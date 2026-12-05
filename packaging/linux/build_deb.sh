#!/usr/bin/env bash
# Debian / Ubuntu (.deb) kurulum paketi üretici.
# Ön koşul: dist/MaskData/ (scripts/build_portable.py ile üretilmiş) ve dpkg-deb.
set -euo pipefail

ROOT="$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)"
VERSION="${MASK_DATA_VERSION:-1.0.0}"
ARCH="${MASK_DATA_ARCH:-amd64}"
DIST_DIR="$ROOT/dist/MaskData"
OUT_DIR="$ROOT/downloads"
OUT_DEB="$OUT_DIR/mask-data_${VERSION}_${ARCH}.deb"

if [ ! -x "$DIST_DIR/MaskData" ]; then
  echo "HATA: $DIST_DIR/MaskData bulunamadı. Önce scripts/build_portable.py çalıştırın." >&2
  exit 1
fi

mkdir -p "$OUT_DIR"
STAGE="$(mktemp -d)"
trap 'rm -rf "$STAGE"' EXIT

mkdir -p \
  "$STAGE/DEBIAN" \
  "$STAGE/opt/mask-data" \
  "$STAGE/usr/bin" \
  "$STAGE/usr/share/applications"

cp -a "$DIST_DIR/." "$STAGE/opt/mask-data/"
chmod 755 "$STAGE/opt/mask-data/MaskData"

cat > "$STAGE/usr/bin/mask-data-app" <<'EOF'
#!/bin/sh
export MASK_DATA_DESKTOP_MODE=1
exec /opt/mask-data/MaskData "$@"
EOF
chmod 755 "$STAGE/usr/bin/mask-data-app"

cat > "$STAGE/usr/share/applications/mask-data.desktop" <<'EOF'
[Desktop Entry]
Type=Application
Name=Mask Data
GenericName=KVKK Belge Maskeleme
Comment=PDF, Excel, Word ve görüntülerdeki kişisel verileri çevrimdışı maskeleyin
Exec=/usr/bin/mask-data-app
Terminal=false
Categories=Office;Utility;Security;
StartupNotify=true
EOF

INSTALLED_KB="$(du -sk "$STAGE/opt/mask-data" | awk '{print $1}')"

cat > "$STAGE/DEBIAN/control" <<EOF
Package: mask-data
Version: ${VERSION}
Section: utils
Priority: optional
Architecture: ${ARCH}
Installed-Size: ${INSTALLED_KB}
Maintainer: Mask Data <security@maskdata.local>
Description: %100 cevrimdisi kurumsal KVKK / PHI belge maskeleme uygulamasi
 PDF, Word, Excel, goruntu ve metin belgelerindeki kisisel verileri
 buluta cikmadan kalici olarak maskeler.
EOF

cat > "$STAGE/DEBIAN/postinst" <<'EOF'
#!/bin/sh
set -e
if command -v update-desktop-database >/dev/null 2>&1; then
  update-desktop-database /usr/share/applications >/dev/null 2>&1 || true
fi
EOF
chmod 755 "$STAGE/DEBIAN/postinst"
chmod 755 "$STAGE/DEBIAN"

dpkg-deb --build --root-owner-group "$STAGE" "$OUT_DEB"
echo "Debian kurulum paketi hazır: $OUT_DEB"
