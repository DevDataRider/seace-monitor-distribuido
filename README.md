# SEACE Monitor distribuido

Proyecto final de Sistemas Distribuidos (UNAC, 2026B). Partimos de un script secuencial que consulta el buscador de contrataciones del SEACE, filtra las que nos interesan y envía un correo con la tabla de las nuevas. Lo separamos en servicios que se comunican por RabbitMQ y guardan el resultado en PostgreSQL. Todo corre en local con Docker Compose.

El script original está en https://github.com/DevDataRider/seace-monitor.

**Integrantes:** Aguilar Mendoza, Leidy Verónica · Bernales Ramos, Valerie Karla · Bravo Sánchez, Rider Arcenio. Docente: Eddie Malca.

## Objetivo

Diseñar, implementar y validar una versión distribuida del monitor de contrataciones del SEACE: que cumpla la misma función que el script original (descargar contrataciones, filtrarlas y enviar un correo HTML con las nuevas), pero repartiendo el trabajo entre servicios independientes que se comunican por mensajería y toleran fallos sin perder datos.

## Qué es el producto

SEACE Monitor es un sistema de 5 servicios más un broker de mensajes (RabbitMQ) y una base de datos (PostgreSQL), 7 contenedores en total. Cada servicio hace una sola tarea:

1. **colector**: descarga las contrataciones y las publica, una por mensaje.
2. **filtro** (2 réplicas): se queda con las que interesan (palabras clave, estado «Vigente», cotizables) y les agrega el cronograma y los documentos.
3. **notificador**: guarda las que pasaron en PostgreSQL, sin repetir ninguna.
4. **resumen**: envía UN correo HTML con todo lo pendiente, a las 8:00 y a las 16:00 (hora de Lima).
5. **api**: permite consultar lo guardado (con login y JWT) y ver el estado del sistema.

Arquitectura de microservicios orientada a eventos. Patrones aplicados: tuberías y filtros (*pipes and filters*), consumidores competidores (*competing consumers*), cola de mensajes fallidos (*dead letter queue*), receptor idempotente (*idempotent receiver*) y entrega «al menos una vez» (*at-least-once*).

**Requisitos principales.** Funcionales: descargar del SEACE (o leer datos de muestra), filtrar, guardar sin duplicados, enviar un solo correo por horario y consultar por API. No funcionales: no perder mensajes ante fallos, escalar agregando réplicas del filtro, reconectarse solos, no publicar credenciales y cuidar las consultas al SEACE.

## Arquitectura

![Arquitectura de SEACE Monitor](docs/arquitectura.png)

Los servicios solo se comunican por red: AMQP entre ellos y RabbitMQ, SQL hacia PostgreSQL, HTTP hacia la API. Cada uno corre en su contenedor y copia dentro de la imagen el código común de `common/`. No hay volúmenes compartidos.

Las reglas de mensajería son las mismas en todos los servicios. Las colas son durables y los mensajes persistentes. El ACK es manual y el prefetch es 1. Un mensaje se reintenta 3 veces y después va a la cola `.dlq` de su cola. El reintento se publica antes de hacer ACK, así que si un proceso muere en medio puede haber un duplicado, pero no una pérdida. La conexión se reabre con espera exponencial (2, 4, 8, 16 s…) cuando RabbitMQ o PostgreSQL no responden.

Para que una contratación no se guarde dos veces, el notificador hace `INSERT ... ON CONFLICT DO NOTHING` sobre `id_contrato`. La fila nueva queda con `notificado=false`. El orden es: insertar, confirmar la transacción (`COMMIT`) y hacer ACK. El notificador ya no envía correo. Si muere entre el `COMMIT` y el ACK, el mensaje vuelve a la cola y `ON CONFLICT` lo ignora, así que no hay filas repetidas.

El correo lo envía el servicio `resumen`: junta en UN solo correo HTML, con una tabla, todas las contrataciones con `notificado=false`, igual que el script original. Lo envía automáticamente a las 8:00 y a las 16:00 (hora de Lima, UTC-5 fijo; `RESUMEN_HORAS`). Cada `RESUMEN_CHEQUEO_SEGUNDOS` (30) revisa si pasó algún horario desde el último envío, que guarda en la tabla `resumen_estado`. Por eso, si la PC estaba apagada a las 8:00, al encenderla el resumen detecta el horario vencido y envía lo pendiente. Marca `notificado=true` solo después de enviar bien, en la misma transacción. Si el SMTP falla, registra el error, deja los pendientes y reintenta en el siguiente ciclo sin caerse. Si no hay pendientes, no envía nada. Para la demo se puede disparar a mano, sin esperar al horario:

```
docker compose exec resumen python resumen.py --ahora
```

## Servicios

| Servicio | Qué hace | Cola | Puerto |
|---|---|---|---|
| colector | Descarga las contrataciones (o lee `datos_demo/`), las normaliza al mensaje JSON y las publica. En modo real consulta antes a PostgreSQL y publica solo las contrataciones que aún no están guardadas. Repite cada `COLECTOR_INTERVALO_SEGUNDOS` (300 s en demo, 1800 s en real). | publica en `nuevas` | ninguno |
| filtro (2 réplicas) | Aplica palabras clave, estado «Vigente» y solo cotizables. Descarta el resto con ACK y un log. A las que pasan les agrega etapas y documentos (en modo real, con una pausa entre consultas y reintentos si SEACE responde 403 o 429). | consume `nuevas`, publica en `filtradas` | ninguno |
| notificador | Guarda en PostgreSQL con `notificado=false` (`INSERT ... ON CONFLICT DO NOTHING`, `COMMIT`, ACK). No envía correo. | consume `filtradas` | ninguno |
| resumen | Lee de PostgreSQL las filas con `notificado=false` y envía UN correo HTML con la tabla (8:00 y 16:00 hora de Lima, o con `--ahora`). No usa RabbitMQ. | ninguna (solo lee PostgreSQL) | ninguno |
| api | `POST /login` (devuelve un JWT), `GET /contrataciones` (protegido, con `limite` y `desplazamiento`) y `GET /estado` (revisa PostgreSQL y RabbitMQ). | ninguna | 8000 |
| rabbitmq | Broker AMQP y panel de administración. | | 15672 (panel) |
| postgres | Tablas `contrataciones` y `resumen_estado` (último envío), creadas con `sql/init.sql`. | | no se publica al host |

El mensaje JSON lleva `id_contrato`, `descripcion`, `entidad`, `estado`, `cotizar`, `etapas`, `documentos` y `ts`, más `tipo` y `cierre`, que usa la tabla del correo. PostgreSQL los guarda como columnas, junto con `notificado`. El colector manda `etapas` y `documentos` vacíos y el filtro los completa, para hacer las llamadas a SEACE solo para lo que pasa el filtro.

## Cómo correrlo

Necesitamos Docker con Compose v2 y Git. Para las pruebas también Python 3 con `requests`. En Windows los comandos se ejecutan desde Git Bash o WSL.

El repositorio es privado: para clonarlo hace falta una cuenta de GitHub con acceso.

```
git clone https://github.com/DevDataRider/seace-monitor-distribuido.git
cd seace-monitor-distribuido
cp .env.example .env
python -c "import secrets; print(secrets.token_urlsafe(32))"
```

El último comando genera un secreto. Lo ejecutamos dos veces y pegamos los resultados en `JWT_SECRET` y `API_PASSWORD` de `.env`. Si no hay Python, sirve `openssl rand -hex 32`. La API no arranca si están vacíos. Después:

```
docker compose up --build --scale filtro=2
```

`compose.yml` ya declara 2 réplicas del filtro, pero en todas las pruebas las levantamos con `--scale filtro=2` y por eso recomendamos ese comando. Usamos 2 réplicas y no 3 por la memoria de la laptop (8 GB).

Qué abrir:

- Panel de RabbitMQ: http://localhost:15672. El usuario y la contraseña son `RABBITMQ_USER` y `RABBITMQ_PASSWORD` de `.env`.
- API en http://localhost:8000. Ejemplo con curl:

```
curl -s -X POST http://localhost:8000/login -H "Content-Type: application/json" -d '{"usuario":"admin","password":"<API_PASSWORD>"}'
curl -s "http://localhost:8000/contrataciones?limite=5" -H "Authorization: Bearer <token>"
curl -s http://localhost:8000/estado
```

