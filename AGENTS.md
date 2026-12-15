# AGENTS.md — CA&LI Analyzer

Guía para agentes de IA que trabajen en este proyecto. Léela completa antes
de modificar código: contiene decisiones de diseño y trampas conocidas que
no son evidentes leyendo los archivos por separado.

## ¿Qué es este proyecto?

Aplicación web **Dash (Python/Flask)** para analizar archivos Excel:
el usuario inicia sesión (Supabase Auth), sube un `.xlsx`/`.xls`, la app
detecta tipos de columnas y calidad de datos, y permite generar gráficas
(Plotly), guardarlas en una **Bóveda personal persistente en Supabase**,
armar un **reporte PDF** eligiendo PLANTILLA (las gráficas se asignan
desde la Bóveda; texto por reglas, sin LLM ni red) y descargarlo en la
vista "Reportes", acotar el análisis a un intervalo de filas (archivos
grandes) y administrar archivos compartidos y usuarios por rol.

## Comandos (Windows)

El `python` global NO tiene las dependencias. Usa siempre el venv:

```powershell
.\venv\Scripts\python.exe app.py                    # correr la app
.\venv\Scripts\python.exe -m pytest tests -q        # correr tests
.\venv\Scripts\python.exe desktop.py                # versión escritorio (dev)

# Versión escritorio (exe, PyInstaller):
.\scripts\compilar_desktop.ps1                      # compila dist\CAyLIAnalyzer\
.\scripts\prueba_humo_desktop.ps1                   # verifica el exe (--once)

# Acceso directo del Escritorio ("CA&LI Analyzer"): lanza desktop.py
# con venv\Scripts\pythonw.exe (sin consola). Es la vía que funciona en
# este equipo: Smart App Control bloquea el .exe no firmado (ver
# "Trampas conocidas").
```

## Variables de entorno (.env)

Requeridas en producción; sin ellas la app arranca con degradaciones
controladas (SECRET_KEY temporal, login sin funcionar):

- `SUPABASE_URL`, `SUPABASE_ANON_KEY` — login contra Supabase Auth.
- `SUPABASE_SERVICE_ROLE_KEY` — solo server-side, para leer `public.profiles`
  (rol del usuario). NUNCA mandarla al navegador.
- `SECRET_KEY` — firma de la cookie de sesión de Flask.
- `DASH_DEBUG` ("true"/"false"), `MAX_UPLOAD_SIZE_MB` (default 20).

## Estructura

