# Script reproducible de empaquetado Windows para NEXORA Desktop (Fase 8 - Opcion A)
# Ejecutar desde desktop\:  powershell -ExecutionPolicy Bypass -File packaging\build_windows.ps1

param(
    [string]$Version = "1.4.0",
    [switch]$SkipTesseract,
    [switch]$SkipInstaller
)

$ErrorActionPreference = "Stop"
$PackagingDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$DesktopDir = Split-Path -Parent $PackagingDir
$VenvPy = Join-Path $DesktopDir "..\.venv\Scripts\python.exe"
$PyInstaller = Join-Path $DesktopDir "..\.venv\Scripts\pyinstaller.exe"

if (-not (Test-Path $VenvPy)) {
    throw "No se encontro el entorno virtual Python en $VenvPy"
}

Push-Location $DesktopDir
try {
    Write-Host "[1/5] Generando THIRD_PARTY_LICENSES.txt..." -ForegroundColor Cyan
    & $VenvPy packaging\generate_licenses.py

    if (-not $SkipTesseract) {
        Write-Host "[2/5] Preparando Tesseract OCR portable (spa + eng)..." -ForegroundColor Cyan
        $TessSrc = "C:\Program Files\Tesseract-OCR"
        $TessDst = Join-Path $PackagingDir "tesseract"
        if (Test-Path $TessSrc) {
            if (Test-Path $TessDst) { Remove-Item -Recurse -Force $TessDst }
            New-Item -ItemType Directory -Force -Path (Join-Path $TessDst "tessdata") | Out-Null
            Copy-Item (Join-Path $TessSrc "tesseract.exe") $TessDst -Force
            Copy-Item (Join-Path $TessSrc "*.dll") $TessDst -Force
            foreach ($lang in @("spa.traineddata", "eng.traineddata", "osd.traineddata")) {
                $lf = Join-Path $TessSrc "tessdata\$lang"
                if (Test-Path $lf) { Copy-Item $lf (Join-Path $TessDst "tessdata") -Force }
            }
        } else {
            Write-Warning "Tesseract no encontrado en $TessSrc; omitiendo bundle OCR portable."
        }
    }

    Write-Host "[3/5] Compilando NEXORA.exe + NEXORA-Updater.exe compartidos (Qt podado)..." -ForegroundColor Cyan
    & $PyInstaller --noconfirm --clean packaging\NEXORA.spec

    if (-not $SkipInstaller) {
        $Iscc = Get-ChildItem -Path "C:\Program Files (x86)\Inno Setup*", "C:\Program Files\Inno Setup*", "$env:LOCALAPPDATA\Programs\Inno Setup*" -Filter "ISCC.exe" -Recurse -ErrorAction SilentlyContinue | Select-Object -First 1 -ExpandProperty FullName
        if ($Iscc) {
            Write-Host "[4/5] Generando payload silencioso NEXORA-Payload.exe con Inno Setup..." -ForegroundColor Cyan
            & $Iscc "/DMyAppVersion=$Version" packaging\NEXORA_Setup.iss

            $DistInstallerDir = Join-Path $PackagingDir "dist_installer"
            if (-not (Test-Path $DistInstallerDir)) {
                New-Item -ItemType Directory -Force -Path $DistInstallerDir | Out-Null
            }

            Write-Host "[5/5] Empaquetando instalador grafico propio NEXORA-Setup.exe..." -ForegroundColor Cyan
            & $PyInstaller --noconfirm --clean --distpath $DistInstallerDir packaging\NEXORA-Setup.spec

            $SetupExe = Join-Path $DistInstallerDir "NEXORA-Setup.exe"
            if (Test-Path $SetupExe) {
                $Hash = (Get-FileHash -Path $SetupExe -Algorithm SHA256).Hash.ToLower()
                "$Hash  NEXORA-Setup.exe" | Set-Content -Path (Join-Path $DistInstallerDir "SHA256SUMS.txt") -Encoding ascii
                $SizeMb = [math]::Round((Get-Item $SetupExe).Length / 1MB, 1)
                Write-Host "NEXORA-Setup.exe generado ($SizeMb MB) | SHA256: $Hash" -ForegroundColor Green
            }
        } else {
            Write-Warning "Inno Setup (ISCC.exe) no instalado; instala Inno Setup 6 para compilar NEXORA-Setup.exe."
        }
    }
}
finally {
    Pop-Location
}
