# SEACE Monitor distribuido

Proyecto final de Sistemas Distribuidos (UNAC, 2026B). Partimos de un script secuencial que consulta el buscador de contrataciones del SEACE, filtra las que nos interesan y envía un correo. Lo separamos en servicios que se comunican por RabbitMQ y guardan el resultado en PostgreSQL. Todo corre en local con Docker Compose.

El script original está en https://github.com/DevDataRider/seace-monitor.

## Arquitectura

```mermaid
flowchart LR
    S["SEACE<br/>(datos_demo/ en modo demo)"] --> C[colector]
    subgraph MQ["RabbitMQ"]
        N[["cola nuevas"]]
        F[["cola filtradas"]]
        DN[["nuevas.dlq"]]
        DF[["filtradas.dlq"]]
    end
    C --> N
    N --> F1[filtro 1]
    N --> F2[filtro 2]
    F1 --> F
    F2 --> F
    F --> NO[notificador]
    NO --> PG[("PostgreSQL")]
    NO --> M["correo SMTP<br/>(log en modo demo)"]
    N -. "3 fallos" .-> DN
    F -. "3 fallos" .-> DF
    U[cliente] -- "JWT" --> A["API FastAPI"]
    A --> PG
    A -. "/estado" .-> MQ
```

Los servicios solo se comunican por red: AMQP entre ellos y RabbitMQ, SQL hacia PostgreSQL, HTTP hacia la API. Cada uno corre en su contenedor y copia dentro de la imagen el código común de `common/`. No hay volúmenes compartidos.

Las reglas de mensajería son las mismas en todos los servicios. Las colas son durables y los mensajes persistentes. El ACK es manual y el prefetch es 1. Un mensaje se reintenta 3 veces y después va a la cola `.dlq` de su cola. El reintento se publica antes de hacer ACK, así que si un proceso muere en medio puede haber un duplicado, pero no una pérdida. La conexión se reabre con espera exponencial (2, 4, 8, 16 s…) cuando RabbitMQ o PostgreSQL no responden.

Para que no se envíe dos veces el mismo correo, el notificador hace `INSERT ... ON CONFLICT DO NOTHING` sobre `id_contrato` y envía el correo solo si la fila es nueva. El orden es: insertar sin confirmar, enviar el correo, confirmar la transacción y hacer ACK. Si el correo falla, se deshace el insert y el mensaje se reintenta, así que el correo no se pierde. Si el proceso muere después de enviar y antes de confirmar, el correo puede repetirse.

## Servicios

| Servicio | Qué hace | Cola | Puerto |
|---|---|---|---|
| colector | Descarga las contrataciones (o lee `datos_demo/`), las normaliza al mensaje JSON y las publica. Repite cada `COLECTOR_INTERVALO_SEGUNDOS`. | publica en `nuevas` | ninguno |
| filtro (2 réplicas) | Aplica palabras clave, estado «Vigente» y solo cotizables. Descarta el resto con ACK y un log. A las que pasan les agrega etapas y documentos. | consume `nuevas`, publica en `filtradas` | ninguno |
| notificador | Guarda en PostgreSQL y envía el correo si la fila es nueva. | consume `filtradas` | ninguno |
| api | `POST /login` (devuelve un JWT), `GET /contrataciones` (protegido, con `limite` y `desplazamiento`) y `GET /estado` (revisa PostgreSQL y RabbitMQ). | ninguna | 8000 |
| rabbitmq | Broker AMQP y panel de administración. | | 15672 (panel) |
| postgres | Tabla `contrataciones`, creada con `sql/init.sql`. | | no se publica al host |

El mensaje JSON lleva `id_contrato`, `descripcion`, `entidad`, `estado`, `cotizar`, `etapas`, `documentos` y `ts`. El colector manda `etapas` y `documentos` vacíos y el filtro los completa, para hacer las llamadas a SEACE solo para lo que pasa el filtro.

## Cómo correrlo

Necesitamos Docker con Compose v2. Para las pruebas también Python 3 con `requests`.

```
cp .env.example .env
python -c "import secrets; print(secrets.token_urlsafe(32))"
```

El segundo comando genera un secreto. Lo ejecutamos dos veces y pegamos los resultados en `JWT_SECRET` y `API_PASSWORD` de `.env`. La API no arranca si están vacíos. Después:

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

Para apagar usamos `docker compose down`. Con `-v` también se borra el volumen de PostgreSQL.

## Modo demo

