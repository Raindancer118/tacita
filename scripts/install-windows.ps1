# Tarnkappe unter Windows installieren (Doppelklick auf Installieren.bat im Release-Paket).
# Braucht einmalig Internet: Texterkennung, Python-Laufzeit und KI-Modell. Danach läuft alles offline.
param(
    [string]$Ordner = "$([Environment]::GetFolderPath('MyDocuments'))\Tarnkappe"
)
$ErrorActionPreference = "Stop"
$hier = $PSScriptRoot

Write-Host "1/5 Texterkennung (Tesseract) ..."
$tess = "$env:ProgramFiles\Tesseract-OCR"
if (-not (Test-Path "$tess\tesseract.exe")) {
    winget install --id UB-Mannheim.TesseractOCR -e --accept-package-agreements --accept-source-agreements
}
if (-not (Test-Path "$tess\tessdata\deu.traineddata")) {
    # Der stille Installer bringt nur Englisch mit. Kopieren nach Programme braucht Adminrechte.
    $tmp = Join-Path $env:TEMP "deu.traineddata"
    Invoke-WebRequest "https://github.com/tesseract-ocr/tessdata_best/raw/main/deu.traineddata" -OutFile $tmp
    Start-Process powershell -Verb RunAs -Wait -ArgumentList "-Command", "Copy-Item '$tmp' '$tess\tessdata\deu.traineddata'"
}

Write-Host "2/5 Python-Laufzeit (uv) ..."
if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    powershell -ExecutionPolicy Bypass -c "irm https://astral.sh/uv/install.ps1 | iex"
}
$env:Path = "$env:USERPROFILE\.local\bin;$env:Path"

Write-Host "3/5 Tarnkappe-Engine ..."
$wheel = Get-ChildItem $hier -Filter "tarnkappe-*.whl" | Select-Object -First 1
$quelle = if ($wheel) { $wheel.FullName } else { Split-Path -Parent $hier }
uv tool install --force --python 3.12 "tarnkappe[ner] @ $quelle"
uv tool update-shell | Out-Null

Write-Host "4/5 KI-Modell (einmalig, ca. 1 GB) ..."
tarnkappe modell-laden
tarnkappe einrichten "$Ordner"
tarnkappe check "$Ordner"

Write-Host "5/5 App und Verknüpfungen ..."
$exe = Join-Path $hier "Tarnkappe.exe"
if (Test-Path $exe) {
    $ziel = "$env:LOCALAPPDATA\Programs\Tarnkappe"
    New-Item -ItemType Directory -Force $ziel | Out-Null
    Copy-Item $exe "$ziel\Tarnkappe.exe" -Force
    $shell = New-Object -ComObject WScript.Shell
    foreach ($ort in @([Environment]::GetFolderPath('Desktop'), "$env:APPDATA\Microsoft\Windows\Start Menu\Programs")) {
        $lnk = $shell.CreateShortcut("$ort\Tarnkappe.lnk")
        $lnk.TargetPath = "$ziel\Tarnkappe.exe"
        $lnk.Save()
    }
    Start-Process "$ziel\Tarnkappe.exe"
}
Write-Host "Fertig. Arbeitsordner: $Ordner"