```
app.py                  Punto de entrada MÍNIMO: layout raíz (con los
                        stores del analizador + report-store + toast-inbox
                        como hijos),
                        re-exports, __main__. NO agregar lógica aquí (ver
                        "Trampas").
config.py               Constantes del entorno (DEBUG_MODE, límites incl.
                        MIN_FILAS_PARA_INTERVALO, MAX_ITEMS_BOVEDA,
                        MAX_BOVEDA_JSON_BYTES, EN_EJECUTABLE) y logger
                        "ca_li_analyzer"
app_instance.py         Instancia Dash + SECRET_KEY + singletons
                        (analyzer, chart_generator). Existe para romper
                        imports circulares: los callbacks importan de aquí.
desktop.py              Lanzador de la VERSIÓN ESCRITORIO: levanta el
                        servidor Flask en 127.0.0.1 (puerto libre), abre
                        ventana nativa con pywebview (WebView2) y cae al
                        navegador si falla; al cerrar la ventana el
                        proceso termina. `--once` = prueba de humo del
                        exe; `--navegador` fuerza el modo navegador.
                        Cualquier fallo de arranque queda en app.log.
CAyLIAnalyzer.spec      Spec de PyInstaller (onedir, SIN consola): embebe
                        assets/, datos de kaleido/choreographer/dash/
                        dash_iconify/plotly/reportlab y las plataformas
                        nativas de pywebview (winforms + clr). El .env va
                        JUNTO AL .EXE (nunca dentro del binario).
core/
  security.py           is_authenticated, require_session, require_role,
                        require_vista + VISTAS_PERMITIDAS_POR_ROL y
                        obtener_rol_usuario (única fuente del rol)
  helpers.py            user_facing_error, restore_column_types
components/
  login.py              Layout de la pantalla de login. Tras autenticarse NO
                        hay home: el usuario entra directo a su vista
                        inicial según rol (callbacks/auth.py)
  sidebar.py            Barra lateral: items de navegación filtrados por
                        rol (matriz de core/security.py), etiquetas
                        "Pronto" (VISTAS_PRONTO) y bloque de usuario
                        al fondo con avatar/correo/rol y "Cerrar
                        sesión" (reusa el id de patrón nav-item)
  shell.py              Shell de vista: sidebar + encabezado de la
                        vista (títulos y descripciones en INFO_VISTAS)
                        + vista activa (se usa en TODAS las vistas
                        menos login). `construir_contenido_vista`
                        compone cada vista; `analizador_desde_fila`
                        monta el analizador precargado SEMBRANDO los
                        stores raíz (lo usan abrir en compartidos y en
                        la Bóveda); IDS_STORES_ANALIZADOR es el orden
                        EXACTO de los 7 stores que esos callbacks
                        siembran.
  analyzer.py           Layout de la vista del analizador. Solo PINTA a
                        partir de un estado (default: vacío); NO monta
                        stores: los 8 del analizador viven en el layout
                        raíz (app.py). Organizado en CUATRO PESTAÑAS por
                        función (2026-12-07, decisión 26): "Análisis",
                        "Gráficas", "Resumen por" y "Calidad" viven
                        SIEMPRE montadas (paneles `analyzer-panel`) y solo
                        alternan su `display`; la barra
                        `analyzer-tabs-bar` (con las acciones del archivo
                        "Cambiar de tabla" y "Nuevo archivo") aparece solo
                        con archivo. La sección del intervalo de filas
                        (interval-section) vive dentro de "Análisis" y el
                        botón "Guardar gráfica en Bóveda" (boveda-save)
                        dentro de "Gráficas". El
                        botón "🗑️ Nuevo archivo" usa
                        `estado.clear_file_button_style` (2026-11-08):
                        nacía oculto "en duro" y en el shell precargado
                        (Bóveda/Compartidos/navegación) ningún Output
                        venía a mostrarlo. Las
                        descargas y "Agregar al reporte" se RETIRARON
                        (2026-11-05): el flujo de gráficas pasa por la
                        Bóveda y el PDF se arma en la vista Reportes.
  analyzer_state.py     Construcción del estado visual de un archivo ya
                        analizado (tarjetas, vista previa, columnas,
                        opciones) + deserialización de archivos
                        compartidos. La comparten upload y el analizador
                        precargado. `estado_desde_stores()` reconstruye
                        el estado desde los stores raíz (navegación);
                        `UploadState.as_outputs()` devuelve un tuple de
                        26 valores que casa con process_excel/rango
                        (los Outputs nuevos SIEMPRE al final).
  analyzer_tabs.py      Regla PURA de las pestañas del analizador
                        (2026-12-07): PESTANAS/ETIQUETAS/ICONOS,
                        `tiene_archivo(file_info_style)`,
                        `pestana_inicial` (sin archivo "Análisis"; con
                        archivo y gráfica "Gráficas"), `estilos_paneles`,
                        `clases_pestanas`. La comparten el layout y
                        callbacks/tabs.py: no duplicar la regla.
  graficas_sugeridas.py Tarjetas de "Gráficas sugeridas" (ids de patrón
                        {"type": "grafica-sugerida", "index"}); la
                        PRIMERA se dibuja sola (híbrido). Solo
                        presentación: la selección vive en
                        services/sugerencias_graficas.py.
  calidad.py            Pestaña "Calidad": semáforo de completitud,
                        chips (registros/columnas/duplicados),
                        completitud por columna y hallazgos con
                        severidad. SEÑALA, no edita. Degrada con
                        `calidad_datos.desde_analisis` si el análisis es
                        viejo y no trae `result["calidad"]`.
  resumen_por.py        Pestaña "Resumen por": esqueleto estático
                        (dimensión/medida/agregación + botón), tabla del
                        ranking y `dcc.Graph` estático; el callback solo
                        cambia `figure` para no nacer con ancho 0.
  reportes.py           Vista "Reportes": maqueta EDITABLE del PDF —
                        selector de plantilla; barra de edición FUERA
                        de la hoja (paginador ‹ Página N de M ›,
                        "➕ Nueva página", "🗑️ Eliminar página" y
                        Autocompletar); título y metadatos en línea,
                        intro y conclusiones in-place (secciones con
                        listón corto, campo blanco y pista externa),
                        PÁGINAS de dos ranuras (una visible a la vez)
                        con título/comentario, "Lectura clave" por
                        gráfica, línea de alcance, "Acción recomendada"
                        (cierre de la última página) y descarga. La
                        plantilla 'lista' conserva su panel heredado
                        (congelado, sin vía de entrada).
  report.py             Helpers PUROS del reporte (sin layout ni
                        callbacks): normalizar_reporte (endurecimiento
                        del contenido de report-store, esquema v5 con
                        plantilla/textos automáticos/ranuras/páginas/
                        pagina_actual/lecturas/periodo/acción),
                        componer_alcance,
                        lectura_para_ranura, construir_lista_reporte
                        (plantilla 'lista') y CAMPOS_ITEM. Los usan
                        callbacks/report.py y la vista reportes.py (no
                        inventar el formato en otro lado).
  boveda.py             Vista "Bóveda": tarjetas de archivos/gráficas/
                        PDF personales, filtro por tipo + buscador por
                        nombre y acciones (Ver/abrir/descargar/eliminar en
                        dos pasos). Reutiliza las clases CSS de
                        components/compartidos.py.
  vista_previa_archivo.py
                        Vista previa de solo lectura de un ARCHIVO
                        (metadatos + tipos de columna + primeras
                        FILAS_VISTA_PREVIA=20 filas, recortadas en
                        servidor). ÚNICO dueño del panel: la usan
                        Archivos compartidos (todos los roles) y la
                        Bóveda (usuario/admin/superadmin), que además
                        pinta "Abrir en analizador" al pie. Normaliza
                        las dos formas de fila (shared_files en el nivel
                        superior; boveda_items dentro de `payload`) y
                        nunca lanza con un payload dañado.
  compartidos.py        Vista "Archivos compartidos": buscador por
                        nombre/autor + filtros por tipo, tarjetas con
                        autor, metadatos y acciones (Ver/abrir/descargar/
                        eliminar) según rol. "Ver" aplica a TODOS los
                        tipos: gráficas (img), PDF (iframe) y archivos
                        (tabla de solo lectura de las primeras filas).
  administrator.py      Vista de Administración: tarjetas de usuarios,
                        formulario modal (alta con CONTRASEÑA GENERADA
                        server-side, con recuadro/copiable y botón
                        "Regenerar contraseña" en modo editar) y modal
                        de eliminación con re-auth
  notifications.py      make_toast(): construcción de notificaciones toast
callbacks/              Cada módulo registra sus callbacks con @app.callback
                        al ser importado; callbacks/__init__.py los importa
  admin.py              6 callbacks de la vista de Administración
                        (abrir/guardar formulario, activar/desactivar en
                        dos pasos, modal de eliminar con re-auth,
                        regenerar contraseña):
                        require_role("superadmin","admin") PRIMERA línea
  auth.py               authenticate (login -> vista inicial según rol:
                        lector -> compartidos; resto -> analizador;
                        rol desconocido NO crea sesión), logout y helper
                        compartido cerrar_sesion() (lo usan también el
                        sidebar vía navigation)
  navigation.py         navigate/navegar_a_vista: cambio de vista del
                        shell; valida con require_vista() (403 si el rol
                        no puede) y maneja el item "Cerrar sesión" (que
                        LIMPIA los stores raíz). Reconstruye el analizador
                        desde los stores (estado_desde_stores) y consulta
                        la Bóveda al entrar a esa vista.
  rango.py              aplicar_rango: callback del INTERVALO DE FILAS
                        (24 Outputs, allow_duplicate). Recorta el
                        DataFrame, re-analiza, sella "usuario" en
                        rango-filas-store y NUNCA reescribe excel-full-store.
  boveda.py             Callbacks de la Bóveda: abrir item 'archivo' en
                        el analizador (respuesta SIEMPRE shell completo
                        precargado; el aviso de error va DENTRO del
                        file-status del analizador, nunca en
                        `boveda-message`, que moriría con la vista),
                        filtro por tipo + BUSCADOR por nombre (re-consulta
                        al servicio; nunca decide visibilidad la UI),
                        descargar (grafica->PNG, pdf->PDF vía
                        entregar_descarga), VER la vista previa de
                        cualquier tipo (archivos: muestra de solo
                        lectura con "Abrir en analizador" dentro del
                        modal), eliminar en dos pasos,
                        guardar la gráfica activa en dos pasos (con
                        "Guardar y crear otra": mismo guardado y reinicia
                        SOLO la gráfica, conservando controles/filtros)
                        y resolver el DUPLICADO del auto-save
                        (`resolver_duplicado_puro`, 28 Outputs de
                        clear_file: sobreescribir = eliminar el viejo
                        + guardar el activo y el analizador sigue
                        cargado; cancelar = analizador limpio y Bóveda
                        intacta). Requiere sesión; los servicios
                        revalidan dueño/server-side.
  shared.py             Archivos compartidos: abrir en el analizador
                        (require_vista; siembra los stores raíz con
                        components/shell.analizador_desde_fila), eliminar
                        en dos pasos (require_session + servicio),
                        compartir el archivo del analizador
                        (require_role usuario+), VER el contenido de un
                        ARCHIVO en modal de solo lectura (metadatos +
                        tipos de columna + primeras 20 filas, Fase 2;
                        panel compartido en
                        components/vista_previa_archivo.py) y
                        BUSCADOR por nombre/autor + filtros por tipo
                        (re-consulta al servicio; el store recibe la
                        lista ya filtrada).
  upload.py             process_excel (26 Outputs; el 26º es
                        boveda-duplicado-section: si el archivo YA está
                        en la Bóveda NO auto-guarda copia, muestra la
                        barra Sobreescribir/Cancelar); la UI del archivo
                        analizado se construye con
                        components/analyzer_state.py. Sella "usuario" en
                        rango-filas-store y Auto-save best-effort del
                        archivo en la Bóveda (gated: no-op bajo pytest).
                        Guard anti-fantasma (2026-11-07): con
                        contents=None levanta PreventUpdate. clear_file
                        (28 Outputs) también limpia la barra.
                        RAMA MULTI-HOJA (2026-11-09, decisión 21):
                        tras decodificar detecta las tablas del libro
                        (services/hoja_herramienta). Con >=2 candidatas
                        NO carga nada: el cuadro de estado muestra las
                        tarjetas {"type": "hoja-card"} y el contenido
                        pre-extraído viaja en excel-full-store (dict
                        {"herramienta": True, ...}); SIN auto-save de
                        Bóveda hasta elegir. Con 1 candidata en un libro
                        MULTI-hoja extrae limpio y renombra
                        "base — etiqueta"; archivos de UNA hoja
                        conservan el flujo/nombre de siempre.
                        `seleccionar_hoja` (clic en tarjeta, replicar el
                        MISMO contrato de 26 Outputs con
                        allow_duplicate) analiza la tabla elegida y
                        cae al MISMO final (duplicado/auto-save con el
                        nombre completo, vía
                        `_sellar_duplicado_o_guardar` compartido).
                        `cambiar_hoja` (2026-11-30) vuelve al selector
                        SIN re-subir: el libro queda en
                        `rango-filas-store["herramienta"]` tras elegir;
                        `actualizar_boton_cambiar_hoja` muestra el botón
                        solo con la tabla cargada.
  chart_controls.py     update_chart_types, update_advanced_controls,
                        update_filtro_col_options y
                        update_filtro_val_options (opciones del filtro
                        v1: columnas del archivo y valores únicos
                        acotados a MAX_OPCIONES_FILTRO)
  chart.py              generate_chart (6 Outputs: el 6º es
                        chart-params-store, con descripción/comentario ya
                        calculados; al final 4 States de filtro —
                        filtro-col, filtro-val y filtro-fechas
                        start/end — y el de rango-filas-store, el
                        filtrado EN SERVIDOR con aplicar_filtro; el
                        detalle viaja en params["filtros"] y el
                        intervalo en params["rango"])
  tabs.py               cambiar_pestana_analizador (2026-12-07): Input
                        file-info.style + clics de patrón
                        {"type": "analyzer-tab", "index"} y State de
                        current-figure-store; 6 Outputs (estilo de la
                        barra, estilos de los 4 paneles y clases de los
                        botones). require_session() primera línea y
                        guard anti-fantasma (n_clicks=0 -> PreventUpdate).
                        Sin archivo la barra se oculta; con archivo y
                        gráfica activa repinta "Gráficas", si no
                        "Análisis".
  sugerencias.py        actualizar_sugerencias (espejo sobre
                        analysis-store: repinta las tarjetas con el MISMO
                        helper del layout) y grafica_sugerida (híbrido:
                        auto-dibuja la PRIMERA sugerencia si no hay
                        gráfica activa y cambia con un clic; reutiliza
                        generate_chart y sincroniza column-selector y
                        chart-type-selector). require_session() + guard.
  calidad.py            actualizar_calidad (espejo sobre analysis-store):
                        repinta #calidad-panel-contenido. No agrega
                        Outputs a los contratos de upload/rango.
  resumen.py            actualizar_controles_resumen (espejo: opciones
                        de dimensión/medida y LIMPIA el resultado previo
                        al cambiar de archivo/intervalo),
                        generar_resumen (tabla + barras + payload del PDF
                        en resumen-figura-store) y guardar_resumen_boveda
                        (dos pasos reutilizando
                        callbacks.boveda._guardar_grafica_puro).
  report.py             Callbacks del reporte (vista "Reportes"):
                        gestionar_reporte (persistir textos al
                        desenfocar, plantilla, ranuras desde la Bóveda,
                        vaciar, textos automáticos), mostrar_panel_
                        plantilla, renderizar_lista_reporte y
                        autocompletar con gráficas recientes
                        (listar_graficas_recientes, monkeypatcheable;
                        Input report-autofill al FINAL) y
                        descargar_reporte (revalida la Bóveda EN
                        SERVIDOR con la indirección recargar_ranuras,
                        monkeypatcheable en tests; copia best-effort en
                        la Bóveda; gated bajo pytest)
  notifications.py      Toasts: callbacks "espejo" que observan los mensajes
                        inline (file-status/chart-message/rango-message/
                        boveda-message/admin-message/
                        shared-message/share-message/report-message) y los
                        replican como toast vía dcc.Store("toast-inbox").
services/               Lógica de negocio pura (sin Dash):
  excel_analyzer.py     Detección de tipos, estadísticas, identificadores
                        y, desde 2026-12-07, el bloque `calidad` DENTRO
                        del análisis (calculado una sola vez con el
                        DataFrame; ver calidad_datos.py).
  calidad_datos.py      Informe de la pestaña "Calidad" (puro, sin
                        red): semáforo por completitud, resumen de
                        columnas, duplicados, columnas vacías, plantilla
                        en cero, folios repetidos, atípicos (1.5 IQR),
                        categorías inconsistentes y negativos.
                        `desde_analisis(analysis)` degrada sin DataFrame
                        para análisis viejos.
  sugerencias_graficas.py Sugerencias por tipo de dato (numérica ->
                        línea de su evolución; fecha -> línea mensual;
                        categórica -> barras; segunda numérica ->
                        dispersión; tercera numérica -> burbujas;
                        booleana -> barras). Nunca sugiere identificadores
                        ni columnas constantes; tope 4. Desde 2026-12-08
                        ya NO sugiere histograma ni caja (decisión 27).
  resumen_por.py        "Resumen por": opciones de dimensión/medida,
                        `agregar(df, dimensión, medida, suma/promedio/
                        conteo)` con agrupación de vacíos en «(sin dato)»
                        y tope 15 filas, y `figura_resumen` (barras con
                        el estilo de marca). ValueError con mensaje de
                        usuario.
  chart_generator.py    Generación de figuras Plotly con el estilo de
                        marca. Catálogo 2026-12-08 (decisión 27): bar,
                        line, pie, donut (anillo), combo (barras+línea
                        con eje secundario), funnel (embudo por
                        conteos), waterfall (cascada por conteos),
                        scatter y bubbles (dispersión con tamaño).
                        Retirados histogram y box.
  supabase_client.py    Autenticación: sign_in + lectura de rol desde
                        public.profiles (cliente admin)
  shared_files.py       Persistencia de archivos compartidos (tabla
                        shared_files): save/list/get_by_id/delete. El
                        filtro de visibilidad del lector se aplica EN LA
                        CONSULTA y el borrado re-valida dueño/admin+.
  boveda.py             Persistencia de la Bóveda personal (tabla
                        boveda_items): guardar_archivo/grafica/pdf,
                        listar/obtener/eliminar/contar,
                        listar_graficas_con_datos (para la vista
                        Reportes: incluye datos_base64 Y payload para
                        textos/autocompletado). TODAS las
                        consultas filtran por user_id (es estrictamente
                        personal: nadie —ni admin+— borra lo ajeno) y el
                        tope MAX_ITEMS_BOVEDA se revalida en servidor.
                        Nunca lanza (contrato {"success","error"}).
  descargas_nativas.py  entregar_descarga(): en la versión ESCRITORIO
                        (EN_EJECUTABLE, config.py) pide el destino con
                        el SAVE_DIALOG de pywebview y escribe el archivo
                        (devuelve None); en web usa `web_output` (p. ej.
                        dcc.send_data_frame) o dcc.send_bytes. Sin
                        pywebview/fallo del diálogo: fallback de siempre.
  user_admin.py         Gestión de usuarios para la vista de
                        Administración: listar/crear (contraseña
                        generada)/regenerar contraseña/editar/
                        desactivar/eliminar, con cliente admin y
                        jerarquía re-validada contra la BD. La
                        service key NUNCA llega al navegador.
  chart_image.py        Figura Plotly -> PNG con kaleido (servidor
                        singleton caliente) + validación/dimensiones del
                        PNG y precalentamiento en hilo de fondo
  report_summary.py     Texto del reporte por REGLAS: descripción y
                        comentario de cada gráfica, encabezado del
                        archivo y estadísticas de caja (cuantiles
                        equivalentes a Plotly); introduccion_automatica
                        (intro de la vista Reportes por archivos +
                        nº de gráficas) y componer_resumen (conclusiones)
  report_pdf.py         PDF "lista" con ReportLab Platypus:
                        validación de las figuras, escapado de texto,
                        "Página X de Y" y bloques indivisibles
  reporte_plantillas.py Motor de la plantilla EJECUTIVO DASHBOARD:
                        construir_pdf_dashboard (una página: logo,
                        título, intro, ranuras de gráficas y pie) y
                        validar_ranuras. Calibrada en
                        scripts/spike_plantilla_ejecutiva.py
  normalization.py      Normalización de texto
  hoja_herramienta.py   Detector de TABLAS en libros multi-hoja (la
                        "Herramienta Financiera México"): escaneo fila
                        por fila MULTI-TABLA (una hoja puede traer
                        formulario + resumen + base de datos
                        apilados), gates de encabezado (textos
                        >=5 letras, densidad, span contiguo), regla
                        de LLAVE (la fila es dato solo si llena la
                        PRIMERA obligatoria '*'), placeholders
                        "dd/mm/aa"/"$x.x" y crumb de UI fuera del
                        dato. detectar_tablas (nunca lanza) +
                        extraer_tabla / _extraer_de_matriz (etiquetas
                        limpias y ÚNICAS, sin '*'). Capa PURA; los
                        macros JAMÁS se ejecutan (openpyxl lee, no
                        corre VBA).
  filtros_datos.py      Filtros v1 de gráficas: aplicar_filtro(df,
                        columna, valor, desde, hasta) con REGLA "UN
                        filtro a la vez" (columna+valor gana sobre el
                        rango de fechas), comparación por TEXTO
                        strip-clean y fechas inclusivas normalizadas.
                        ValueError con mensaje de usuario => warning
                        no destructivo de generate_chart.
migrations/             SQL pendiente de aplicar en Supabase
                        (001: columnas nombre/puesto/estado en profiles;
                         002: default false + backfill de
                         shared_files.visible_para_lectores;
                         003: DROP de profiles.activo — fuente de verdad
                         única: estado;
                         004: tabla boveda_items + RLS solo dueño —
                         REQUERIDA para la Bóveda;
                         006: columnas tipo/datos_base64/payload en
                         shared_files + DROP NOT NULL de
                         dataframe_json/analysis_json — REQUERIDA para
                         compartir gráficas y PDF desde la Bóveda;
                         esas dos columnas son anulables POR DISEÑO:
                         solo las llenan los tipo 'archivo')
utils/                  Utilidades varias
scripts/                Spikes de R0 (spike_pdf.py, spike_frozen.py):
                        verifican PDF + kaleido y el congelado con
                        PyInstaller. No los usa la app. Además:
                        spike_plantilla_ejecutiva.py (calibración de la
                        plantilla Ejecutivo Dashboard; borra
                        muestra_ejecutivo_dashboard.pdf cuando ya no
                        sirva), compilar_desktop.ps1 (compila el exe) y
                        prueba_humo_desktop.ps1 (lo verifica con --once:
                        copia .env junto al exe, lo lanza y espera
                        código 0; los logs quedan en
                        %LOCALAPPDATA%\CAyLIAnalyzer\app.log).
                        simular_datos_herramienta.py (2026-12-07):
                        genera en samples/ libros .xlsx de PRUEBA con
                        valores literales que reproducen la estructura
                        de la Herramienta Financiera México (nunca toca
                        el .xlsm real): variante "realista" (calidad en
                        verde) y "problemas" (suciedad deliberada para
                        la pestaña Calidad). Se autoverifica con
                        detectar_tablas/extraer_tabla antes de terminar;
                        ver samples/README.md.
samples/                Libros simulados de prueba (SIN versionar:
                        .gitignore) + README con el recorrido manual.
tests/                  Suite pytest (invoca callbacks directamente;
                        desde 2026-12-07 incluye test_analyzer_tabs.py,
                        test_sugerencias.py, test_calidad_datos.py y
                        test_resumen_por.py)
assets/style.css        Estilos (Dash los sirve automáticamente)
assets/keyboard.js      Atajos y foco de modales (Escape, Enter NO
                        destructivo, autofoco; decisión 23). Dash lo
                        sirve automáticamente como los demás assets.
assets/icons/           Íconos SVG del sidebar (servidos en
                        /assets/icons/<nombre>.svg; ver decisión 11)
assets/logo.png         Logo de la empresa (copia del logo.png raíz;
                        lo muestran el login y el sidebar. Dash solo
                        sirve archivos dentro de assets/)
assets/logo.ico         Ícono de la ventana de escritorio (desktop.py)
                        y del .exe (CAyLIAnalyzer.spec)
assets/favicon.ico      Ícono de la pestaña del navegador (copia de
                        logo.ico; Dash lo detecta solo)
```

Regla de capas: la lógica de negocio va en `services/`; los callbacks en
`callbacks/` solo orquestan (validan sesión, llaman servicios, arman UI).

## Convenciones

- Código, comentarios, docstrings y mensajes de UI en **español**.
- Errores al usuario SIEMPRE vía `user_facing_error()` (mensaje genérico en
  UI + detalle técnico solo en el log). Nunca exponer trazas, rutas, ni
  nombres de librerías al usuario.
- Callbacks protegidos llaman `require_session()` (u `require_role()`)
  como PRIMERA línea; `abort()` (no `return`) para rechazar peticiones.
- Mensajes de UI con clases CSS existentes: `error-message`,
  `warning-message`, `success-message`.

## Decisiones de diseño que NO deben "simplificarse"

