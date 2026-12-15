# Pruebas de fallos y recuperación (día 4, parte B)

Cada escenario usa 40 mensajes sintéticos con ids únicos y pausa del filtro de 1 s (`tests/compose.fallos.yml`). Todo lo de abajo es lo medido o visto en logs en la última ejecución de cada escenario.

## Hallazgo y corrección: heartbeat

En la primera ejecución, con `RABBITMQ_HEARTBEAT=600` (heartbeat negociado según la API de RabbitMQ: 600 s), el escenario `red` falló: durante 200 s de desconexión el filtro no registró la caída ni hizo reintentos. Se aplicó `RABBITMQ_HEARTBEAT=60`, `SEACE_TIMEOUT=15` y `SMTP_TIMEOUT=15` (ninguna tarea del callback dura más que el heartbeat) y se repitieron los escenarios: con esos valores el filtro detecta la caída a los 120 s (ver `red`).

## Escenario `notificador`: OK

| Aspecto | Detalle |
|---|---|
| Qué se rompió | Se detuvo el notificador (docker compose stop) con 40 mensajes publicados en 'nuevas'. |
| Qué se observó | 'filtradas' acumuló 40 mensajes (persistentes: 40) y PostgreSQL tenía 0 filas. |
| Cómo se recuperó | Al arrancar el notificador se entregaron los 40 mensajes acumulados en 3 s. |
| Pérdida | 0 ids sin fila de 40; 0 filas sin notificar tras el resumen |
| Duplicados | 0 publicaciones repetidas en 'filtradas'; 1 resumen(es) enviados por --ahora (se espera 1) |
| Limitaciones | Solo se probó una parada limpia (stop), no un fallo del contenedor; la cola vive en el disco del broker. |

Evidencia (logs):

```
notificador-1  | 2026-12-15 04:12:25,586 [db] Conectado a RabbitMQ
notificador-1  | 2026-12-15 04:12:25,725 [db] Esperando mensajes en 'filtradas'
notificador-1  | 2026-12-15 04:13:16,625 [db] Conectado a RabbitMQ
notificador-1  | 2026-12-15 04:13:16,633 [db] Esperando mensajes en 'filtradas'
```

## Escenario `filtro`: OK

| Aspecto | Detalle |
|---|---|
| Qué se rompió | Se mató (docker stop -t 0, equivale a SIGKILL) una de las 2 réplicas del filtro mientras procesaba. |
| Qué se observó | RabbitMQ contó 1 mensaje(s) reentregado(s) en 'nuevas' (stat 'redeliver'). Réplicas en ejecución al final: 1 de 2 (la mató la prueba, no se reinició). |
| Cómo se recuperó | La réplica restante terminó los mensajes pendientes; las 40 filas llegaron 35 s después del fallo. |
| Pérdida | 0 ids sin fila de 40; 0 filas sin notificar tras el resumen |
| Duplicados | 0 publicaciones repetidas en 'filtradas'; 1 resumen(es) enviados por --ahora (se espera 1) |
| Limitaciones | El mensaje en vuelo de la réplica muerta no se pierde: RabbitMQ lo reentrega a la otra. Un duplicado en 'filtradas' sería posible si la réplica muriera entre publicar y hacer ACK; el notificador lo absorbe con ON CONFLICT. |

Evidencia (logs):

```
redeliver=1 (stat de la cola 'nuevas' en la API de RabbitMQ)
```

## Escenario `red`: OK

| Aspecto | Detalle |
|---|---|
| Qué se rompió | Se desconectó el filtro de la red (docker network disconnect) en pleno procesamiento. |
| Qué se observó | Desconexión detectada por el filtro a los 122 s. Líneas 'reintento en' nuevas durante la desconexión: 3. Heartbeat negociado según la API de RabbitMQ (s): [60]. |
| Cómo se recuperó | Red reconectada; las 40 filas completas 39 s después. |
| Pérdida | 0 ids sin fila de 40; 0 filas sin notificar tras el resumen |
| Duplicados | 1 publicaciones repetidas en 'filtradas'; 1 resumen(es) enviados por --ahora (se espera 1) |
| Limitaciones | Heartbeat negociado [60] s; detección medida: 122 s. Una caída real tarda en detectarse del orden de 2 x heartbeat (~2 min con 60 s), no segundos. Si SEACE falla o tarda más de SEACE_TIMEOUT, obtener_detalle/obtener_documentos devuelven [] y el mensaje sale con etapas y documentos vacíos en vez de reintentarse. Solo se probó el filtro con 1 réplica. |