Con `MODO_DEMO=1` (el valor de `.env.example`) el colector lee `datos_demo/contrataciones.json`, que tiene 15 registros. El filtro no llama a SEACE: toma etapas y documentos de ese mismo archivo y espera 0,2 s por mensaje (`FILTRO_PAUSA_DEMO` en `compose.yml`) para simular la latencia de las llamadas HTTP. El notificador no usa SMTP: escribe una línea `[CORREO]` en su log (`docker compose logs notificador`).

De los 15 registros pasan el filtro 8. Uno de ellos, `DEMO-011`, está duplicado a propósito, así que la tabla queda con 7 filas y el log con 7 correos. Eso lo comprueba `tests/dia3_notificador_api.py`.

Con `MODO_DEMO=0` el sistema usa SEACE y SMTP real, con las variables `SMTP_*` y `EMAIL_*`. No probamos este modo: no hicimos llamadas reales a SEACE ni enviamos correos reales.

## Pruebas

Las pruebas viven en `tests/`, usan `assert` y escriben una línea `OK` o `FALLO` (`FALLÓ` en `dia4_fallos.py`) por cada comprobación. Se corren desde la raíz del repositorio, por ejemplo `python tests/dia2_filtro.py`. Las que usan Docker levantan lo que necesitan y lo apagan al terminar. `dia1` y `dia2` leen `.env` o, si no existe, `.env.example`. Las demás leen `.env`.

| Prueba | Qué comprueba | Peso |
|---|---|---|
| `colector_orden.py` | El colector descarga antes de abrir la conexión AMQP y la cierra antes de dormir. Simula `pika`. | Instantánea, sin Docker |
| `dia1_colector.py` | `nuevas` recibe los 15 mensajes de demo. | Unos minutos |
| `dia2_filtro.py` | Con 2 réplicas, `filtradas` recibe solo lo que pasa el filtro, ambas réplicas procesan y un mensaje inválido llega a `nuevas.dlq` tras 3 intentos. | Unos minutos |
| `dia3_notificador_api.py` | Filas únicas, un correo por contratación, `/login`, JWT, 401 y `/estado`. Termina con `down -v`. | Unos minutos |
| `carga.py` | 500 mensajes con 1 y 2 réplicas, 3 corridas cada una, más una línea base secuencial. Guarda `tests/resultados/carga.csv` y `carga.md`. | Pesada: más de 10 minutos |
| `dia4_fallos.py [escenario]` | Cinco escenarios de fallos: `notificador`, `filtro`, `red`, `bd` y `broker`. Se puede correr uno solo. Usa `tests/compose.fallos.yml` (pausa de 1 s). Guarda `tests/resultados/fallos.md`. | Pesada: más de 10 minutos en total |

Las pruebas `dia3`, `carga` y `dia4_fallos` ejecutan `docker compose down -v` al empezar y al terminar, así que borran el volumen de PostgreSQL de este proyecto.

## Variables de entorno

Están en `.env.example`. Dejamos vacías las que son secretos y las que dependen de una cuenta de correo.

| Variable | Para qué sirve |
|---|---|
| `MODO_DEMO` | 1 usa `datos_demo/` y escribe el correo en el log. 0 usa SEACE y SMTP. |
| `RABBITMQ_USER`, `RABBITMQ_PASSWORD` | Credenciales de RabbitMQ (secreto). |
| `RABBITMQ_HOST`, `RABBITMQ_PORT`, `RABBITMQ_MGMT_PORT` | Dirección del broker y puerto del panel. |
| `COLA_NUEVAS`, `COLA_FILTRADAS` | Nombres de las colas. |
| `RABBITMQ_HEARTBEAT` | Heartbeat de los consumidores, en segundos (60). |
| `POSTGRES_HOST`, `POSTGRES_PORT`, `POSTGRES_DB`, `POSTGRES_USER` | Conexión a PostgreSQL. |
| `POSTGRES_PASSWORD` | Contraseña de PostgreSQL (secreto). |
| `COLECTOR_INTERVALO_SEGUNDOS` | Pausa entre ciclos del colector (300). |
| `SEACE_BASE`, `SEACE_PATH` | Dirección del buscador del SEACE. Tienen valor por defecto en `common/config.py`. |
| `SEACE_TIMEOUT`, `SMTP_TIMEOUT` | Tiempo máximo de cada llamada HTTP a SEACE y de la conexión SMTP, en segundos (15). |
| `SMTP_HOST`, `SMTP_PORT`, `EMAIL_DESTINO`, `EMAIL_REMITENTE` | Envío de correo en modo real. |
| `EMAIL_PASSWORD` | Contraseña del correo remitente (secreto). |
| `API_PORT`, `API_USUARIO` | Puerto de la API y usuario de `/login`. |
| `API_PASSWORD` | Contraseña de `/login` (secreto, obligatoria). |
| `JWT_SECRET` | Clave con la que se firma el JWT (secreto, obligatoria). |
| `JWT_EXPIRA_MINUTOS` | Duración del token (60). |