Para apagar usamos `docker compose down`. Con `-v` también se borra el volumen de PostgreSQL. `sql/init.sql` solo se ejecuta al crear el volumen: si cambiamos el esquema hay que hacer `docker compose down -v` para que se aplique.

## Modo demo

Con `MODO_DEMO=1` (el valor de `.env.example`) el colector lee `datos_demo/contrataciones.json`, que tiene 15 registros. El filtro no llama a SEACE: toma etapas y documentos de ese mismo archivo y espera 0,2 s por mensaje (`FILTRO_PAUSA_DEMO` en `compose.yml`) para simular la latencia de las llamadas HTTP.

De los 15 registros pasan el filtro 8. Uno de ellos, `DEMO-011`, está duplicado a propósito, así que la tabla queda con 7 filas, todas con `notificado=false` hasta que sale el resumen. Eso lo comprueba `tests/dia3_notificador_api.py`.

El envío del correo se controla aparte, con `CORREO_REAL`, y es independiente de `MODO_DEMO`:

- `CORREO_REAL=0` (valor de `.env.example`): el resumen no usa SMTP. Escribe UNA línea `[CORREO] resumen | N contrataciones | ids` y marca las filas como enviadas. Con `--ahora` la línea sale en la salida del propio comando, y con el envío automático en `docker compose logs resumen`.
- `CORREO_REAL=1`: envía el correo de verdad por SMTP. Para Gmail usamos `SMTP_HOST=smtp.gmail.com`, `SMTP_PORT=465`, `EMAIL_REMITENTE`, `EMAIL_DESTINO` y en `EMAIL_PASSWORD` una contraseña de aplicación (no la de la cuenta). Con `MODO_DEMO=1` y `CORREO_REAL=1` llega al correo un resumen con los datos de demo, que es como probamos el envío real.

`docs/demo.sh` recorre la demo completa con una pausa entre pasos (ver `docs/guion-demo.md`): `bash docs/demo.sh` (en Windows, desde Git Bash o WSL). Lee las credenciales de `.env` sin mostrarlas.

Con `MODO_DEMO=0` el sistema usa el SEACE real. Lo probamos el 15 y el 16 de diciembre de 2026 (ver «Prueba real contra el SEACE»). El envío por SMTP lo probamos con datos de demo y con datos reales.

En modo real cuidamos cuántas consultas hacemos a SEACE, porque el script original corría una vez por horario y SEACE bloqueó temporalmente nuestra IP (403) cuando consultábamos mucho más:

- El colector pregunta primero a PostgreSQL, con una sola consulta (`WHERE id_contrato = ANY(...)`), cuáles de las 100 contrataciones ya están guardadas y publica solo las nuevas. Por eso el colector ahora depende de PostgreSQL. Si la consulta falla, registra el error y publica todo igual: preferimos repetir trabajo a perder datos. «Ya vista» significa «ya guardada»: lo que el filtro descarta no se guarda y vuelve a publicarse, pero el filtro lo descarta sin llamar a SEACE.
- El intervalo por defecto del colector es de 1800 s en modo real. Si tu `.env` define `COLECTOR_INTERVALO_SEGUNDOS`, ese valor manda sobre el defecto.
- El filtro espera `SEACE_PAUSA_SEGUNDOS` (1 s) entre la consulta de detalle y la de documentos, y al terminar cada contratación. Si SEACE responde 403 o 429 reintenta hasta 3 veces, esperando 2, 4 y 8 s. Si sigue fallando, publica la contratación sin detalle, como antes.

En modo demo no hay ninguna pausa nueva ni consulta a PostgreSQL desde el colector: la demo se comporta igual que antes (`docs/demo.sh` no cambió). Lo único distinto en modo demo es que el contenedor del colector ahora espera a que PostgreSQL esté sano para arrancar.

## Prueba real contra el SEACE

Resultado de la prueba del 16/12/2026 (20:03 a 20:30, hora de Lima), con `MODO_DEMO=0`, `CORREO_REAL=1` y 2 réplicas del filtro:

| Qué | Resultado |
|---|---|
| Descargadas del SEACE | 100 |
| Descartadas por no tener palabra clave | 60 |
| Descartadas por no ser cotizables | 7 |
| Descartadas por su estado («Culminado») | 1 |
| Publicadas en `filtradas` y guardadas | 32 |
| Suma (60 + 7 + 1 + 32) | 100: no se perdió ninguna |
| Respuestas 403 o 429 | 0 |
| Correos enviados por el resumen | 1, con 32 contrataciones |

