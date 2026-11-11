#!/bin/sh
set -eu

APP_PATH=${1:-}
if [ -z "$APP_PATH" ] || [ ! -d "$APP_PATH/Contents/MacOS" ]; then
  echo "Kullanım: $0 '/Applications/Mask Data.app'" >&2
  exit 1
fi

SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
SOURCE="$SCRIPT_DIR/Mask Data ile Filtrele.workflow"
TARGET="$HOME/Library/Services/Mask Data ile Filtrele.workflow"
EXECUTABLE_NAME=$(/usr/libexec/PlistBuddy -c 'Print :CFBundleExecutable' "$APP_PATH/Contents/Info.plist")
EXECUTABLE="$APP_PATH/Contents/MacOS/$EXECUTABLE_NAME"

if [ ! -x "$EXECUTABLE" ]; then
  echo "Uygulama çalıştırılabilir dosyası bulunamadı: $EXECUTABLE" >&2
  exit 1
fi

mkdir -p "$TARGET/Contents"
cp "$SOURCE/Contents/Info.plist" "$TARGET/Contents/Info.plist"
cp "$SOURCE/Contents/document.wflow" "$TARGET/Contents/document.wflow"
COMMAND="\"$EXECUTABLE\" --context-filter \"\$@\" >\"\${TMPDIR:-/tmp}/mask-data-quick-action.log\" 2>&1"
/usr/bin/plutil -replace actions.0.action.ActionParameters.COMMAND_STRING -string "$COMMAND" "$TARGET/Contents/document.wflow"
/usr/bin/killall pbs 2>/dev/null || true

echo "Kuruldu: Finder > Hızlı Eylemler > Mask Data ile filtrele"
