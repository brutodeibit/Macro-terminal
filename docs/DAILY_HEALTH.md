# Comprobación local y conexión con Catalina

La tarea existente `MacroMonitor-Local-Auto` arranca el servicio de Macro Monitor.
El comprobador comienza el ciclo de lunes a viernes a partir de las 00:01 en
Europe/Madrid. Espera al lote activo. Si no se ha marcado el mapa del día, le
da hasta las 00:31 para arrancar. Al iniciar Windows recupera una sola fecha
pendiente, con el viernes como referencia durante el fin de semana.

La comprobación lee el snapshot y la caché SQLite en modo lectura. No consulta
proveedores ni usa IA. Conserva separadas las fechas de captura, valoración,
observación y vencimiento, cuando la fuente las informa. La referencia de
cierre de Estados Unidos se muestra aparte, sin aplicarla a los calendarios
de Eurex y Deribit. Tradytics conserva su programador, las reservas por sesión,
el presupuesto local y las pausas ante errores.

Los archivos privados se guardan bajo `%LOCALAPPDATA%/MacroMonitor`:

- `daily-health.json` contiene la última verificación, sus fechas y la cobertura.
- `daily-health-runs.jsonl` registra todas las ejecuciones, aunque no haya incidencias.
- `daily-health-events.jsonl` contiene solo cambios de incidencias.
- `catalina-orders.sqlite3` registra cada orden y el resultado de su despacho.

Desde la misma cuenta Windows, el adaptador de Catalina puede llamar al
cliente sin abrir puertos adicionales:

```powershell
python scripts/catalina_bridge.py status
python scripts/catalina_bridge.py events --offset 0
python scripts/catalina_bridge.py submit recalculate snapshot --id <UUID>
python scripts/catalina_bridge.py submit refresh options --id <UUID>
python scripts/catalina_bridge.py submit retry tradytics --id <UUID>
python scripts/catalina_bridge.py order <UUID>
```

Conservar el nuevo offset después de leer eventos. Ante un fallo de transporte,
reenviar el mismo UUID. La orden caduca tras una hora. Un UUID ya registrado no
vuelve a ejecutar el trabajo. Una orden interrumpida durante el despacho queda
registrada y requiere una decisión explícita antes de volver a enviarla.
Un estado `accepted` devuelve el ID del lote, cuya ejecución se comprueba por
separado con el estado del servicio. El recálculo usa el snapshot local y la
actualización de grupos respeta la caché y el bloqueo del servicio. El reintento
de Tradytics pasa por el recolector existente y sus límites.

El cliente usa el directorio privado de la cuenta local. Compartirlo con otra
cuenta, exponerlo por red o conectarlo a otra instalación de Catalina requiere
configurar ese acceso por separado.
