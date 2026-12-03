# -*- mode: python ; coding: utf-8 -*-
"""
Spec de PyInstaller para "CA&LI Analyzer" como app de escritorio.

Compilación (desde la raíz del proyecto):

    .\\venv\\Scripts\\pyinstaller.exe CAyLIAnalyzer.spec --noconfirm --clean

Resultado:

    dist\\CAyLIAnalyzer\\CAyLIAnalyzer.exe     (carpeta "onedir")

Por qué ONEDIR y no ONEFILE:
    - Arranque de ~3-6 s; ONEFILE extrae cientos de MB a %TEMP% en cada
      inicio y con pandas/plotly el arranque se va a los 10-20 s.
    - Dash localiza `assets/` relativo al módulo de la app, y kaleido/
      choreographer buscan su Chromium "junto a sí": con ONEDIR todo
      queda en <dist>\\CAyLIAnalyzer\\_internal\\ de forma estable.
    - Menos falsos positivos de antivirus.

El .env va JUNTO AL .EXE (lo edita el usuario); NUNCA se embebe en el
ejecutable (las llaves de Supabase NO son parte de la app).
"""

from PyInstaller.utils.hooks import collect_data_files

datas = [
    # Assets de la app (style.css, icons/, logo.png). Dash 4.4 los
    # encuentra vía get_root_path("app_instance") -> dirname de
    # `app_instance.__file__`, que en el exe apunta a _internal: con el
    # destino "assets" quedan en _internal\assets, justo donde Dash
    # busca al levantar el servidor.
    ("assets", "assets"),
]

# Datos de las librerías: bundles JS de Dash/Plotly, fuentes embebidas
# de reportlab, Chromium y plantillas de kaleido/choreographer, y
# ensamblados .NET de pywebview/pythonnet (clr_loader).
#
# dash_iconify LEE su package-info.json al importarse (no al renderizar):
# sin collect_data_files el exe muere en el arranque con FileNotFoundError
# (se detectó en la prueba de humo; quedó en app.log).
for paquete in (
    "dash",
    "dash_iconify",
    "plotly",
    "reportlab",
    "kaleido",
    "choreographer",
    "webview",
    "pythonnet",
    "clr_loader",
):
    try:
        datas += collect_data_files(paquete)
    except Exception:
        # Un paquete ausente no debe romper la compilación: el que
        # falte se detecta usando la app (y en la prueba de humo).
        pass

a = Analysis(
    ["desktop.py"],
    pathex=["."],
    binaries=[],
    datas=datas,
    hiddenimports=[
        # pd.read_excel importa openpyxl de forma perezosa: sin esto el
        # exe no podría leer los .xlsx.
        "openpyxl",
        # Igual que openpyxl, xlrd (lectura de .xls) es perezoso: sin
        # esto el exe subiría los .xls con error.
        "xlrd",
        # Render PNG del reporte (kaleido 1.x = choreographer + Chromium).
        "kaleido",
        "choreographer",
        # Plataformas nativas de la ventana: pywebview las importa con
        # importlib en runtime, así que PyInstaller no las detecta solo.
        "webview.platforms.winforms",
        "webview.platforms.edgechromium",
        "clr",
    ],
    excludes=[
        # kaleido 1.x sin mocker: scripts/spike_frozen.py ya validó que
        # el render funciona con esta combinación exacta.
        "kaleido.mocker",
    ],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="CAyLIAnalyzer",
    debug=False,
    # App de escritorio: SIN terminal gris. config.py desvía entonces
    # todos los logs a %LOCALAPPDATA%\CAyLIAnalyzer\app.log (rotativo).
    console=False,
    disable_windowed_traceback=False,
    arcname=None,
    # Ícono del ejecutable (barra de tareas/Explorador). La ventana en
    # ejecución lo toma de assets/logo.ico vía desktop.py.
    icon="assets/logo.ico",
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    # UPX "optimiza" el exe pero es el clásico disparador de avisos de
    # los antivirus: se deja desactivado a propósito.
    upx=False,
    name="CAyLIAnalyzer",
)
