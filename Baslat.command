#!/bin/bash
# Çift tıklayın: ilk açılışta kurar (internet gerekir), sonra uygulamayı açar.
cd "$(dirname "$0")" || exit 1
PY=""
for p in python3.13 python3.12 python3.11 python3.10 python3; do
  if command -v $p >/dev/null && $p -c 'import sys; sys.exit(not (3,10) <= sys.version_info < (3,14))'; then PY=$p; break; fi
done
[ -z "$PY" ] && { echo "Python 3.10 ile 3.13 arası bir sürüm gerekli: https://www.python.org/downloads/"; read -r; exit 1; }
if [ ! -f .venv/kuruldu ] || [ pyproject.toml -nt .venv/kuruldu ]; then
  echo "İlk kurulum yapılıyor..."
  $PY -m venv .venv && .venv/bin/pip install -q --upgrade pip && .venv/bin/pip install -q -e ".[kisayol,dev]" && touch .venv/kuruldu || { echo "Kurulum tamamlanamadı."; read -r; exit 1; }
fi
exec .venv/bin/python -m maskdata "$@"
