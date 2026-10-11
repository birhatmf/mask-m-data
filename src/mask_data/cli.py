from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .pdf import MaskingError, mask_pdf
from .xlsx import mask_xlsx


MASKERS = {".pdf": mask_pdf, ".xlsx": mask_xlsx}


def parser() -> argparse.ArgumentParser:
    command = argparse.ArgumentParser(
        prog="mask-data", description="Locally redact personal data from PDF and XLSX files."
    )
    command.add_argument("source", type=Path)
    command.add_argument("-o", "--output", type=Path)
    command.add_argument("--report", type=Path, help="Write a privacy-safe JSON report")
    return command


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    extension = args.source.suffix.lower()
    masker = MASKERS.get(extension)
    if masker is None:
        print(f"error: unsupported format: {extension or '(none)'}", file=sys.stderr)
        return 2
    output = args.output or args.source.with_name(f"{args.source.stem}.masked{extension}")
    try:
        result = masker(args.source, output)
    except (MaskingError, OSError, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2

    rendered = json.dumps(result, ensure_ascii=False, indent=2)
    if args.report:
        args.report.write_text(rendered + "\n", encoding="utf-8")
    print(rendered)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
