# Pruebas de fallos y recuperación (día 4, parte B)

Cada escenario usa 40 mensajes sintéticos con ids únicos y pausa del filtro de 1 s (`tests/compose.fallos.yml`). Todo lo de abajo es lo medido o visto en logs en la última ejecución de cada escenario.

## Hallazgo y corrección: heartbeat

En la primera ejecución, con `RABBITMQ_HEARTBEAT=600` (heartbeat negociado según la API de RabbitMQ: 600 s), el escenario `red` falló: durante 200 s de desconexión el filtro no registró la caída ni hizo reintentos. Se aplicó `RABBITMQ_HEARTBEAT=60`, `SEACE_TIMEOUT=15` y `SMTP_TIMEOUT=15` (ninguna tarea del callback dura más que el heartbeat) y se repitieron los escenarios: con esos valores el filtro detecta la caída a los 120 s (ver `red`).

## Escenario `notificador`: OK

| Aspecto | Detalle |
|---|---|
| Qué se rompió | Se detuvo el notificador (docker compose stop) con 40 mensajes publicados en 'nuevas'. |
| Qué se observó | 'filtradas' acumuló 40 mensajes (persistentes: 40) y PostgreSQL tenía 0 filas. |
| Cómo se recuperó | Al arrancar el notificador se entregaron los 40 mensajes acumulados en 1 s. |
| Pérdida | 0 ids sin fila de 40; 0 filas sin notificar tras el resumen |
| Duplicados | 0 publicaciones repetidas en 'filtradas'; 1 resumen(es) enviados por --ahora (se espera 1) |
| Limitaciones | Solo se probó una parada limpia (stop), no un fallo del contenedor; la cola vive en el disco del broker. |

Evidencia (logs):

```
notificador-1  | 2026-12-15 03:36:21,183 [db] Conectado a RabbitMQ
notificador-1  | 2026-12-15 03:36:21,188 [db] Esperando mensajes en 'filtradas'
notificador-1  | 2026-12-15 03:37:13,151 [db] Conectado a RabbitMQ
notificador-1  | 2026-12-15 03:37:13,157 [db] Esperando mensajes en 'filtradas'
```

## Escenario `filtro`: OK

| Aspecto | Detalle |
|---|---|
| Qué se rompió | Se mató (docker stop -t 0, equivale a SIGKILL) una de las 2 réplicas del filtro mientras procesaba. |
| Qué se observó | RabbitMQ contó 1 mensaje(s) reentregado(s) en 'nuevas' (stat 'redeliver'). Réplicas en ejecución al final: 1 de 2 (la mató la prueba, no se reinició). |
| Cómo se recuperó | La réplica restante terminó los mensajes pendientes; las 40 filas llegaron 32 s después del fallo. |
| Pérdida | 0 ids sin fila de 40; ? filas sin notificar tras el resumen |
| Duplicados | 0 publicaciones repetidas en 'filtradas'; ? resumen(es) enviados por --ahora (se espera 1) |
| Limitaciones | El mensaje en vuelo de la réplica muerta no se pierde: RabbitMQ lo reentrega a la otra. Un duplicado en 'filtradas' sería posible si la réplica muriera entre publicar y hacer ACK; el notificador lo absorbe con ON CONFLICT. |

Evidencia (logs):

```
redeliver=1 (stat de la cola 'nuevas' en la API de RabbitMQ)
```

## Escenario `red`: OK

| Aspecto | Detalle |
|---|---|
| Qué se rompió | Se desconectó el filtro de la red (docker network disconnect) en pleno procesamiento. |
| Qué se observó | Desconexión detectada por el filtro a los 120 s. Líneas 'reintento en' nuevas durante la desconexión: 3. Heartbeat negociado según la API de RabbitMQ (s): [60]. |
| Cómo se recuperó | Red reconectada; las 40 filas completas 40 s después. |
| Pérdida | 0 ids sin fila de 40; ? filas sin notificar tras el resumen |
| Duplicados | 1 publicaciones repetidas en 'filtradas'; ? resumen(es) enviados por --ahora (se espera 1) |
| Limitaciones | Heartbeat negociado [60] s; detección medida: 120 s. Una caída real tarda en detectarse del orden de 2 x heartbeat (~2 min con 60 s), no segundos. Si SEACE falla o tarda más de SEACE_TIMEOUT, obtener_detalle/obtener_documentos devuelven [] y el mensaje sale con etapas y documentos vacíos en vez de reintentarse. Solo se probó el filtro con 1 réplica. |

Evidencia (logs):

