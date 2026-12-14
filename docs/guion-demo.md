# Guion de la demo (unos 5 minutos)

**Este guion se ensayó el 2026-12-13** (pasos 1 a 4 y cierre), con los resultados reales anotados en cada paso. El ensayo ejecutó el reparto y la caída en dos corridas separadas; la corrida única del paso 3 es la fusión de ambas y está por probar tal cual. Lo que además medimos en pruebas automáticas está marcado con su archivo. Lo único que no se miró con los ojos en el ensayo es la interfaz web del panel: los datos de colas y consumidores salieron de la misma API de gestión que usa el panel.

Los comandos son para Git Bash o WSL, desde la raíz del repositorio. Hacen falta dos terminales abiertas: la 1 para correr el sistema y la 2 para matar la réplica en el paso 3.

## Antes de empezar (no cuenta en los 5 minutos)

1. `.env` con `JWT_SECRET` y `API_PASSWORD` rellenados (ver README).
2. Docker Desktop encendido y sin el sistema levantado: `docker compose down -v`.
3. Navegador con http://localhost:15672 listo. El usuario es `seace` (el valor de `RABBITMQ_USER` en `.env`, no `guest`) y la contraseña es `RABBITMQ_PASSWORD`.

## 1. Levantar todo (0:00 a 1:00)

```
docker compose up --build -d --scale filtro=2
docker compose ps
```

Mostrar: siete contenedores en marcha (rabbitmq, postgres, colector, notificador, api y dos de filtro).

Decir: cada servicio es un contenedor distinto y se hablan solo por la red. El colector publica en `nuevas`, el filtro (dos réplicas) pasa lo que sirve a `filtradas`, el notificador guarda en PostgreSQL y envía el correo, y la API lee de PostgreSQL. En modo demo no se llama a SEACE ni se envía correo real.

Si el arranque tarda, es la carrera entre el healthcheck y el broker: los servicios reintentan solos con espera 2, 4, 8 s. Lo vimos en los logs de las pruebas (`tests/resultados/fallos.md`).

## 2. Panel de RabbitMQ (1:00 a 2:00)

Abrir http://localhost:15672, pestaña Queues.

Mostrar: las colas `nuevas`, `filtradas`, `nuevas.dlq` y `filtradas.dlq`, todas durables. Abrir `nuevas` y buscar la sección Consumers: aparecen las dos réplicas del filtro. Verificado en el ensayo por la API de gestión: 2 consumidores en `nuevas`, cada uno con ACK manual y prefetch 1 (y por logs en `tests/dia2_filtro.py`). `filtradas` tiene 1 consumidor: el notificador.

Decir: los mensajes son persistentes y el ACK es manual. Si un mensaje falla 3 veces va a la cola `.dlq`.

Para ver el resultado de los 15 mensajes de demo:

```
docker compose logs notificador | grep "\[CORREO\]"
```

Esperado: 7 líneas, una por contratación. De los 15 registros pasan el filtro 8, y `DEMO-011` está repetido, así que queda una sola fila. Eso lo comprueba `tests/dia3_notificador_api.py`.

Ojo si la demo pasa de 5 minutos desde el `up`: el colector, en modo demo, vuelve a publicar los 15 registros cada 300 s (`COLECTOR_INTERVALO_SEGUNDOS`). En ese segundo ciclo el filtro publica 8 líneas `DEMO-` más, pero PostgreSQL las ignora por `ON CONFLICT` y no sale ningún correo nuevo (ensayo: 216 publicaciones en el filtro, 207 filas y 207 correos). Sirve de ejemplo de idempotencia.

## 3. Reparto entre las dos réplicas y caída de una (2:00 a 4:00)

Con solo 15 mensajes el reparto dura un par de segundos, así que publicamos un lote de 200 y, con él en marcha, matamos una réplica. En la terminal 2 se deja escrito el comando de matar (más abajo).

Terminal 1:

```
python docs/publicar_lote_demo.py 200
```

Mostrar en el panel (Queues, cola `nuevas`, sección Consumers): los 2 consumidores. `nuevas` baja y `filtradas` sube. El panel refresca sus estadísticas cada unos 5 s, así que las cifras se mueven a saltos. Todo el lote tarda unos 30 segundos desde que se lanza el script (en el ensayo, 31 s): los 20 s de proceso puro (200 mensajes x 0,2 s / 2 réplicas) más la publicación por HTTP, que va mensaje a mensaje.

