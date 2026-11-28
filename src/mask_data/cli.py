from __future__ import annotations

import argparse
import json
import logging
import sys
import time
import traceback
from pathlib import Path

from .audit import record_event, sha256_file
from .core import MaskingError
from .formats import FORMATS
from .logging_setup import configure_logging, describe, log_path
from .policy import PRESETS, get_policy

logger = logging.getLogger(__name__)


def parser() -> argparse.ArgumentParser:
    command = argparse.ArgumentParser(
        prog="mask-data", description="Locally redact personal data from PDF, Office, image, and text files."
    )
    command.add_argument("source", type=Path)
    command.add_argument("-o", "--output", type=Path)
    command.add_argument("--report", type=Path, help="Write a privacy-safe JSON report")
    command.add_argument(
        "--preset",
        choices=tuple(PRESETS),
        default="medical",
        help="Maskeleme politikası profili (varsayılan: medical)",
    )
    command.add_argument("--stamp-labels", action="store_true", help="Siyah kutu üzerine [TCKN]/[PERSON] etiketi yaz")
    command.add_argument("--password", default="", help="Parola korumalı PDF şifresi")
    command.add_argument("--allow", action="append", default=[], help="Korunacak özel terim (allowlist, tekrarlanabilir)")
    command.add_argument("--deny", action="append", default=[], help="Zorunlu maskelenecek terim (denylist, tekrarlanabilir)")
    command.add_argument("--debug", action="store_true", help="Print the full traceback on failure")
    return command


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    configure_logging()
    extension = args.source.suffix.lower()
    fmt = FORMATS.get(extension)
    if fmt is None:
        print(f"error: unsupported format: {extension or '(none)'}", file=sys.stderr)
        return 2
    output = args.output or args.source.with_name(f"{args.source.stem}.masked{extension}")
    policy = get_policy(
        args.preset,
        allowlist=tuple(args.allow),
        denylist=tuple(args.deny),
        stamp_labels=args.stamp_labels,
        pdf_password=args.password,
    )
    started = time.perf_counter()
    try:
        result = fmt.masker(args.source, output, policy=policy)
    except (MaskingError, OSError, ValueError) as error:
        record_event(
            channel="cli",
            preset=policy.preset,
            extension=extension,
            status="error",
            duration_ms=int((time.perf_counter() - started) * 1000),
            input_sha256=sha256_file(args.source),
        )
        logger.exception("maskeleme başarısız: %s", args.source)
        print(f"error: {error}", file=sys.stderr)
        if args.debug:
            traceback.print_exc()
        return 2
    except Exception as error:  # noqa: BLE001
        record_event(
            channel="cli",
            preset=policy.preset,
            extension=extension,
            status="error",
            duration_ms=int((time.perf_counter() - started) * 1000),
            input_sha256=sha256_file(args.source),
        )
        logger.exception("beklenmeyen hata: %s", args.source)
        print(f"error: {describe(error)}", file=sys.stderr)
        print(f"details: {log_path()} (MASK_DATA_LOG_STDERR=1 ile canlı izleyin)", file=sys.stderr)
        if args.debug:
            traceback.print_exc()
        return 1

    record_event(
        channel="cli",
        preset=policy.preset,
        extension=extension,
        status="ok",
        redacted=int(result.get("redacted", 0)),
        counts=result.get("counts"),
        duration_ms=int((time.perf_counter() - started) * 1000),
        input_sha256=sha256_file(args.source),
        output_sha256=sha256_file(output),
    )

    rendered = json.dumps(result, ensure_ascii=False, indent=2)
    if args.report:
        args.report.write_text(rendered + "\n", encoding="utf-8")
    print(rendered)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
