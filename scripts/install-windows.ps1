# Tarnkappe unter Windows installieren. In PowerShell ausführen:
#   powershell -ExecutionPolicy Bypass -File install-windows.ps1 [-Quelle <Pfad oder Git-URL>] [-Ordner <Arbeitsordner>]
# Braucht einmalig Internet (Python, Tesseract, KI-Modell). Danach läuft alles offline.
param(
    [string]$Quelle = (Split-Path -Parent $PSScriptRoot),
    [string]$Ordner = "$([Environment]::GetFolderPath('MyDocuments'))\Tarnkappe"
)
$ErrorActionPreference = "Stop"

Write-Host "1/4 Texterkennung (Tesseract) ..."
$tess = "$env:ProgramFiles\Tesseract-OCR"
if (-not (Test-Path "$tess\tesseract.exe")) {
    winget install --id UB-Mannheim.TesseractOCR -e --accept-package-agreements --accept-source-agreements
}
if (-not (Test-Path "$tess\tessdata\deu.traineddata")) {
    # Deutsches Sprachpaket nachladen (der stille Installer bringt nur Englisch mit), braucht Adminrechte
    $tmp = Join-Path $env:TEMP "deu.traineddata"
    Invoke-WebRequest "https://github.com/tesseract-ocr/tessdata_best/raw/main/deu.traineddata" -OutFile $tmp
    Start-Process powershell -Verb RunAs -Wait -ArgumentList "-Command", "Copy-Item '$tmp' '$tess\tessdata\deu.traineddata'"
}

Write-Host "2/4 Python-Umgebung (uv) ..."
if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    powershell -ExecutionPolicy Bypass -c "irm https://astral.sh/uv/install.ps1 | iex"
    $env:Path = "$env:USERPROFILE\.local\bin;$env:Path"
}

Write-Host "3/4 Tarnkappe ..."
uv tool install --force --python 3.12 "tarnkappe[ner] @ $Quelle"
uv tool update-shell | Out-Null
$env:Path = "$env:USERPROFILE\.local\bin;$env:Path"

Write-Host "4/4 KI-Modell (einmalig, ca. 1 GB) und Arbeitsordner ..."
tarnkappe modell-laden
tarnkappe einrichten "$Ordner"
tarnkappe check "$Ordner"
Write-Host "Fertig. Arbeitsordner: $Ordner"
explorer "$Ordner"
