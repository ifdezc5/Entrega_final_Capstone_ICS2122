# Guía del caso base — versión final (frecuencias mínimas + TAT adaptado)

Grupo 11 · P5 Flota carguera · ICS2122. Esta guía explica el caso base **como quedó al final** y, sobre todo, **cómo se agregaron las dos restricciones nuevas** (frecuencias comprometidas y tiempos en tierra adaptados) para que sea comparable con el modelo v4.

**Qué NO tiene el caso base (a propósito):** interchange (transbordo/bodegaje entre vuelos) y las *ventanas* de distribución equilibrada de frecuencias. El enunciado solo exige las frecuencias mínimas semanales; la "distribución equilibrada" la define el modelo v4, no el caso base.

---

## 1. Estructura general (3 fases)

| Fase | Qué hace | Salida |
|---|---|---|
| **Fase 1 – Itinerarios** | Avión por avión (en orden de costo, R1) arma su secuencia de vuelos: opción simple, par de tramos o camino hacia una ruta con frecuencia pendiente (RF3). | `fase1_itinerarios.csv` |
| **Fase 2 – Carga** | Recorre los vuelos por hora de salida y asigna carga según demanda pendiente. | `fase2_vuelos_con_carga.csv` |
| **Fase 3 – Evaluación** | Calcula margen, ocupación, cumplimiento de demanda, frecuencias, utilización. | `kpis_caso_base.csv` |

Archivos de código en `Caso_base/`:
- `greedy_tere.py` — el algoritmo (flags al inicio).
- `red.py` — red de rutas, tiempos en tierra (`tiempo_tierra`), tabla de regreso a base.
- `verificar.py` — verificador independiente de factibilidad.

## 2. Flags (arriba de `greedy_tere.py`)

```python
FRECUENCIAS_MINIMAS = True     # RF1–RF3
BONO_FRECUENCIA     = 250_000  # solo afecta el puntaje de Fase 1
TAT_ADAPTADO        = True     # RT1–RT3
THETA               = 0.90     # umbral "avión lleno"
```

Las carpetas de salida cambian según los flags:

| Flags | Carpeta |
|---|---|
| ninguno | `resultados` |
| frecuencias | `resultados_frecuencias` |
| frecuencias + TAT | `resultados_frecuencias_tat` |
| solo TAT | `resultados_tat` |

Así se pueden comparar corridas sin pisar resultados.

---

## 3. Cómo se agregaron las **frecuencias mínimas** (RF1–RF3)

**Qué exige el enunciado:** 25 rutas con frecuencia semanal mínima (99 vuelos/semana en total). Cuenta cualquier vuelo de esa ruta, con o sin carga.

- **RF1 – Contador.** `frec_min = {(origen, destino): n}` y se descuenta cada vez que se agenda un vuelo de esa ruta (`registrar_frecuencia`).
- **RF2 – Bono.** `bono_frecuencia(o, d)` suma `BONO_FRECUENCIA` (250.000 USD) al puntaje de una opción **solo mientras la ruta tenga frecuencias pendientes**. Una vez cumplidas, el bono vale 0. El bono **solo** orienta la decisión de Fase 1: **nunca se descuenta ni se suma al margen reportado**.
- **RF3 – Opción "camino".** Con solo el bono quedaba 24/25 (faltaba LAX→BOG), porque el avión no pasaba por el origen de la ruta. Se agregó una tercera opción en Fase 1: si hay una ruta pendiente, construir el camino (reposicionamientos vacíos) hasta su origen y volar la ruta, evaluando el conjunto con el bono.

Ejemplo real (AC-04, SUR), itinerario que cumple LAX→BOG:

```
PTY → LAX  t=152,8   carga 0,0   (reposicionamiento hacia el origen pendiente)
LAX → BOG  t=160,4   carga 41,6  ← cuenta para la frecuencia mínima
BOG → PTY  t=168,9
PTY → LAX  t=171,5
LAX → BOG  t=179,1   carga 22,2  ← el margen es negativo (-24.201), pero se vuela por la frecuencia
```

Resultado: 25/25 rutas y 99/99 vuelos mínimos (antes 92/99). El costo es margen: 5.037.460 → 4.421.985 (≈ −12 %), porque se vuelan rutas poco rentables por compromiso.

---

## 4. Cómo se agregó el **TAT adaptado** (RT1–RT3)

**Regla (igual que el modelo v4 y el verificador):**
- Llega a un aeropuerto técnico (PTY/SID): **50 min**.
- Llega **lleno** y sale **lleno** (carga > 0,90 × capacidad): **90 min**.
- Cualquier otro caso: **70 min**.

El problema: en Fase 1 todavía no se sabe la carga (esa se asigna en Fase 2). Se resolvió con **dos relojes** por avión y una predicción.

