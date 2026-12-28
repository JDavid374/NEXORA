# Guía reproducible de empaquetado y distribución — NEXORA Desktop (Fase 8)

## 1. Windows 10/11 x64

### Requisitos de compilación
- Entorno virtual Python 3.15.2 con `requirements-dev.txt` y `pyinstaller==6.22.3`.
- **Tesseract OCR** instalado en `C:\Program Files\Tesseract-OCR` (con `spa` y `eng`) para empaquetarlo como bundle portable dentro de `tesseract/` (~45 MB, Apache 2.0) sin requerir instaladores externos ni avisos UAC al usuario final.
- **Inno Setup 6** (`ISCC.exe`) para generar `NEXORA-Setup.exe`.

### Pasos de build
```powershell
cd desktop
powershell -ExecutionPolicy Bypass -File packaging\build_windows.ps1 -Version 1.4.0
```

Artefactos generados:
- `desktop/dist/NEXORA/NEXORA.exe` (`console=False`, enlace dinámico Qt LGPL-3.0, sin `QtWebEngine`).
- `desktop/dist/NEXORA-Updater/NEXORA-Updater.exe` (UI compartida con separador diagonal, carrusel claro/oscuro, verificación SHA-256 y desinstalador).
- `desktop/packaging/dist_installer/NEXORA-Setup.exe` + `SHA256SUMS.txt` (listo para adjuntar en GitHub Releases bajo el tag **`desktop-v1.4.0`**).

### Convención de Releases en GitHub
- Desktop usa el prefijo **`desktop-vX.Y.Z`** (ej. `desktop-v1.4.0`).
- Mobile (futuro Flutter/Android) usa el prefijo **`mobile-vX.Y.Z`**.
- Ambos auto-updaters filtran por su propio prefijo para no interferir entre sí.

### Preservación de datos y 3 puntos de desinstalación
- **Actualizaciones:** `nexora_config.json` (`%APPDATA%\NEXORA\`), `nexora.db` y adjuntos (`%LOCALAPPDATA%\NEXORA\`) y secretos de `keyring` nunca son sobrescritos.
- **Desinstalación:** accesible desde (1) *Configuración → Desinstalar NEXORA*, (2) menú Inicio / `Win + S` (*Desinstalar NEXORA*), y (3) *Configuración → Aplicaciones instaladas* / *Panel de control*.

## 2. Guía reproducible para macOS y Linux (futuro)
- **macOS:** ejecutar PyInstaller en macOS nativo (`onedir` → `.app`) y empaquetar en `.dmg` (firmado/notarizado si se distribuye públicamente); rutas automáticas vía `platformdirs`.
- **Linux:** generar bundle `onedir` con PyInstaller y empaquetar como **AppImage** o **Flatpak** (con portal SecretService para `keyring`).
