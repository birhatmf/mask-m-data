import os

os.environ.setdefault("MASK_DATA_DESKTOP_MODE", "1")

from mask_data.launcher import main


if __name__ == "__main__":
    raise SystemExit(main())
