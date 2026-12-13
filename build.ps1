<#
.SYNOPSIS
    Builds ScanDownloader.exe (one file, no console window) next to this script.
.PARAMETER Python
    A Python with curl_cffi, pillow, img2pdf, pymupdf (>=1.26,<2) and pyinstaller installed.
#>
param([string]$Python = "python")

$ErrorActionPreference = "Stop"
$work = Join-Path ([IO.Path]::GetTempPath()) "scandl-build"

& $Python -m PyInstaller --noconfirm --clean --onefile --windowed --noupx --name ScanDownloader `
    --distpath $PSScriptRoot --workpath $work --specpath $work `
    --paths $PSScriptRoot --collect-submodules scandl `
    --hidden-import html.parser --hidden-import xml.etree.ElementTree --hidden-import xml.dom.minidom `
    --hidden-import configparser --hidden-import logging.handlers --hidden-import uuid `
    --hidden-import urllib.robotparser `
    (Join-Path $PSScriptRoot "app.py")
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed with exit code $LASTEXITCODE" }

Remove-Item -LiteralPath $work -Recurse -Force
Get-Item (Join-Path $PSScriptRoot "ScanDownloader.exe") | Select-Object Name, @{n = "MB"; e = { [math]::Round($_.Length / 1MB, 2) } }
