#!/usr/bin/env bash
# macOS (.dmg) disk imajı üretici.
# Ön koşul: dist/Mask Data.app (macOS üzerinde scripts/build_portable.py ile üretilmiş) ve hdiutil.
set -euo pipefail

ROOT="$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)"
VERSION="${MASK_DATA_VERSION:-1.0.0}"
APP_BUNDLE="$ROOT/dist/Mask Data.app"
OUT_DIR="$ROOT/downloads"
OUT_DMG="$OUT_DIR/MaskData-${VERSION}-macos.dmg"

if [ ! -d "$APP_BUNDLE" ]; then
  echo "HATA: $APP_BUNDLE bulunamadı. Önce macOS üzerinde scripts/build_portable.py çalıştırın." >&2
  exit 1
fi

mkdir -p "$OUT_DIR"
STAGE="$(mktemp -d)"
trap 'rm -rf "$STAGE"' EXIT

cp -R "$APP_BUNDLE" "$STAGE/Mask Data.app"
ln -s /Applications "$STAGE/Applications"

rm -f "$OUT_DMG"
hdiutil create \
  -volname "Mask Data ${VERSION}" \
  -srcfolder "$STAGE" \
  -ov \
  -format UDZO \
  "$OUT_DMG"

echo "macOS DMG paketi hazır: $OUT_DMG"