```
filtro-1  | 2026-12-09 03:07:29,025 [mq] Conexion con RabbitMQ perdida (No activity or too many missed heartbeats in the last 60 seconds); reconectando
filtro-1  | 2026-12-09 03:07:31,038 [mq] RabbitMQ no disponible ([Errno -3] Temporary failure in name resolution); reintento en 2s
filtro-1  | 2026-12-09 03:07:33,045 [mq] RabbitMQ no disponible ([Errno -3] Temporary failure in name resolution); reintento en 4s
filtro-1  | 2026-12-09 03:07:37,053 [mq] RabbitMQ no disponible ([Errno -3] Temporary failure in name resolution); reintento en 8s
filtro-1  | 2026-12-09 03:07:45,078 [mq] Conectado a RabbitMQ
```

## Escenario `bd`: OK

| Aspecto | Detalle |
|---|---|
| Qué se rompió | Se reinició PostgreSQL (docker compose restart postgres) con mensajes en curso. |
| Qué se observó | 'Conectado a Postgres' aparece 2 vez/veces en total (1 = sin reconexión). Mensajes con error en el notificador tras el reinicio: 1. |
| Cómo se recuperó | El notificador reabrió la conexión y las 40 filas llegaron 35 s después del reinicio. |
| Pérdida | 0 ids sin fila de 40; 0 filas sin notificar tras el resumen |
| Duplicados | 0 publicaciones repetidas en 'filtradas'; 1 resumen(es) enviados por --ahora (se espera 1) |
| Limitaciones | Si Postgres cae entre el INSERT y el COMMIT el mensaje no se confirma (ACK) y se reintenta; ON CONFLICT evita filas duplicadas. El correo sale solo en el resumen, después de guardar. |

Evidencia (logs):

```
notificador-1  | 2026-12-15 03:38:09,107 [db] Error procesando mensaje: server closed the connection unexpectedly
notificador-1  | 2026-12-15 03:38:09,126 [db] Postgres no disponible (connection to server at "postgres" (172.18.0.2), port 5432 failed: Connection refused
notificador-1  | 2026-12-15 03:38:11,153 [db] Conectado a Postgres
```

## Escenario `broker`: OK

| Aspecto | Detalle |
|---|---|
| Qué se rompió | Se reinició RabbitMQ (docker compose restart rabbitmq) con mensajes en curso. |
| Qué se observó | Servicios reconectados 34 s después del reinicio. 'Conexion perdida' tras el reinicio: filtro 1, notificador 1. |
| Cómo se recuperó | Ambos servicios reconectaron solos; las 40 filas completas 68 s después del reinicio. |
| Pérdida | 0 ids sin fila de 40; ? filas sin notificar tras el resumen |
| Duplicados | 0 publicaciones repetidas en 'filtradas'; ? resumen(es) enviados por --ahora (se espera 1) |
| Limitaciones | Los mensajes sobreviven porque se publicaron con delivery_mode=2 en colas durables; un broker sin su volumen de datos no los conservaría. |

Evidencia (logs):

```
filtro-1  | 2026-12-09 03:14:00,159 [mq] Conexion con RabbitMQ perdida (Channel is closed.); reconectando
filtro-1  | 2026-12-09 03:14:02,166 [mq] RabbitMQ no disponible (); reintento en 2s
filtro-1  | 2026-12-09 03:14:04,174 [mq] RabbitMQ no disponible (); reintento en 4s
filtro-1  | 2026-12-09 03:14:08,181 [mq] RabbitMQ no disponible (); reintento en 8s
filtro-1  | 2026-12-09 03:14:16,190 [mq] RabbitMQ no disponible (); reintento en 16s
filtro-1  | 2026-12-09 03:14:32,210 [mq] Conectado a RabbitMQ
notificador-1  | 2026-12-09 03:13:59,778 [db] Conexion con RabbitMQ perdida ((320, "CONNECTION_FORCED - broker forced connection closure with reason 'shutdown'")); reconectando
notificador-1  | 2026-12-09 03:14:01,795 [db] RabbitMQ no disponible (); reintento en 2s
notificador-1  | 2026-12-09 03:14:03,802 [db] RabbitMQ no disponible (); reintento en 4s
notificador-1  | 2026-12-09 03:14:07,808 [db] RabbitMQ no disponible (); reintento en 8s
notificador-1  | 2026-12-09 03:14:15,815 [db] RabbitMQ no disponible (); reintento en 16s
notificador-1  | 2026-12-09 03:14:31,849 [db] Conectado a RabbitMQ
```