El enlace «Ver anuncio» del correo abrió el anuncio correcto en el SEACE. Una prueba anterior (15/12), ya con las correcciones de abajo, dejó 17 contrataciones y tampoco tuvo 403 ni 429.

Para repetirla (se hace UNA sola vez; si aparecen muchos 403 o 429, parar con `docker compose down -v` y no reintentar):

```
sed -i 's/^MODO_DEMO=.*/MODO_DEMO=0/; s/^CORREO_REAL=.*/CORREO_REAL=1/' .env
docker compose down -v && docker compose up --build -d --scale filtro=2
docker compose logs colector filtro --no-log-prefix 2>&1 | grep -E "Descargados|Publicados|publicado en|descartado|403|429"
docker compose exec resumen python resumen.py --ahora
```

Al terminar: `docker compose down -v` y devolver `.env` a `MODO_DEMO=1` y `CORREO_REAL=0`, para no dejar el sistema consultando al SEACE ni enviando correos.

## Pruebas

Las pruebas viven en `tests/`, usan `assert` y escriben una línea `OK` o `FALLO` (`FALLÓ` en `dia4_fallos.py`) por cada comprobación. Se corren desde la raíz del repositorio, por ejemplo `python tests/dia2_filtro.py`. Las que usan Docker levantan lo que necesitan y lo apagan al terminar. `dia1` y `dia2` leen `.env` o, si no existe, `.env.example`. Las demás leen `.env`.

| Prueba | Qué comprueba | Peso |
|---|---|---|
| `colector_orden.py` | El colector descarga antes de abrir la conexión AMQP y la cierra antes de dormir. Simula `pika`. | Instantánea, sin Docker |
| `dia1_colector.py` | `nuevas` recibe los 15 mensajes de demo. | Unos minutos |
| `dia2_filtro.py` | Con 2 réplicas, `filtradas` recibe solo lo que pasa el filtro, ambas réplicas procesan y un mensaje inválido llega a `nuevas.dlq` tras 3 intentos. | Unos minutos |
| `dia3_notificador_api.py` | 7 filas únicas con `notificado=false` y 0 correos antes del resumen. Después de `resumen.py --ahora`: 1 línea `[CORREO] resumen \| 7`, las 7 filas con `notificado=true` y un segundo `--ahora` que no envía nada. Además `/login`, JWT, 401 y `/estado`. Termina con `down -v`. | Unos minutos |
| `dia5_resumen.py` | Sin Docker: lógica de horarios (vencido, no vencido, PC apagada) y HTML con N filas. Con Docker (solo postgres y resumen): un fallo de SMTP deja los pendientes y el servicio no se cae; al volver a `CORREO_REAL=0` se envían. Termina con `down -v`. | Unos minutos |
| `carga.py` | 500 mensajes con 1 y 2 réplicas, 3 corridas cada una, más una línea base secuencial. Guarda `tests/resultados/carga.csv` y `carga.md`. | Pesada: más de 10 minutos |
| `dia4_fallos.py [escenario]` | Cinco escenarios de fallos: `notificador`, `filtro`, `red`, `bd` y `broker`. Se puede correr uno solo. Al final de cada uno dispara `resumen.py --ahora` y comprueba 1 solo resumen con las 40 contrataciones y todas con `notificado=true`. Usa `tests/compose.fallos.yml` (pausa de 1 s). Guarda `tests/resultados/fallos.md`. Conviene correrla con `CORREO_REAL=0`. | Pesada: más de 10 minutos en total |

Las pruebas `dia3`, `dia5`, `carga` y `dia4_fallos` ejecutan `docker compose down -v` al empezar y al terminar, así que borran el volumen de PostgreSQL de este proyecto.

## Variables de entorno

Están en `.env.example`. Dejamos vacías las que son secretos y las que dependen de una cuenta de correo.

