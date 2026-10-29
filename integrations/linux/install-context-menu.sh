#!/bin/sh
set -eu

EXECUTABLE=${1:-}
if [ -z "$EXECUTABLE" ] || [ ! -x "$EXECUTABLE" ]; then
  echo "Kullanım: $0 /tam/yol/MaskData" >&2
  exit 1
fi

SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
TEMPLATES="$SCRIPT_DIR/templates"
BIN_DIR="$HOME/.local/bin"
APPLICATIONS_DIR="$HOME/.local/share/applications"
KDE_DIR="$HOME/.local/share/kio/servicemenus"
NAUTILUS_DIR="$HOME/.local/share/nautilus/scripts"
WRAPPER="$BIN_DIR/mask-data-filter"

mkdir -p "$BIN_DIR" "$APPLICATIONS_DIR" "$KDE_DIR" "$NAUTILUS_DIR"
escaped_executable=$(printf '%s' "$EXECUTABLE" | sed 's/[&|]/\\&/g')
escaped_wrapper=$(printf '%s' "$WRAPPER" | sed 's/[&|]/\\&/g')
sed "s|__EXECUTABLE__|$escaped_executable|g" "$TEMPLATES/mask-data-wrapper" > "$WRAPPER"
sed "s|__WRAPPER__|$escaped_wrapper|g" "$TEMPLATES/mask-data.desktop" > "$APPLICATIONS_DIR/mask-data.desktop"
sed "s|__WRAPPER__|$escaped_wrapper|g" "$TEMPLATES/mask-data-servicemenu.desktop" > "$KDE_DIR/mask-data.desktop"
sed "s|__WRAPPER__|$escaped_wrapper|g" "$TEMPLATES/Mask Data ile Filtrele" > "$NAUTILUS_DIR/Mask Data ile Filtrele"
chmod +x "$WRAPPER" "$KDE_DIR/mask-data.desktop" "$NAUTILUS_DIR/Mask Data ile Filtrele"

command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database "$APPLICATIONS_DIR" || true
echo "Kuruldu: Dolphin doğrudan; GNOME Files > Betikler/Scripts altında 'Mask Data ile Filtrele'."
