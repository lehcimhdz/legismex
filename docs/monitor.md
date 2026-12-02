# Monitor Diario y conectividad de las fuentes

Documentado el **2 de diciembre de 2026**, hora de Ciudad de México. Los resultados
de esta página corresponden a las muestras enlazadas; el estado más reciente se
consulta en las ejecuciones del monitor.

## Resultado de la investigación

Las nueve consultas investigadas respondieron HTTP 200 desde el entorno local
del proyecto. Desde los runners de GitHub, siete agotaron el tiempo al abrir la
conexión TCP y dos recibieron un desafío de Cloudflare con HTTP 403. El resultado
se repitió en Ubuntu y macOS de Actions.

Estos fallos concretos ocurren antes de que el cliente pueda procesar la
respuesta esperada. No se encontró una corrección del parser o de las URLs que
los resolviera. La evidencia apunta a diferencias de acceso según la red de
origen; no identifica la regla de filtrado, la ruta afectada ni su responsable.

| Fuente | Entorno local | Actions Ubuntu 24.04 | Actions macOS 15 |
| --- | --- | --- | --- |
| Guerrero PO | HTTP 200 | Timeout TCP | Timeout TCP |
| Quintana Roo PO | HTTP 200 | Timeout TCP | Timeout TCP |
| Tabasco PO | HTTP 200 | Timeout TCP | Timeout TCP |
| Tlaxcala PO | HTTP 200 | Timeout TCP | Timeout TCP |
| Veracruz Congreso | HTTP 200 | Timeout TCP | Timeout TCP |
| Veracruz PO | HTTP 200 | Timeout TCP | Timeout TCP |
| Zacatecas PO | HTTP 200 | Timeout TCP | Timeout TCP |
| Sinaloa PO | HTTP 200 | HTTP 403, desafío de Cloudflare | HTTP 403, desafío de Cloudflare |
| Sonora PO | HTTP 200 | HTTP 403, desafío de Cloudflare | HTTP 403, desafío de Cloudflare |

La columna local refleja las peticiones de `httpx` que reproducen los clientes.
Algunas variantes adicionales de `curl` a Sinaloa agotaron el límite de la sonda
local, aunque la petición habitual respondió HTTP 200. Los resultados de cada
variante están conservados en el archivo de evidencia.

## Pruebas y evidencia

Se compararon `httpx` y `curl`, IPv4 explícito, encabezados de navegador y TLS 1.2.
Las variantes no resolvieron los nueve fallos desde Actions. Los siete hosts con
timeout resolvieron a las mismas direcciones IPv4 en los tres entornos. En las
resoluciones obtenidas para esos siete hosts solo aparecieron direcciones IPv4.

En los siete timeouts, `curl` terminó con código 28 y `time_connect = 0`: no se
completó la conexión TCP. El fallo precede a la negociación TLS, la respuesta
HTTP y el parser. No hay evidencia suficiente para atribuirlo específicamente
a una regla por IP, ASN, país o a un problema de enrutamiento.

