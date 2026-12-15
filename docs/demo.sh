#!/usr/bin/env bash
# Demo completa del sistema, paso a paso, con una pausa entre cada uno.
# Uso (Git Bash, desde cualquier carpeta):  bash docs/demo.sh
# Las credenciales se leen de .env y NUNCA se muestran en pantalla.
cd "$(dirname "$0")/.." || exit 1

# Lee una variable de .env (quita el \r por si el archivo tiene finales de linea de Windows)
leer() { grep "^$1=" .env | cut -d= -f2- | tr -d '\r'; }
MQ_USER=$(leer RABBITMQ_USER); MQ_PASS=$(leer RABBITMQ_PASSWORD); MQ_PORT=$(leer RABBITMQ_MGMT_PORT)
API_USER=$(leer API_USUARIO); API_PASS=$(leer API_PASSWORD); API_PORT=$(leer API_PORT)
MQ_PORT=${MQ_PORT:-15672}; API_PORT=${API_PORT:-8000}

paso() { echo; echo "=============================================================="; echo "PASO $1: $2"; echo "=============================================================="; }
pausa() { echo; echo -n ">> Enter para continuar... "; read -r _; }
sql() { docker compose exec -T postgres sh -c "psql -U \"\$POSTGRES_USER\" -d \"\$POSTGRES_DB\" -tAc \"$1\"" | tr -d '\r'; }
# Consumidores de 'nuevas' segun la API del panel de RabbitMQ (la misma que usa http://localhost:15672)
consumidores() { curl -s -u "$MQ_USER:$MQ_PASS" "http://localhost:$MQ_PORT/api/queues/%2f/nuevas" | grep -o '"consumers":[0-9]*' | cut -d: -f2; }
# Espera hasta que una condicion (comando) sea verdadera, maximo 180 s
esperar() { for _ in $(seq 90); do eval "$1" && return 0; sleep 2; done; echo "TIEMPO AGOTADO esperando: $2"; return 1; }

paso 1 "Levantar todo desde cero: down -v y up --build con 2 replicas del filtro"
docker compose down -v
docker compose up --build -d --scale filtro=2
pausa

paso 2 "Esperar de verdad a que las 2 replicas del filtro consuman la cola 'nuevas' (no solo 'healthy')"
esperar '[ "$(consumidores)" = "2" ]' "2 consumidores en nuevas" && echo "OK: la API del panel reporta 2 consumidores en 'nuevas'."
pausa

paso 3 "Estado de los contenedores (docker compose ps)"
docker compose ps
pausa

paso 4 "Resumen por correo: 7 contrataciones de demo guardadas con notificado=false y disparo manual (UN solo correo)"
esperar '[ "$(sql "SELECT count(*) FROM contrataciones")" = "7" ]' "7 filas de demo en PostgreSQL"
echo "Filas en PostgreSQL: $(sql 'SELECT count(*) FROM contrataciones') (pendientes de correo: $(sql 'SELECT count(*) FROM contrataciones WHERE NOT notificado'))"
echo "--- primer disparo ---"
docker compose exec -T resumen python resumen.py --ahora 2>&1 | cut -c1-200
echo "--- segundo disparo: ya no hay pendientes ---"
docker compose exec -T resumen python resumen.py --ahora 2>&1 | cut -c1-200
echo "Pendientes de correo ahora: $(sql 'SELECT count(*) FROM contrataciones WHERE NOT notificado')"
pausa

paso 5 "Lote de 200 mensajes y caida de la replica filtro-2 a los 8 s (docker stop -t 0 = SIGKILL)"
python docs/publicar_lote_demo.py 200 &
( sleep 8
  victima=$(docker compose ps --format '{{.Name}}' filtro | grep -- '-2$')
  echo ">>> Matando $victima"; docker stop -t 0 "$victima" >/dev/null ) &
# 7 filas de las contrataciones de demo + 200 del lote; la replica que queda termina el trabajo
esperar '[ "$(sql "SELECT count(*) FROM contrataciones")" = "207" ]' "207 filas en PostgreSQL" \
  && echo "OK: 207 filas en PostgreSQL: no se perdio ningun mensaje aunque murio una replica."
wait
pausa

paso 6 "Estado de las colas (mensajes pendientes y consumidores; las .dlq deben estar en 0)"
docker compose exec -T rabbitmq rabbitmqctl list_queues name messages consumers
pausa

paso 7 "Filas en la API: sin token -> 401, login, con token -> 200"
esperar 'curl -s -o /dev/null -w "%{http_code}" "http://localhost:$API_PORT/estado" | grep -q 200' "API lista"
echo -n "GET /contrataciones sin token:  HTTP "; curl -s -o /dev/null -w "%{http_code}\n" "http://localhost:$API_PORT/contrataciones"
TOKEN=$(curl -s -X POST -H 'Content-Type: application/json' -d "{\"usuario\":\"$API_USER\",\"password\":\"$API_PASS\"}" \
  "http://localhost:$API_PORT/login" | sed -n 's/.*"access_token":"\([^"]*\)".*/\1/p')
[ -n "$TOKEN" ] && echo "POST /login: token recibido (no se muestra)" || echo "POST /login: FALLO"
echo -n "GET /contrataciones con token:  HTTP "; curl -s -o /dev/null -w "%{http_code}\n" -H "Authorization: Bearer $TOKEN" "http://localhost:$API_PORT/contrataciones?limite=100"
# Las 200 del lote quedan pendientes a proposito: saldrian en el siguiente resumen (8:00 o 16:00).
# No se envian ahora porque Gmail recorta los correos HTML muy largos.
echo "Filas en PostgreSQL: $(sql 'SELECT count(*) FROM contrataciones') (ya enviadas: $(sql 'SELECT count(*) FROM contrataciones WHERE notificado'); pendientes del proximo resumen: $(sql 'SELECT count(*) FROM contrataciones WHERE NOT notificado'))"
pausa

paso 8 "Apagar todo y borrar volumenes (down -v)"
docker compose down -v
echo "Demo terminada."
