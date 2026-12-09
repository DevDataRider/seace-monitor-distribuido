# Prueba de carga del filtro (500 mensajes, pausa simulada 0.2 s por mensaje)

Mediana de 3 corridas por configuracion. Mejora = tiempo de la linea base / tiempo.

| Configuracion | Segundos | Mensajes/s | Mejora vs linea base |
|---|---|---|---|
| Linea base secuencial | 100.45 | 4.98 | 1.00x |
| Filtro, 1 replica | 106.80 | 4.68 | 0.94x |
| Filtro, 2 replicas | 51.90 | 9.63 | 1.94x |

2 replicas vs 1 replica: 2.06x.

## Corridas individuales

| Configuracion | Corrida | Segundos | Mensajes/s |
|---|---|---|---|
| 1 replica(s) | 1 | 130.19 | 3.84 |
| 1 replica(s) | 2 | 106.09 | 4.71 |
| 1 replica(s) | 3 | 106.80 | 4.68 |
| 2 replica(s) | 1 | 51.90 | 9.63 |
| 2 replica(s) | 2 | 51.72 | 9.67 |
| 2 replica(s) | 3 | 53.74 | 9.30 |
