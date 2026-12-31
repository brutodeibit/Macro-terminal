# Macro Monitor

Interfaz oficial: [Macro Monitor](https://brutodeibit.github.io/Macro-terminal/).
La portada `index.html` reúne la versión Claude V7 y la navegación V2.
Los módulos incluyen Panel de mercado (con bonos y crédito), Sentimiento,
Posicionamiento, Opciones y Dark Pools. Todas las economías siguen accesibles
desde la navegación lateral o el selector móvil.

La interfaz carga `macro-feed-v7.json` mediante el conector existente y su
workflow `update-preview.yml`. Cada serie conserva su fecha, fuente y estado.
Los cinco temas y los modos Esencial, Avanzado y Ultra cambian la presentación.
Los antiguos enlaces de revisión redirigen a la portada.

## Qué incluye
- Monitor macro global con tipos, reuniones, curva y datos.
- Historial de 3 reuniones y detalle ampliable de puntos clave.
- Motor de sesgo macro separado por inflación, empleo, crecimiento, banco central y mercado.
- **Econic personalizado integrado en el RESUMEN GLOBAL:** Risk-On/Risk-Off con SP500, Nasdaq, VIX, VVIX, SKEW, crédito HY (opcional FRED), DXY, AUD/JPY, oro, cobre, Brent/WTI, TLT/SPY y BTC/ETH.
- `macro-feed.json` separado del HTML.
- `update_feed.py` para actualizar automáticamente.
- Feed oficial V7 cada dos horas y feed base cada seis horas, con caché por fuente.

## Integridad de expectativas y bancos centrales

- El panel no muestra porcentajes de la próxima reunión si faltan `expectationsUpdated`, `expectationsSource` y `expectationsUrl`. No sustituye ese hueco por probabilidades antiguas ni por estimaciones.
- `update_feed.py` elimina cualquier snapshot de expectativas que no tenga esos tres campos y no lo incorpora al sesgo FX.
- El calendario de decisiones y ruedas de prensa se incorpora desde las páginas oficiales de los bancos centrales. Cada evento conserva un enlace a su fuente; el calendario se actualiza sin requerir una clave de Trading Economics.
- El historial de comunicados usa una lista de hasta tres entradas. Un futuro conector de comunicado sólo debe insertar documentos oficiales con fecha, URL y título; nunca debe borrar un comunicado anterior por un fallo de fuente.

## GitHub
Sube el contenido de esta carpeta a la raíz del repositorio que usas para GitHub Pages. El workflow base se programa cada seis horas (`45 */6 * * *`) y V7 cada dos horas (`17 */2 * * *`, UTC). GitHub puede retrasar ejecuciones. Cada recolector usa su propia caché; una descarga no convierte una observación antigua en actual.

Para consensos/forecasts de Trading Economics, añade `TE_API_KEY` como GitHub Secret. Para HY Spread histórico desde FRED, añade `FRED_API_KEY`.

## Importante
El score Risk-On/Risk-Off es descriptivo y transparente; no constituye una señal automática de entrada. Se muestra también qué elementos confirman y cuáles generan tensión.


## Monitor Estadístico por Activo
- `statistical-monitor.html` separado del Monitor Macro para no cargar el HTML principal.
- `update_stats.py` calcula estadísticas descriptivas con hasta 5 años diarios cuando Yahoo Finance entrega la serie.
- Incluye pullbacks en tendencia, impulsos, días explosivos, drawdown y estacionalidad por día del mes.
- Incluye una primera capa de ventanas de liquidez intradía en hora de Nueva York. La muestra intradía pública se etiqueta como parcial y **no se presenta todavía como el backtest de 1–3 años**.
- `stats-feed.json` conserva el último snapshot válido.

## Actualización manual de las fuentes

El botón «Actualizar fuentes» de la copia de trabajo consulta los recolectores
desde un servicio local, sin abrir GitHub. En Windows, abrir
`Iniciar actualización de fuentes.cmd` y usar `http://127.0.0.1:8766/`.
La primera ejecución prepara las dependencias de Python. Mantener su ventana
abierta; los resultados quedan en el ordenador y no publican Pages.
El selector local permite consultar todos los grupos o recalcular sin red. Hay un cooldown de 15 minutos por fuente, incluso cuando se solapan grupos. En Pages, «Consultar fuentes ahora» abre el workflow autenticado con selección de grupo; «Cargar última publicación» solo descarga el snapshot. No hay intermediario remoto desplegado.
Estado, pruebas y limitaciones: [diagnóstico del 22/11](docs/REFRESCO_Y_COBERTURA_20261122.md).

### Cobertura de opciones

La [matriz de cobertura](docs/COBERTURA_OPCIONES_20261213.md) documenta el
resultado por fuente, los contratos de Eurex, el modelo de futuros y
el formato del fichero de importación privada. Para reproducir el
detalle por vencimiento, ejecuta `python scripts/options_coverage.py SNAPSHOT --detail`.

### Tradytics privado

El [servidor local](scripts/source_refresh_server.py) recoge la sesión estadounidense
con la clave de cuenta disponible en la variable de proceso `TRADYTICS_API_KEY`.
Revisa el calendario de Nueva York cada 30 minutos mientras el servicio está activo.
A partir de las 19:00 de Nueva York solicita ese cierre. La respuesta de SPY debe
confirmar la sesión antes de solicitar el resto. Los fines de semana conserva la
última sesión válida. El trabajo local queda acotado a 45 intentos
diarios UTC con un intervalo mínimo de 16 segundos. El límite de
Tradytics se comparte con otros clientes de esa misma cuenta.

Opciones muestra la exposición de Tradytics y permite abrir su cadena al cierre en los gráficos. La capa del SDK requiere el paquete opcional `tradytics` en el Python del servidor local.
Dark Pools muestra concentraciones de 1, 5 y 21 sesiones según el ETF, además de agregados diarios en SPY, QQQ y GLD.
El perfil 0DTE de SPX queda fechado como histórico. La clave permanece en el
servidor y la caché SQLite en el directorio de datos del usuario, fuera del
repositorio. El proceso de GitHub Pages continúa con sus fuentes públicas.
La licencia Free es para uso personal. La ruta de prints individuales de la
guía anterior no aparece en OpenAPI y requiere validación autenticada aparte.
[OpenAPI](https://tradytics.com/api/public/v1/openapi.json) · [Cuotas y licencia](https://tradytics.com/docs/pricing)

### Automatización local de opciones

La tarea de Windows `MacroMonitor-Local-Auto` arranca el servicio al iniciar
sesión y comprueba su ejecución cada 15 minutos. El servicio requiere
`--automatic` para consultar las fuentes públicas vencidas cada hora de lunes
a viernes. Las fuentes públicas de opciones se consultan en la carga diaria.
Las políticas individuales de caché evitan repetir descargas.
La cuenta de Tradytics conserva un máximo de 45 intentos diarios UTC.
El mapa diario de todos los símbolos estadounidenses configurados se prepara
a partir de las 00:01 de Europe/Madrid, de lunes a viernes. El lunes
recoge el cierre del viernes y el viernes por la mañana el cierre del jueves.
El viernes hay una captura adicional tras el cierre, desde las 17:30 de
Nueva York para fuentes públicas y las 19:00 para Tradytics. Si el servicio
arranca durante el fin de semana, recupera la captura pendiente del viernes.
Incluye exposición para índices/ETF/acciones, cadenas prioritarias y el 0DTE
del día cerrado. Eurex y Deribit conservan sus recolectores. No hay un lote
intradía adicional automático: el usuario puede consultar Tradytics durante
la sesión y el botón manual sigue respetando la cuota compartida.

La tarea necesita Windows encendido, conexión e inicio de sesión del usuario
que cifró la clave. Tras suspensión se recupera con StartWhenAvailable.
La comprobación de Codex está programada a las 00:01 de Madrid, de lunes
a viernes, para verificar el mapa que se usa al empezar el día.
La caché y las claves de Tradytics quedan fuera del repositorio.

La ruta actual de contratos omite precio y bid/ask. El panel puede calcular
un escenario europeo equivalente utilizando su IV y un cierre de referencia
fechado en la misma sesión, conservando el origen y los supuestos. Una muestra
paginada conserva sus strikes e IV, mientras el agregado queda sin calcular.
El 0DTE de SPX es un modelo del proveedor; el de SPY y QQQ representa exposición
sobre flujo direccional de opciones, con metodología identificada.
