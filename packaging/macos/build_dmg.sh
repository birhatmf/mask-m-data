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

# Opsiyonel imzalama: CI'da MACOS_SIGN_IDENTITY + MACOS_SIGN_KEYCHAIN verilirse .app imzalanır.
# Sertifika yoksa (yerel/unsigned derleme) sessizce atlanır; paket yine üretilir.
if [ -n "${MACOS_SIGN_IDENTITY:-}" ]; then
  echo "Kod imzalanıyor: $MACOS_SIGN_IDENTITY"
  codesign --force --deep --timestamp \
    --options runtime \
    --sign "$MACOS_SIGN_IDENTITY" \
    "$APP_BUNDLE"
  codesign --verify --strict --verbose=2 "$APP_BUNDLE"
else
  echo "UYARI: MACOS_SIGN_IDENTITY yok; .app imzalanmadı (Gatekeeper uyarabilir)."
fi

mkdir -p "$OUT_DIR"
STAGE="$(mktemp -d)"
trap 'rm -rf "$STAGE"' EXIT

cp -R "$APP_BUNDLE" "$STAGE/Mask Data.app"
ln -s /Applications "$STAGE/Applications"

rm -f "$OUT_DMG"
if [ -n "${MACOS_SIGN_IDENTITY:-}" ]; then
  hdiutil create \
    -volname "Mask Data ${VERSION}" \
    -srcfolder "$STAGE" \
    -ov \
    -format UDZO \
    -sign "$MACOS_SIGN_IDENTITY" \
    "$OUT_DMG"
else
  hdiutil create \
    -volname "Mask Data ${VERSION}" \
    -srcfolder "$STAGE" \
    -ov \
    -format UDZO \
    "$OUT_DMG"
fi

echo "macOS DMG paketi hazır: $OUT_DMG"
