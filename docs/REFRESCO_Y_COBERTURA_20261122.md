# Actualización desde el monitor y cobertura pendiente

## Implementado en la copia de trabajo

- El botón «Actualizar fuentes» abre un panel dentro del monitor; no abre GitHub.
- Tres consultas independientes: opciones, Dark Pools/prints y macro/tipos.
- Servicio local `scripts/source_refresh_server.py`, puerto 8766, iniciado con
  `Iniciar actualización de fuentes.cmd`. Conserva la página utilizable durante
  la consulta. Una consulta simultánea y 15 minutos de espera por grupo.
- Se reutiliza `update_preview.py`: no se crea un motor financiero paralelo.
  Se trabaja sobre una copia temporal y se publica localmente de forma atómica.
  Un fallo completo conserva el feed anterior. Los errores de una fuente no
  equivalen a dato nuevo; se muestra su estado individual.
- El botón «Cargar última publicación» conserva su función independiente.
- La consulta manual no crea commits, no publica Pages y no necesita token GitHub.
- No se modifica la cadencia automática existente: lectura visible cada 30
  minutos; ejecución del feed cada dos horas, con cachés por fuente.

## Errores corregidos

1. El feed V7 no programaba los recolectores existentes FINRA/agregados ni
   SquawkFlow. Se incorporan con sus estados y retrasos, sin cambiar sus fórmulas.
2. La selección de semanas FINRA tenía una expresión regular con escapes dobles.
3. InfoLib insertaba filas sin sincronizar recuentos, nocional ni estado del activo.
   Ahora muestra filas visibles y fecha observada, separadas del total del proveedor.
4. Las griegas completadas por un modelo podían contabilizarse como aportadas por
   Cboe. La cobertura del proveedor se captura antes de completar valores.
5. El respaldo SPX confundía fecha observada con vencimiento. Ahora la cobertura
   de vencimientos queda desconocida y se advierte si el modelo tiene más de
   cuatro días o carece de fecha. No se renueva su observación al descargarlo.
6. El resumen de opiniones del BoJ publicado el 9/11 se clasificaba como una
   reunión nueva. Se conserva como documento de apoyo; la decisión más reciente
   recuperada vuelve al 30/10. BoE conserva su publicación combinada de decisión
   y actas.
7. Se desactiva la extracción automática de la tabla pública de cadenas Cboe:
   su página la prohíbe expresamente. El parser se conserva para archivos
   autorizados/pruebas; las estadísticas agregadas Cboe son otro recurso.

## Comprobación real del 22/11

El feed de partida está generado el 22/11 a las 02:17 UTC. La consulta real de
InfoLib se ejecutó a las 10:17 UTC sobre una copia de prueba, sin publicar datos.
El proveedor devolvió 1.863 filas: 46 corresponden a los activos del monitor
(AAPL 26, NVDA 16, QQQ 2, SLV 2). Fechas más recientes: AAPL 19/11, NVDA 20/11,
QQQ 26/8, SLV 18/9. No hay filas nuevas verificadas para SPY, GLD, USO o BNO en
esa respuesta. La descarga reciente no convierte esas operaciones en recientes.

InfoLib no documenta en esas filas zona horaria, venue ni comprador/vendedor.
Se muestran por fecha y como información del proveedor; no como tape consolidado
independientemente verificado. FINRA ATS/OTC son agregados semanales: no ofrecen
ejecuciones individuales para superponer en velas intradía.

## Opciones: qué sigue faltando

| Activo/capa | Cobertura del feed inspeccionado | Pendiente |
| --- | --- | --- |
| SPY, GLD, USO, BNO | Precio de referencia, sin perfiles de cadena | OI, IV y griegas fechadas por contrato/vencimiento |
| SPX | Modelo SquawkFlow del 30/10, no cadena completa | Actualización verificable, cobertura y metodología del proveedor |
| Eurex | OI/volumen y vencimientos; sin IV/griegas verificadas | Precios/IV necesarios antes de calcular GEX y Gamma Flip |
| BTC/ETH Deribit | Perfiles de opciones e IV; Gamma Flip ausente | Modelo específico de contratos, validado; no trasladar el de acciones sin revisión |

