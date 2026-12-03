# ============================================================
# Prueba de humo del ejecutable de escritorio
# ============================================================
# Uso (después de compilar):
#
#     .\scripts\prueba_humo_desktop.ps1
#
# Qué valida:
#   1. Que el exe ARRANCA congelado (imports pesados: pandas, dash,
#      plotly, kaleido) sin consola y sin traceback de la ventana.
#   2. Que levanta el servidor Flask/Dash en 127.0.0.1 (puerto libre).
#   3. Que el .env junto al exe se lee (config.py, modo EN_EJECUTABLE):
#      si faltara, la app aún arranca degradada, así que el detalle
#      técnico lo reporta el LOG, no el código de salida.
#
# Mecanismo: CAyLIAnalyzer.exe --once levanta el servidor y sale con
# código 0 en cuanto el puerto escucha (no abre ventana).

$ErrorActionPreference = "Stop"

Set-Location (Join-Path $PSScriptRoot "..")

$ruta_exe = Join-Path $PWD "dist\CAyLIAnalyzer\CAyLIAnalyzer.exe"

if (-not (Test-Path $ruta_exe)) {
    Write-Error "No existe $ruta_exe. Ejecuta antes .\scripts\compilar_desktop.ps1"
    exit 1
}

if (-not (Test-Path (Join-Path (Split-Path $ruta_exe) ".env"))) {
    Write-Warning "El .env NO está junto al .exe: la app arrancará degradada (sin Supabase) por diseño. Copialo y repite."
}

$proceso = Start-Process -FilePath $ruta_exe -ArgumentList "--once" -PassThru

if (-not $proceso.WaitForExit(300000)) {
    $proceso.Kill()
    Write-Error "El exe no respondió en 5 minutos (arranque congelado demasiado lento)."
    exit 1
}

Write-Host ("Código de salida: " + $proceso.ExitCode)

if ($proceso.ExitCode -eq 0) {
    Write-Host "PRUEBA DE HUMO OK: el exe arrancó, sirvió y cerró limpio."
}
else {
    Write-Error "PRUEBA DE HUMO FALLIDA. Revisa %LOCALAPPDATA%\CAyLIAnalyzer\app.log"
}

exit $proceso.ExitCode
