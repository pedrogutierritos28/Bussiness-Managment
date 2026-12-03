# Crea o actualiza el acceso directo del Escritorio "CA&LI Analyzer"
# con el LOGO de la empresa como icono propio (IconLocation del .lnk).
# Ademas MIGRA: si existe el .lnk con el nombre antiguo ("CA Y LI
# Analyzer.lnk"), lo elimina para no dejar un duplicado obsoleto.
#
# Contexto: el destino es venv\Scripts\pythonw.exe (via soportada en
# este equipo: Smart App Control bloquea el .exe de PyInstaller no
# firmado), asi que Windows muestra el icono generico de Python. Un
# .lnk puede llevar un icono INDEPENDIENTE del destino: ese es este
# script. Requiere assets\logo.ico (generado desde logo.png).
#
# Uso:
#   powershell -ExecutionPolicy Bypass -File scripts\aplicar_icono_acceso.ps1
#   (desde la raiz del proyecto)

$ErrorActionPreference = "Stop"

# Raiz del proyecto: la carpeta padre de scripts\.
$raiz = Split-Path -Parent $PSScriptRoot

$ico = Join-Path $raiz "assets\logo.ico"
if (-not (Test-Path $ico)) {
    throw "No existe $ico. Genera primero assets\logo.ico (Pillow, desde logo.png)."
}

$pythonw = Join-Path $raiz "venv\Scripts\pythonw.exe"
if (-not (Test-Path $pythonw)) {
    throw "No existe $pythonw (venv del proyecto requerido)."
}

$escritorio = [Environment]::GetFolderPath("Desktop")
$lnk = Join-Path $escritorio "CA&LI Analyzer.lnk"

# Migracion de nombre: el acceso directo nacio como "CA Y LI Analyzer".
$viejo = Join-Path $escritorio "CA Y LI Analyzer.lnk"
if ((Test-Path $viejo) -and -not (Test-Path $lnk)) {
    Remove-Item $viejo -Force
    Write-Host "Eliminado acceso directo con el nombre antiguo: $viejo"
}

$sh = New-Object -ComObject WScript.Shell
$acceso = $sh.CreateShortcut($lnk)
$acceso.TargetPath = $pythonw
$acceso.Arguments = "desktop.py"
$acceso.WorkingDirectory = $raiz
$acceso.IconLocation = "$ico,0"
$acceso.Description = "CA&LI Analyzer (version escritorio)"
$acceso.Save()

Write-Host "Acceso directo actualizado: $lnk"
Write-Host "Icono: $ico"

# Windows cachea los iconos del escritorio: si el cambio no se
# refleja al instante, refrescar el cache de iconos.
Start-Process ie4uinit.exe -ArgumentList "-show" -WindowStyle Hidden
Write-Host "Cache de iconos refrescada (ie4uinit -show)."