Decir: es el patrón de consumidores competidores. Las dos réplicas leen de la misma cola y RabbitMQ entrega un mensaje a la vez a cada una (prefetch 1). Medimos 106,80 s con una réplica y 51,90 s con dos para 500 mensajes (`tests/carga.py`, 2,06 veces más rápido). La pausa de 0,2 s por mensaje simula la latencia de las llamadas HTTP a SEACE. Es un supuesto y no la medimos.

Terminal 2, a los 5 u 8 segundos de lanzar el lote (en el ensayo, a los 6 s):

```
docker compose ps filtro
docker stop -t 0 seace-monitor-distribuido-filtro-2
docker compose logs --tail 5 filtro
```

El nombre del contenedor sale de `docker compose ps`; en el ensayo era `seace-monitor-distribuido-filtro-2`. `docker stop -t 0` equivale a matar el proceso sin avisar y, al ser una parada manual, Docker no la reinicia (queda `Exited (137)`, con política `on-failure`).

Mostrar: en los logs, solo `filtro-1` sigue escribiendo líneas `publicado en`. En el panel, `nuevas` debe pasar a 1 consumidor y el contador de reentregas (`redeliver` en la API de gestión) a 1. Ambos valores los vimos por la API al terminar el ensayo, pero no los miramos en la interfaz mientras ocurría: comprobar cómo y cuándo los muestra el panel antes de la presentación. Cuando termine el lote:

```
docker compose logs filtro | grep "publicado en" | grep LOTE- | cut -d'|' -f1 | sort | uniq -c
docker compose exec postgres sh -c 'psql -U $POSTGRES_USER -d $POSTGRES_DB -c "select count(*) from contrataciones"'
```

Esperado: el primer comando suma 200 en total, pero el reparto ya no es parejo porque una réplica murió a mitad (en el ensayo, 169 y 31). Sin matar a nadie, el reparto fue parejo: 108 y 108 en una corrida en la que se contaron también las líneas `DEMO-`. El segundo comando da 207 filas (7 de demo y 200 del lote), sin ninguna perdida.

Decir: el mensaje que la réplica muerta tenía sin confirmar vuelve a la cola y lo procesa la otra. En el ensayo RabbitMQ contó 1 mensaje reentregado y quedaron las 207 filas. En `tests/dia4_fallos.py` (escenario `filtro`) también fue 1 reentrega y quedaron las 40 filas. Si el mensaje se repitiera, PostgreSQL lo ignora por `ON CONFLICT` y no se envía otro correo.

**Si se quiere mostrar el reparto por separado (sin matar nada) y después la caída:** entre los dos hay que hacer `docker compose down -v` y volver a levantar con `docker compose up --build -d --scale filtro=2` (y esperar unos 20 s a que se procesen los 15 de demo). El script publica siempre los mismos ids, de `LOTE-0000` a `LOTE-0199`, así que un segundo lote no añade filas: PostgreSQL ignora los ids repetidos y el conteo de 207 saldría igual aunque se perdiera un mensaje, es decir, la comprobación no probaría nada.

## 4. Login y consulta a la API (4:00 a 5:00)

Sustituir `<API_PASSWORD>` por el valor de `.env` y `<token>` por el que devuelve el login:

```
curl -s -X POST http://localhost:8000/login -H "Content-Type: application/json" -d '{"usuario":"admin","password":"<API_PASSWORD>"}'
curl -s -o /dev/null -w "%{http_code}\n" http://localhost:8000/contrataciones
curl -s "http://localhost:8000/contrataciones?limite=3" -H "Authorization: Bearer <token>"
curl -s http://localhost:8000/estado
```

Mostrar: el login devuelve un token. Sin token, `/contrataciones` responde 401. Con token devuelve 3 contrataciones. `/estado` muestra PostgreSQL y RabbitMQ en `ok`. Esos cuatro comportamientos los comprueba `tests/dia3_notificador_api.py`.

Decir: el JWT está firmado con una clave que sale de una variable de entorno y vence a los 60 minutos. La API solo lee de PostgreSQL.

## Cierre

```
docker compose down -v
```

Decir: con un heartbeat de 600 s el filtro no detectaba una caída de red, y lo bajamos a 60 s. Ahora tarda unos 2 minutos en notarla, y eso queda como limitación. Las demás limitaciones están en el README.

## Si algo falla durante la demo

- Una réplica del filtro no aparece: `docker compose ps -a` y `docker compose logs filtro`.
- La API no arranca: casi siempre `JWT_SECRET` o `API_PASSWORD` vacíos en `.env`. Se ve en `docker compose logs api`.
- `curl` falla en PowerShell: usar Git Bash o `curl.exe` con las comillas escapadas.
