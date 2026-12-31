# Cobertura de derivados en el Macro Monitor

El panel utiliza la clase contractual, vencimiento, ámbito, fuente, fecha y unidad de cada lectura. La vista Datos y calidad presenta las alternativas por separado y permite abrir su perfil. Las filas de la matriz pueden mostrar un dato histórico, un cálculo parcial, un modelo sin cruce o un dato del proveedor. Una fecha de consulta puede ser posterior a la observación.

## Opciones

- GEX neto y Gamma Flip se validan por separado. El cruce recalcula gamma sobre una parrilla de precios con el OI fijo, con un mínimo del 90 % del OI utilizable. Un GEX parcial conserva el denominador de OI informado. Ni el signo supuesto de calls/puts ni la banda estimada describen posiciones observadas de dealers.
- Para IV se conserva el origen de la cadena. Yahoo puede recuperar IV con el punto medio bid/ask y Eurex puede usar liquidaciones con contratos emparejados. La interpolación local de varianza entre strikes válidos solamente estima la IV ATM de una clase y vencimiento. No se usa para completar las griegas del resto de la cadena.
- El rango previo conserva su precio y fecha. Cuando hay una vela posterior reciente del mismo instrumento, Volatilidad compara el rango recalculado con ese precio y conserva la fecha de la IV. El straddle bilateral se muestra separado.
- Las fuentes de Tradytics incluyen el perfil hipotético agregado, histórico y cambios. Un agregado de vencimientos no sustituye un perfil contractual; se conserva aparte el 0DTE y no se reutiliza el expirado como dato nuevo.
- La capa Black-76 de futuros mantiene el forward, el multiplicador y el ámbito de los archivos autorizados. Ver [CME y mapa diario](CME_Y_MAPA_DIARIO.md) para acceso y límites.

## Dark Pools

Tradytics ofrece bloques por intervalo, concentración por precio y totales. El gráfico de operaciones individuales conserva su fuente y el alcance de cada muestra. El cálculo pondera por tamaño solo cuando consta el número de acciones. Los niveles de opciones se combinan en la escala del mismo instrumento y muestran su fecha. Las observaciones FINRA ATS y OTC permanecen agregadas y separadas.

En la comprobación del 14/12/2026, las rutas de [perfil de gamma](https://tradytics.com/docs/options-positioning/options-exposure-profile), [histórico](https://tradytics.com/docs/options-positioning/options-exposure-history), [cambios](https://tradytics.com/docs/options-positioning/options-exposure-changes) y [flujo de bloques](https://tradytics.com/docs/darkpool/darkpool-flow) respondieron con capturas de sesión o series verificables. La ruta de prints individuales de Tradytics devolvió HTTP 410 y la exposición de DJX devolvió HTTP 404. Esto describe las rutas probadas con la cuenta local.

## Regenerar las matrices

    python scripts/options_coverage.py macro-feed-v7.json --detail --output matriz.md
    python scripts/options_coverage.py macro-feed-v7.json --detail --local-private --output matriz-privada.md

La opción privada agrega la caché local y los futuros autorizados importados, si existen. Guardar esa salida fuera de publicación y de los cambios preparados para Git. Para comparar cortes, ejecutar el mismo comando contra el respaldo y la última versión del feed.

## Acceso y actualización

El botón local respeta el intervalo mínimo entre consultas por fuente. Cuando se elige Todo, fuerza la consulta de las fuentes elegibles, conserva la última observación válida y actualiza la copia local. Las cargas automáticas de mercado mantienen sus cachés; el mapa diario, el cierre del viernes y los reintentos de Tradytics conservan su propio calendario y presupuesto.

### Captura intradía

El servicio local consulta 0DTE de SPX, SPY y QQQ en apertura, mediodía y tramo final de Nueva York, respetando sesiones abreviadas. Reserva hasta nueve de las 45 peticiones locales por día UTC y recupera las consultas de cierre pendientes cuando termina la sesión. Conserva una captura por ventana y marca el histórico cuando no existe una lectura de hoy. También rota SPY, QQQ y GLD como referencia diaria de cambios de gamma dentro del mismo presupuesto. SPX por strike usa el modelo del proveedor; SPY y QQQ agregan flujo direccional en opciones de ese día. [Definición de Tradytics](https://tradytics.com/docs/options-positioning/options-exposure-0dte).

### Liquidaciones y permisos

Datos y calidad muestra la liquidación oficial de calls y puts por strike para las series estándar de Eurex, incluidas las opciones americanas EXS1, EUN2, EXSA y las opciones de futuros de renta fija cuando su fichero diario está disponible. Con precios de liquidación solos no se obtiene una IV americana defendible sin entradas adicionales del contrato.

Para DJX y DJXW, Cboe ofrece un [CSV de marcas oficiales](https://www.cboe.com/markets/us/options/market-statistics/product-data/proprietary-index-marking-prices) al que enlaza el panel. Las [condiciones de Cboe](https://www.cboe.com/terms) limitan su reutilización. La tabla de cotizaciones retrasadas también prohíbe la extracción automática. Las marcas son una referencia distinta de una cadena autorizada con OI.
