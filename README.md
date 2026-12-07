# SEACE Monitor distribuido

Proyecto final de **Sistemas Distribuidos 2026B (UNAC)**. Convierte el script secuencial
[SEACE Monitor](https://github.com/DevDataRider/seace-monitor) en un sistema de microservicios
con mensajería, todo local con Docker Compose.

```
[Colector] → cola "nuevas" → [Filtro ×2] → cola "filtradas" → [Notificador] → SMTP
                         RabbitMQ (AMQP)                            │
                                              PostgreSQL ◄──────────┴── [API FastAPI + JWT]
```

## Estado
- [ ] Día 1: Compose (RabbitMQ + PostgreSQL), `common/`, colector (modo demo)
- [ ] Día 2: filtro con réplicas, reintentos y DLQ
- [ ] Día 3: notificador idempotente + API con JWT
- [ ] Día 4: pruebas 1–7

## Uso (cuando exista el compose)
```
cp .env.example .env
docker compose up --build --scale filtro=2
```
