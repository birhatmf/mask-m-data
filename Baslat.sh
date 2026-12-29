#!/bin/bash
# Linux: ilk çalıştırmada kurar (internet gerekir), sonra uygulamayı açar. Dosya verilirse komut satırı gibi çalışır.
HERE="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)" || exit 1
VENV="$HERE/.venv-linux"      # .venv başka bilgisayardan (Mac) kopyalanmış olabilir, ona dokunulmaz
dur() { echo "$1"; [ -t 0 ] && read -rp "Kapatmak için Enter'a basın."; exit 1; }
if [ ! -f "$VENV/kuruldu" ] || [ "$HERE/pyproject.toml" -nt "$VENV/kuruldu" ] || ! "$VENV/bin/python" -c '' 2>/dev/null; then
  echo "İlk kurulum yapılıyor, birkaç dakika sürebilir..."
  PY=""
  for p in python3.13 python3.12 python3.11 python3.10 python3; do
    if command -v "$p" >/dev/null && "$p" -c 'import sys, ensurepip, venv; sys.exit(not (3,10) <= sys.version_info < (3,14))' 2>/dev/null; then PY=$p; break; fi
  done
  if [ -n "$PY" ]; then
    "$PY" -m venv --clear "$VENV" && "$VENV/bin/pip" install -q --upgrade pip && "$VENV/bin/pip" install -q -e "$HERE[kisayol,dev]"
  elif command -v uv >/dev/null; then      # sistem Python'u fazla yeniyse uv uygun sürümü kendisi bulur
    uv venv -q --clear --python 3.13 "$VENV" && uv pip install -q --python "$VENV/bin/python" -e "$HERE[kisayol,dev]"
  else
    dur "Python 3.10 ile 3.13 arası bir sürüm (venv ile) ya da uv gerekli: https://docs.astral.sh/uv/"
  fi || dur "Kurulum tamamlanamadı."
  touch "$VENV/kuruldu"
fi
if [ ! -f "$HERE/models/ner-en/model_quantized.onnx" ]; then
  echo "İngilizce ad tanıma modeli indiriliyor (yaklaşık 87 MB)..."
  "$VENV/bin/python" "$HERE/araclar/modelleri_indir.py" || echo "Model indirilemedi. Uygulama açılır ama İngilizce belgeler hazır sayılmaz."
fi
exec "$VENV/bin/python" -m maskdata "$@"