Un Gamma Flip ausente puede significar datos insuficientes o que no existe una
raíz dentro del rango calculado. Son estados distintos. No se rellena con cero,
con el cruce acumulado de barras por strike ni con IV de otro instrumento.

Fuentes candidatas: Eurex oficial para OI/volumen; Deribit público para su mercado;
Yahoo como alternativa de disponibilidad irregular, sin garantía de servicio;
Massive solo con acceso y derechos de datos adecuados. Las cotizaciones retrasadas
de futuros CME no constituyen por sí solas una cadena de opciones con griegas.
La viabilidad contractual y la cobertura deben verificarse antes de añadir otra API.

## Macro por economía: siguiente prioridad recomendada

- Fuera de EE. UU. solo hay 2–3 indicadores por economía en el feed inspeccionado;
  algunas fichas mantienen valores con fechas abreviadas y sin fuente por fila.
  El resumen actualizado de la página no demuestra frescura de esos indicadores.
- Completar primero inflación/subyacente, empleo/salarios y actividad por economía,
  con periodo de referencia, fecha ISO de publicación, revisión, unidad y URL.
- Añadir consenso únicamente cuando la fuente lo aporte. Separar consenso,
  expectativas monetarias implícitas y confirmación del precio.
- GBP/NZD siguen sin curva completa; CHF presenta observaciones del 30/10 en
  algunos vencimientos. No sustituirlos por tipos de bancos centrales o depósitos.
- Revisión de expectativas de tipos y motor semanal comparable entre divisas
  siguen siendo parciales. No presentar confianza como probabilidad calibrada.
- COT conserva prioridad secundaria.

## Bloqueo de la web pública

Pages sirve archivos estáticos. Para consultar proveedores desde cualquier
dispositivo se necesita un servicio alojado, con control de acceso/coste y sin
secretos en el navegador. No se ha creado ni reutilizado el proyecto de Trading
Journal para este fin. La elección entre servicio gratuito separado y servicio
local está pendiente de respuesta. El servicio local funciona con el ordenador
encendido; sus resultados no actualizan la publicación compartida en Pages.

Estimación orientativa: copiar el feed cada 30 minutos pesa solo cuando se
descarga; consultar todas las cadenas cada minuto multiplicaría las peticiones
sin mejorar el OI diario. No se ha medido un coste cloud ni se garantiza coste
cero. No se han medido FPS ni consumo GPU porque este cambio no rediseña gráficos.
La consulta local real de Dark Pools (cuatro recolectores) tardó 36,5 segundos
en esta ejecución; no es una garantía de latencia de otras consultas/proveedores.

## Referencias