1. **El rol se lee con el service_role key** (`get_admin_client()` en
   `services/supabase_client.py`), no con el cliente de la anon key: el
   cliente anon es singleton `@lru_cache` cuyo estado de sesión se pisaría
   entre logins concurrentes, y dependería de políticas RLS. No "arreglarlo".
2. **`require_role()` se aplica en los callbacks de Administración**
   (callbacks/admin.py: primera línea de los 5, con 401/403) y en el de
   "Compartir" del analizador (callbacks/shared.py). Los callbacks de
   abrir/eliminar archivos compartidos usan `require_vista()` /
   `require_session()` y delegan la autorización que depende de los
   datos (visibilidad del lector, dueño del archivo) al servicio. Para
   limitar por rol, `require_role(...)`/`require_vista(...)` como
   PRIMERA línea, con `abort()` (nunca un return "vacío").
3. **Guards contra el "disparo fantasma" de Dash** en `authenticate`/`logout`
   (`if not n_clicks: raise PreventUpdate`): impiden que remontar el botón
   dispare el callback y cierre la sesión recién creada. NO quitarlos.
4. **El mock de los tests depende de las re-exportaciones de `app.py`**
   (`process_excel`, `authenticate`, `supabase_client`, etc.). Si se quitan,
   `tests/test_app_callbacks.py` se rompe aunque la app funcione. Si se
   mueve una función, hay que mantener el re-export o actualizar el target
   del monkeypatch (ej. `callbacks.upload.MAX_FILE_SIZE_BYTES`).
5. **Los toasts se emiten con callbacks "espejo"**, no agregando Outputs a
   los callbacks existentes (eso rompería el unpacking por tuplas en los
   tests). El login fallido NO genera toast (solo mensaje inline) por
   decisión del usuario.
6. **La matriz de vistas por rol vive SOLO en `core/security.py`**
   (`VISTAS_PERMITIDAS_POR_ROL`, junto con `obtener_rol_usuario()` como
   única lectura del rol). El sidebar la usa para decidir qué items
   mostrar y `navegar_a_vista()` para autorizar en servidor
   (`require_vista()` -> 403). No duplicar la matriz ni leer
   `session["role"]` a mano en componentes.
7. **El analizador SOBREVIVE a la navegación (revoca la decisión antigua
   de "cambiar de vista reinicia el analizador").** Los stores del
   analizador (`excel-data-store`, `analysis-store`,
   `current-figure-store`, `chart-params-store`, `current-file-store`,
   `rango-filas-store`, `excel-full-store`) viven en el LAYOUT RAÍZ
   (app.py), fuera de `#app-container`, y `report-store` también. La
   navegación (callbacks/navigation.py) los lee como State,
   reconstruye el estado visual con
   `analyzer_state.estado_desde_stores()` y lo repinta en la MISMA
   respuesta: el archivo, la gráfica activa y el intervalo de filas se
   conservan al entrar/salir del analizador. Reglas:
   - `rango-filas-store` lleva un SELLO de dueño (`"usuario"`). Si no
     coincide con `session["user_id"]` (login anterior distinto en la
     misma pestaña), la navegación descarta y limpia los stores
     (anti-fuga entre usuarios). El sello lo escriben los callbacks que
     escriben los stores: process_excel, aplicar_rango y
     `components/shell.analizador_desde_fila`.
   - `analyzer_layout(estado)` SOLO pinta el estado que le llega: no
     monta stores propios. Quien SIEMBRA los stores en la misma
     respuesta es quien abre un archivo externo: abiertos de compartidos
     y de la Bóveda usan `components/shell.analizador_desde_fila`
     (orden de outputs: shell + IDS_STORES_ANALIZADOR + mensaje, con
     `allow_duplicate` + `prevent_initial_call`).
   - Al cerrar sesión los stores se limpian a None (navegación);
     `report-store` conserva su mecanismo propio de dueño
     (`user_id` guardado dentro del store).
   - `no_update` en los 7 stores cuando la navegación no los toca: el
     callback de navegación retorna `(shell, toast, *stores)`.
   - `navigate` lee además `excel-full-store` como State FINAL (2026-11-29):
     si es el dict `{"herramienta": True, "archivo", "tablas"}` de un libro
     multi-hoja SIN tabla elegida, `estado_desde_stores` repinta el
     SELECTOR de tablas (`estado_selector_hoja`) en vez de un analizador
     vacío. Cuando ya hay tabla elegida el store es su JSON (texto) y el
     camino no aplica. Parámetro `excel_full` SIEMPRE al final de
     `navegar_a_vista`/`estado_desde_stores` (llamadas posicionales de
     tests viejas siguen válidas).
    - **Cambiar de tabla sin re-subir (2026-11-30)**: al elegir una
      tabla, el dict `herramienta` original se conserva en
      `rango-filas-store["herramienta"]` (mismo store del sello y del
      intervalo; NO se agregó otro store ni otro Output al contrato de
      26). `cambiar_hoja` lo revalida por dueño y devuelve el selector;
      `aplicar_rango` y el resolver de duplicado lo preservan. Abrir un
      archivo normal, "Nuevo archivo" o cerrar sesión lo limpian.
8. **`suppress_callback_exceptions` queda DESACTIVADO a propósito.** La
   app ya intercambia login -> shell sin esa bandera: los
   callbacks cuyos inputs no existen en el layout actual simplemente no
   se disparan, y la validación estricta detecta antes ids duplicados
   o typos.
9. **El guard anti-disparo-fantasma de `navigate`**
   (`_vista_desde_disparo`) no es opcional: cada cambio de vista
   re-remonta el sidebar y sus items nacen con `n_clicks=0`, lo que
   re-dispara el callback. Solo se actúa ante un clic real
   (n_clicks > 0). NO quitarlo: es la misma familia que el punto 3.
10. **Títulos de vistas, etiquetas "Pronto" y logout del sidebar tienen
    dueño único.** El encabezado del área de contenido sale de
    `INFO_VISTAS` (components/shell.py), un diccionario por vista:
    la marca "CA&LI Analyzer" vive SOLO arriba del sidebar (el
    analizador no trae título propio). La
    etiqueta "Pronto" de vistas aún sin construir la controla
    `VISTAS_PRONTO` (components/sidebar.py): quitar la vista de esa
    lista cuando la feature exista. El "Cerrar sesión" del sidebar
    vive en el bloque de usuario (fondo), visible para todos los
    roles, con el MISMO id de patrón {"type": "nav-item",
    "index": "logout"} de antes: lo consume `navigate` ->
    `cerrar_sesion()`. No crear callbacks de logout nuevos ni moverlo
    a la lista de items (es una acción, no un destino).
11. **Los íconos del sidebar son SVG propios, sin librerías.** Cada item
    pinta su ícono con un `html.Span` decorativo (`aria-hidden="true"`)
    coloreado por CSS (`mask` + `currentColor`): el color no vive en el
    SVG sino en el estado del item (gris inactivo, blanco sobre la
    píldora activa, oscuro en hover). Para agregar un ícono nuevo:
    (1) crea `assets/icons/<nombre>.svg` (viewBox 24x24, solo negro,
    trazo 2, extremos redondeados); (2) agrega la clase
    `.sidebar-icon-<nombre>` en `assets/style.css` con
    `mask-image: url("/assets/icons/<nombre>.svg")`; (3) usa ese
    `<nombre>` como campo "icono" de la tupla en `ITEMS_MENU`
    (components/sidebar.py). NO instalar librerías de íconos nuevas.
12. **Administración de usuarios: jerarquía, SIN correos, contraseñas
    generadas y re-auth.**
    - La jerarquía vive en `core/security.py`
      (`ROLES_GESTIONABLES_POR_ROL`): admin solo gestiona/asigna
      usuario/lector; superadmin a todos. El dropdown del formulario se
      limita con esto y `services/user_admin.py` lo RE-VALIDA leyendo
      el rol real de la base de datos — no se confía en lo que manda
      el navegador.
    - Autoprotecciones SIEMPRE: nadie se elimina/desactiva a sí mismo,
      cambia su propio rol NI regenera su propia contraseña
      (`user_admin.regenerar_password` rechaza `user_id == operador_id`).
    - Alta SIN correos (revoca la "invitación", dec. 2026-11-05): el
      SMTP integrado del free tier permitía ~2 correos/hora y daba
      HTTP 429 "email rate limit exceeded". Ahora la app GENERA la
      contraseña server-side (`user_admin.generar_contrasena`, secrets,
      alfabeto sin caracteres ambiguos) y crea al usuario YA CONFIRMADO
      con `auth.admin.create_user` (`email_confirm=True`): no hay rate
      limit y el usuario entra de inmediato con la contraseña que el
      operador le comparte. El formulario NO tiene campo manual de
      contraseña: no reintroducirlo.
    - La contraseña se muestra UNA vez en el recuadro
      `user-password-box` del modal (con `dcc.Clipboard`, prop
      `content`) y en crear con éxito el modal permanece abierto hasta
      que se copia; al cerrarse se va — y NUNCA vuelve a invertirse:
      ninguna consulta de Supabase expone contraseñas (viven hasheadas
      en auth.users).
    - Regenerar: en modo editar, el botón "Regenerar contraseña" genera
      una NUEVA contraseña aleatoria y la asigna con
      `auth.admin.update_user_by_id`; se muestra en el mismo recuadro
      y la vieja queda invalidada. Es la única vía de recuperación de
      una contraseña olvidada.
    - Outputs de contraseña/regeneración: van SIEMPRE AL FINAL de los
      callbacks 1 (abrir) y 2 (guardar) y del callback 6 (regenerar) —
      misma regla posicional que process_excel/aplicar_rango.
    - Desactivar es la acción reversible (confirmación inline de dos
      pasos); eliminar pide re-autenticación con la contraseña del
      PROPIO operador, validada con un cliente desechable
      (`user_admin.verificar_password_operador`) para no pisar el
      estado del cliente singleton.
    - REQUIERE las columnas del esquema REAL de public.profiles:
      `nombre` y `correo` son NOT NULL SIN default (verificado con
      information_schema el 2026-11-05) — `user_admin._guardar_perfil`
      SIEMPRE los manda, con `upsert(..., on_conflict="id")` explícito
      (sin ese target el upsert degradaba a INSERT y fallaba aunque el
      trigger ya hubiera creado la fila). El trigger `handle_new_user`
      (migrations/005, aplicado a mano el 27-oct-2026) crea la fila
      base al dar de alta; si faltara, el upsert del servicio la crea.
      Un usuario `estado = 'inactivo'` NO puede iniciar sesión
      (sign_in lo rechaza).
13. **Archivos compartidos: la visibilidad y el borrado se deciden en el
    SERVIDOR, nunca solo en la UI.** Reglas (core/security.py +
    services/shared_files.py):
    - Compartir: `ROLES_QUE_COMPARTEN` = superadmin/admin/usuario. El
      lector es de solo lectura y NUNCA ve el botón (ni puede invocar el
      callback: `require_role`).
    - `visible_para_lectores` se decide al compartir con un checkbox
      (default desmarcado) y se envía SIEMPRE explícito a
      `save_shared_file` (el default false de la migración 002 es solo
      una segunda barrera). El modal de la Bóveda NO tiene casilla: al
      compartir desde ahí el elemento se publica OCULTO
      (`visible_para_lectores=False` explícito) y el dueño lo muestra
      después con el botón de la tarjeta en Compartidos. El lector solo
      recibe archivos visibles:
      `list_shared_files` y `get_shared_file_by_id` filtran en la
      CONSULTA y `get` devuelve None (sin confirmar si existe) para un
      archivo oculto.
    - Abrir en el analizador exige `require_vista("analizador")` ANTES
      de tocar la BD (el lector recibe 403). El analizador precargado se
      construye con components/analyzer_state.py, la MISMA función que
      usa el upload: no duplicar esa UI.
    - Eliminar: dueño del archivo o admin+ (`puede_eliminar_archivo`);
      el servicio lo re-valida leyendo `uploaded_by` de la BD, aunque la
      UI oculte el botón. La confirmación es de dos pasos inline.
    - **Cambiar la visibilidad DESPUÉS de compartir (2026-11-29; revoca
      el "se elimina y se vuelve a compartir")**: la tarjeta tiene
      "🙈 Ocultar a lectores" / "👁️ Mostrar a lectores"
      (`{"type": "toggle-shared-visible", "index"}`). Misma regla que
      eliminar (dueño o admin+, `core.security.puede_cambiar_visibilidad`)
      y el servicio (`shared_files.update_shared_visibility`) la RE-VALIDA
      leyendo `uploaded_by` de la BD. Un solo clic (no es destructivo);
      refresca tarjeta y store. La tarjeta muestra el chip
      "Oculto para lectores" (`.shared-chip-oculto`) cuando aplica.
    - Tope de `MAX_SHARED_JSON_BYTES` (5 MB) al compartir: un Excel de
      20 MB puede expandirse 3-10x como JSON.
14. **`profiles.estado` es la ÚNICA fuente de verdad del estado de la
    cuenta.** Existía también `profiles.activo` (bool), que ninguna
    consulta de la app usaba: `migrations/003_eliminar_activo_profiles.sql`
    la elimina. Un usuario `estado = 'inactivo'` NO puede iniciar sesión
    (services/supabase_client.py::sign_in). `profiles.departamento`
    existe en la BD pero ningún código la usa: si se incorpora al panel
    de Administración, agregarla al formulario/tarjetas y a
    `user_admin.listar_usuarios` en la misma tarea.
