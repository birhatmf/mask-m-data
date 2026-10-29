#!/bin/sh
set -eu
rm -rf "$HOME/Library/Services/Mask Data ile Filtrele.workflow"
/usr/bin/killall pbs 2>/dev/null || true
echo "Mask Data Finder Hızlı Eylemi kaldırıldı."