Evidencia (logs):

```
filtro-1  | 2026-12-15 04:17:37,308 [mq] Conexion con RabbitMQ perdida (No activity or too many missed heartbeats in the last 60 seconds); reconectando
filtro-1  | 2026-12-15 04:17:39,327 [mq] RabbitMQ no disponible ([Errno -3] Temporary failure in name resolution); reintento en 2s
filtro-1  | 2026-12-15 04:17:41,334 [mq] RabbitMQ no disponible ([Errno -3] Temporary failure in name resolution); reintento en 4s
filtro-1  | 2026-12-15 04:17:45,346 [mq] RabbitMQ no disponible ([Errno -3] Temporary failure in name resolution); reintento en 8s
filtro-1  | 2026-12-15 04:17:53,379 [mq] Conectado a RabbitMQ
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
notificador-1  | 2026-12-15 04:19:19,558 [db] Error procesando mensaje: server closed the connection unexpectedly
notificador-1  | 2026-12-15 04:19:22,946 [db] Postgres no disponible (could not translate host name "postgres" to address: Name or service not known
notificador-1  | 2026-12-15 04:19:24,973 [db] Conectado a Postgres
```

## Escenario `broker`: OK

| Aspecto | Detalle |
|---|---|
| Qué se rompió | Se reinició RabbitMQ (docker compose restart rabbitmq) con mensajes en curso. |
| Qué se observó | Servicios reconectados 36 s después del reinicio. 'Conexion perdida' tras el reinicio: filtro 1, notificador 1. |
| Cómo se recuperó | Ambos servicios reconectaron solos; las 40 filas completas 68 s después del reinicio. |
| Pérdida | 0 ids sin fila de 40; 0 filas sin notificar tras el resumen |
| Duplicados | 0 publicaciones repetidas en 'filtradas'; 1 resumen(es) enviados por --ahora (se espera 1) |
| Limitaciones | Los mensajes sobreviven porque se publicaron con delivery_mode=2 en colas durables; un broker sin su volumen de datos no los conservaría. |

Evidencia (logs):

```
filtro-1  | 2026-12-15 04:20:47,782 [mq] Conexion con RabbitMQ perdida (Channel is closed.); reconectando
filtro-1  | 2026-12-15 04:20:49,805 [mq] RabbitMQ no disponible (); reintento en 2s
filtro-1  | 2026-12-15 04:20:51,813 [mq] RabbitMQ no disponible (); reintento en 4s
filtro-1  | 2026-12-15 04:20:55,818 [mq] RabbitMQ no disponible (); reintento en 8s
filtro-1  | 2026-12-15 04:21:03,826 [mq] RabbitMQ no disponible (); reintento en 16s
filtro-1  | 2026-12-15 04:21:19,883 [mq] Conectado a RabbitMQ
notificador-1  | 2026-12-15 04:20:47,748 [db] Conexion con RabbitMQ perdida ((320, "CONNECTION_FORCED - broker forced connection closure with reason 'shutdown'")); reconectando
notificador-1  | 2026-12-15 04:20:49,757 [db] RabbitMQ no disponible (); reintento en 2s
notificador-1  | 2026-12-15 04:20:51,763 [db] RabbitMQ no disponible (); reintento en 4s
notificador-1  | 2026-12-15 04:20:55,769 [db] RabbitMQ no disponible (); reintento en 8s
notificador-1  | 2026-12-15 04:21:03,777 [db] RabbitMQ no disponible (); reintento en 16s
notificador-1  | 2026-12-15 04:21:19,809 [db] Conectado a RabbitMQ
```
