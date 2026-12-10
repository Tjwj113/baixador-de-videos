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
# Formato do sha256sum: fim de linha LF e sem BOM, para "sha256sum -c" funcionar
# no Linux/Git Bash. (Out-File gravaria CRLF.) Caminho absoluto: o .NET não
# segue o Set-Location do PowerShell.
[IO.File]::WriteAllText(
    (Join-Path $PSScriptRoot "dist\BaixadorDeVideos.exe.sha256"),
    "$hash  BaixadorDeVideos.exe`n",
    [Text.Encoding]::ASCII
)
Write-Host "Pronto: dist\BaixadorDeVideos.exe"
Write-Host "SHA-256: $hash"
