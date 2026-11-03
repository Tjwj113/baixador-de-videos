# Gera dist\BaixadorDeVideos.exe com o PyInstaller, num ambiente virtual separado.
# Uso (PowerShell, na pasta do projeto):  .\build.ps1
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

if (-not (Test-Path ".venv-build")) {
    python -m venv .venv-build
}
& .\.venv-build\Scripts\python.exe -m pip install --disable-pip-version-check -q pyinstaller

& .\.venv-build\Scripts\python.exe baixador_youtube.py --self-test
if ($LASTEXITCODE -ne 0) { throw "Autoteste falhou; o .exe não foi gerado." }

& .\.venv-build\Scripts\python.exe -m PyInstaller --noconfirm --clean --onefile --windowed `
    --name BaixadorDeVideos `
    --icon assets\icone.ico `
    --add-data "assets\icone.ico;assets" `
    baixador_youtube.py

$hash = (Get-FileHash dist\BaixadorDeVideos.exe -Algorithm SHA256).Hash.ToLower()
"$hash  BaixadorDeVideos.exe" | Out-File -Encoding ascii dist\BaixadorDeVideos.exe.sha256
Write-Host "Pronto: dist\BaixadorDeVideos.exe"
Write-Host "SHA-256: $hash"
