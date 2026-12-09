# Guion de la demo (unos 5 minutos)

**Los comandos de este guion no se ejecutaron la noche en que lo escribimos.** Las partes que ya medimos en pruebas están marcadas con su archivo. Lo demás son los resultados que esperamos y hay que ensayarlo antes de la presentación.

Los comandos son para Git Bash o WSL, desde la raíz del repositorio. Hacen falta dos terminales abiertas: la 1 para correr el sistema y la 2 para el paso 4.

## Antes de empezar (no cuenta en los 5 minutos)

1. `.env` con `JWT_SECRET` y `API_PASSWORD` rellenados (ver README).
2. Docker Desktop encendido y sin el sistema levantado: `docker compose down -v`.
3. Navegador con http://localhost:15672 listo. El usuario y la contraseña son `RABBITMQ_USER` y `RABBITMQ_PASSWORD` de `.env`.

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

Mostrar: las colas `nuevas`, `filtradas`, `nuevas.dlq` y `filtradas.dlq`, todas durables. Abrir `nuevas` y buscar la sección Consumers: deberían aparecer las dos réplicas del filtro. Esto último no lo verificamos en el panel, solo por logs (`tests/dia2_filtro.py`).

Decir: los mensajes son persistentes y el ACK es manual. Si un mensaje falla 3 veces va a la cola `.dlq`.

Para ver el resultado de los 15 mensajes de demo:

```
docker compose logs notificador | grep "\[CORREO\]"
```

Esperado: 7 líneas, una por contratación. De los 15 registros pasan el filtro 8, y `DEMO-011` está repetido, así que queda una sola fila. Eso lo comprueba `tests/dia3_notificador_api.py`.

## 3. Reparto entre las dos réplicas (2:00 a 3:00)

Con solo 15 mensajes el reparto dura un par de segundos, así que publicamos un lote de 200 y miramos el panel mientras se procesa:

```
python docs/publicar_lote_demo.py 200
docker compose logs filtro | grep "publicado en" | cut -d'|' -f1 | sort | uniq -c
```

Mostrar: en el panel, `nuevas` baja y `filtradas` sube. El segundo comando cuenta cuántos mensajes publicó cada réplica. Esperamos números parecidos (en `tests/dia2_filtro.py` fueron 24 y 24 de 48 mensajes, y en `tests/carga.py` 2 réplicas fueron 2,06 veces más rápidas que 1). Con 200 mensajes y 0,2 s por mensaje debería tardar unos 20 segundos.

Decir: es el patrón de consumidores competidores. Las dos réplicas leen de la misma cola y RabbitMQ entrega un mensaje a la vez a cada una (prefetch 1). Medimos 106,80 s con una réplica y 51,90 s con dos para 500 mensajes. La pausa de 0,2 s por mensaje simula la latencia de las llamadas HTTP a SEACE. Es un supuesto y no la medimos.

## 4. Matar una réplica (3:00 a 4:00)

En la terminal 2, con el comando ya escrito, a los 5 u 8 segundos de lanzar el lote del paso 3:

```
docker compose ps filtro
docker stop -t 0 seace-monitor-distribuido-filtro-2
docker compose logs --tail 5 filtro
```

El nombre del contenedor sale de `docker compose ps`: ajustarlo si es distinto. `docker stop -t 0` equivale a matar el proceso sin avisar y, al ser una parada manual, Docker no la reinicia.

Mostrar: solo `filtro-1` sigue escribiendo líneas `publicado en`. Después, cuando termine el lote:

```
docker compose exec postgres sh -c 'psql -U $POSTGRES_USER -d $POSTGRES_DB -c "select count(*) from contrataciones"'
```

Esperado: 207 filas (7 de demo y 200 del lote), sin ninguna perdida.

Decir: el mensaje que la réplica muerta tenía sin confirmar vuelve a la cola y lo procesa la otra. En `tests/dia4_fallos.py` (escenario `filtro`) RabbitMQ contó 1 mensaje reentregado y quedaron las 40 filas. Si el mensaje se repitiera, PostgreSQL lo ignora por `ON CONFLICT` y no se envía otro correo.

## 5. Login y consulta a la API (4:00 a 5:00)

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
