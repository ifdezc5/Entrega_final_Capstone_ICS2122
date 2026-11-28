# Diseño óptimo del itinerario semanal de una flota carguera

Entrega final · ICS2122 Capstone · Pontificia Universidad Católica de Chile · Grupo 11 (Proyecto P5)

Este repositorio contiene los datos, el código y los resultados del informe final. El problema consiste en armar el itinerario semanal de una flota de 19 aviones cargueros que opera para cuatro operadores (AND, BRA, PAC y SUR), de modo de maximizar el margen neto cumpliendo las frecuencias mínimas semanales, los tiempos mínimos en tierra, la mantención y las reglas de operación.

## Contenido

```
data/                  Datos del problema (11 archivos)
Caso_base/             Heurística del caso base y su verificador
Codigos_y_Resultados/  Notebooks del modelo y del análisis de sensibilidad, con sus resultados
Presentación/          Presentación del proyecto (PDF)
figuras_para_overleaf/ Figuras usadas en el informe
```

### data/

| Archivo | Contenido |
|---|---|
| `airports.csv` | Aeropuertos |
| `fleet.csv` | Flota: avión, operador y capacidad de carga |
| `legs_catalog.csv` | Catálogo de tramos operables |
| `traffic_rights.csv` | Derechos de tráfico |
| `cost_params.csv` | Parámetros de costo |
| `landing_fees.csv` | Tasas de aterrizaje |
| `maintenance.csv` | Ventanas de mantención por avión |
| `demand_weekly.csv` | Demanda semanal por par origen-destino |
| `demand_daily.csv` | Demanda por día de la semana (base de las frecuencias diarias) |
| `ops_rules.yaml` | Reglas operativas (inicio de semana, tiempos en tierra, etc.) |
| `interchange_airports.csv` | Aeropuertos donde cada operador puede hacer interchange |

## Caso base

Es una heurística en tres fases (itinerarios por avión, asignación de carga y evaluación). No usa interchange. Está descrita en `Caso_base/guia_caso_base_final.md`.

Para ejecutarlo se necesita Python 3 con `pandas`, `numpy` y `networkx`:

```
cd Caso_base
python cb_base.py
python verificar.py
```

`cb_base.py` escribe los resultados en `Caso_base/resultados_frecuencias_tat/` (itinerarios, vuelos con carga y `kpis_caso_base.csv`). `verificar.py` revisa de forma independiente que la solución sea factible.

## Modelo

El modelo se resuelve por generación de columnas, seguido de una etapa entera (diving, price-and-branch y maestro restringido). Está en el notebook `Codigos_y_Resultados/Codigo metodología.ipynb`.

- Requiere Gurobi (versión 14.0) con licencia vigente, además de `pandas`, `numpy` y `numba`.
- Los notebooks fueron ejecutados en Google Colab y leen y escriben en la carpeta de Drive `Colab CAPSTONE`. Para correrlos en otro entorno hay que ajustar esa ruta y subir ahí los archivos de `data/`.
- Los resultados del modelo están en `Codigos_y_Resultados/resultados_matodología.zip`.

El análisis de sensibilidad está en `Codigos_y_Resultados/Código análisis de sensibilidad.ipynb` y sus resultados en `resultados_análisis_de_sensibilidad.zip`.

## Resultados principales

| Indicador | Caso base | Modelo |
|---|---|---|
| Margen neto (USD) | 4,38 M | 4,77 M |
| Aviones utilizados | 14 | 11 de 19 |
| Vuelos semanales | 336 | 327 |
| Demanda atendida | 78,9 % | 74,8 % |
| Factor de ocupación | 60,0 % | 64,5 % |
| Horas de reposicionamiento | 26,1 % | 14,1 % |

El margen del modelo descuenta una penalización de USD 140.000 por frecuencias diarias no cumplidas. La cota del solver es 5,76 M (brecha de 24,4 %). El detalle está en el informe.

## Presentación

`Presentación/P3_aviones_cargueros.pdf`
