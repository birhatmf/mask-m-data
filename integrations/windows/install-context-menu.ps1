param(
    [Parameter(Mandatory = $true)]
    [string]$ExecutablePath
)

$resolved = (Resolve-Path -LiteralPath $ExecutablePath -ErrorAction Stop).Path
$extensions = @(".pdf", ".xlsx", ".docx", ".jpg", ".jpeg", ".png", ".tiff", ".tif", ".bmp", ".webp", ".txt", ".md", ".csv", ".tsv", ".json", ".html", ".xml", ".rtf")

foreach ($extension in $extensions) {
    $verb = "HKCU:\Software\Classes\SystemFileAssociations\$extension\shell\MaskData.Filter"
    $command = Join-Path $verb "command"

    New-Item -Path $verb -Force | Out-Null
    Set-Item -Path $verb -Value "Mask Data ile filtrele"
    New-ItemProperty -Path $verb -Name "Icon" -Value $resolved -PropertyType String -Force | Out-Null
    New-ItemProperty -Path $verb -Name "MultiSelectModel" -Value "Player" -PropertyType String -Force | Out-Null
    New-Item -Path $command -Force | Out-Null
    Set-Item -Path $command -Value ('"{0}" --context-filter "%1" %*' -f $resolved)
}

Write-Host "Kuruldu: desteklenen dosya türlerinin sağ tık menüsünde 'Mask Data ile filtrele'."
