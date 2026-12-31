# Mapa diario y opciones sobre futuros

La base cubre todos los instrumentos seleccionables. USO representa el ETF
sobre WTI y BNO el ETF sobre Brent. GC, CL o Brent B son contratos diferentes.
Los datos de cada vehículo conservan sus propios strikes y multiplicadores.
El mapa se carga a las 00:01 de Madrid, de lunes a viernes. El lunes incorpora
el cierre estadounidense del viernes, y el viernes de madrugada el del jueves.
Tras el cierre del viernes se prepara la lectura de fin de semana, con
recuperación al reanudar el servicio si estaba apagado. Si hubo
festivo, se conserva la fecha de la última sesión estadounidense disponible.
Cada fuente conserva su fecha de observación al comienzo de la sesión asiática.

Tradytics tiene prioridad para exposición y niveles de proveedor en los instrumentos
que cubre. Las cadenas por vencimiento y el modelo propio permanecen identificados.
Eurex atiende el DAX, EURO STOXX 50, STOXX Europe 600, ETF UCITS y las opciones de
renta fija disponibles. Deribit aporta BTC y ETH. Yahoo es alternativa de cadena
y referencia fechada cuando la fuente principal omite un campo. Un agregado de
todos los vencimientos nunca rellena el Gamma Flip de una expiración individual.

Las consultas privadas de contratos de EE. UU. priorizan una misma fecha
mensual para comparar los activos dentro de la cuota gratuita. SPX y SPXW
mantienen series y horarios de liquidación distintos, al igual que NDX y NDXP.
En los modelos AM de SPX y NDX, las 09:30 de Nueva York son la referencia
para el plazo hasta la apertura de los componentes. Los perfiles de
vencimiento privado requieren un precio del subyacente fechado en esa
misma sesión. Un dato agregado de Tradytics por fecha de vencimiento se
muestra por separado porque puede combinar clases AM y PM.


## CME pendiente

Objetivo pendiente: confirmar una vía gratuita y autorizada para cadenas de
opciones sobre ES/NQ/YM/RTY, materias primas y renta fija que permita almacenar
liquidaciones, strikes, OI e IV para calcular escenarios por contrato. Crear una
cuenta gratuita en CME sirve para herramientas que la soliciten; no concede por
sí solo acceso de API ni permiso para recolectar y reutilizar el dato del sitio.

- Consultar en CME los boletines y herramientas para uso permitido. La web
  puede mostrar referencias retrasadas o liquidaciones, con condiciones propias.
- Contrastar proveedores autorizados que ya permita la cuenta del usuario.
  Revisar futuros y opciones reales, retraso, permisos y coste antes de conectar.
- Barchart queda como candidato sujeto a sus permisos y al acceso efectivo.
  Su página pública no prueba que exista una API gratuita para esta cadena.
- Tradier/Alpaca usados para opciones de acciones/ETF no sustituyen por sí solos
  una fuente de opciones sobre futuros. La capa CME de referencia de BTC tampoco
  constituye una cadena general.
- Eurex y Deribit siguen conectados en su universo. El importador privado de futuros
  admite snapshots normalizados de un origen autorizado y conserva el modelo
  Black-76 para las clases europeas adecuadas. Las series americanas requieren
  su tratamiento específico.

Fuentes oficiales revisadas:
[CME, condiciones de mercado](https://www.cmegroup.com/trading/market-data-explanation-disclaimer.html),
[CME, boletín diario](https://www.cmegroup.com/market-data/daily-bulletin.html),
[Tradytics, cuotas](https://tradytics.com/docs/pricing).

El mapa del vencimiento reúne IV ATM, movimiento diario de 1σ en puntos y
porcentaje, GEX neto, Gamma Flip y muros call/put. Junto al nivel aparece la
distancia respecto al precio de referencia y, si hay una banda del mismo
snapshot, en múltiplos de la amplitud de 1σ. Los cálculos detallados conservan
los horizontes, la IV empleada y el straddle ATM observado cuando existe.

El Gamma Flip es un nivel modelizado. Gamma negativa puede amplificar movimientos
bajo el supuesto de dealers cortos de gamma; no identifica por sí sola dirección
ni garantiza un squeeze. Las bandas de movimiento esperado dependen de IV y plazo.

Actualización de acceso de CME contrastada el 14/12/2026: algunas referencias
y liquidaciones especializadas requieren iniciar sesión en una cuenta gratuita.
QuikStrike incluye herramientas gratuitas de opciones y una herramienta de
liquidaciones con IV; hay que verificar los permisos y el formato de exportación
antes de conectar su salida al importador. La hora de publicación indicada por
CME pertenece a Central Time y puede ser posterior a las 00:01 de Madrid.
No se fuerza una sesión nueva hasta que exista una observación publicada.

[Política de acceso CME 2026](https://www.cmegroup.com/articles/2026/update-to-our-market-data-online-access-policy.html),
[QuikStrike y liquidaciones de opciones](https://www.cmegroup.com/tools-information/quikstrike/product-market-data-tools.html),
[Disponibilidad de liquidaciones](https://www.cmegroup.com/articles/faqs/access-to-cme-group-settlement-data-faq.html).