- [FINRA OTC Transparency](https://www.finra.org/filing-reporting/otc-transparency)
- [Cboe: tabla y restricción de extracción automática](https://www.cboe.com/data/quotes/spx/options)
- [CME: cotizaciones retrasadas](https://www.cmegroup.com/market-data/browse-data/delayed-quotes.html)
- [InfoLib: respuesta pública consultada](https://infolib.org/market-dashboard/get-darkpools-raw)

## Pruebas

- 50 pruebas Python: correctas, incluidas conservación atómica, errores, consulta
  única, espera mínima, rechazo de orígenes ajenos y BoJ/documentos de apoyo.
- Pruebas existentes de renderizado y contratos de gráficos: correctas.
- Chrome: botón, progreso, una sola petición, carga del resultado, servicio
  desconectado y tamaño móvil: correctos con API simulada.
- Chrome: regresión con el feed real, 11 apartados globales, nueve economías,
  15 combinaciones de tema/modo, gráficos y navegación móvil: correcta.
- Consulta real InfoLib: correcta en copia aislada. No se ha ejecutado una
  actualización completa de todas las fuentes ni verificado un servicio cloud.
- Servicio local: consulta real del grupo Dark Pools terminada el 22/11 a las
  10:21 UTC; cuatro recolectores procesados y publicación local atómica. Esto
  comprueba el recorrido real de la API; no certifica que todas las fuentes
  hayan entregado observaciones nuevas. El feed local resultante se conserva
  para inspección, sin incluirlo en los commits ni publicarlo en Pages.


## Continuación local — 06/12/2026

- Rama `codex/finish-20261201`, base sincronizada `c0b6b01`. Backup anterior en `backups/pre-integral-20261206` (local). Sin push ni merge a main.
- Política compartida `v7_refresh_policy.py`: mercado, bonos, opciones, dark pools, economía, bancos centrales, flujos, todos y recálculo sin red. Cadencia efectiva V7 dos horas; base seis horas. Los intervalos por fuente son mínimos y los intentos reales dependen del scheduler. No prometer 1–5 min ni intradía con fuentes diarias. El servicio local usa cooldown por fuente aunque los grupos se solapen; el snapshot contiene la caché persistente. El cooldown manual es en memoria durante la vida del servicio. `nextCheckAt` es disponibilidad de un nuevo intento, no una cita garantizada.
- Los resultados parciales de ETF, opciones, Eurex y reuniones se distinguen de un fallo total. Los recolectores heredados que no devuelven estado explícito aún pueden producir `unchanged_or_unavailable`; no interpretar `processed` como certificación de nueva observación en cada registro.
- Curvas: conservar tenores fechados que no llegan o cuya fecha retrocede. Combinar históricos solo si la fuente y método coinciden. Los tipos oficiales no sustituyen yields.
- Opciones: criterio de cobertura GEX del 90% del OI recibido, no del mercado completo; cero OI observado no requiere gamma. Inversión de IV del punto medio solo si quote bilateral válido, solución acotada y sensibilidad identificable. Es equivalente Black–Scholes (r=4%, q=0), sin modelar ejercicio anticipado y sin sincronía bid/ask certificada. IV del proveedor y modelada separadas. Se mantienen bloqueos de 0DTE/AM/VIX sin inputs adecuados. Root repricing conserva raíces múltiples, no-cruce y muestra insuficiente. SPXO se distingue como AM según Cboe.
- UI: filtro de plazos, controles de visibilidad de niveles, historial 5/21 capturas de mismo vencimiento/clase/proveedor, no inventar sesiones. Última métrica válida se archiva con precio y fecha originales sin combinarla con el snapshot nuevo.
- FX: hipótesis monetaria/fundamental y confirmación de rendimiento/precio separadas; media por categoría de sorpresas para no premiar cantidad de indicadores, deduplicación por nombre/fecha, cobertura y coherencia heurísticas (no probabilidad). La matriz mantiene pesos relativos anteriores de los tres factores fundamentales; tendencias se muestran como confirmación, no se suman. Se versiona la captura semanal local para no comparar scores de metodologías distintas. No calibrado point-in-time; pesos propuestos por economía/régimen pendientes de estudio fuera de muestra.
- Prints InfoLib: conservar multiplicidad de registros idénticos visibles sin ID y evitar duplicarlos en consultas repetidas. No se certifica que dos filas sin ID sean operaciones distintas; no deducir lado, institución ni ATS. Mantener registros de fuente/fecha y gráficos diarios, no proyectarlos como intradía.

### Prueba de conectividad y permisos

Yahoo: prueba real SPY/QQQ el 06/12/2026 ~04:47 UTC; QQQ enero 15: 93,09% del OI cubierto; GEX modelado y raíz calculables. SPY diciembre 18: 88,81%, QQQ diciembre 18: 88,17%, permanecen sin GEX/Flip. Fallback midpoint recuperó 3 contratos QQQ enero pero no cubrió todos los huecos. No se guardaron los resultados nuevos en el snapshot público.

Tradytics: [opciones](https://tradytics.com/learn/options-chain-api), [prints](https://tradytics.com/learn/dark-pool-data-api), [precios y derechos](https://tradytics.com/docs/pricing), [condiciones](https://tradytics.com/terms-and-conditions). Anuncia 5 llamadas/min, 50/día gratuitas, compartidas con MCP; documentación de endpoints/entitlements tiene versiones contradictorias. No hay clave autorizada disponible en el proceso. Probe local aislado y fixtures, no integrado al feed. Incluso con acceso personal no se admite publicación de datos Tradytics en repositorio público sin autorización de redistribución. No usar pay-per-call. Cboe quote dashboard no se automatiza. Tradier sandbox/Alpaca indicativo/Massive gratis de cierre siguen candidatos condicionados a acceso y licencia; Deribit y Eurex conservan conectores existentes. No se creó cuenta ni se compró. FINRA OTC/ATS semanal agregado no es tape individual.

### Acceso remoto: diseño propuesto, no desplegado

- **Actual**: autenticación de GitHub del usuario + workflow_dispatch con grupo y force_refresh, sin secretos en JS. El botón de Pages lleva a Actions; la recarga posterior descarga el feed público. Los resultados no son inmediatos y pueden hacerse esperar por la cola, los proveedores y Pages.
- **Preferido si se autoriza**: Worker de Cloudflare protegido por Access (usuario permitido explícitamente, validación JWT aud/iss/exp, CSRF y rate-limit persistente). Worker acepta únicamente POST con uno de los grupos, utiliza credencial GitHub de mínimo privilegio (Actions write solo en este repo) en secret de servidor; dispara workflow específico y devuelve ID/estado de solicitud. No abrir rutas proxy arbitrarias. UI consulta progreso autenticado, y después carga snapshot publicado con commit/fecha verificables. No exponer servidor de casa.
- [Workers Free](https://developers.cloudflare.com/workers/platform/limits/): 100.000 requests/día, 10 ms CPU/invocación, 128 MB, 50 subrequests; adecuado para despacho ligero, no recolectores Python de varios minutos. Access gratuito hasta 50 usuarios según documentación Cloudflare, confirmar modalidad y requisitos de dominio/cuenta antes de desplegar. No contratar plan ni activar facturación.
- [Render Free](https://render.com/docs/free): posible Python web service, se suspende tras 15 min sin peticiones, arranque ~1 min, filesystem efímero y restricciones de recursos. No adecuado como persistencia de mercado fiable sin otra capa, ni como scheduler automático. No desplegado.
- Mantener cron GitHub como fuente automática y evitar pings para evitar suspensión de servicios gratuitos. Revisar permisos de redistribución de cada proveedor antes de cualquier publicación (acceso gratuito no equivale a licencia de datos). Los snapshots heredados requieren revisión de derechos, no se aumenta su redistribución aquí.

### Calendarios, UI y archivo COT
- `v7_bank_schedule.py` consulta los calendarios oficiales de ocho bancos; los parsers obtuvieron respuestas reales para Fed (8 decisiones futuras), BCE (17), BoE (9), BoJ (9) y SNB (9) el 06/12/2026. RBA, RBNZ y BoC devolvieron HTTPError en la consulta local; el respaldo de fechas 2027 procede de sus páginas oficiales revisadas y no se presenta como una lectura HTTP nueva. Los horarios no confirmados permanecen como fechas sin hora; BoJ no promete hora fija. Las fechas previstas no se incorporan como decisiones publicadas. Alemania comparte BCE. El caché restaura el calendario aun si otro recolector lo reemplaza; avanza al detectar decisión oficial del día.
- `scripts/cot.py` transforma el archivo auxiliar bruto en un índice `data/cot-feed.json` v2 con fragmentos `data/cot/<informe>/<mes>.json`, conteos y SHA256. El módulo COT de la web sigue leyendo su feed resumido y no requiere cambiar su esquema. Prueba en memoria del archivo real: 17.454 filas, 24 fragmentos, mayor 9.410.193 bytes. No se ha escrito el archivo de datos aún; el próximo workflow profesional autorizado generará el índice y las partes en un commit atómico. Para consumidores externos del antiguo archivo v1, cargar cada `parts[].path` relativo a `data/`; verificar sha256 y concatenar filas del informe. Los informes anteriores se conservan en la rama y el historial Git, y los fragmentos de años previos no se eliminan. Cadencia viernes/sábado UTC.
- Fix de navegación: sentimiento ya no depende de que ETF tenga un hermano de bonos posterior. Bonos usa la misma función de retornos de ETF que régimen, en su propia ruta; no se duplican cálculos. Búsqueda de activos/módulos (Ctrl+K), concentración, filtro de plazos, historial de capturas y selector OI/volumen utilizan las visualizaciones existentes; no confunden volumen ausente con cero.

### Verificación final de la rama (06/12/2026)
- Se reprodujo el fallo Treasury: HTML 200 sin tabla de rendimientos. Sustituido por la [API XML oficial](https://home.treasury.gov/treasury-daily-interest-rate-xml-feed); prueba real en memoria: siete tenores 3M–30Y con observación 03/12, incluyendo 2Y=4,860% y 10Y=5,080%, variaciones 1/5/21 sesiones y YTD. El snapshot original permanece intacto. No equivale a cotización intradía. Canadá 20/30Y conserva dato del 10/11 ante 403; AUS 3M/1Y/20Y/30Y, NZ 3M/20Y/30Y y otros huecos sin serie compatible siguen sin inventar. GBP 1–30Y y NZ 1–10Y están en el snapshot real del 03/12.
- Actualización selectiva real de bancos centrales en copia descartable: siete calendarios recuperados, NZ con respaldo oficial revisado, ocho economías con tres decisiones. Se verificaron rechazo de una consulta repetida durante cooldown y recálculo sin red. Aún no se garantiza automatización de todos los resúmenes de documentos, consensos, ni frecuencias intradía.
- Dark pools: ventanas de 1/5/21 sesiones de velas observadas, agrupación por fuente y banda de precio, importe, número de filas y fechas; overlay opcional. En diario se distingue el porcentaje off-exchange (posiblemente ausente) del volumen semanal FINRA; no se transforma un agregado semanal en porcentaje diario. El snapshot disponible contiene AAPL/NVDA recientes y otros símbolos sin prints recientes.
- Pruebas: 104 unitarias Python, validadores estructurales de dashboard y snapshot, JS de opciones/gráficos/runtime/precisión; Edge con snapshot real: 11 secciones, nueve economías y 15 combinaciones tema/modo, navegación móvil, búsqueda y concentración. Prueba específica Europa: GEX OESX real, escala EUR, term structure por contrato, Eurostat, tabla de prints sin hora conservada en intradía y ausencia de porcentaje off-exchange; correcta tras corregir la ambigüedad FINRA. Interfaz de actualización verificada con respuestas simuladas, además de ejecución real del grupo central en copia aislada. No se ejecutaron todos los recolectores juntos ni se publicó el workflow modificado.

## Cierre local de opciones — 13/12/2026

- Se integró la referencia adjunta en `expected_move.py`, sin un segundo motor. Los rangos 1σ/2σ/3σ usan la IV ATM del mismo instrumento. En 1/5/21 sesiones base 252 (acciones e índices) o 1/7/30 días base 365 (Deribit), se interpola varianza total solo entre vencimientos compatibles de la misma captura. Fuera de ese intervalo se muestra la IV del vencimiento seleccionado como aproximación. Al vencimiento se emplea ACT/365. La valoración y su referencia se conservan en el snapshot, sin avanzar su fecha al recalcular. Los datos no sincronizados al inicio de sesión siguen siendo estimaciones de captura. El straddle se muestra por separado con sus dos bid/ask del mismo strike, cuando existen.
- El régimen usa el signo de GEX neto del modelo en el spot. El perfil de escenarios reutiliza la función de repricing del solver. Se respetan las exclusiones VIX, 0DTE no verificado, clases AM y cobertura de OI insuficiente; Eurex mantiene el modelo Black-76 con carry inferido de paridad, separado del spot Black–Scholes de Yahoo y del perfil cripto. Los modelos propios y el modelo firmado por flujo de Tradytics se muestran por separado.
- El botón local ejecuta el grupo real. Todos aplica la caché por fuente y la consulta selectiva conserva el cooldown de 15 minutos. Opciones / Dark Pools / Todos incluyen el recolector privado cuando existe una clave. Recalcular no realiza consultas. El proceso privado añade GEX por vencimiento para SPX/SPY/QQQ/GLD, DEX de SPY en acciones, ventana de 1 sesión y agregados diarios para SPY/QQQ/GLD. La superposición de zonas agregadas es opcional; una zona no certifica ejecuciones individuales. Límite 45 intentos por día UTC, uno cada 16 s, deduplicación entre programador y botón. El entorno de esta ejecución no tiene clave.
- Comprobación real mediante POST al servidor local en una copia temporal: HTTP 202 y finalización con SQUAWK procesado, OPTIONS y EUREX parciales, Tradytics sin configurar. Rangos a vencimiento (1σ): SPY 14/12 ±9,21; QQQ 14/12 ±11,40; GLD 15/01 ±28,60; DAX 18/12 ±591,85; SX5E 18/12 ±148,93; BTC 14/12 ±1.275,93; ETH 14/12 ±38,93. Se mantuvieron las fechas de captura y de liquidación correspondientes. Sin push.
- `python option_range_backtest.py observaciones.jsonl` requiere `ticker, horizon, knownAt, start, end, observedThrough, spot, ivDecimal, periods, annualPeriods, close`; admite `low, high, events, netGex, gammaKnownAt`. Fechas con offset, información conocida al inicio, OHLC referido al mismo periodo y extremos opcionales juntos. Emite conteos, denominadores y tasas por evento, activo, horizonte, régimen y sigma. Un cierre dentro tras ruptura solo se cuenta si existen extremos observados.
- `python option_range_spx_benchmark.py SP500-VIXCLS.csv` usa el CSV conjunto descargable de FRED, sin almacenar los datos crudos en Git. Ensayo real por cierres, 12/12/2016–11/12/2026, SPX y VIX de cierre anterior como proxy de volatilidad a 30 días, sin afirmaciones sobre IV de un vencimiento concreto. En 1D, 1σ 2.052/2.513 (81,66 %) y 2σ 2.463/2.513 (98,01 %). 1S 1σ 2.082/2.509 (82,98 %); 1M 1σ 2.040/2.493 (81,83 %); las ventanas largas se solapan. Sin extremos intradiarios, datos de gamma o eventos se conserva únicamente la métrica de cierre. La serie gratuita SP500 de FRED limita el tramo disponible a diez años.
- Pendiente contrastar Tradytics con capturas autenticadas y el mismo instante, contrato, unidad, spot y vencimiento, y verificar si el endpoint de prints individuales está autorizado en la cuenta. El plan Free no documenta derechos de republicación pública. Las frecuencias objetivo intradía y el acceso remoto siguen sujetos al proveedor y a autorización de despliegue. DAV-20, DAV-21 y DAV-23 revisadas; no se cerraron.

## Actualización de pendientes — bonos, prints y contraste de gamma

- `SWISS_10Y` lee el R10 CHF del RSS oficial del SNB cada 12 h como mínimo. La observación del 11/12/2026 fue 0,492 %; la curva completa del 30/11 conserva su 10Y de 0,583 %. La ficha muestra el dato diario con un marcador separado y los spreads siguen usando una fecha común, sin mezclar tenores.
- Consulta local real de Canadá 20Y/30Y: 3,933 % y 4,044 % el 25/11/2026, curva oficial cero cupón. El exportador devolvió datos en esta consulta. Siguen siendo observaciones con el retraso del publicador. El snapshot local se regeneró con ambos recolectores.
- El recolector privado puede solicitar una página de prints diarios para SPY/QQQ/GLD con `TRADYTICS_ENABLE_PRINTS=true` y la clave autorizada. Conserva únicamente ejecuciones etiquetadas por el proveedor como `dark_pool` y `trade` con ID, hora, fecha de sesión y nocional consistente; separa subastas y bolsa y muestra la posible paginación. Hasta 43 llamadas habituales con esta opción, dentro del límite interno de 45. La ruta aparece en una edición anterior de la documentación, pero falta del OpenAPI vigente. Solo validado con respuestas simuladas.
- `python v7_quant.py modelo_propio.json modelo_proveedor.json` compara signo y diferencia en GEX y Gamma Flip. Requiere `ticker, expiration, contractCode, gexUnit, observedAt, spot`; admite `gammaNet, gammaFlip, gammaFlipCoveragePct`. Espera observaciones con hora y offset, hasta 15 min de diferencia y 0,5 % de desviación de spot. No deduce la hora de la consulta ni sustituye una clase de contrato por otra. Aún no hay dos capturas reales compatibles de Tradytics y el modelo local.
