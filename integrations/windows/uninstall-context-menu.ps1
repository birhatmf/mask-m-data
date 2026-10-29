$extensions = @(".pdf", ".xlsx", ".docx", ".jpg", ".jpeg", ".png", ".tiff", ".tif", ".bmp", ".webp", ".txt", ".md", ".csv", ".tsv", ".json", ".html", ".xml", ".rtf")

foreach ($extension in $extensions) {
    $verb = "HKCU:\Software\Classes\SystemFileAssociations\$extension\shell\MaskData.Filter"
    Remove-Item -LiteralPath $verb -Recurse -Force -ErrorAction SilentlyContinue
}

Write-Host "Mask Data sağ tık menüsü kaldırıldı."