`FILTRO_PAUSA_DEMO` se define directamente en `compose.yml` (0,2 s) y `tests/compose.fallos.yml` lo sube a 1 s.

## Resultados

Los detalles y las corridas individuales están en `tests/resultados/`.

Carga (`carga.md`): publicamos 500 mensajes y medimos hasta que `filtradas` los tiene todos. Con 1 réplica la mediana de 3 corridas fue 106,80 s (4,68 mensajes/s). Con 2 réplicas fue 51,90 s (9,63 mensajes/s). Un script secuencial que espera lo mismo por mensaje tardó 100,45 s (4,98 mensajes/s). Dos réplicas fueron 2,06 veces más rápidas que una. Una réplica quedó algo por debajo de la línea base, y lo atribuimos al costo de entregar y confirmar cada mensaje en RabbitMQ, que el script secuencial no paga. No lo medimos por separado. La primera corrida con 1 réplica tardó 130,19 s y no sabemos por qué. La pausa de 0,2 s por mensaje es un supuesto: representa las dos llamadas HTTP a SEACE que hace el script original por contratación, a unos 100 ms cada una. No medimos la latencia real de SEACE. Como esa espera no usa CPU, no probamos qué pasa con trabajo de CPU real ni con 3 o más réplicas.

Fallos (`fallos.md`): en cada escenario publicamos 40 mensajes con ids únicos y provocamos el fallo con el sistema en marcha. En los cinco quedaron las 40 filas en PostgreSQL, ninguna sin su correo en el log y ningún id perdido. Cada escenario se ejecutó una vez.

| Escenario | Lo que medimos |
|---|---|
| Notificador parado | `filtradas` acumuló 40 mensajes persistentes y al arrancar el notificador se entregaron los 40. |
| Una réplica del filtro muerta | RabbitMQ contó 1 mensaje reentregado y la otra réplica terminó el trabajo. |
| Filtro desconectado de la red | Detectó la caída a los 120 s, reintentó con esperas de 2, 4 y 8 s y retomó al volver la red. Hubo 1 publicación repetida en `filtradas`. |
| PostgreSQL reiniciado | El notificador falló un mensaje, reconectó y terminó. |
| RabbitMQ reiniciado | Filtro y notificador reconectaron con esperas de 2, 4, 8 y 16 s. |

Con un heartbeat de 600 s, el filtro no notó una desconexión de 200 s. Lo bajamos a 60 s y fijamos el límite de cada llamada a SEACE y a SMTP en 15 s. Así, ninguna tarea dura más que el heartbeat.

## Limitaciones y mejoras

Una caída real tarda en detectarse del orden de dos heartbeats, unos 2 minutos con 60 s. Un heartbeat más corto detectaría antes, pero cerraría conexiones sanas si una tarea dura más que él.

Si SEACE falla o no responde en 15 s, el filtro publica el mensaje con `etapas` y `documentos` vacíos en vez de reintentarlo. Una mejora sería distinguir un fallo de red de una respuesta vacía y reintentar solo el primero.

El correo se entrega al menos una vez: puede repetirse si el notificador muere entre enviarlo y confirmar la fila. En los escenarios de fallos no vimos correos repetidos, pero tampoco forzamos esa ventana.

Hay un solo RabbitMQ, un solo PostgreSQL y un solo notificador. Probamos fallos de un servicio a la vez, y el de red solo con una réplica del filtro. No hay clúster ni réplicas de la base de datos.

La API tiene un único usuario, definido por variables de entorno, y sirve por HTTP sin cifrar. El token no se puede revocar ni renovar. Para un despliegue real habría que usar HTTPS y una tabla de usuarios.

Los valores por defecto de `common/config.py` para RabbitMQ y PostgreSQL son de desarrollo, y `.env.example` trae contraseñas de demostración para ambos. Fuera de una máquina local hay que cambiarlos, y conviene que el código falle si faltan en vez de usar un valor por defecto.

Las pruebas se ejecutan a mano. No hay integración continua.
