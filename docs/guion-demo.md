# Guion de la demo (unos 5 minutos)

La demo completa está en `docs/demo.sh`: una sola terminal, ocho pasos y una pausa «Enter para continuar» entre cada uno. Cada paso imprime un título que dice qué se está mostrando. Se corre desde Git Bash:

```
bash docs/demo.sh
```

Los datos que se citan abajo salen de las corridas de `docs/demo.sh`, de `tests/resultados/fallos.md` y de `tests/resultados/carga.md`. Lo que no se midió se dice como tal. Lo que no miramos con los ojos es la interfaz web del panel de RabbitMQ: los números de colas y consumidores salen de su API de gestión y de `rabbitmqctl`.

## Antes de empezar (no cuenta en los 5 minutos)

1. Empezar unos 10 minutos antes: la primera construcción de imágenes y el arranque de RabbitMQ y PostgreSQL tardan.
2. Docker Desktop encendido. El script ya hace `docker compose down -v` al principio y al final, pero entre repeticiones hay que dejarlo terminar o correr `docker compose down -v` a mano.
3. `.env` con `JWT_SECRET` y `API_PASSWORD` rellenados (ver README). El script los lee sin mostrarlos. **No abrir `.env` en pantalla.**
4. Elegir la variante del correo (ver más abajo) y dejar `CORREO_REAL` en `.env` como corresponda.
5. Opcional: el navegador con http://localhost:15672 abierto. El usuario es `seace` (el valor de `RABBITMQ_USER` en `.env`, no `guest`) y la contraseña es `RABBITMQ_PASSWORD`. El panel no es necesario para el script.

## Variantes de la demo

- **Variante A, correo real (`CORREO_REAL=1`)**: en `.env` también van `SMTP_HOST=smtp.gmail.com`, `SMTP_PORT=465`, `EMAIL_REMITENTE`, `EMAIL_DESTINO` y `EMAIL_PASSWORD` (contraseña de aplicación). En el paso 4 llega a la bandeja un correo HTML con las 7 contrataciones de demo; tener Gmail abierto en el navegador. En nuestra prueba con esos 7 datos el envío tardó unos 3 s.
- **Variante B, plan B (`CORREO_REAL=0`)**: no se envía nada. En el paso 4 se ve en la terminal UNA línea `[CORREO] resumen | 7 contrataciones | ids`. Usarla si no hay internet o falla Gmail.

**Por qué el resumen va antes del lote:** Gmail recorta los correos HTML muy largos (muestra «Ver mensaje completo» y oculta el final). Con el lote de 200 el correo tendría 207 filas con su cronograma y sus documentos y saldría recortado. Por eso la demo manda el resumen cuando solo están las 7 de demo, y después del lote solo muestra filas, colas y API. Las 200 del lote quedan con `notificado=false`: saldrían en el siguiente resumen automático.

## Los pasos de `docs/demo.sh`

Los tiempos son aproximados y suman unos 5 minutos si se habla con fluidez. Los pasos 1 y 2 incluyen espera real de la máquina: mientras corren, explicar la arquitectura.

### Pasos 1 y 2: levantar y esperar a las dos réplicas (0:00 a 1:15)

El script hace `docker compose down -v`, luego `docker compose up --build -d --scale filtro=2` y espera, preguntándole a la API del panel de RabbitMQ, a que la cola `nuevas` tenga 2 consumidores. No se conforma con que los contenedores estén «healthy».

Mostrar: el mensaje «OK: la API del panel reporta 2 consumidores en 'nuevas'».

Decir:
- **Middleware**: RabbitMQ es el middleware de mensajería. Desacopla a los servicios: cada uno es un contenedor y se hablan solo por red.
- **Sockets/TCP**: la comunicación es AMQP sobre TCP (puerto 5672) entre servicios y broker, y SQL sobre TCP (5432) hacia PostgreSQL, dentro de la red `seace_net`. Solo se publican al host el panel (15672) y la API (8000).
- Los servicios reintentan la conexión con espera exponencial (2, 4, 8 s…) si el broker aún no acepta conexiones.

### Paso 3: estado de los contenedores (1:15 a 1:45)

El script ejecuta `docker compose ps`.

Mostrar: ocho contenedores en marcha: rabbitmq, postgres, colector, notificador, resumen, api y dos de filtro.

Decir (**productor-consumidor**): el colector (productor) publica en `nuevas`; el filtro (consumidor y a la vez productor) pasa lo que sirve a `filtradas`; el notificador (consumidor) guarda en PostgreSQL; el resumen envía el correo; la API lee de PostgreSQL. En modo demo no se llama a SEACE.

### Paso 4: las 7 de demo y el disparo manual del resumen (1:45 a 2:45)

El script espera a que aparezcan las 7 contrataciones de demo en PostgreSQL y muestra que están pendientes de correo (`notificado=false`). Luego ejecuta dos veces `docker compose exec -T resumen python resumen.py --ahora`.

Mostrar:
- Primer disparo: UNA sola línea `[CORREO] resumen | 7 contrataciones | …` (variante B) o «resumen enviado a …» y el correo en la bandeja (variante A). Después, «Resumen manual: 7 contrataciones enviadas».
- Segundo disparo: «Sin pendientes: no se envía nada». Pendientes ahora: 0.