- **RT1 – Dos relojes.** El estado del avión pasa de `(aeropuerto, h)` a `(aeropuerto, h_min, h_lleno)`:
  - `h_min` = hora en que podría salir con TAT mínimo (70, o 50 en técnico).
  - `h_lleno` = hora en que podría salir si llegó lleno y sale lleno (90).
  - `listo_despues(destino, llegada, lleno)` devuelve `(llegada + tat_min, llegada + (tat_lleno si lleno else tat_min))`.
- **Predicción de "lleno".** `es_lleno(...)` estima la carga del vuelo como `min(capacidad, demanda pendiente ese día)` y compara con `THETA·cap`. `proxima_salida(h_min, h_lleno, ...)` devuelve la salida y si se espera lleno: si el vuelo siguiente será lleno y el anterior también, espera hasta `h_lleno`.
- **Factibilidad y regreso a base** usan siempre el TAT mínimo (`tat_min`), para no descartar rutas por un supuesto conservador. Los reposicionamientos (R8/R9) también usan el mínimo.
- **RT2 – Actualización de estado.** Antes de descontar demanda (R7) se calcula `lleno_ult` del último tramo; luego `h_min, h_lleno = listo_despues(des_u, lleg_u, lleno_ult)`.
- **RT3 – Tope en Fase 2.** Si la predicción falló (el avión llegó lleno pero salió antes de 90 min y la carga real supera 0,9·cap), Fase 2 **topa la carga a 0,9·cap** para mantener la factibilidad. Se cuentan en los KPIs: "Vuelos topados por tiempo en tierra lleno→lleno" y "toneladas no cargadas por ese tope".

Ejemplo real de 90 min (AC-02, GRU→MAO): llega a las 103,83, sale a las 105,33 con carga 54/54 — la espera lleno→lleno la respeta la Fase 1.
Ejemplo de tope (AC-01, BOG→MIA, t=196,67): el hueco real fue de 70 min, así que la carga se topó a 46,8 t.

Estadística de conexiones en la corrida final:

| Tipo de conexión | N.º | Con la espera esperada |
|---|---|---|
| lleno → lleno | 34 | 31 a 90 min |
| otras | 281 | 252 a 70 min |
| tras PTY/SID | 7 | 7 a 50 min |

13 vuelos topados, 69,0 t no cargadas en total.

---

## 5. Cómo correrlo

```bash
cd Caso_base
python3 greedy_tere.py                    # usa los flags del archivo
python3 verificar.py --frecuencias --tat-adaptado   # verificación con las mismas reglas
```

Usar **los mismos flags** en el verificador que en el greedy. Si se corre sin `--tat-adaptado` sobre una solución con TAT adaptado, aparecen cientos de falsas violaciones (pasó: 252) y además se pisa el CSV de verificación.

Resultado esperado: 0 violaciones.

---

## 6. Resultados

| Versión | Margen (USD) | Vuelos | Aviones | Frec. 99 | Ventanas vacías (de 124) |
|---|---|---|---|---|---|
| Base original | 5.037.460 | 318 | 16 | 92/99 | 16 |
| + frecuencias | 4.421.985 | 340 | 16 | 99/99 | 7 |
| + frecuencias + TAT | **4.376.330** | 336 | 14 | 99/99 | 3 |
| Solo TAT | 5.095.912 | 315 | — | — | — |

KPIs de la versión final: ingreso 16.440.244 · manipulación 448.020 · costo de vuelos 11.615.894 · demanda total 78,90 % (directa 80,77 %) · ocupación 60,01 % · 93 vuelos vacíos de 336 · reposicionamiento 26,10 % de las horas · utilización 42,46 % de las horas disponibles · 14 de 19 aviones.

Comparación con el modelo v4: margen 4.481.415 (sin multas) con gap MIP 18,9 %.

## 7. Cuidados al comparar

- **El greedy es sensible** (dependiente de la trayectoria): cambios mínimos de reglas mueven el margen ±5 %. Un barrido de TAT entre 60 y 120 min dio 3,92–4,42 M sin tendencia. No sobreinterpretar diferencias de 1–2 %.
- Que el caso base (4,38 M) quede cerca del modelo (4,48 M) se explica en buena parte por el gap de 18,9 % del MIP: el modelo no está cerca de su cota (5,26 M).
- Hay una diferencia de 235 USD entre 5.037.460 y el CSV de KPIs de la base original: es el orden de desempate en Fase 2 entre vuelos simultáneos (mismos 318 vuelos).
- Interchange sigue fuera del caso base: el modelo lo usa y el greedy no, y eso sigue sesgando la comparación a favor del modelo.

## 8. Resumen de cómo agregar una restricción nueva a este greedy

1. Definir el **flag** y la carpeta de salida.
2. Decidir **dónde actúa**: Fase 1 (qué se agenda) o Fase 2 (cuánto se carga) — o ambas, como el TAT.
3. Si la regla depende de algo desconocido en Fase 1 (la carga), **predecirlo** y **corregir en Fase 2**.
4. Agregarla al **verificador** con el mismo flag.
5. Correr los 4 escenarios, confirmar 0 violaciones y comparar contra la tabla.