En Sinaloa y Sonora se recibió `cf-mitigated: challenge`, junto con una página
HTML en lugar del contenido esperado. Esa cabecera identifica un desafío de
Cloudflare, según su [documentación oficial](https://developers.cloudflare.com/cloudflare-challenges/challenge-types/challenge-pages/detect-response/).
Cambiar el User-Agent no eliminó el desafío en las pruebas.

Referencias reproducibles:

- [Diagnóstico en Ubuntu de Actions](https://github.com/lehcimhdz/legismex/actions/runs/46785719742),
  commit `571b2a693d00a287c9987d440003446c019feafe`.
- [Diagnóstico en macOS de Actions](https://github.com/lehcimhdz/legismex/actions/runs/46786053081),
  commit `3ccbfeb6ca2eb0821cc55accb2321eeb54e7d5db`.
- [Sonda utilizada](https://github.com/lehcimhdz/legismex/blob/3ccbfeb6ca2eb0821cc55accb2321eeb54e7d5db/scripts/probe_scraper_network.py),
  conservada en la rama de diagnóstico `diagnostics/scraper-connectivity`.
- [Copia resumida de las muestras en JSON](assets/monitor-network-diagnostics-2026-12-02.json),
  con versiones de los clientes, IP resueltas, métricas y resultados por variante.

Los jobs de diagnóstico terminaron correctamente porque recopilaron y guardaron
los resultados. Su estado verde no significa que los portales fueran accesibles;
hay que consultar los resultados individuales del artefacto
`scraper-connectivity-diagnostics` o la copia JSON de esta página.

La sonda limita la conexión a 8 segundos y el tiempo total de `curl` a 12 segundos.
La auditoría real ya había reproducido los siete timeouts con peticiones de
30 segundos y un reintento. La sonda también replica los ajustes TLS existentes
de cada cliente, incluidos los clientes que ya usan `verify=False`.

Para mantener comparables los parámetros, la sonda fija fechas de consulta:
marzo de 2026 para Quintana Roo, enero de 2025 para Veracruz PO y del 1 de noviembre
al 1 de diciembre de 2026 para Sinaloa. Consulta los mismos endpoints que los
clientes; no es una auditoría de contenido del día actual.

## Interpretación del estado del monitor

Los tests unitarios de `tests/unit` usan respuestas simuladas y validan el código
sin depender de los portales. El Monitor Diario realiza consultas reales y mide
la disponibilidad desde la red del runner. Un fallo del monitor no demuestra por
sí solo que la biblioteca tenga un error ni que el portal esté caído para todos
sus usuarios.

| Estado del reporte | Significado | Efecto en la auditoría |
| --- | --- | --- |
| `ok` | El script terminó correctamente. | Se cuenta como verificación correcta. |
| `unavailable` | Fallo DNS conocido de Oaxaca PO, en las condiciones indicadas abajo. | Advertencia; no se cuenta como correcta y no provoca por sí sola la salida con error. |
| `fail` | Otro error del script, conexión, TLS, HTTP o parser. | Mantiene el código de salida distinto de cero. |

En la [auditoría remota de referencia](https://github.com/lehcimhdz/legismex/actions/runs/46783132817)
se registraron **36 verificaciones correctas, 1 fuente no disponible y 9 fallos**.
La auditoría local completa registró **45 correctas, 1 fuente no disponible y 0
fallos**. La clasificación de los dos HTTP 403 se confirmó con los logs completos;
el resumen de esa ejecución anterior los mostraba como `script`. El
[PR #166](https://github.com/lehcimhdz/legismex/pull/166) corrigió la clasificación
de los mensajes HTTP multilínea.

### Excepción temporal de Oaxaca PO

Oaxaca es un incidente separado: el dominio `periodicooficial.oaxaca.gob.mx`
devolvió NXDOMAIN en la comprobación documentada. Solo el script
`verify_oaxaca_po.py`, con ese host real y un error terminal DNS de
`httpx.ConnectError`, puede producir `unavailable`.

La consulta continúa ejecutándose diariamente. Su diagnóstico y el enlace al
[issue #163](https://github.com/lehcimhdz/legismex/issues/163) se conservan en el
reporte. Una respuesta correcta vuelve a registrarse como `ok`; al resolverse el
incidente debe retirarse la excepción de `verify.py`. Otros errores de Oaxaca y
los nueve fallos de esta investigación siguen siendo bloqueantes.

Los reportes bloqueantes reutilizan el issue abierto de alertas, preferentemente
el #163. Actualizan el diagnóstico solo cuando cambia y conservan la discusión;
no generan un issue nuevo cada día si ya hay uno abierto.

## Alternativas de solución

La opción recomendada es ejecutar **solo el monitor** desde un entorno dedicado
con una red cuyo acceso se haya comprobado, conservando los tests unitarios en
los runners habituales de GitHub. La red local demostró acceso en las muestras;
eso no garantiza que cualquier servidor o proveedor nuevo lo tenga.

Antes de cambiar el entorno de ejecución:

1. Ejecutar las nueve consultas y la auditoría completa desde la red candidata.
2. Confirmar que se obtienen los datos y documentos esperados, además de HTTP 200.
3. Reservar el ejecutor para el monitor y código de confianza; no ejecutar en él
   pull requests de terceros.
4. Asegurar su disponibilidad y, si el proveedor exige una lista de acceso,
   disponer de una IP de salida estable y autorizada.

Para continuar usando la red actual de Actions, se necesita investigar con los
operadores el filtrado o enrutamiento de los siete hosts y solicitar acceso
autorizado o una API adecuada para Sinaloa y Sonora. GitHub documenta el uso de
[runners propios o rangos de IP estables](https://docs.github.com/en/actions/reference/runners/github-hosted-runners#ip-addresses)
cuando el acceso depende de la red de origen.

Cambiar Ubuntu por macOS, forzar IPv4, modificar encabezados o limitar TLS a 1.2
no solucionó estos casos. Aumentar el timeout no resuelve por sí solo la falta
de conexión observada. Desactivar la validación TLS o ampliar globalmente las
excepciones tampoco identifica ni corrige el problema de acceso.

Esta investigación no cambió el runner de producción ni amplió las excepciones
del monitor. El seguimiento operativo continúa en el issue #163.

## Repetir y revisar el diagnóstico

Para comprobar una fuente con la auditoría habitual:

```bash
python verify.py --estado guerrero --modulo po --report-dir scraper-report
python verify.py --all --retries 1 --report-dir scraper-report
```

Revisa `summary.json`, `summary.md` y el `.log` del script afectado. En Actions se
publican en el artefacto `scraper-report`, incluso si la auditoría falla.

Para recuperar y ejecutar la sonda histórica sin cambiar de rama de trabajo:

```bash
git fetch origin diagnostics/scraper-connectivity
git show 3ccbfeb6ca2eb0821cc55accb2321eeb54e7d5db:scripts/probe_scraper_network.py > /tmp/legismex-network-probe.py
PROBE_OUTPUT=/tmp/legismex-network-probe python /tmp/legismex-network-probe.py
```

La sonda necesita `httpx` y `curl`; escribe `metadata.json` y `results.json` en el
directorio indicado. Los límites cortos sirven para comparar conectividad;
interpreta las muestras junto con los logs de la auditoría normal.

Una vez corregido el acceso, ejecuta de nuevo la auditoría completa desde el
runner que vaya a operar el monitor y registra la ejecución en el issue #163.