| Variable | Para qué sirve |
|---|---|
| `MODO_DEMO` | 1 usa `datos_demo/` en vez de llamar a SEACE. 0 usa SEACE. No controla el envío del correo. |
| `CORREO_REAL` | 0 el resumen escribe una línea `[CORREO] resumen \| N contrataciones` y marca como enviadas. 1 envía el correo por SMTP. |
| `RESUMEN_HORAS` | Horarios del envío automático, hora de Lima (08:00,16:00). |
| `RESUMEN_CHEQUEO_SEGUNDOS` | Cada cuántos segundos el resumen revisa si hay un horario vencido (30). |
| `RABBITMQ_USER`, `RABBITMQ_PASSWORD` | Credenciales de RabbitMQ (secreto). |
| `RABBITMQ_HOST`, `RABBITMQ_PORT`, `RABBITMQ_MGMT_PORT` | Dirección del broker y puerto del panel. |
| `COLA_NUEVAS`, `COLA_FILTRADAS` | Nombres de las colas. |
| `RABBITMQ_HEARTBEAT` | Heartbeat de los consumidores, en segundos (60). |
| `POSTGRES_HOST`, `POSTGRES_PORT`, `POSTGRES_DB`, `POSTGRES_USER` | Conexión a PostgreSQL. |
| `POSTGRES_PASSWORD` | Contraseña de PostgreSQL (secreto). |
| `COLECTOR_INTERVALO_SEGUNDOS` | Pausa entre ciclos del colector. Si no se define: 300 en modo demo y 1800 en modo real. |
| `SEACE_PAUSA_SEGUNDOS` | Pausa del filtro entre consultas a SEACE (detalle, documentos y fin de cada contratación), solo en modo real (1.0). |
| `SEACE_BASE`, `SEACE_PATH` | Dirección del buscador del SEACE. Tienen valor por defecto en `common/config.py`. |
| `SEACE_TIMEOUT`, `SMTP_TIMEOUT` | Tiempo máximo de cada llamada HTTP a SEACE y de la conexión SMTP, en segundos (15). |
| `SMTP_HOST`, `SMTP_PORT`, `EMAIL_DESTINO`, `EMAIL_REMITENTE` | Envío de correo cuando `CORREO_REAL=1`. |
| `EMAIL_PASSWORD` | Contraseña del correo remitente; en Gmail, una contraseña de aplicación (secreto). |
| `API_PORT`, `API_USUARIO` | Puerto de la API y usuario de `/login`. |
| `API_PASSWORD` | Contraseña de `/login` (secreto, obligatoria). |
| `JWT_SECRET` | Clave con la que se firma el JWT (secreto, obligatoria). |
| `JWT_EXPIRA_MINUTOS` | Duración del token (60). |

`FILTRO_PAUSA_DEMO` se define directamente en `compose.yml` (0,2 s) y `tests/compose.fallos.yml` lo sube a 1 s. `compose.yml` pasa `CORREO_REAL`, `RESUMEN_HORAS`, `RESUMEN_CHEQUEO_SEGUNDOS`, `SMTP_HOST` y `SMTP_PORT` al resumen con valor por defecto, así que se pueden cambiar en una sola corrida sin editar `.env`, por ejemplo `CORREO_REAL=0 docker compose up -d resumen`.

## Resultados

Los detalles y las corridas individuales están en `tests/resultados/`.

Carga (`carga.md`): publicamos 500 mensajes y medimos hasta que `filtradas` los tiene todos. Con 1 réplica la mediana de 3 corridas fue 106,80 s (4,68 mensajes/s). Con 2 réplicas fue 51,90 s (9,63 mensajes/s). Un script secuencial que espera lo mismo por mensaje tardó 100,45 s (4,98 mensajes/s). Dos réplicas fueron 2,06 veces más rápidas que una. Una réplica quedó algo por debajo de la línea base, y lo atribuimos al costo de entregar y confirmar cada mensaje en RabbitMQ, que el script secuencial no paga. No lo medimos por separado. La primera corrida con 1 réplica tardó 130,19 s y no sabemos por qué. La pausa de 0,2 s por mensaje es un supuesto: representa las dos llamadas HTTP a SEACE que hace el script original por contratación, a unos 100 ms cada una. No medimos la latencia real de SEACE. Como esa espera no usa CPU, no probamos qué pasa con trabajo de CPU real ni con 3 o más réplicas.