15. **Reporte PDF: vista "Reportes" con PLANTILLAS y ranuras desde la
    Bóveda (2026-11-05; revoca "Agregar al reporte" y las descargas
    CSV/PNG/reporte de calidad del analizador).**
    - **El analizador quedó con UNA sola acción de gráfica:**
      "Guardar gráfica en Bóveda" (`boveda-save`, dos pasos). Los
      botones "Descargar CSV/PNG/Reporte de calidad" y "Agregar al
      reporte" MURIERON (callbacks/exports.py SE BORRÓ; su espejo de
      toasts "export-message" también). El flujo de gráficas pasa por
      la Bóveda y el PDF se arma en la vista `reportes`. El "Reporte
      de calidad" como PDF queda para una iteración futura.
    - **Plantilla elegible** (`report-plantilla`): `ejecutivo`
      (Ejecutivo Dashboard, services/reporte_plantillas.py) o `lista`
      (herencia del reporte clásico, services/report_pdf.py). La vista
      es una MAQUETA editable: reproduce el armado del PDF con inputs
      in-place (título, intro, conclusiones, ranuras).
    - **La plantilla ejecutiva asigna gráficas DESDE LA BÓVEDA
      (RANURAS)**: dropdowns patterned `{"type":"report-slot","index"}`
      (2 por página; el tope `RANURAS_TOPE` = `RANURAS_EJECUTIVO *
      MAX_PAGINAS_REPORTE` = 40 es solo un guard TÉCNICO, no una regla
      de producto; duplicados rechazados con warning). El store solo
      guarda IDS;
      `normalizar_reporte` los recorta/rellena al total vigente y
      limpia vacíos. Borrar
      el item de la Bóveda NO rompe el reporte: la maqueta avisa
      "⚠️ eliminada de la Bóveda". La revalidación de la Bóveda usa los
      ids PROPUESTOS (la ranura en edición ya aplicada,
      `_ids_propuestos_de_disparo`): con el store viejo, TODA primera
      asignación a una ranura vacía fallaba (bug corregido el
      2026-11-06).
    - **PÁGINAS, LECTURA CLAVE, ALCANCE Y ACCIÓN (2026-12-01; stepper
      retirado 2026-12-06).** La vista
      ya no pregunta "cuántas gráficas": la BARRA DE EDICIÓN vive FUERA
      de la hoja (`.reporte-barra`) y muestra un PAGINADOR
      `‹ Página N de M ›` (`report-prev-page` / `report-pages-label` /
      `report-next-page`) + "➕ Nueva página" (`report-add-page`) +
      "🗑️ Eliminar página" (`report-remove-page`) + "⚡ Autocompletar".
      Internamente mueve `total_ranuras` de 2 en 2 (2 por página,
      dinámico, sin límite de producto); las flechas solo cambian la
      página VISIBLE (una a la vez), "Nueva página" añade una página
      vacía al final y salta a ella y "Eliminar página" borra la actual
      (deshabilitado en la página 1; las posteriores recorren un
      lugar). Los botones de flecha son icónicos (`title` y
      `aria-label`), el contador dice "Página 1 de 1", "Página 2 de 3"
      (`_rotulo_paginas`; texto SOLO de UI) y los extremos se
      deshabilitan de verdad. `#report-panel-ejecutivo` conserva su
      `style` (block/none) y dentro aloja la barra + la hoja
      (`.reporte-maqueta`), que solo pinta el documento: encabezado,
      título, metadatos en una línea (`report-para-input` +
      `report-periodo-input`), origen/alcance, secciones de texto,
      ranuras y pie. Nada de controles de edición dentro de la hoja.
      - **Una sola página visible**: `bloques_paginas` monta TODAS las
        páginas como bloques `{"type":"report-page-block","index"}` con
        `style` display flex/none; el callback `gestionar_paginas_
        reporte` cambia solo los estilos al navegar (los campos no se
        remontan) y RECONSTRUYE el contenedor
        (`report-paginas-container.children`) al añadir/quitar/vaciar.
        **Conclusiones y Acción cierran la ÚLTIMA página CON contenido**
        (2026-12-07; tanto en la maqueta como en el PDF): una página
        recién añadida nace TOTALMENTE en blanco y el cierre salta a
        ella en cuanto recibe una gráfica o texto de continuación. Si
        ninguna continuación tiene contenido, cierra la página 1 (con
        una sola página se conserva el flujo de siempre). La regla vive
        en `components/report.py::indice_pagina_cierre` y coincide con
        el PDF, que omite las continuaciones vacías.
      - Las secciones Introducción/Conclusiones/Acción comparten
        `_seccion_texto`: cabecera con listón corto + acciones
        ("↺ automático", "✨ Redactar con IA") y un `dcc.Textarea`
        blanco con borde (`.reporte-seccion-campo`); la pista va FUERA
        del campo (`.reporte-seccion-pista`) para que no parezca
        contenido del reporte. La Acción recomendada usa listón GRIS
        (es el cierre, no un hallazgo).
      - Cada continuación nace VACÍA (2026-12-05): sin títulos fijos
      ("Análisis complementario"/"Detalle adicional"). Tiene título
      OPCIONAL (`report-page-title`) y un texto rotulado
      **"Continuación"** (`report-page-comment`), que es una
      continuación del reporte y no una nueva introducción; en el PDF
      arranca en hoja nueva (`PageBreak`) con su título opcional y su
      texto. Cada ranura gana un
      textarea "Lectura clave" (`report-slot-lectura`, con etiqueta
      propia `reporte-slot-campo-etiqueta` y miniatura a todo el ancho)
      que edita SOLO la presentación de ESTE reporte (`lecturas` por id
      de Bóveda; una edición vacía oculta deliberadamente el comentario
      original) y alimenta las conclusiones automáticas. La línea
      "Alcance: …"
      (`componer_alcance`) se arma solo con hechos: periodo escrito por
      el usuario (`report-periodo-input`), registros del encabezado,
      intervalos de filas y filtros de las gráficas (no repite la línea
      de origen). "Acción recomendada" (`report-accion-input`) es un
      cuadro aparte tras Conclusiones: el título "Conclusiones" NO
      cambia (los tests lo afirman).
      - La lógica vive en el callback SEPARADO
        `gestionar_paginas_reporte` (12 Outputs: store, mensaje,
        conclusiones, `report-paginas-container.children`, label y los
        4 `disabled` de las flechas/alta/baja, estilos de los
        `report-page-block`, alcance children/style), no en
        `procesar_accion_reporte`, que conserva su contrato de 9
        valores. `gestionar_reporte` creció con los Outputs de alcance,
        lecturas, controles de página y campos nuevos (allow_duplicate
        en todo lo compartido).
      - Al añadir/quitar/vaciar se RECONSTRUYE la hoja con
        `bloques_paginas` (misma fuente que el render inicial); al
        navegar con las flechas solo cambian los estilos de los bloques
        (los campos permanecen montados).
    - **La descarga sigue revalidando la Bóveda** y ahora pasa
      `paginas_extra`, `lecturas`, `alcance` y `accion_recomendada` al
      motor del PDF con los ids ALINEADOS por ranura (los huecos no se
      compactan: la página 2 recibe su par, no las primeras gráficas).
    - **La plantilla 'lista' está CONGELADA**: sus gráficas viven en
      `items` (legado, con imágenes base64 ya renderizadas) y NO hay
      vía nueva de entrada; su panel conserva título/resumen/acciones
      heredados. El título es UNO para todo el reporte: la maqueta y
      el panel lista tienen inputs de id distinto (`report-title` /
      `report-title-lista`) que escriben el MISMO campo.
    - **Textos por REGLAS, editables in-place** (`services/
      report_summary.py`: sin red, sin APIs, sin LLM — no "mejorarlos"
      con un modelo): `texto_intro`/`intro_auto` y
      `texto_conclusiones`/`conclusiones_auto`. Editar a mano pone el
      flag `_auto=False` (nunca se pisa una edición del usuario); el
      botón "↺ automático" re-activa y regenera con las gráficas
      VIGENTES. Asignar/vaciar ranura re-propone SOLO los fijos en
      automático (y devuelve el valor al textarea, si no quedaba
      desincronizado). La intro automática la componen
      `introduccion_automatica(archivos, total_graficas)` (lista
      TODOS los archivos de origen de las gráficas) y las
      conclusiones `componer_resumen("", comentarios)`.
    - **Campo "Preparado para"** (v3): cuadro editable bajo el título
      permite indicar el destinatario del reporte. Aparece como
      "Preparado para: Cliente X" en el PDF y en la línea de origen del
      encabezado. Si está vacío, no se muestra. El campo también se
      incluye en la línea de origen de la maqueta: "Elaborado a partir
      del archivo "X"" + "Preparado para: Cliente X" si corresponde.
    - **Mezcla de archivos PERMITIDA** (revoca el "un solo archivo
      por reporte"): las gráficas pueden venir de archivos
      distintos; la intro automática los lista.
    - `dcc.Store("report-store")` es **raíz** (app.py), fuera de
      `#app-container`: sobrevive a la navegación. Esquema v5:
      `{titulo, resumen, resumen_auto, user_id, archivo, encabezado,
      plantilla, texto_intro, intro_auto, texto_conclusiones,
      conclusiones_auto, preparado_para, periodo, accion_recomendada,
      total_ranuras, ranuras:[id_boveda|None x(total_ranuras)],
      paginas_extra:[{titulo,texto} x(total_ranuras//2 - 1)],
      pagina_actual, lecturas:{id_boveda:texto},
      items:[...]}` — `ranuras` y `paginas_extra` tienen largo
      DINÁMICO (2 ranuras por página) y `pagina_actual` guarda la
      página visible (1..N). `items`/`resumen`/`resumen_auto` quedaron
      congelados para la plantilla 'lista' (herencia). `id` de items =
      `uuid4().hex`;
      tope `MAX_FIGURAS_REPORTE` (8) aplicado en la normalización.
      El campo `preparado_para` (texto del input "Preparado para") se
      persiste al desenfocar y se incluye en el título del PDF cuando
      se define.
    - **La descarga revalida EN SERVIDOR**: la plantilla ejecutiva
      RE-LEE la Bóveda (`recargar_ranuras`, indirección
      monkeypatcheable para que la suite no toque red) y verifica
      dueño/existencia (ranura perdida => aviso, no PDF con hueco);
      errores `user_facing_error`. La descarga usa `entregar_descarga`
      (diálogo nativo en escritorio / dcc.send_bytes en web) y deja
      copia best-effort en la Bóveda (`guardar_pdf_en_boveda`,
      no-op bajo pytest). El reporte NUNCA vuelve a renderizar con
      kaleido: los PNG ya vienen de la Bóveda (datos_base64) o del
      store (items legados).
    - `user_id` del dueño se guarda en el store y el contenido NO se
      pinta si no coincide con la sesión (evita mostrar el reporte de
      un login anterior). No toca el logout ni los guards.
    - Los callbacks del reporte usan `require_session()` (NO
      `require_role`): el reporte es estado local de la sesión; la
      autorización de la vista ya la aplica `require_vista` al
      navegar. `gestionar_reporte` es un solo callback con blur de
      todos los cuadros (la lógica pura vive en
      `procesar_accion_reporte`, invocable en tests sin runtime de
      Dash); sus Outputs patterned de ranura
      `Output({"type":"report-slot","index":ALL}, "value",
      allow_duplicate=True)` SON válidos en Dash.
    - PDF con **ReportLab Platypus** (`PageBreak` al inicio de cada
      página de continuación y `NumberedCanvas` para "Página X de Y"),
      fuentes estándar Helvetica/WinAnsi (admiten "—" y comillas
      curvas) + sanitizador que reemplaza lo no codificable por "?".
      **TODO** texto se escapa (`texto_seguro`), incluidos nombres de
      columna y de archivo. La "lectura clave" de cada tarjeta se
      acota a `MAX_LECTURA_PDF` (480 caracteres) en el motor: una tabla
      de dos columnas no puede partirse y un texto pegado gigante
      desbordaría la tarjeta.
    - El histograma NO afirma "intervalo con más registros"; los
      cuartiles/atípicos de la caja se calcularon con cuantiles
      `linear` (los de Plotly) y están probados con un caso fijo.
      (2026-12-08: ambos tipos salieron del catálogo —decisión 27—;
      sus textos se conservan SOLO para payloads viejos de la Bóveda.)
    - **"✨ Redactar con IA" (prototipo, 2026-11-10; proveedor
      NVIDIA).** Implementación del prototipo acordado: introducción +
      conclusiones (2026-11-10) y, desde el 2026-12-07, TAMBIÉN cada
      PÁGINA DE CONTINUACIÓN; la Acción recomendada NO se redacta con
      IA. Todo con **voz de director** en primera persona del plural
      (2026-12-05). Reglas:
      - El botón de intro/conclusiones vive en la caja de introducción
        de la maqueta (`report-auto-ia`); el de cada continuación vive
        en la cabecera de SU página
        (`{"type":"report-page-ia","index"}`). Ambos dependen de
        `llm.disponible()` (llave `LLM_NVIDIA_API_KEY` en .env) para
        VERSE, pero NO para existir: `report-auto-ia` se monta SIEMPRE
        y sin llave queda con `display: none` (2026-12-15; es un Input
        FIJO de `gestionar_reporte` y su ausencia mataba la vista
        completa — ver "Trampas conocidas"). El botón por página sí es
        de patrón y puede faltar sin romper nada. Sin llave la vista es
        idéntica a siempre y los textos por REGLAS siguen siendo la vía
        principal ("↺ automático").
      - `services/llm.py` capa aislada: disponible()
        (bool de la llave), paquete_de_ranuras() y
        paquete_de_pagina() (SOLO hechos ya calculados: título del
        reporte, descripción, archivo de origen y comentario de cada
        gráfica asignada —o la "Lectura clave" editada—, más
        destinatario, periodo, número de página y título de la página
        anterior en las continuaciones; el Excel crudo, PNG ni
        dataframes NUNCA viajan),
        redactar_intro_y_conclusiones() y redactar_continuacion() con
        endpoint compatible con OpenAI
        (`https://integrate.api.nvidia.com/v1/chat/
        completions`, stdlib urllib, Authorization Bearer; default
        meta/llama-3.1-8b-instruct). El endpoint OpenAI-compatible es
        deliberado: mañana sirve para "pregúntale a tus datos" u
        otros proveedores sin reescribir la capa. La llamada HTTP
        comparten `_llamar_llm` (un solo gating de red).
      - NUNCA lanza: (intro, conclusiones, error|None) y
        (texto, error|None) con errores YA
        en español de usuario (sin trazas/librerías), timeout
        LLM_TIMEOUT_SEG (30 s), prompt exige formato EXACTO
        "INTRODUCCION: ...\nCONCLUSIONES: ..." (continuación: texto
        plano, sin etiquetas; `_extraer_texto_pagina` tolera
        "CONTINUACIÓN:"/"PÁGINA N:") y parseo tolerante
        (_extraer_bloques). El LLM SOLO REDACTA: no calcula cifras.
      - TONO (afinado en vivo el 2026-11-10 con 3 iteraciones sobre
        el endpoint real): v1 formalesco mecánico ("evidenciada por un
        coeficiente de Pearson de 0.989", con nombres de columnas entre
        comillas) → v2 "natural" QUE SE PASÓ DE LISTO (tiraba las
        cifras clave y hasta dirigió al lector: "Jefe, revisé el
        reporte...") → v3 "punto medio entre vago y mecánico":
        hallazgo EMPIEZA por el comportamiento (prohibido arrancar con
        "La gráfica muestra N pares" — con esa frase listaba conteos y
        perdía la conclusión), cada hallazgo SIEMPRE con su cifra
        clave tal cual ("van de la mano (0.99)"), cierre práctico del
        bloque, cero jerga ("Pearson"/"dispersión" prohibidas) y cero
        comillas de columnas. → **v4 (2026-12-05): VOZ DE DIRECTOR en
        primera persona del plural** ("vimos", "encontramos",
        "recomendamos"), cercana y con carácter, sin frases genéricas
        de plantilla ("el presente reporte tiene como objetivo…"). Se
        conservan TODAS las reglas de precisión de v3 (solo cifras del
        contexto, jamás inventadas) y el paquete viaja también con
        "Preparado para" y "Periodo" para personalizar el texto.
        Temperatura 0.6 (0.4 mecánica; 0.7
        ignoraba las reglas de precisión). El MODELO también se
        calibró con pruebas reales del endpoint: Mistral Large 4 y
        DeepSeek no terminan en 2 min (reasoning alto default,
        prototipo gratis lento); el elegido es
        `nvidia/nemotron-3.5-bolt-e4b` — 3.3 s con formato y español
        impecables (el ID va en .env, NUNCA en código).
      - El botón ES el permiso (como "↺ automático"): la redacción
        reemplaza las dos cajas Y deja flags `_auto` en False (la
        edición manual subsecuente queda protegida; re-proponer
        re-activa con "↺ automático"). En las continuaciones el botón
        reemplaza SOLO el texto de ESA página (no hay flag `_auto`: el
        texto solo lo escriben el usuario o la IA); Introducción,
        Conclusiones y Acción recomendada NO se tocan.
      - Callback propio `redactar_pagina_ia` (callbacks/report.py):
        Input de patrón `{"type":"report-page-ia","index"}.n_clicks`,
        States de títulos/comentarios de página + `report-store` +
        título/destinatario/periodo. Devuelve store, mensaje y los
        values de `{"type":"report-page-comment","index":ALL}` (SIEMPRE
        lista, una entrada por textarea montado). Antes de redactar
        persiste los campos de página en pantalla
        (`_persistir_campos_pagina`) y revalida las gráficas de SU par
        con `recargar_ranuras` (monkeypatcheable).
      - Config en config.py (LLM_NVIDIA_API_KEY / LLM_NVIDIA_MODEL /
        LLM_TIMEOUT_SEG) se lee LAZY por atributo de módulo en cada
        llamada: monkeypatch de la suite funciona sin recargar.
      - Gating red bajo pytest (mismo patrón que el auto-save de la
        Bóveda): `_llamar_llm` es no-op con
        PYTEST_CURRENT_TEST; los tests calan el flujo con falsos
        monkeypatcheando services.llm (disponible / paquete / redactar).
      - Sin llave / sin ranuras asignadas / fallo de red o cuota:
        aviso warning no destructivo en report-message y NADA más
        cambia (no_update). La llave NUNCA sale del servidor.
      - `gestionar_reporte` ganó UN Input (`report-auto-ia`) junto a
        los automáticos + la condición de recarga de Bóveda (mismo
        items_ranuras revalidado); su rama en
        procesar_accion_reporte respeta el contrato de 9 valores
        (blindado en test_todas_las_acciones...). La prueba real del
        prototipo se hará con datos reales del jefe (con el archivo
        virgen la IA describiría "todo en ceros").
16. **Bóveda personal en Supabase (tabla `boveda_items`,
    migrations/004_boveda.sql — PENDIENTE de aplicar; sin ella las
    escrituras fallan con mensaje claro).**
    - Estrictamente PERSONAL: cada consulta del servicio
      (services/boveda.py) filtra por `user_id` EN LA CONSULTA y el
      borrado re-valida el dueño. No hay admins que borren lo ajeno
      (a diferencia de shared_files). RLS solo-dueño como segunda
      barrera.
    - Vista para usuario/admin/superadmin; el lector es de solo lectura
      y NO tiene Bóveda (`require_vista("boveda")` en la navegación; su
      matriz no la incluye).
    - Tipos: `'archivo'` (payload con dataframe_json/analysis_json, como
      shared_files → se reabre en el analizador con la MISMA mecánica),
      `'grafica'` (PNG ya renderizado en `datos_base64` + params en
      payload) y `'pdf'` (bytes del reporte en `datos_base64`).
    - Tope `MAX_ITEMS_BOVEDA` revalidado en SERVIDOR al escribir (la UI
      no decide); `MAX_BOVEDA_JSON_BYTES` acota el payload de archivos.
    - Auto-save CON DUPLICADO (revocado el comportamiento del 7-nov;
      VIGENTE desde el 2026-11-08): al subir un archivo (process_excel)
      primero se consulta `boveda.buscar_archivo_por_nombre` (gated
      bajo pytest, igual que el guardado — la suite no toca la red).
      Si NO existe, se guarda la copia best-effort — NUNCA interrumpe
      el trabajo del usuario. Si YA existe, NO se inserta copia y el
      archivo NO SE CARGA en el analizador: `process_excel` transforma
      el estado con `analyzer_state.estado_pendiente_duplicado`
      (vista VACÍA: secciones ocultas, clear-file-button oculto,
      file-status VACÍO — el ÚNICO aviso es la barra, no duplicar
      mensajes) con la barra `boveda-duplicado-section` (Output 25)
      con "🔄 Sobreescribir en Bóveda" / "❌ Cancelar"; los stores SÍ
      quedan sembrados (excel-data/analysis/current-file/rango con
      sello/excel-full) porque el resolver los necesita.
      `callbacks/boveda.py::resolver_duplicado_puro` (contrato de 28
      Outputs, el MISMO que clear_file) re-busca el duplicado POR
      NOMBRE en servidor (no recuerda el id: sobrevive a la
      navegación). Comportamiento decidido por el usuario:
      SOBREESCRIBIR = eliminar el item viejo (el servicio re-valida el
      dueño) + guardar el activo desde `excel-full-store` +
      `analysis-store` + `current-file-store` + RECONSTRUIR el estado
      cargado con `estado_desde_stores` (mismo helper de la
      navegación; helper `_salidas_analizador_cargado`, outputs 0-23
      reales y el éxito SOLO en el cuadro de estado — la barra se
      vacía, UN solo aviso); si la reconstrucción
      falla degrada (solo barra de aviso, el archivo queda accesible
      desde la Bóveda). CANCELAR = Bóveda intacta +
      `estado_limpio_analizador()` (la tupla EXACTA de clear_file: el
      analizador queda vacío y los stores a None, nada se guarda).
      Edge aceptado: si el usuario navega a otra vista SIN decidir y
      vuelve, `estado_desde_stores` repinta el archivo cargado (los
      stores viven); no invalida la decisión posterior (Cancelar
      limpia, Sobreescribir sigue funcionando). La subida del
      duplicado jamás se bloquea: la barra y el warning explican el
      porqué.
    - Guardar gráfica: dos pasos inline desde el analizador
      (`boveda-save` -> muestra "Confirmar" y "Guardar y crear otra";
      `boveda-save-confirmar` -> renderiza el PNG vía la indirección
      `renderizar_png` de callbacks/boveda.py, monkeypatcheable en
      tests, y guarda). Sin gráfica activa: warning, sin guardar.
      `boveda-save-next` (2026-11-30) hace el MISMO guardado y, solo si
      tuvo éxito, limpia figura/params activos y muestra el placeholder:
      tipo, columnas, filtros y archivo NO se tocan.
    - Descargar un item: `entregar_descarga` (diálogo nativo en
      escritorio / dcc.send_bytes en web); el tipo decide el nombre y el
      filtro del diálogo.
    - Ver (2026-11-06): SOLO para tipo 'grafica' y 'pdf' — modal
      `boveda-preview-modal` con `<img>`/`<iframe>` data-URI y ancla de
      descarga de respaldo (gráficas muestran PNG; PDF si WebView2 no
      lo embebe se descarga). Los archivos NO tienen Ver: ya tienen
      "Abrir en analizador", su forma natural de verse. El modal de
      editar/renombrar/compartir vive en `boveda-modal` (sin casilla de
      visibilidad: comparte oculto y se muestra desde Compartidos,
      decisión 13); `boveda.renombrar_item` revalida
      dueño con el UPDATE.
    - Eliminar: dos pasos inline que REFRESCA la tarjeta desde
      `tarjetas_boveda(items, pendiente=id)` (nada de placeholders).
17. **Intervalo de filas (archivos grandes).**
    - Si el archivo excede `MIN_FILAS_PARA_INTERVALO` (config.py;
      **2,000** desde 2026-12-08: con 50 salía en archivos normales de
      999 filas y estorbaba), el analizador muestra `interval-section`:
      acota el análisis a desde/hasta (1-based inclusivo), validado EN
      SERVIDOR (enteros, 1 <= desde <= hasta <= total). Lo que manda el
      navegador no se confía.
    - La sección nace **PLEGADA** dentro de un `html.Details`
      (`.intervalo-detalle`): el `Summary` dice "✂️ Analizar solo un
      rango de filas" y, si hay rango aplicado, "Filas 100–500 de
      2,400" (se abre solo al haber rango). Los ids del contrato
      (`rango-desde`/`rango-hasta`/`rango-aplicar`/`rango-reset`/
      `rango-message`) NO cambian: `interval-section.style` sigue
      siendo el único visor (Outputs de upload/rango/bóveda). El
      rótulo/despliegue del `Details` se refresca con un callback
      ESPEJO aparte (`actualizar_encabezado_intervalo`, Input
      `rango-filas-store`): no agrega Outputs a los contratos 26/28.
    - Aplicarlo afecta a TODO el análisis: se re-analiza el subconjunto
      y se repinta la UI con el MISMO contrato de 24 Outputs que
      process_excel (`aplicar_rango` en callbacks/rango.py).
    - El original NUNCA se destruye: `excel-full-store` conserva el
      archivo completo y `excel-data-store` pasa a contener el
      subconjunto. `aplicar_rango` NUNCA escribe `excel-full-store`
      (siempre `no_update` en esa posición). "Rango completo" restaura
      el análisis completo desde el store.
    - Un intervalo inválido es NO destructivo: solo cambia el Output 0
      (mensaje) y los otros 23 van con `no_update`.
    - La gráfica activa se descarta al aplicar el rango (describía otra
      porción de los datos).
    - El store `rango-filas-store` guarda
      `{"desde","hasta","filas","usuario"}`: la vista previa y la
      navegación saben del contexto y el dueño queda sellado (decisión 7).
      Si vino de un multi-hoja lleva además `"herramienta"` (libro
      original); `aplicar_rango(..., herramienta=...)` la conserva.
18. **Descargas con diálogo nativo en la versión escritorio
    (services/descargas_nativas.py).** Todas las descargas vigentes
    (PDF del reporte en la vista Reportes e items de la Bóveda) pasan
    por `entregar_descarga(bytes, nombre, filtros, web_output=None)`:
    - Escritorio (`EN_EJECUTABLE` en config.py): pide destino con el
      SAVE_DIALOG de pywebview, escribe el archivo y devuelve None → el
      callback retorna `no_update` para el dcc.Download.
    - Web / pytest / fallo del diálogo / sin pywebview: fallback
      `web_output` si se pasó (p. ej. dcc.send_data_frame) o
      dcc.send_bytes por defecto. Nunca lanza.
    - En el exe (sin consola), cualquier fallo queda en
      %LOCALAPPDATA%\CAyLIAnalyzer\app.log.
    - Las descargas CSV/PNG/reporte de calidad del analizador murieron
      con callbacks/exports.py (2026-11-05; decisión 15): si alguna
      vuelve a producto, re-producir el flujo desde cero con esta
      misma puerta.
19. **La pantalla de home quedó ELIMINADA (dec. 2026-11-05): login ->
    vista inicial directa.** `components/home.py` ya no existe (se
    retiró del repo). `authenticate` (callbacks/auth.py) muestra el
    shell de la vista inicial del rol según la matriz
    `VISTAS_PERMITIDAS_POR_ROL` — lector: "compartidos"; cualquier otro:
    "analizador". Un rol QUE NO ESTÉ EN LA MATRIZ (incluye ausente) NO
    crea sesión: se trata como login fallido con el mensaje "Tu cuenta
    no tiene un rol reconocido" (antes se asumía "usuario"; ya no). El
    patrón de id `{"type": "nav-item", "index": <vista>}` solo lo
    emiten los items del sidebar. No reconstruir el home sin una
    decisión de producto.
20. **Barras VERTICALES para columna numérica y codificación
    (dec. 2026-11-08):** en `services/chart_generator.py`, la gráfica
    "bar" con columna numérica pone las filas del archivo en el eje X
    (1-based, rotuladas "Fila") y el valor de la columna en el eje Y —
    la MISMA convención de la gráfica de línea (antes eran barras
    horizontales de fábrica: fila en Y, valor en X). El caso
    categórico sigue vertical por value_counts. El archivo fue
    REESCRITO por codificación corrupta (doble UTF-8→Latin-1: los
    literales nacían "Ã³"/"ðŸ“Š" y se veían mojibake en UI y PDF);
    la nota "NOTA DE CODIFICACIÓN" vive en el propio archivo. Si un
    archivo nuevo muestra ese síntoma, corregir su codificación en
    origen — nunca parchear las cadenas en runtime.
21. **Libros multi-hoja ("Herramienta Financiera México") y filtros v1
    (dec. 2026-11-09).** El jefe sube un .xlsm de 19 hojas aplicada
    (menús, formularios, dashboards): las hojas no son datasets, y una
    hoja puede traer VARIAS tablas apiladas que PISAN las mismas
    columnas (formulario arriba, resumen anual en medio, "BASE DE
    DATOS" abajo).
    - **Acepta .xlsm** (`ALLOWED_UPLOAD_EXTENSIONS`, texto del
      capturador, `SUPPORTED_EXTENSIONS`): las macros JAMÁS se
      ejecutan — openpyxl lee datos, no corre VBA. El .xlsm del jefe
      NUNCA se escribe de regreso.
    - **Detección** (services/hoja_herramienta.py, decisiones contra
      el libro REAL calibradas): escaneo fila-por-fila multi-tabla con
      reclamo de bloque; encabezado = textos con sentido (>=4
      palabras, >=3 con >=5 letras, densidad >= 0.6, span CONTIGUO con
      hueco > 2 cortado — "Verificación" externa), regla de LLAVE (la
      fila es dato SOLO si llena la PRIMERA obligatoria '*' — excluye
      la fila de ayuda "dd/mm/aa", los botones y la plantilla de
      fórmulas), placeholders ("dd/mm/aa", "$x.x") y crumb de UI
      ("Volver al MENÚ", "Video Tutorial"... en PALABRAS_UI) NO son
      datos, horizonte 200 filas, tabla NO se oferta con <3 filas de
      datos (nada de tarjetas fantasma). El título de la card sale de
      la sección en mayúsculas más cercana ENCIMA ("Ventas Anuales").
    - **Selector de tablas** (Fase 1): >=2 candidatas => el analizador
      NO carga nada; file-status muestra tarjetas `{"type":
      "hoja-card","index"}` y `excel-full-store` DEJA DE SER el JSON
      del archivo para ser el dict `{"herramienta": True, "archivo",
      "tablas": [{...,"dataframe_json"}]}` (extraídas al subir, con
      cada hoja leída UNA sola vez). `seleccionar_hoja` replica el
      contrato de 26 Outputs de process_excel (allow_duplicate +
      prevent_initial_call) y cae al MISMO final (auto-save/duplicado
      de Bóveda con nombre `"<base> — <etiqueta>"` p. ej.
      "Herramienta Financiera México — Ventas Anuales"). **Sin decisión,
      el SELECTOR SOBREVIVE a la navegación (2026-11-29; revoca el
      "analizador vacío al volver")**: `navigate` lee `excel-full-store`
      como State final y `estado_desde_stores` repinta las tarjetas
      `hoja-card` cuando el store es el dict `{"herramienta": True, ...}`.
      "Nuevo archivo" sigue siendo la vía para cancelar la elección.
      **"🔀 Cambiar de tabla" (2026-11-30)**: tras elegir, el libro
      original se conserva en `rango-filas-store["herramienta"]`; el
      botón devuelve a las tarjetas sin re-subir y la nueva elección cae
      al MISMO final (gráfica reiniciada + auto-save/duplicado). Solo se
      muestra con la tabla cargada (no en selector, duplicado pendiente
      ni archivo normal) y se repinta al navegar con
      `estilo_boton_cambiar_hoja`.
      Solo aplica a libros MULTI-hoja: un libro de UNA hoja mantiene el
      flujo/nombre de siempre aunque su tabla sea detectable.
    - **Filtros v1 (Fase 2)** en `chart-builder-section`: dropdown
      `filtro-col` (todas las columnas), dropdown `filtro-val`
      (valores únicos <= MAX_OPCIONES_FILTRO, encadenado y reset
      al cambiar columna) y `dcc.DatePickerRange` `filtro-fechas`. UN
      filtro a la vez: columna+valor gana, si no, fechas (inclusive,
      primera columna datetime del archivo). generate_chart lleva 4
      States NUEVOS AL FINAL (después del filename); el filtrado es EN
      SERVIDOR con `aplicar_filtro` (services/filtros_datos.py) y un
      filtro inconsistente es un warning no destructivo. El detalle
      humano ("Filtro: «Concepto» = Renta") viaja en
      `params["filtros"]` y va como sufijo de `descripcion`.
      Multi-filtros combinados es un futuro si el jefe lo pide.
    - **Bóveda guarda la ÚLTIMA versión**: al re-subir la herramienta,
      la barra de duplicado existente (Sobreescribir/Cancelar) es la
      vía de actualización — SIN historial diario.
    - **Afinado de columnas "sí o sí" (2026-11-09, probado con el
      libro real del jefe en desktop.py)**: el archivo virgen deja
      de mostrar ruido; lo capturable se conserva completo.
      - **Regla de MITAD de fila**: sin campos obligatorios ('*'), una
        fila solo es dato si llena >= la mitad de las columnas del
        span (mínimo 2). Los menús/dashboards sueltan texto en 1-3
        celdas de rejillas densas: murieron las tarjetas basura "Cac"
        (hoja MENU) y "GRAF" (sin título) y "Comparación Por Área" se
        apaga hasta que haya datos (reaparece sola al llenarse; la
        regla es estable en el archivo LLENO del jefe). Con '*'
        manda la regla de LLAVE (formularios intactos).
      - **Columnas 100% VACÍAS fuera** (`_extraer_de_matriz`): cero
        valores útiles en datos = encabezado de sección de la
        herramienta (el "2023" anual, "Cliente", "% Cobranza",
        "Verificación", "👆 límite"). Las puro-cero SÍ se conservan:
        un 0 es un valor (plantilla sin capturas).
      - **Encabezados no titulables → "Columna N"**: una celda
        NUMÉRICA del encabezado o un texto de puros dígitos <= 2
        caracteres (el contador "0" de Total Ingresado) no titulan;
        un año ("2023") sí se respeta. `_tablas_del_libro` sincroniza
        `tabla["columnas"]` con la tabla ya limpiada (tarjeta fiel).
      - **Regla de la TABLA ANGOSTA CHICA**: sin '*', span <= 6
        columnas y < 5 filas = lista de CONFIGURACIÓN (los combos de
        "Tu Empresa" en EDIT), no dataset: no se oferta. Excepciones
        deliberadas: formularios ('*') y tablas anchas ("Montos De
        Facturación": 3 filas x 14 columnas, conservada). Selector
        real quedó en 9 tarjetas (antes 13).
      - **Badge "⚠️ Plantilla sin capturas: todos los valores son 0"**
        (components/analyzer_state.py): columna numérica con
        statistics min = max = 0; span discreto en
        `.column-plantilla` (assets/style.css). Desaparece solo al
        capturar datos reales; la gráfica de barras iguales no se lee
        como un bug.
      - Idea FUTURA del 2026-11-09 IMPLEMENTADA como prototipo el
        2026-11-10 (decisión de producto del usuario): ver el punto
        "✨ Redactar con IA" dentro de la decisión 15. La maqueta y
        los textos por REGLAS NO cambiaron de dueño: el botón IA es
        una vía EXTRA, opcional y solo intro + conclusiones. EXCLUSIVA
        del texto: si algún día se incorporan comentarios por ranura
        o "pregúntale a tus datos", cada caso necesita su decisión de
        producto explícita y reusa la capa services/llm.py.
22. **Cierre rápido 2026-11-27: spinner global, favicon y sin vistas
    muertas.**
    - **Spinner**: `dcc.Loading(id="app-loading", type="circle",
      color="#FF0F0F", delay_show=400, show_initially=False,
      fullscreen=True)` envuelve `#app-container` en app.py. TODO
      callback pinta dentro de ese contenedor, así que un solo wrapper
      cubre login, navegación, subida/análisis, gráficas, PDF, IA y
      Bóveda. `delay_show=400` evita el parpadeo en acciones rápidas
      (filtros, búsquedas, blur); el overlay bloquea dobles clics en
      operaciones lentas (kaleido/IA). `fullscreen=True` (2026-11-29)
      fija el overlay al VIEWPORT: sin él se centraba en el alto total
      del contenido y en vistas largas el spinner aparecía fuera de la
      pantalla (la app parecía congelada). NO envolver además cada
      layout por separado.
    - **Favicon/ícono**: `assets/favicon.ico` (copia de logo.ico) es
      el ícono de la pestaña (Dash lo detecta solo) y
      `CAyLIAnalyzer.spec` declara `icon="assets/logo.ico"` para el
      .exe. La ventana de escritorio ya lo tomaba de desktop.py.
    - **Vista "editor" retirada**: nunca se construyó y la matriz la
      concedía como permiso muerto. Se quitó de
      `VISTAS_PERMITIDAS_POR_ROL`, de `INFO_VISTAS` y se borró
      `components/placeholder.py`; el fallback defensivo de
      `construir_contenido_vista` es un mensaje neutro. No volver a
      meterla sin la feature completa.
    - **Sidebar FIJO (sticky)**: `.sidebar` se queda pegado a la
      ventana (`position: sticky; top: 0; align-self: flex-start;
      height: 100vh`) y el menú scrollea por dentro
      (`.sidebar-menu { min-height: 0; overflow-y: auto }`), así el
      bloque de usuario y "Cerrar sesión" SIEMPRE quedan visibles
      aunque la vista sea larga. Antes el sidebar se estiraba con el
      contenido (`.app-shell` es flex) y el logout quedaba al final
      del scroll. En <=900px vuelve a `position: static` y fluye como
      encabezado horizontal. El wrapper de `dcc.Loading` solo agrega
      `position: relative`, no un `overflow`: no rompe el sticky. NO
      volver a quitar la altura fija ni el scroll interno del menú.
23. **UX de modales con teclado y responsive (2026-11-30).**
    - `assets/keyboard.js` (Dash lo incluye solo) tiene una lista CONFIG
      de modales: Escape pulsa el botón Cancelar/Cerrar EXISTENTE (se
      reutiliza el callback, no se duplica lógica) y un MutationObserver
      enfoca el campo principal solo en la transición oculto -> visible
      (no roba el foco mientras el usuario escribe).
    - Enter SOLO confirma acciones no destructivas: Guardar/Compartir en
      la Bóveda y Guardar usuario. NUNCA eliminar (el modal de borrado
      no tiene `confirm`). No actúa en textareas, botones, dropdowns ni
      con el recuadro de contraseña generada visible (evita repetir el
      alta/regeneración).
    - CSS <=600 px: modales acotados al viewport, botones con wrap y
      acciones del analizador a ancho flexible. No cambiar la lógica de
      visibilidad en JS: sigue siendo de los callbacks de Dash.
24. **Ahorro de tiempo en el flujo Excel -> gráficas -> PDF
    (2026-11-30).**
    - **Autocompletar reporte**: `report-autofill` consulta UNA vez
      `listar_graficas_recientes` (servicio ordenado fecha desc y por
      dueño), rellena SOLO las ranuras visibles con ids únicos, conserva
      las ocultas y deja vacías las que falten. Respeta título,
      destinatario, nombre y textos manuales; solo regenera los textos
      `_auto`. Los items se realinean por id antes de repintar minis.
      `listar_graficas_con_datos` DEBE incluir `payload` en el SELECT:
      ahí viven descripcion/comentario/archivo usados por los textos.
    - **Guardar y crear otra**: `boveda-save-next` nace en el paso 1
      junto a Confirmar. El callback tiene 9 Outputs (los 2 históricos
      + su estilo + 6 de reinicio); `_guardar_grafica_puro` conserva su
      contrato de 2 por defecto y con `con_estado=True` agrega el bool
      de éxito. Solo éxito reinicia figura/params; controles/filtros no
      se tocan. Los tres botones tienen guard anti-fantasma.
25. **Páginas del reporte con contenido propio (2026-12-01; navegación
    página por página: 2026-12-06; cierre en la última CON contenido e
    IA por página: 2026-12-07).** El reporte ejecutivo se arma por
    PÁGINAS de dos ranuras. La página 1 (siempre visible) trae
    encabezado, título, metadatos, Introducción y sus dos ranuras; las
    continuaciones traen su título OPCIONAL, el texto "Continuación" y
    su par de ranuras; **Conclusiones y Acción recomendada cierran la
    ÚLTIMA página CON contenido** (maqueta y PDF). No hay dropdown de
    cantidad ni store nuevo: `total_ranuras` crece de 2 en 2 (dinámico,
    sin límite de producto; `MAX_PAGINAS_REPORTE` = 20 es un guard
    técnico) y `ranuras`/`paginas_extra` tienen largo dinámico. Reglas:
    - **La barra de edición vive FUERA de la hoja.** `_barra_edicion`
      (dentro de `#report-panel-ejecutivo`, antes de `.reporte-maqueta`)
      tiene el paginador `‹ Página N de M ›` (`report-prev-page` /
      `report-pages-label` / `report-next-page`), "➕ Nueva página"
      (`report-add-page`), "🗑️ Eliminar página" (`report-remove-page`)
      y "⚡ Autocompletar"; la hoja blanca (`.reporte-maqueta`) solo
      reproduce el documento. El id/`style` del panel no cambian (la
      plantilla 'lista' sigue ocultándolo entero).
    - **Una sola página visible a la vez**: `bloques_paginas` monta
      TODAS las páginas como `{"type":"report-page-block","index"}`
      (`display` flex/none). Las flechas solo cambian los estilos (los
      campos no se remontan); "➕ Nueva página" añade una página VACÍA al
      final y salta a ella; "🗑️ Eliminar página" borra la página actual
      (deshabilitado en la 1; las posteriores recorren un lugar). Añadir/
      quitar/vaciar RECONSTRUYEN el contenedor
      (`report-paginas-container.children`).
    - `_seccion_texto` compone Introducción/Conclusiones/Acción: cabecera
      con listón corto (rojo; GRIS en Acción, el cierre) + acciones
      ("↺ automático", "✨ Redactar con IA") y un `dcc.Textarea` blanco
      con borde (`.reporte-seccion-campo`); la pista va FUERA del campo
      (`.reporte-seccion-pista`). Alturas: intro 3 filas, conclusiones
      4, acción 2; `resize: vertical` se conserva.
    - Metadatos ("Preparado para" / "Periodo") en UNA línea con input
      subrayado (`.reporte-meta`); se apilan en <=720 px.
    - Los controles y los campos de cada página viven en
      `gestionar_paginas_reporte` (12 Outputs, `prevent_initial_call`),
      SEPARADO de `gestionar_reporte`, para no romper el contrato de 9
      valores de `procesar_accion_reporte` que blinda la suite.
    - Comparten `report-store`, `report-message`,
      `report-conclusiones-input`, `report-paginas-container.children` y
      `report-alcance` con `gestionar_reporte`: TODO Output compartido
      lleva `allow_duplicate=True` (los de página incluidos) y
      `prevent_initial_call=True`.
    - Los botones de alta/baja y las flechas tienen guard anti-fantasma
      (`n_clicks=0` -> PreventUpdate) porque la vista se re-renderiza al
      navegar. Las flechas son ICÓNICAS (`title` + `aria-label`), el
      extremo (1 / última) se deshabilita en gris y "Eliminar página"
      nace deshabilitado en la página 1.
    - `gestionar_reporte` solo reescribe los campos de página y los
      textos de continuación al VACIAR; en las demás acciones devuelve
      `no_update` para no pisar lo que el usuario está escribiendo.
    - "Vaciar" restablece rótulo, botones, flechas, periodo, acción y
      los títulos/comentarios de página al estado recién creado
      (Outputs 15-23 de `gestionar_reporte`) y reconstruye la hoja con
      una sola página.
    - En el PDF, una continuación sin gráficas NI texto no genera hoja
      en blanco (`_paginas_extra_para_pdf` filtra). `figuras_extra` se
      mantiene en `construir_pdf_dashboard` como una página sin título
      (compatibilidad con llamadas viejas y tests del motor) y también
      va ANTES de Conclusiones.
    - **El cierre vive en la última página CON contenido
      (`indice_pagina_cierre`, components/report.py).** Una página
      recién añadida nace TOTALMENTE en blanco (sin Introducción, sin
      Conclusiones): el cierre solo aparece en la última página que
      tenga alguna gráfica asignada o texto de continuación no vacío
      (el título solo NO cuenta, igual que el PDF). Si ninguna
      continuación tiene contenido, cierra la página 1. `gestionar_
      reporte` RECONSTRUYE la hoja cuando una asignación de ranura o
      "⚡ Autocompletar" cambia la página de cierre; sin eso el cierre
      se quedaría en la página anterior hasta el próximo cambio.
    - **"✨ Redactar con IA" en cada continuación (2026-12-07).** Botón
      `{"type":"report-page-ia","index"}` en la cabecera de la página
      (solo si `llm.disponible()`); redacta SOLO el texto de ESA página
      con `llm.paquete_de_pagina` + `llm.redactar_continuacion` (sus
      gráficas, lectura clave, título del reporte, página anterior,
      destinatario y periodo). NO toca Introducción, Conclusiones ni
      Acción recomendada. Sin gráficas en la página / sin llave / fallo
      de red: warning no destructivo y nada cambia. El callback
      `redactar_pagina_ia` comparte `report-store`, `report-message` y
      `report-page-comment.value` (allow_duplicate) y su Output de
      patrón SIEMPRE devuelve una lista del largo renderizado.

26. **Analizador en CUATRO PESTAÑAS por función (2026-12-07).** La
    vista crecía en scroll vertical con cada función nueva; se repartió
    en "Análisis" (entender el archivo), "Gráficas" (ver una variable),
    "Resumen por" (agrupar y totalizar) y "Calidad" (¿puedo confiar?).
    Una función por pestaña: no agrupar varias en una.
    - **Montaje: paneles SIEMPRE montados + `display` flex/none**, el
      mismo patrón de las páginas del Reporte. NO se usa `dcc.Tabs`
      (desmontaría contenido y rompería ids/contratos). Los 26 Outputs
      de `process_excel`/`aplicar_rango`, los 28 de `clear_file`, los 7
      stores raíz y `navigate` NO cambian. Todos los ids internos
      (`upload-excel`, `file-info`, `chart-output`, `boveda-save`...)
      se conservan; las pruebas de compartidos/reporte que los buscan
      siguen válidas.
    - La barra `analyzer-tabs-bar` aparece SOLO con archivo (sin
      archivo la vista es únicamente el cajón de importar). Ahí viven
      las acciones del archivo: "🔀 Cambiar de tabla" y "🗑️ Nuevo
      archivo". `file-info.style` es la señal de "hay archivo" (el
      estado vacío, el duplicado pendiente y el selector multi-hoja lo
      dejan oculto).
    - Pestaña de arranque (`components/analyzer_tabs.pestana_inicial`):
      sin archivo -> "Análisis"; con archivo y gráfica activa ->
      "Gráficas" (no esconder el trabajo hecho al volver de otra
      vista); con archivo y sin gráfica -> "Análisis".
    - `callbacks/tabs.py` es un solo callback (6 Outputs: estilo de la
      barra, estilos de los 4 paneles y clases de los botones) con
      `require_session()`, `prevent_initial_call=True` y guard
      anti-fantasma: al remontarse la vista los botones nacen con
      `n_clicks=0` y Dash re-dispara; solo se actúa con un clic real
      (misma familia que `navigate`).
    - **El contenido nuevo NO toca contratos**: se pinta con callbacks
      "espejo" que observan `analysis-store` (mismo patrón que los
      toasts). `#analyzer-suggestions`, `#calidad-panel-contenido` y
      los controles de "Resumen por" existen SIEMPRE en el layout; los
      controles de resumen son estáticos (ids siempre presentes, con
      `suppress_callback_exceptions` desactivado). Al REMONTAR la vista
      (navegación) los espejo NO se disparan porque el análisis no
      cambió: sugerencias, calidad y las OPCIONES de resumen se siembran
      desde `estado.analysis` en el propio layout (si se agrega contenido
      dependiente del análisis, hay que hacer lo mismo).
    - **Gráficas sugeridas (híbrido)**: `services/sugerencias_graficas`
      elige hasta 4 tarjetas por tipo de dato (nunca identificadores ni
      columnas constantes). La PRIMERA se dibuja SOLA al cargar el
      archivo (`callbacks/sugerencias.grafica_sugerida`, disparado por
      `analysis-store`/`file-info` con `current-figure-store` vacío), y
      las demás cambian la gráfica con un clic. Reutiliza
      `generate_chart` (mismo motor, filtros y params del reporte) y
      sincroniza `column-selector.value` y `chart-type-selector.value`.
      Si ya hay una gráfica activa, el disparo por archivo NO la pisa.
      Ojo: el `dcc.Graph` vive en el panel oculto al subir; se
      confía en `config={"responsive": True}` para que Plotly reajuste
      al mostrar la pestaña (validar visualmente si se toca el CSS).
    - **Calidad**: `services/calidad_datos.evaluar(dataframe, result)` se
      ejecuta UNA vez dentro de `ExcelAnalyzer.analyze` y viaja DENTRO
      del análisis (`result["calidad"]`), así también está al reabrir
      desde la Bóveda/Compartidos y no se recalcula al navegar. Un
      análisis viejo sin ese bloque degrada con `desde_analisis` (solo
      completitud/duplicados/vacías/plantilla). La pestaña SEÑALA, no
      edita; nunca lanza (cada chequeo se omite si falla).
    - **Resumen por**: `services/resumen_por.agregar(df, dimensión,
      medida, suma/promedio/conteo)` (medida especial
      `__conteo__` = número de registros; vacíos agrupados en
      «(sin dato)»; tope 15 filas) + `figura_resumen` (barras con el
      estilo de marca). Al cambiar el análisis se limpian controles y
      resultado (un resumen del archivo previo no debe quedar visible).
      "💾 Guardar en Bóveda" es de DOS pasos y reutiliza
      `callbacks.boveda._guardar_grafica_puro` (mismo PNG, payload y
      validaciones), para que el ranking pueda entrar al reporte.
      `resumen-figura-store` es LOCAL al panel (no es un store raíz):
      al salir de la vista y volver, el resultado se recalcula.
27. **Catálogo de gráficas de empresa + barra de pestañas fija +
    intervalo plegable (2026-12-08).** Cierre de la revisión de producto
    del analizador: las gráficas que el usuario "no sabía explicar"
    (histograma y caja) salieron y entraron las de uso diario.
    - **Catálogo (`ChartGenerator.CHART_TYPES`)**: bar, line, pie,
      **donut** (anillo), **combo** (barras + línea con eje Y
      secundario), **funnel** (embudo por conteos de categoría),
      **waterfall** (cascada por conteos), scatter y **bubbles**
      (dispersión con tamaño). RETIRADOS `histogram` y `box`: la UI
      ya no los ofrece y `generate()` los rechaza. `report_summary`
      conserva sus textos SOLO para payloads viejos de la Bóveda
      (un reporte antiguo debe seguir abriendo); `TIPOS_SOPORTADOS`
      refleja el catálogo vigente y hay un test de paridad.
    - **Por tipo de columna** (`get_available_charts`): numérica ->
      bar, line, combo, scatter, bubbles; categórica -> bar, pie,
      donut, funnel, waterfall; fecha -> line, bar; booleana -> bar,
      pie, donut, funnel.
    - **Semántica**: combo y bubbles exigen la "Segunda columna"
      (States `secondary-column-selector`); bubbles además
      `size-column-selector` ("Tamaño de la burbuja"). Sin la columna
      requerida lanzan `ValueError` con mensaje de usuario. Funnel y
      waterfall usan conteos por categoría con tope de 15 + "Otros"
      (`_top_conteos`), NO admiten columnas numéricas como etapa.
    - **Contrato de `generate_chart`**: el 6º State/parámetro
      posicional pasó de `nbins-slider` a `size-column-selector`
      (`size_column`); se quitó el control `nbins-group`. Los params
      del reporte guardan `"tamano"` (solo burbujas) y dejan
      `"nbins": None` por compatibilidad de esquema. Los States de
      filtros/rango siguen AL FINAL.
    - **Sugerencias**: la numérica principal propone LÍNEA (evolución);
      se quitó "Atípicos" (caja); con 2 numéricas propone dispersión y
      con 3, burbujas (`tamano` en la sugerencia).
    - **Barra de pestañas FIJA a cualquier ancho**: se eliminó la
      regla `@media (max-width: 720px) { .analyzer-tabs-bar {
      position: static } }` — con el escalado de Windows el área útil
      cae por debajo de 720 px y la barra dejaba de ser sticky (causa
      reportada: "desaparece al bajar"). Fondo blanco opaco para que
      el contenido no se transparente al pasar por debajo. NO volver a
      desactivar el sticky en media queries.
    - **Intervalo**: umbral 2,000 filas + sección plegable (ver
      decisión 17).

## Trampas conocidas

- **Un solo Input fijo ausente mata el callback COMPLETO (2026-12-15).**
  Dash solo ignora en silencio un callback cuando faltan TODOS sus ids
  fijos; si faltan algunos y otros están en pantalla, el renderer lanza
  `ReferenceError` (`fillVals` -> `refErr`) y NO ejecuta el cuerpo. Así
  se cayó la vista Reportes en la WEB: `report-auto-ia` nacía solo con
  `LLM_NVIDIA_API_KEY` (Render no la tiene) y `gestionar_reporte` (24
  salidas) dejó de responder en TODAS sus acciones —asignar ranura,
  "↺ automático", "⚡ Autocompletar" y "Vaciar"— mientras
  `gestionar_paginas_reporte` seguía viva; la descarga sí respondía,
  pero con el `report-store` vacío ("Asigna al menos una gráfica…").
  Regla: si un callback usa un id FIJO, ese componente se monta
  SIEMPRE (oculto con `display: none` si depende de entorno o rol).
  Los ids de patrón no tienen el problema (toleran cero
  coincidencias). Lo blinda `tests/test_callback_layouts.py`, que arma
  cada vista con y sin llave y verifica que "algunos presentes" nunca
  ocurra sin "todos presentes".
- **Hot-reload en dev (Dash DEBUG) reinicia los stores**: cada recarga
  del servidor remonta el layout y los `dcc.Store` de memory vuelven
  a nacer vacíos — el analizador, el reporte y el intervalo de filas
  "se reinician de 0" aunque NADIE haya cerrado sesión ni borrado los
  stores. Es comportamiento del reload, no un bug de callbacks: los
  stores viven en memoria del navegador y el reload invalida lo que
  el servidor creía saber de la sesión. Diagnóstico confirmado el
  04-nov-2026 (el "bug del intervalo" no fue reproducible); si el
  usuario reporta pérdida de estado en dev, primero descartar que
  hubiera hot-reload en medio. En producción/exe no aplica.
- Estado de referencia de la suite al actualizar este archivo:
  **693 passed, 34 warnings** (actualizado el 2026-12-15: +6 de
  `tests/test_callback_layouts.py` — consistencia layout↔callbacks en
  cada vista con y sin llave del LLM, y el botón de IA siempre
  montado; el informe técnico conserva **687** como foto del
  2026-12-08). Antes 687 con el catálogo de
  gráficas de empresa —anillo, combinada, embudo, cascada y burbujas;
  fuera histograma y caja—, intervalo de filas en 2,000 + plegable y
  barra de pestañas fija a cualquier ancho; antes 672 con el analizador
  en 4 pestañas — Análisis/Gráficas/Resumen por/Calidad —, gráficas
  sugeridas con auto-dibujo, informe de calidad dentro del análisis y
  "Resumen por" con guardado en Bóveda; antes 638 con el cierre en la
  última página CON contenido + "✨ Redactar con IA" por página de
  continuación; antes 626 con la navegación página por página —
  paginador ‹ Página N de M ›, "Nueva página"/"Eliminar página", una
  sola página visible y Conclusiones/Acción al cierre; antes 622 con
  páginas de continuación vacías + "Continuación" + voz de director en
  la IA; antes 617 con el fix del Output de patrón que devolvía
  `no_update` suelto en `gestionar_reporte` — la vista Reportes "no
  respondía" —, antes 616 con el stepper de páginas fuera de la hoja y
  las secciones de texto con campo blanco/pista externa, y 588 antes de
  las páginas).
  - El 2026-12-08 se sumaron pruebas de anillo/combinada/embudo/
    cascada/burbujas y de la retirada de histograma/caja en
    `test_chart_generator.py` y `test_report_summary.py`, de las
    sugerencias nuevas en `test_sugerencias.py` y del umbral 2,000 +
    plegado en `test_analyzer_tabs.py`.
  - El 2026-12-07 se sumaron `tests/test_analyzer_tabs.py` (regla de
    pestañas, paneles montados y guards), `test_sugerencias.py`
    (selección por tipo, tarjetas y callback espejo), `test_calidad_
    datos.py` (hallazgos, degradación y bloque en analyze) y
    `test_resumen_por.py` (agregaciones, tope, figura, generación y
    guardado en Bóveda reutilizando el helper de boveda.py).
  - El test `test_todas_las_acciones_de_la_vista_devuelven_9_valores` blinda
    el contrato posicional; si una rama devuelve menos, el `*_` de los tests
    de la rama lo tragaba — el fail solo aparecía en runtime.
  - Se agregaron tests nuevos: `total_ranuras`, `cambiar_cantidad`, `descargar_4_ranuras`,
    `asignacion_oculta_no_bloquea`, etc. El 2026-12-01 se sumaron los de
    páginas (`anadir_pagina`, `quitar_pagina`, `titulo_y_comentario`,
    `lectura_clave`, `periodo_alcance`, `accion_recomendada`,
    `paginas_extra_arrancan_en_hoja_nueva`) y el "Vaciar" con los
    controles nuevos. El 2026-12-06 se sumaron los de la navegación
    página por página (`total_ranuras` dinámico, `estilos_paginas`,
    `anadir_pagina`, `quitar_pagina_actual`, `flechas_cambian_la_pagina`,
    `tope_tecnico`, cierre de Conclusiones/Acción en la última página y
    el orden del PDF). El 2026-12-07 se sumaron los del cierre en la
    última página CON contenido (`el_cierre_va_a_la_ultima_pagina_con_
    contenido`, `asignar_la_primera_grafica_mueve_el_cierre_a_la_pagina`)
    y los de la IA por página (`paquete_de_pagina`, `prompt_continuacion`,
    `boton_ia_de_continuacion_solo_con_llave`,
    `ia_redacta_el_texto_de_una_pagina_de_continuacion`,
    `ia_continuacion_sin_graficas_avisa`, fallo de red y guard sin clic).
  - Fase 2: `_ver_compartido` ramifica por tipo; el panel de ARCHIVO
    recorta a `FILAS_VISTA_PREVIA` (20) EN SERVIDOR y usa
    `deserializar_archivo_compartido` (nunca manda el archivo completo
    al navegador). El buscador de compartidos re-consulta
    `list_shared_files` en cada filtrado (la visibilidad por rol se
    aplica en el servicio) y deja en `shared-files-store` la lista YA
    filtrada; el de la Bóveda combina `listar_boveda(tipo)` con
    `_filtrar_items(texto)`. Los botones de filtro se remontan al
    re-renderizar su contenedor (`shared-filtros`/`boveda-filtros`):
    el guard anti-fantasma (`n_clicks=0` -> PreventUpdate) es
    obligatorio, y el buscador vive FUERA del contenedor re-escrito
    para no perder texto ni foco.
- **`process_excel` y `aplicar_rango` devuelven un tuple posicional**
  (`UploadState.as_outputs`, 26 `Output` del decorador desde el
  2026-11-07 — el antiguo Output 20 `report-add-section.style` se
  retiró con "Agregar al reporte"; los tests usan índices fijos:
  0 = file-status, 6 = excel-data, 7 = analysis, 4 = column_options,
  8-13 = estilos de sección, 14 = nombre del archivo). Cualquier
  `Output` nuevo se AGREGA AL FINAL (y su campo al final de
  `UploadState`), nunca en medio; si no, los tests asignan valores al
  componente equivocado sin avisar. Índices: 15-19 = reinicio de la
  gráfica (15 current-figure-store, 16 chart-output.figure,
  17 chart-output.style, 18 chart-placeholder.style,
  19 chart-params-store), 20 = interval-section.style,
  21 = rango-filas-store, 22 = excel-full-store,
  23 = clear-file-button.style (2026-11-07),
  24 = chart-message.children (aviso de regenerar la gráfica tras
  aplicar un intervalo; 2026-11-07) y 25 = boveda-duplicado-section
  .children (aviso de duplicado de la Bóveda; 2026-11-07).
  `aplicar_rango_callback` tiene guard anti-disparo-fantasma (`if not
  _aplicar and not _reset: raise PreventUpdate`), sus rechazos son NO
  destructivos (`_solo_mensaje`, 25 no_update tras el mensaje) y su
  posición 25 es SIEMPRE no_update (el intervalo no toca la barra de
  duplicado). `clear_file` (28 Outputs) también limpia la barra.
  GENERATE_CHART (2026-11-09): el filename conserva su posición con
  default; los 4 States de filtro (filtro-col, filtro-val y
  filtro-fechas start/end) y el de `rango-filas-store` (2026-12-01)
  van AL FINAL con default None — las llamadas posicionales de tests
  viejos siguen válidas. El intervalo vigente se copia a
  `params["rango"]` para que la Bóveda lo guarde en el payload y el
  reporte lo use en "Alcance: …".
- **`allow_duplicate=True` exige `prevent_initial_call=True`** (lo valida
  `dash/_validate.py` al registrar el callback). `process_excel`,
  `aplicar_rango`, `generate_chart`, `navigate`, `seleccionar_hoja`,
  `abrir_archivo_compartido`, `abrir_boveda_item`, los callbacks de la
  Bóveda, los del reporte (`gestionar_reporte` con `report-message`
  y las ranuras; `descargar_reporte_callback` con `download-pdf.data`)
  y los de las pestañas del analizador (2026-12-07:
  `actualizar_controles_resumen`, `generar_resumen` y
  `guardar_resumen_boveda` sobre `resumen-tabla.children`,
  `resumen-grafica.figure/style`, `resumen-guardar.style` y
  `resumen-figura-store.data`; `grafica_sugerida` sobre
  `chart-output`/`chart-message`/stores) comparten salidas (los 7
  stores del analizador, `chart-output.figure/style`,
  `chart-placeholder.style`, `app-container`, `interval-section.style`)
  y por eso lo declaran.
  Los Outputs PATTERNED también lo admiten:
  `Output({"type":"report-slot","index":ALL}, "value",
  allow_duplicate=True)` es válido. No quitar
  `prevent_initial_call` sin quitar también el `allow_duplicate` (o al
  revés): la app no arranca.
- **Un Output de PATRÓN (`index=ALL`) debe devolver SIEMPRE lista o
  tuple**, con una entrada por componente renderizado, aunque sea
  `[no_update] * N`. Un `no_update` suelto hace que Dash responda 500
  y TODA la respuesta se pierde (bug 2026-12-05 en `gestionar_reporte`:
  asignar ranura, "⚡ Autocompletar", "↺ automático", IA y los textos
  "no respondían" y las miniaturas seguían en "Sin gráfica"). La suite
  no lo detectaba porque invoca los callbacks DIRECTOS, sin la
  validación de `_prepare_response`. Lo blinda
  `tests/test_report_ui.py::test_las_salidas_de_patron_son_listas_en_todas_las_acciones`
  (posiciones 6, 8, 9, 11, 14, 20 y 21 del callback). Si agregas un
  Output de patrón nuevo, súmalo a esa tupla.
- **Repintado en caliente de las ranuras (2026-11-06):** la miniatura
  y el aviso de cada ranura son IDS DE PATRÓN (`report-slot-mini` /
  `report-slot-aviso`, salidas `children` con `allow_duplicate`):
  `gestionar_reporte` devuelve 10 salidas (las 8 del contrato +
  minis + avisos). El render estático (`construir_ranuras`) y el
  caliente comparten el helper
  `components/report.miniatura_y_aviso()`: al ASIGNAR una gráfica la
  miniatura aparece y el texto "Ranura vacía" desaparece SIN cambiar
  de pestaña (lógica probada en `_repintar_ranuras_out`).
- **El criterio del diálogo nativo NO es `EN_EJECUTABLE`
  (2026-11-06):** `EN_EJECUTABLE` es `sys.frozen` (True solo en el
  exe). `services/descargas_nativas.entregar_descarga` INTENTA el
  diálogo SIEMPRE que exista una ventana pywebview (exe Y modo
  escritorio dev con desktop.py); sin ventana (web/pytest)
  `_dialogo_nativo` devuelve (None, motivo) al instante y el fallback
  de siempre actúa. La suite no toca nada nativo.
- **Kaleido se usa con servidor singleton caliente**
  (`kaleido.start_sync_server`), no con `figura.to_image()`: este último
  arranca un navegador por llamada (12-20 s cada una). Con el servidor
  arriba, Plotly IGNORA width/height/scale, así que
  `services/chart_image.py` llama a `kaleido.calc_fig_sync(fig_dict,
  opts=...)`. Medido: ~7-10 s en frío, ~0.35 s en caliente. `precalentar()`
  corre en un hilo daemon y es no-op bajo pytest (`PYTEST_CURRENT_TEST`)
  para que la suite no abra navegadores.
- **La suite NO debe llamar a kaleido ni a la red**: los tests del
  reporte monkeypatchean `callbacks.report.renderizar_png` y construyen
  PNGs con la stdlib (zlib), igual que `tests/test_report_pdf.py` y
  `tests/test_boveda.py` (helpers `png_solido`).
- **Los hooks de la Bóveda fuera de la vista están "gated" bajo pytest**:
  el Auto-save en `process_excel` y la copia del PDF en
  `guardar_pdf_en_boveda` son no-op si `PYTEST_CURRENT_TEST` existe
  (la suite no hace red). Si agregas otro hook de red fuera de un
  callback de vista, dale el MISMO gating. El resto del servicio Bóveda
  NO está gated: los tests lo cubren con clientes fake (FakesQuery),
  como tests/test_shared_files.py.
- **La descarga nativa depende de `EN_EJECUTABLE` (config.py)**: bajo
  pytest/web es False y `entregar_descarga` cae al `web_output`
  (dict filename/content) o a `dcc.send_bytes` — por eso los tests del
  reporte siguen viendo un dict (`"base64": True`, filename
  `reporte_*.pdf`). En el exe hay que conservar la ventana pywebview
  (webview.windows[0]); sin ventana,
  el fallback del navegador se usa con un log informativo.
- RETIRO COMPLETADO (2026-11-09): la instrumentación temporal de
  diagnóstico (`assets/diagnostics.js`, ruta `/_log-js-error`, hook
  "DASH UPDATE" en app_instance.py y los logs temporales de
  process_excel/aplicar_rango/boveda) se RETIRÓ completa tras cerrar
  el bug del "carga y se desaparece" y los diagnósticos del intervalo.
  Si algún día hace falta ver el lado cliente de nuevo (WebView2 no
  muestra consola), re-crear el capturador desde esta nota del
  historial de git, no mantenerlo a ciegas.
- **Este equipo tiene Smart App Control (SAC) en "On"**: Windows 11
  bloquea la ejecución de `.exe` sin firma (CodeIntegrity 3077/3033,
  "no cumple el nivel de firma Enterprise"). La compilación del exe
  FUNCIONA y la app está lista, pero `dist\CAyLIAnalyzer\CAyLIAnalyzer.exe`
  no se puede lanzar en esta máquina hasta que se firme con un
  certificado o se desactive SAC (ajustes de seguridad; es una vía de
  UN solo sentido, no se puede reactivar sin reinstalar Windows). Por
  eso la vía soportada es el acceso directo del Escritorio con
  `pythonw.exe` (firmado por la fundación Python) — y por eso la
  prueba de humo debe ejecutarse con SAC desactivado o en una máquina
  que permita exes sin firma. Los tres primeros builds corrieron
  porque SAC estaba aún en evaluación.
- **dash_iconify lee su `package-info.json` AL IMPORTAR**: sin
  `collect_data_files("dash_iconify")` en el spec el exe muere en el
  arranque con `FileNotFoundError` (aprendido en la primera prueba de
  humo; el fallo quedó en app.log gracias al capturador de excepciones
  de `desktop.py` — no lo quites: sin consola, es la ÚNICA salida de
  errores del arranque del exe).
- **Bajo `pythonw.exe` `sys.stderr` es `None`**: `config.py` solo crea
  el StreamHandler si hay consola real (en el exe windowed los logs van
  a `%LOCALAPPDATA%\CAyLIAnalyzer\app.log`). Un StreamHandler con
  stream None lanza errores silenciosos en cada mensaje de log.
- `analyzer_layout()` (components/analyzer.py) reutiliza la clase CSS
  `.app-container` — la misma del contenedor raíz de app.py, con
  `min-height: 100vh`. Dentro del shell eso dejaba una barra de
  desplazamiento permanente (100vh + encabezado de la vista); el
  override `.shell-content .app-container { min-height: 0 }` en
  assets/style.css lo neutraliza. NO quitar ese override, y no usar
  `.app-container` en layouts que vayan a anidarse en el shell.
- **El reporte PDF NO usa archivos TTF ni librerías de fuentes**: solo
  Helvetica/WinAnsi de ReportLab. Si algún día se agrega una fuente
  nueva, hay que empaquetarla (el `.exe` de PyInstaller no la tendría) y
  actualizar `services/report_pdf.py` + `scripts/spike_frozen.py`.
- No hacer commits ni push sin permiso explícito del usuario.
