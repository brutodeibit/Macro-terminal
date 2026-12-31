# Opciones · cobertura comprobada el 13 de diciembre de 2026

Trabajo sobre la vista principal del checkout activo. Respaldo local
`backup/pre-options-coverage-20261213` en `f813452`. Los datos de prueba se
guardaron fuera del repositorio. La fecha de consulta en domingo se distingue
de la última sesión bursátil y de la fecha de cálculo del OI.

## Lectura y operación

- Massive y Yahoo son cadenas separadas. Un fallo de cobertura, una página
  parcial, una ausencia de horizontes o una métrica sin datos permiten consultar
  Yahoo. El selector conserva el universo, la fecha, los strikes y el modelo
  de cada proveedor. Los complementos de la misma clase y vencimiento conservan
  la fecha y la fuente de origen.
- La capa agregada SPX de SquawkFlow es un modelo externo. En la sesión
  del 11/12 devolvió exposición y Gamma Flip; su universo no se pudo desglosar.
  La cadena SPXW de Yahoo sí aporta strikes y OI por vencimiento. No se asigna
  el agregado de SquawkFlow a SPXW ni al 0DTE. [API de SquawkFlow](https://squawkflow.com/docs/endpoints)
- Los gráficos de SPY, QQQ, NDX, DIA y DJX muestran los campos que devuelve
  Yahoo. En varios vencimientos prioritarios del 14 y 18/12, se recibió OI
  y volumen, pero faltó IV o gamma para suficiente OI. Se mantienen los
  strikes y la parte de exposición que sí se puede calcular. La ausencia de
  un cruce en el rango del modelo tiene un estado distinto de la falta de datos.
  La última consulta confirmó GEX y Flip en NDXP del 18/12, QQQ del 21/12
  y 15/01, y GLD del 15/01. En SPY y DIA sigue faltando cobertura para agregarlos.
- DAX, EURO STOXX 50 y STOXX Europe 600 ofrecen observaciones de Eurex
  del 11/12 y modelos de IV, GEX y Flip para vencimientos cuya paridad y
  cobertura pasan la validación. EXS1 replica DAX, EUN2 replica EURO STOXX 50
  y EXSA replica STOXX Europe 600. En esos ETF americanos se comprobaron
  OI, volumen y liquidaciones en la fuente. En la muestra faltaba además
  el cierre del ETF en la respuesta de Eurex. EWG sigue identificado como
  MSCI Germany y FEZ como ETF estadounidense del EURO STOXX 50.
  [Contratos de ETF en Eurex](https://www.eurex.com/ex-en/markets/etf-etc/eqt-idx-etfs)
- BTC y ETH se verificaron con cadenas inversas de Deribit. El modelo usa
  el forward de cada vencimiento, IV de marca y el factor derivado
  del cociente índice/forward. El GEX en USD y los cruces son estimaciones
  con OI fijo, calls positivas y puts negativas. El volumen es de 24 horas.
  [Metodología de Deribit](https://support.deribit.com/hc/en-us/articles/31424939096093-Inverse-Options)
- Expected Move por IV y equilibrio del straddle son lecturas distintas.
  El straddle requiere call y put del mismo strike próximo al precio, con
  bid/ask válidos. El modelo de IV identifica el vencimiento, la fecha,
  el precio base y las interpolaciones o aproximaciones por plazo.

## Proveedores y futuros

| Instrumento | Mercado y contrato comprobado | Cobertura y límite |
| --- | --- | --- |
| ES y MES | CME, opciones E-mini y Micro E-mini S&P 500; 50 y 5 USD/punto | El boletín lista series y liquidaciones. Cadena automatizada autorizada pendiente. |
| NQ y MNQ | CME, opciones E-mini y Micro E-mini Nasdaq-100; 20 y 2 USD/punto | Contratos semanales y regulares con reglas distintas. Cadena autorizada pendiente. |
| YM | CBOT, OYM y clases semanales; 5 USD/punto | Contrato confirmado. Cadena autorizada pendiente. DJX/DIA son universos separados. |
| MYM y M2K | CBOT/CME, futuros Micro Dow y Micro Russell | Futuro confirmado; no se verificó una cadena de opciones para esas dos raíces en el catálogo contrastado. |
| RTY | CME, E-mini Russell 2000, clases semanales y fin de mes; 50 USD/punto | Contratos confirmados. Cadena autorizada pendiente. |
| FDAX y FDXM | Eurex, DAX y Mini-DAX futuros | Se verificó ODAX/ODAP, opciones liquidadas sobre el índice DAX. No se acreditó una cadena sobre esos futuros exactos. |
| FESX y FXXP | Eurex, futuros EURO STOXX 50 y STOXX Europe 600 | OESX/OEXP y OXXP se identifican como opciones sobre los respectivos índices. No se asignan las cadenas a los futuros. |
| GC y MGC | COMEX, OG/OMG y variantes; 100 y 10 onzas | Contratos confirmados. Hace falta la serie autorizada y revisar el futuro entregable de cada clase. |
| SI | COMEX, SO y variantes; 5.000 onzas | Contrato confirmado. Cadena autorizada pendiente. |
| CL | NYMEX, LO y variantes; 1.000 barriles | Contrato confirmado. Cadena autorizada pendiente. |
| Brent B | ICE Futures Europe, opciones sobre Brent; 1.000 barriles | Se verificó la serie americana. Un calendario público no aporta una cadena autorizada. |
| BTC y MBT | CME, opciones Bitcoin y Micro Bitcoin, mensual micro WM; 5 y 0,1 BTC | Contratos confirmados. La referencia de precio existente y las cadenas Deribit tienen ámbitos distintos. |
| ETH y MET | CME, opciones Ether y Micro Ether, mensual micro VM; 50 y 0,1 ETH | Contratos confirmados. Cadena CME autorizada pendiente. |
| ZT, ZF, ZN, TN, ZB, UB | CBOT, futuros de Treasury de 2/5/10 años, ultra 10, largo y ultralargo | Se normalizan puntos decimales (2.000 USD/punto en ZT; 1.000 en los demás). Sin cadena autorizada. |
| FGBS, FGBM, FGBL, FGBX | Eurex, OGBS/OGBM/OGBL/OGBX; 1.000 EUR por punto del futuro | OI, volumen y liquidaciones reales del 11/12 por strike. Ejercicio americano y prima futures-style. El payload no acredita el futuro entregable y el precio para valorar cada serie. |

Referencias de contratos y acceso [boletín CME](https://www.cmegroup.com/market-data/daily-bulletin.html),
[especificaciones CME de índices](https://www.cmegroup.com/education/brochures-and-handbooks/cme-equity-index-options-on-futures-bloomberg-cheat-sheet.html),
[productos de opciones CME](https://www.cmegroup.com/markets/options),
[Micro Gold](https://www.cmegroup.com/markets/metals/precious/e-micro-gold/overview),
[Micro BTC y ETH](https://www.cmegroup.com/content/dam/cmegroup/markets/cryptocurrencies/files/micro-bitcoin-and-ether-options-fact-card.pdf),
[ICE Brent](https://www.ice.com/products/218/Brent-Crude-American-style-Options/expiry) y
[opciones Eurex sobre soberanos](https://www.eurex.com/ex-en/markets/int/long-term-interest-rates/fix-opt/government-bonds/Options-on-Euro-Bund-Futures-137308).

- **CME/CBOT/COMEX/NYMEX.** Se contrastó el boletín oficial y sus campos, incluidos
  los de la sección de metales. Los términos del mercado limitan el uso
  programático y derivado del dato del sitio. El enlace de consulta queda
  separado del adaptador privado para ficheros de un proveedor que permita
  ese uso. [Condiciones CME](https://www.cmegroup.com/trading/market-data-explanation-disclaimer.html)
- **Tradytics.** El SDK 0.7.0 está instalado. Se integró `options.chain()` en el
  trabajo local de opciones y en su caché SQLite, con paginación identificada,
  sin reintentos del SDK y con el límite global existente de 45 consultas al día.
  La tarjeta privada puede enviar esa cadena a los gráficos. La credencial
  no estaba accesible en el entorno de este trabajo; la respuesta autenticada
  y su cobertura efectiva siguen por verificar. La validación del esquema,
  el cálculo y el control de cuota se probaron con datos de prueba.
  [Cadena de Tradytics](https://tradytics.com/docs/options-contracts/options-chain?snapshot=1)
- **Massive.** El endpoint snapshot necesita una habilitación compatible;
  el plan Basic ofrece datos de fin de sesión y no se acreditó acceso a
  esta ruta en el entorno. En caso de 401/403/429 se detiene Massive para
  esa ejecución y se conserva la alternativa. [Planes Massive](https://massive.com/pricing)
- **Tradier y Alpaca.** Tradier documenta sandbox retrasado y exige token;
  no se verificó cadena autenticada en este entorno. Alpaca Basic exige
  credenciales y su feed indicative altera cotizaciones. La modalidad gratuita queda como referencia de investigación, no como
  NBBO ni como sustituto silencioso. [Tradier](https://docs.tradier.com/brokerage-api/market-data)
  · [Alpaca](https://docs.alpaca.markets/us/docs/historical-option-data)
- **Barchart.** Se conserva como referencia contextual de volatilidad.
  No se verificó una cadena gratuita y autorizada para sustituir los
  datos de los mercados citados. El panel público de Cboe se mantiene
  fuera de la recolección automática.

### Importación local de futuros

El archivo `%LOCALAPPDATA%/MacroMonitor/authorized-futures-options.json`
acepta una lista de snapshots normalizados de un origen autorizado. Cada
snapshot indica `exchange`, `futureRoot`, `underlyingContract` (por ejemplo
`ESH27`), `contractCode`, `multiplier`, `currency`, `futurePrice`,
`observedAt` y `expirationAt` con zona, `exerciseStyle`, `source`,
`sourceUrl` HTTPS sin credenciales, y `complete` si acredita el universo.
`rows` incluye `strike`, `type` (C/P), OI, volumen, IV decimal,
liquidación y bid/ask cuando existan. Las claves son `openInterest`,
`volume`, `iv`, `settlementPrice`, `bid` y `ask`. Los valores
desconocidos son nulos.

Para ejercicio europeo, `premiumStyle` distingue `premium_paid`
(`discountFactor` del mismo plazo cuando esté disponible) de
`futures_style` (factor 1). Black-76 solo se aplica a series europeas.
En series americanas se muestran los campos independientes y la IV
del proveedor si existe. El archivo se lee desde el servicio local del
botón **Opciones** y por el bloque **Futuros · cadenas autorizadas locales**.
Un fichero inválido conserva la última importación válida en la sesión
del servidor. Los datos se mantienen fuera del feed compartido.

## Matriz por instrumento


Fecha de corte por fila. P: proveedor, M: modelo propio, R: última lectura conservada, S: modelo sin cruce, I: dato insuficiente o ausente. Por instrumento, cada celda indica si hay alguna lectura en los vencimientos consultados. Usa --detail para ver todos los perfiles.

| Instrumento | Fuente | Observación/captura | GEX neto | Signo | Flip | Call Wall | Put Wall | Max Pain | IV ATM | OI | Vol. | GEX/strike | Venc. | 0DTE | Rango IV | Straddle | Cobertura y motivo |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| SPX | Yahoo Finance public option chain | 2026-12-13 | I | I | I | M | M | M | I | P | P | I | P | I | I | I | 6 perfiles · DELAYED · Yahoo snapshot; OI observation time not supplied |
| SPY | Yahoo Finance public option chain | 2026-12-13 | I | I | I | M | M | M | M | P | P | M | P | I | M | M | 4 perfiles · DELAYED · Yahoo snapshot; OI observation time not supplied |
| NDX | Yahoo Finance public option chain | 2026-12-13 | M | M | M | M | M | M | M | P | P | M | P | I | M | M | 6 perfiles · DELAYED · Yahoo snapshot; OI observation time not supplied |
| QQQ | Yahoo Finance public option chain | 2026-12-13 | M | M | M | M | M | M | M | P | P | M | P | I | M | M | 4 perfiles · DELAYED · Yahoo snapshot; OI observation time not supplied |
| DJX | Yahoo Finance public option chain | 2026-12-13 | I | I | I | M | M | M | I | P | P | I | P | I | I | I | 4 perfiles · DELAYED · Yahoo snapshot; OI observation time not supplied |
| DIA | Yahoo Finance public option chain | 2026-12-13 | I | I | I | M | M | M | M | P | P | M | P | I | M | M | 3 perfiles · DELAYED · Yahoo snapshot; OI observation time not supplied |
| RUT | Yahoo Finance public option chain | 2026-12-13 | I | I | I | M | M | M | I | P | P | I | P | I | I | I | 6 perfiles · DELAYED · Yahoo snapshot; OI observation time not supplied |
| IWM | Yahoo Finance public option chain | 2026-12-13 | M | M | M | M | M | M | M | P | P | M | P | I | M | M | 4 perfiles · DELAYED · Yahoo snapshot; OI observation time not supplied |
| EWG | Yahoo Finance public option chain | 2026-12-13 | I | I | I | M | M | M | M | P | P | M | P | I | M | M | 2 perfiles · DELAYED · Yahoo snapshot; OI observation time not supplied |
| FEZ | Yahoo Finance public option chain | 2026-12-13 | I | I | I | M | M | M | M | P | P | M | P | I | M | M | 3 perfiles · DELAYED · Yahoo snapshot; OI observation time not supplied |
| GLD | Yahoo Finance public option chain | 2026-12-13 | M | M | M | M | M | M | M | P | P | M | P | I | M | M | 4 perfiles · DELAYED · Yahoo snapshot; OI observation time not supplied |
| IAU | Yahoo Finance public option chain | 2026-12-13 | I | I | I | M | M | M | M | P | P | M | P | I | M | M | 3 perfiles · DELAYED · Yahoo snapshot; OI observation time not supplied |
| SLV | Yahoo Finance public option chain | 2026-12-13 | I | I | I | M | M | M | M | P | P | M | P | I | M | M | 4 perfiles · DELAYED · Yahoo snapshot; OI observation time not supplied |
| USO | Yahoo Finance public option chain | 2026-12-13 | M | M | M | M | M | M | M | P | P | M | P | I | M | M | 4 perfiles · DELAYED · Yahoo snapshot; OI observation time not supplied |
| BNO | Yahoo Finance public option chain | 2026-12-13 | I | I | I | M | M | M | M | P | P | M | P | I | M | M | 3 perfiles · DELAYED · Yahoo snapshot; OI observation time not supplied |
| VIX | Yahoo Finance public option chain | 2026-12-13 | I | I | I | M | M | M | I | P | P | I | P | I | I | I | 3 perfiles · DELAYED · Yahoo snapshot; OI observation time not supplied |
| IBIT | Yahoo Finance public option chain | 2026-12-13 | I | I | I | M | M | M | M | P | P | M | P | I | M | M | 4 perfiles · DELAYED · Yahoo snapshot; OI observation time not supplied |
| AAPL | Yahoo Finance public option chain | 2026-12-13 | M | M | M | M | M | M | M | P | P | M | P | I | M | M | 4 perfiles · DELAYED · Yahoo snapshot; OI observation time not supplied |
| NVDA | Yahoo Finance public option chain | 2026-12-13 | M | M | M | M | M | M | M | P | P | M | P | I | M | M | 4 perfiles · DELAYED · Yahoo snapshot; OI observation time not supplied |
| HYG | Yahoo Finance public option chain | 2026-12-13 | M | M | S | M | M | M | M | P | P | M | P | I | M | M | 3 perfiles · DELAYED · Yahoo snapshot; OI observation time not supplied |
| LQD | Yahoo Finance public option chain | 2026-12-13 | I | I | I | M | M | M | M | P | P | M | P | I | M | M | 4 perfiles · DELAYED · Yahoo snapshot; OI observation time not supplied |
| TLT | Yahoo Finance public option chain | 2026-12-13 | I | I | I | M | M | M | M | P | P | M | P | I | M | M | 4 perfiles · DELAYED · Yahoo snapshot; OI observation time not supplied |
| SGOV | Yahoo Finance public option chain | 2026-12-13 | I | I | I | M | M | M | M | P | P | M | P | I | M | I | 2 perfiles · DELAYED · Yahoo snapshot; OI observation time not supplied |
| BTC | Deribit public options | 2026-12-13 | M | M | M | M | M | M | M | P | P | M | P | I | M | M | 7 perfiles · REAL / DELAYED · Deribit public options |
| ETH | Deribit public options | 2026-12-13 | M | M | M | M | M | M | M | P | P | M | P | I | M | M | 7 perfiles · REAL / DELAYED · Deribit public options |
| SXXP | Eurex · OXXP | 2026-12-11 | M | M | M | M | M | M | M | P | P | M | P | I | M | I | 4 perfiles · REAL / DELAYED · official Eurex chains |
| EXS1 | Eurex · EXS1 | 2026-12-11 | I | I | I | M | M | M | I | P | P | I | P | I | I | I | 2 perfiles · REAL / DELAYED · official Eurex chains |
| EUN2 | Eurex · EUN2 | 2026-12-11 | I | I | I | M | M | M | I | P | P | I | P | I | I | I | 2 perfiles · REAL / DELAYED · official Eurex chains |
| EXSA | Eurex · EXSA | 2026-12-11 | I | I | I | M | M | M | I | P | P | I | P | I | I | I | 2 perfiles · REAL / DELAYED · official Eurex chains |
| OGBS | Eurex · OGBS | 2026-12-11 | I | I | I | M | M | M | I | P | P | I | P | I | I | I | 2 perfiles · REAL / DELAYED · official Eurex chains |
| OGBM | Eurex · OGBM | 2026-12-11 | I | I | I | M | M | M | I | P | P | I | P | I | I | I | 2 perfiles · REAL / DELAYED · official Eurex chains |
| OGBL | Eurex · OGBL | 2026-12-11 | I | I | I | M | M | M | I | P | P | I | P | I | I | I | 3 perfiles · REAL / DELAYED · official Eurex chains |
| OGBX | Eurex · OGBX | 2026-12-11 | I | I | I | M | M | M | I | P | P | I | P | I | I | I | 2 perfiles · REAL / DELAYED · official Eurex chains |
| DAX | Eurex · ODAP | 2026-12-11 | M | M | M | M | M | M | M | P | P | M | P | I | M | I | 6 perfiles · REAL / DELAYED · official Eurex chains |
| SX5E | Eurex · OEXP | 2026-12-11 | M | M | M | M | M | M | M | P | P | M | P | I | M | I | 8 perfiles · REAL / DELAYED · official Eurex chains |
