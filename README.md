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


## Publicación y respaldo

La versión de referencia es `index.html` en https://brutodeibit.github.io/Macro-terminal/. Los cambios aprobados se integran en esa web. Las ramas de trabajo sirven para comprobarlos antes de publicar.

Antes de publicar se guarda una referencia recuperable de la versión pública. Una vez verificada la nueva versión, se actualiza el respaldo de referencia. Se conservan el historial de Git y los cambios recientes. Las claves y los datos privados de proveedores permanecen fuera del repositorio público.
