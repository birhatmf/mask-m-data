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

$Installer = Join-Path $Root "downloads\MaskData-Setup-1.0.0-win64.exe"

# Opsiyonel Authenticode imzası: CI'da WINDOWS_CERT_BASE64 + WINDOWS_CERT_PASSWORD verilirse signtool uygulanır.
# Sertifika yoksa sessizce atlanır (yerel/unsigned derleme).
if ($env:WINDOWS_CERT_BASE64) {
    Write-Host "Windows kurulum dosyası imzalanıyor..."
    $Pfx = Join-Path $env:RUNNER_TEMP "mask-data-cert.pfx"
    [IO.File]::WriteAllBytes($Pfx, [Convert]::FromBase64String($env:WINDOWS_CERT_BASE64))
    $Signtool = Get-Command signtool.exe -ErrorAction SilentlyContinue
    if (-not $Signtool) {
        $Candidates = Get-ChildItem "C:\Program Files (x86)\Windows Kits\10\bin" -Recurse -Filter signtool.exe -ErrorAction SilentlyContinue |
            Where-Object { $_.FullName -match "x64" } | Sort-Object FullName -Descending
        if ($Candidates) { $Signtool = $Candidates[0] }
    }
    if ($Signtool) {
        & $Signtool.Source sign /f $Pfx /p $env:WINDOWS_CERT_PASSWORD /fd SHA256 /tr http://timestamp.digicert.com /td SHA256 $Installer
        if ($LASTEXITCODE -ne 0) { Write-Error "signtool imzalama başarısız"; exit $LASTEXITCODE }
    } else {
        Write-Warning "signtool.exe bulunamadı; imzalama atlandı."
    }
    Remove-Item $Pfx -ErrorAction SilentlyContinue
} else {
    Write-Warning "WINDOWS_CERT_BASE64 yok; kurulum dosyası imzalanmadı (SmartScreen uyarabilir)."
}

Write-Host "Windows kurulum dosyası hazır: downloads\MaskData-Setup-1.0.0-win64.exe"
