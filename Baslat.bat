@echo off
rem Cift tiklayin: ilk acilista kurar (internet gerekir), sonra uygulamayi acar.
cd /d "%~dp0"
if not exist .venv\kuruldu (
  echo Ilk kurulum yapiliyor...
  py -3.12 -m venv .venv 2>nul || py -3.11 -m venv .venv 2>nul || py -3 -m venv .venv || goto hata
  .venv\Scripts\python -m pip install -q --upgrade pip
  .venv\Scripts\python -m pip install -q -e ".[kisayol,dev]" || goto hata
  echo ok> .venv\kuruldu
)
.venv\Scripts\python -m maskdata %*
goto :eof
:hata
echo Kurulum tamamlanamadi. Python 3.10 - 3.13 kurulu olmali: https://www.python.org/downloads/
pause
