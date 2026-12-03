# ============================================================
# Compilación del ejecutable de escritorio (PyInstaller)
# ============================================================
# Uso desde la raíz del proyecto:
#
#     .\scripts\compilar_desktop.ps1
#
# Limpia build/ (--clean) para no mezclar módulos de una compilación
# parcial anterior y va al --distpath dist (NO lo marca git porque
# .gitignore lo excluye).
#
# REQUISITO: el .env debe ir SIEMPRE junto al .exe después de compilar
# (el script lo copia desde la raíz, y la prueba de humo lo verifica).

$ErrorActionPreference = "Stop"

Set-Location (Join-Path $PSScriptRoot "..")

& .\venv\Scripts\pyinstaller.exe CAyLIAnalyzer.spec --noconfirm --clean --workpath build --distpath dist

if ($LASTEXITCODE -ne 0) {
    Write-Error "PyInstaller falló con código $LASTEXITCODE."
    exit $LASTEXITCODE
}

$ruta_exe = Join-Path $PWD "dist\CAyLIAnalyzer\CAyLIAnalyzer.exe"

if (Test-Path ".\.env") {
    Copy-Item ".\.env" (Join-Path $PWD "dist\CAyLIAnalyzer\.env") -Force
    Write-Host ".env copiado junto al .exe."
}
else {
    Write-Warning "No existe .env en la raíz: copiarlo a mano junto al .exe."
}

Write-Host ""
Write-Host "Ejecutable listo: $ruta_exe"
Write-Host "Para verificarlo: .\scripts\prueba_humo_desktop.ps1"
