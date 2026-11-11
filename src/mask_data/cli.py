from __future__ import annotations

import argparse
import json
import logging
import sys
import traceback
from pathlib import Path

from .core import MaskingError
from .formats import FORMATS
from .logging_setup import configure_logging, describe, log_path

logger = logging.getLogger(__name__)


def parser() -> argparse.ArgumentParser:
    command = argparse.ArgumentParser(
        prog="mask-data", description="Locally redact personal data from PDF and XLSX files."
    )
    command.add_argument("source", type=Path)
    command.add_argument("-o", "--output", type=Path)
    command.add_argument("--report", type=Path, help="Write a privacy-safe JSON report")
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
    try:
        result = fmt.masker(args.source, output)
    except (MaskingError, OSError, ValueError) as error:
        logger.exception("maskeleme başarısız: %s", args.source)
        print(f"error: {error}", file=sys.stderr)
        if args.debug:
            traceback.print_exc()
        return 2
    except Exception as error:  # noqa: BLE001
        logger.exception("beklenmeyen hata: %s", args.source)
        print(f"error: {describe(error)}", file=sys.stderr)
        print(f"details: {log_path()} (MASK_DATA_LOG_STDERR=1 ile canlı izleyin)", file=sys.stderr)
        if args.debug:
            traceback.print_exc()
        return 1

    rendered = json.dumps(result, ensure_ascii=False, indent=2)
    if args.report:
        args.report.write_text(rendered + "\n", encoding="utf-8")
    print(rendered)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