Decir:
- **Consistencia**: de los 15 registros de demo pasan el filtro 8, pero uno (`DEMO-011`) está repetido a propósito: PostgreSQL lo ignora por `ON CONFLICT DO NOTHING` y quedan 7 filas. Guardar y avisar son pasos separados.
- **Tolerancia a fallos**: en producción el resumen sale solo a las 8:00 y a las 16:00 (hora de Lima). Si la PC estaba apagada, al encender detecta el horario vencido y envía lo pendiente. `notificado=true` se guarda solo después de enviar bien; si el SMTP falla, los pendientes se conservan y se reintenta en el siguiente ciclo (lo comprueba `tests/dia5_resumen.py`).
- Es UN solo correo con una tabla, como el script original, y no uno por contratación.

### Paso 5: lote de 200 y caída de una réplica (2:45 a 4:00)

El script publica 200 mensajes con `docs/publicar_lote_demo.py` y, a los 8 s, mata la réplica `filtro-2` con `docker stop -t 0` (equivale a matar el proceso sin avisar; Docker no la reinicia). Luego espera de verdad a que haya 207 filas en PostgreSQL (7 de demo y 200 del lote). No hay segundo resumen en este paso.

Mostrar: la línea «Matando …filtro-2» y, al final, «OK: 207 filas en PostgreSQL: no se perdió ningún mensaje…». La publicación por HTTP, mensaje a mensaje, es la parte más lenta del lote.

Decir:
- **Replicación**: son dos réplicas del mismo servicio que leen de la misma cola (consumidores competidores). RabbitMQ entrega un mensaje a la vez a cada una (prefetch 1). Medimos 106,80 s con una réplica y 51,90 s con dos para 500 mensajes (`tests/carga.py`, 2,06 veces más rápido). La pausa de 0,2 s por mensaje simula la latencia de las llamadas a SEACE: es un supuesto, no la medimos.
- **Tolerancia a fallos**: el mensaje que la réplica muerta tenía sin confirmar vuelve a la cola y lo procesa la otra. En `tests/dia4_fallos.py` (escenario `filtro`) RabbitMQ contó 1 mensaje reentregado y las 40 filas llegaron 35 s después del fallo.
- **Consistencia**: si un mensaje se repitiera, PostgreSQL lo ignora por `ON CONFLICT DO NOTHING` y no queda una fila duplicada.

### Paso 6: estado de las colas (4:00 a 4:20)

El script ejecuta `rabbitmqctl list_queues name messages consumers`.

Mostrar: `nuevas` y `filtradas` con 0 mensajes; `nuevas.dlq` y `filtradas.dlq` con 0; `nuevas` con 1 consumidor (la réplica que sigue viva) y `filtradas` con 1 (el notificador).

Decir: las colas son durables, los mensajes persistentes y el ACK es manual. Un mensaje que falla 3 veces va a la cola `.dlq`. Tras la caída de la réplica no se perdió nada.

### Paso 7: filas en la API (4:20 a 5:00)

El script espera a que `/estado` responda 200 y muestra: `/contrataciones` sin token → 401, `/login` (el token se recibe pero no se imprime) y `/contrataciones` con token → 200. Termina con el conteo: 207 filas, 7 ya enviadas y 200 pendientes del próximo resumen.

Decir (**HTTP**): la API es REST sobre HTTP. El JWT va en la cabecera `Authorization: Bearer`; está firmado con una clave de variable de entorno y vence a los 60 minutos. La API solo lee de PostgreSQL.

### Paso 8 y cierre (5:00)

El script ejecuta `docker compose down -v` y termina con «Demo terminada».

Decir: con un heartbeat de 600 s el filtro no detectaba una caída de red; lo bajamos a 60 s. Ahora tarda unos 2 minutos en notarla (122 s en la prueba), y eso queda como limitación. La automatización corre solo mientras Docker y la PC estén encendidos: el script original corría en GitHub Actions. Las demás limitaciones están en el README.

## Notas

- Si la demo pasa de 5 minutos desde el `up`: el colector, en modo demo, vuelve a publicar los 15 registros cada 300 s (`COLECTOR_INTERVALO_SEGUNDOS`). PostgreSQL ignora los repetidos por `ON CONFLICT`, así que no aparecen filas ni correos nuevos. Sirve de ejemplo de idempotencia.
- `docs/publicar_lote_demo.py` publica siempre los mismos ids, de `LOTE-0000` a `LOTE-0199`. Por eso el script empieza con `down -v`: un segundo lote sin borrar el volumen no añadiría filas, y el conteo de 207 no probaría nada.
- Si hay que repetir la demo, correr de nuevo `bash docs/demo.sh` (ya empieza con `down -v`).

## Si algo falla durante la demo

- Una réplica del filtro no aparece: `docker compose ps -a` y `docker compose logs filtro`.
- La API no arranca: casi siempre `JWT_SECRET` o `API_PASSWORD` vacíos en `.env`. Se ve en `docker compose logs api`.
- El paso 4 no envía con `CORREO_REAL=1`: el comando termina con error y las contrataciones siguen pendientes. Ver el motivo en la salida o en `docker compose logs resumen` (login rechazado, sin internet, `SMTP_HOST` incorrecto) y reintentar con `--ahora`. Si no se arregla, pasar a la variante B poniendo `CORREO_REAL=0` en `.env` y `docker compose up -d resumen`.
- `bash docs/demo.sh` falla en PowerShell: usar Git Bash.