Fallos (`fallos.md`): en cada escenario publicamos 40 mensajes con ids únicos y provocamos el fallo con el sistema en marcha. En los cinco quedaron las 40 filas en PostgreSQL y ningún id perdido. Al final de cada uno, un `resumen.py --ahora` envió 1 solo resumen con las 40 contrataciones y las dejó con `notificado=true`. Corrimos los cinco juntos, una vez, con `CORREO_REAL=0`.

| Escenario | Lo que medimos |
|---|---|
| Notificador parado | `filtradas` acumuló 40 mensajes persistentes y al arrancar el notificador se entregaron los 40 en 3 s. |
| Una réplica del filtro muerta | RabbitMQ contó 1 mensaje reentregado y la otra réplica terminó el trabajo: las 40 filas llegaron 35 s después del fallo. |
| Filtro desconectado de la red | Detectó la caída a los 122 s, reintentó con esperas de 2, 4 y 8 s y retomó al volver la red: las 40 filas completas 39 s después. Hubo 1 publicación repetida en `filtradas`. |
| PostgreSQL reiniciado | El notificador falló un mensaje, reconectó y terminó: las 40 filas llegaron 35 s después del reinicio. |
| RabbitMQ reiniciado | Filtro y notificador reconectaron con esperas de 2, 4, 8 y 16 s, 36 s después del reinicio. Las 40 filas completas 68 s después. |

Con un heartbeat de 600 s, el filtro no notó una desconexión de 200 s. Lo bajamos a 60 s y fijamos el límite de cada llamada a SEACE y a SMTP en 15 s. Así, ninguna tarea dura más que el heartbeat.

## Limitaciones y mejoras

Una caída real tarda en detectarse del orden de dos heartbeats, unos 2 minutos con 60 s. Un heartbeat más corto detectaría antes, pero cerraría conexiones sanas si una tarea dura más que él.

Si SEACE falla o no responde en 15 s, el filtro publica el mensaje con `etapas` y `documentos` vacíos. Solo reintenta ante un 403 o un 429; un fallo de red o un timeout no se reintenta. Una mejora sería distinguir un fallo de red de una respuesta vacía y reintentar solo el primero.

Peor caso de una llamada a SEACE con reintentos: 4 respuestas 403 o 429 seguidas que tarden cerca de 15 s cada una, más 14 s de esperas, son 74 s, más que el heartbeat de 60 s, que dejamos igual. Como pika no atiende heartbeats dentro del callback, RabbitMQ cerraría la conexión y el mensaje se reentregaría: sin pérdida, pero con trabajo repetido. Con un 403 normal, que responde rápido, una llamada dura unos 14 s. Esos reintentos no se activaron contra el SEACE real (no recibimos 403 ni 429 en las pruebas reales); los probamos con respuestas simuladas.

El resumen se entrega al menos una vez: si el servicio muere después de enviar el correo y antes de marcar `notificado=true`, el siguiente ciclo vuelve a enviar esas contrataciones. No forzamos esa ventana en las pruebas. Un candado de PostgreSQL evita que el ciclo automático y `--ahora` envíen a la vez.

La automatización corre solo mientras Docker y la PC estén encendidos. El script original corría en GitHub Actions. Si la PC estuvo apagada, el resumen recupera el horario vencido al encender, pero no envía mientras esté apagada. Una mejora sería llevar el sistema a GitHub Actions o a un servidor para tener el envío 24/7.

Para estos horarios, la hora de Lima es UTC-5 fijo (Perú no tiene horario de verano).

Hay un solo RabbitMQ, un solo PostgreSQL, un solo notificador y una sola instancia de `resumen` (no está pensado para varias). Probamos fallos de un servicio a la vez, y el de red solo con una réplica del filtro. No hay clúster ni réplicas de la base de datos.

La API tiene un único usuario, definido por variables de entorno, y sirve por HTTP sin cifrar. El token no se puede revocar ni renovar. Para un despliegue real habría que usar HTTPS y una tabla de usuarios.

Los valores por defecto de `common/config.py` para RabbitMQ y PostgreSQL son de desarrollo, y `.env.example` trae contraseñas de demostración para ambos. Fuera de una máquina local hay que cambiarlos, y conviene que el código falle si faltan en vez de usar un valor por defecto.

Las pruebas se ejecutan a mano. No hay integración continua.
