# Script reproducible de empaquetado Windows para NEXORA Desktop (Fase 8 - Opcion A)
# Ejecutar desde desktop\:  powershell -ExecutionPolicy Bypass -File packaging\build_windows.ps1

param(
    [string]$Version = "1.4.4",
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
    $PkgVersion = (& $VenvPy -c "from pathlib import Path; import sys; sys.path.insert(0, 'packaging'); from version_info import read_nexora_version; print(read_nexora_version())").Trim()
    if ($PkgVersion -ne $Version) {
        throw "ERROR FATAL DE VERSION: build_windows.ps1 recibio -Version '$Version' pero nexora.__version__ es '$PkgVersion'."
    }
    Write-Host "[1/5] Generando THIRD_PARTY_LICENSES.txt (v$Version)..." -ForegroundColor Cyan
    & $VenvPy packaging\generate_licenses.py

    if ($SkipTesseract) {
        if (-not $SkipInstaller) {
            throw "No se permite compilar el instalador de produccion con -SkipTesseract: Tesseract OCR portable (spa + eng) es obligatorio."
        }
        $env:NEXORA_ALLOW_MISSING_TESSERACT = "1"
    } else {
        Remove-Item Env:NEXORA_ALLOW_MISSING_TESSERACT -ErrorAction SilentlyContinue
        Write-Host "[2/5] Preparando y verificando Tesseract OCR portable (spa + eng)..." -ForegroundColor Cyan
        $TessCandidates = @(
            "C:\Program Files\Tesseract-OCR",
            "C:\Program Files (x86)\Tesseract-OCR",
            "$env:LOCALAPPDATA\Programs\Tesseract-OCR"
        )
        $CmdTess = Get-Command tesseract.exe -ErrorAction SilentlyContinue
        if ($CmdTess) {
            $TessCandidates += (Split-Path -Parent $CmdTess.Source)
        }
        $TessSrc = $TessCandidates | Where-Object { $_ -and (Test-Path (Join-Path $_ "tesseract.exe")) } | Select-Object -First 1
        if (-not $TessSrc) {
            throw "ERROR FATAL OCR: No se encontro tesseract.exe en rutas estandar ni en PATH. Instala Tesseract OCR (spa + eng) antes de compilar."
        }

        $TessDst = Join-Path $PackagingDir "tesseract"
        $TessDataDst = Join-Path $TessDst "tessdata"
        if (Test-Path $TessDst) { Remove-Item -Recurse -Force $TessDst }
        New-Item -ItemType Directory -Force -Path $TessDataDst | Out-Null

        Copy-Item (Join-Path $TessSrc "tesseract.exe") $TessDst -Force
        $DllFiles = Get-ChildItem -Path $TessSrc -Filter "*.dll" -File -ErrorAction SilentlyContinue
        if (-not $DllFiles -or $DllFiles.Count -eq 0) {
            throw "ERROR FATAL OCR: No se encontraron DLLs requeridas junto a $TessSrc\tesseract.exe."
        }
        foreach ($dll in $DllFiles) {
            Copy-Item $dll.FullName $TessDst -Force
        }

        # Idiomas obligatorios (spa y eng) + opcional osd
        foreach ($reqLang in @("spa.traineddata", "eng.traineddata")) {
            $lf = Join-Path $TessSrc "tessdata\$reqLang"
            if (-not (Test-Path $lf) -or (Get-Item $lf).Length -lt 1024) {
                throw "ERROR FATAL OCR: Falta el modelo obligatorio $reqLang en $TessSrc\tessdata."
            }
            Copy-Item $lf $TessDataDst -Force
        }
        $OsdFile = Join-Path $TessSrc "tessdata\osd.traineddata"
        if (Test-Path $OsdFile) {
            Copy-Item $OsdFile $TessDataDst -Force
        }

        # Verificacion posterior al copiado (fail-closed)
        $CopiedExe = Join-Path $TessDst "tesseract.exe"
        $CopiedDllCount = (Get-ChildItem -Path $TessDst -Filter "*.dll" -File).Count
        if (-not (Test-Path $CopiedExe) -or $CopiedDllCount -eq 0 -or -not (Test-Path (Join-Path $TessDataDst "spa.traineddata")) -or -not (Test-Path (Join-Path $TessDataDst "eng.traineddata"))) {
            throw "ERROR FATAL OCR: El bundle portable en $TessDst quedo incompleto."
        }
        Write-Host "  OK Tesseract portable: tesseract.exe + $CopiedDllCount DLLs + spa/eng.traineddata verificados." -ForegroundColor Green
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
