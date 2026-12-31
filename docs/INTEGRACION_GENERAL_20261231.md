# Integración general del Macro Monitor · 31/12/2026

Rama local: `codex/general-integration-20261231`. El worktree `finish-20261201`
y sus cambios sin confirmar permanecen intactos. La copia de comparación y
respaldo está en `finish-20261201/.integration/candidate-20261227/`.
No se ha hecho push ni desplegado.

## Resultado comprobado

- La captura V7 conserva 35 mercados. Los seis ausentes en la copia pública
  anterior (EUN2, EXS1, OGBL, OGBM, OGBS y OGBX) son fichas de Eurex fechadas
  el 24/12; su fecha no se convierte en una observación nueva al conservarlas.
- `indexCandles` se actualiza como trabajo independiente y está habilitado por
  defecto. El 31/12 se recuperaron 15 series OHLC; SPX, NDX, DJX, RUT, DAX,
  SX5E y SXXP tienen última vela del 30/12. DJX usa el precio de DJIA dividido
  por 100 solo para la escala del gráfico DJX.
- Una consulta OHLC fallida conserva las velas anteriores y registra un estado
  parcial, sin registrar el intento como cambio financiero. El botón forzado
  puede volver a consultar aunque la caché horaria siga vigente.
- El Tesoro estadounidense actualizó 2Y y 10Y al 30/12. Las curvas UK, NZ y CH
  siguen con algún tenor clave más antiguo de diez días y se marcan parciales.
  Las reuniones recientes tienen enlaces oficiales, pero varias decisiones de
  diciembre aún no contienen un tipo extraído y verificado: MEETINGS es parcial.
- La cabecera distingue fecha de generación del feed de fecha de observación.
  El índice original se verificó en escritorio y a 390 px sin desbordamiento.

## Límites

- `origin/main` se integró en la rama aislada con preferencia por la versión
  local en conflictos de opciones y visualización; las aportaciones remotas
  no conflictivas se incorporaron. Se retiró una definición duplicada de
  `optionHistoryRows` creada por la combinación. La rama contiene el remoto,
  pero no se ha fusionado de vuelta a `main` ni publicado.
- GitHub Actions y GitHub Pages no se han ejecutado con esta rama. El programador
  de Windows existente sigue apuntando a `finish-20261201`, no a esta rama.
- El servidor HTTP de vista local no ofrece `/api/private-tradytics`; su 404
  durante la prueba visual no valida ni invalida el servicio privado real.
- La fecha de consulta de Yahoo no acredita por sí sola la vigencia del OI ni
  de las opciones. Las opciones y Dark Pools siguen en el trabajo paralelo.

## Verificación

- `python -m unittest discover -s tests -q`: 178 pruebas, OK.
- `node tests/dashboard-runtime.cjs index.html`, `node tests/chart-config.cjs`,
  `node tests/options-catalog-runtime.cjs`: OK después de la integración.
- `python validate_preview.py`: validación estructural OK.
- Navegador local: opciones, curva US y COT; escritorio y móvil. Un error 404
  esperado de la API privada no disponible en el servidor estático de prueba.
