# Mask Data Windows (.exe) kurulum sihirbazı derleyici
# Kullanım (Windows PowerShell):
#   .\packaging\windows\build_exe.ps1
$ErrorActionPreference = "Stop"

$Root = Resolve-Path (Join-Path $PSScriptRoot "..\..")
Set-Location $Root
$env:PYTHONUTF8 = "1"
$env:PYTHONIOENCODING = "utf-8"

$Python = if (Test-Path ".venv\Scripts\python.exe") { ".venv\Scripts\python.exe" } else { "python" }
Write-Host "1/2 PyInstaller taşınabilir paket üretiliyor..."
& $Python scripts/build_portable.py
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

$Iscc = Get-Command iscc -ErrorAction SilentlyContinue
if (-not $Iscc) {
    $DefaultIscc = "C:\Program Files (x86)\Inno Setup 6\ISCC.exe"
    if (Test-Path $DefaultIscc) {
        $IsccPath = $DefaultIscc
    } else {
        Write-Error "Inno Setup 6 (ISCC.exe) bulunamadı. https://jrsoftware.org/isinfo.php adresinden kurun veya 'choco install innosetup' çalıştırın."
        exit 1
    }
} else {
    $IsccPath = $Iscc.Source
}

New-Item -ItemType Directory -Force -Path (Join-Path $Root "downloads") | Out-Null
Write-Host "2/2 Windows kurulum sihirbazı (.exe) derleniyor..."
& $IsccPath "packaging\windows\MaskData.iss"
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

Write-Host "Windows kurulum dosyası hazır: downloads\MaskData-Setup-1.0.0-win64.exe"
