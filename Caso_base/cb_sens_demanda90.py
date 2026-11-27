# Caso base sensibilizado con DEMANDA MÍNIMA (obliga a atender el 90 % de la demanda).
#
# Mismo caso base de cb_base.py (frecuencias mínimas + tiempos en tierra adaptados), pero la heurística debe
# terminar atendiendo al menos DEMANDA_MIN_PCT de la demanda semanal. Como el greedy decide avión por avión y no
# tiene una restricción global, la exigencia se traduce en un BONO DE SERVICIO: un precio sombra LAMBDA
# (USD por tonelada esperada) que se suma al puntaje de cada tramo en la Fase 1, igual que el bono de frecuencias.
# Se busca el LAMBDA más bajo con el que la corrida completa (Fase 1 + Fase 2) cumple la meta. El bono solo
# orienta la decisión: NUNCA entra al margen reportado, que es el real (ingreso − manipulación − costo de vuelos).
# Si ningún LAMBDA llega a la meta, se reporta la corrida de mayor cobertura y se avisa.
#
#   python3 cb_sens_demanda90.py            # meta 90 %
#   python3 cb_sens_demanda90.py 0.95       # otra meta (0,80 / 0,85 / 0,95 para la frontera margen–servicio)
import sys
import time
from red import preparar_red, tiempo_tierra
from datos import ventanas_aviones, demanda_directa, manipulacion
import math
import networkx as nx
import pandas as pd
from pathlib import Path

### Restricciones que se le agregan al caso base (True = se exigen) ###

# Frecuencias mínimas semanales: cada ruta con min_weekly_freq > 0 debe tener al menos esa
# cantidad de vuelos en la semana. Cuenta cualquier vuelo de la ruta, con o sin carga
# (igual que en el maestro del modelo final).
FRECUENCIAS_MINIMAS = True
BONO_FRECUENCIA = 250_000   # USD por vuelo pendiente que cubre una opción (mismo valor que PENAL_FREQ del modelo)

# Tiempos en tierra adaptados a la carga (igual que el modelo final y su verificador):
#   50 min si el avión llega a una escala técnica (PTY, SID)
#   90 min si llega lleno y sale lleno
#   70 min en el resto
# Un vuelo es "lleno" si lleva más de THETA × capacidad. False = caso base original (90 min en todo).
TAT_ADAPTADO = True
THETA = 0.90

# Demanda mínima exigida (fracción de la demanda semanal). El denominador es el mismo de los KPIs del caso base:
# "total" = las 57 rutas (13.376,8 t); "directa" = solo las rutas con tramo directo (13.067,1 t), porque el
# caso base no puede atender las 17 rutas sin tramo directo (309,7 t = 2,3 % del total).
DEMANDA_MIN_PCT = 0.90
DENOMINADOR = "total"
if __name__ == "__main__" and len(sys.argv) > 1:
    DEMANDA_MIN_PCT = float(sys.argv[1])
LAMBDA = 0.0     # bono de servicio vigente (USD/t); lo mueve la búsqueda de más abajo


### Cargar todo lo preparado ###

d, validos, mapas, regreso = preparar_red(TAT_ADAPTADO)
aviones = ventanas_aviones(d)
demanda, tarifa = demanda_directa(d, validos)
manip = manipulacion(d)
reglas = d["reglas"]
tecnicas = set(reglas["technical_stop_airports"])

sem = d["demanda_sem"]
frec_min = {(o, x): int(m) for o, x, m in zip(sem["origin"], sem["dest"], sem["min_weekly_freq"]) if m > 0}


### Funciones que voy a necesitar ###

# Obtiene el día de despegue a partir de el tiempo de salida
def dia_despegue(t):                     
    return int(t // 24) % 7


# Obtiene el puntaje esperado del tramo: margen esperado + bono de servicio por tonelada esperada (LAMBDA)
def margen_tramo(origen, destino, salida, avion, d_pendiente):     
    operador = avion["operador"]
    ton_esperadas = min(avion["capacidad"], d_pendiente.get((origen, destino, dia_despegue(salida)), 0))
    ingreso = (tarifa.get((origen, destino), 0) - manip[operador] + LAMBDA) * ton_esperadas
    return ingreso - mapas[operador][origen][destino]["costo"]


# Tiempo en tierra mínimo en un aeropuerto (70 min adaptado, 90 original; 50 en PTY y SID)
def tat_min(aeropuerto):
    return tiempo_tierra(aeropuerto, reglas, TAT_ADAPTADO)


# Tiempo en tierra si el avión llegó lleno y sale lleno (90 min; 50 en PTY y SID)
def tat_lleno(aeropuerto):
    return tiempo_tierra(aeropuerto, reglas, False)


# ¿Se espera que el vuelo salga lleno? Carga esperada (la del puntaje) mayor a THETA × capacidad
def es_lleno(origen, destino, salida, avion, d_pendiente):
    if not TAT_ADAPTADO:
        return False
    ton = min(avion["capacidad"], d_pendiente.get((origen, destino, dia_despegue(salida)), 0))
    return ton > THETA * avion["capacidad"] + 1e-9


# Hora de salida del próximo vuelo y si se espera lleno (RT1).
# h_min: hora más temprana con el tiempo mínimo; h_lleno: hora más temprana si el vuelo anterior llegó lleno
# y este sale lleno. Si se espera que sea lleno-lleno, espera hasta h_lleno.
def proxima_salida(h_min, h_lleno, origen, destino, avion, d_pendiente):
    salida = h_min
    lleno = es_lleno(origen, destino, salida, avion, d_pendiente)
    if lleno and h_lleno > salida:
        salida = h_lleno
        lleno = es_lleno(origen, destino, salida, avion, d_pendiente)   # el día puede cambiar
    return salida, lleno


# Cuándo queda listo el avión después de aterrizar: (con tiempo mínimo, si el siguiente sale lleno) (RT2)
def listo_despues(destino, llegada, lleno):
    return llegada + tat_min(destino), llegada + (tat_lleno(destino) if lleno else tat_min(destino))


# Bono por cubrir una frecuencia mínima todavía pendiente (0 si la ruta ya cumplió o no tiene mínimo)
def bono_frecuencia(origen, destino):
    return BONO_FRECUENCIA if frec_pendiente.get((origen, destino), 0) > 0 else 0


# Anota un vuelo programado: baja en 1 lo que le falta a su ruta
def registrar_frecuencia(origen, destino):
    if (origen, destino) in frec_pendiente:
        frec_pendiente[(origen, destino)] = max(0, frec_pendiente[(origen, destino)] - 1)


# Formato chileno: punto para miles, coma para decimales (5.037.460 · 78,38 %)
def fmt(x, dec=0):
    return f"{x:,.{dec}f}".replace(",", "X").replace(".", ",").replace("X", ".")

def pct(x, dec=2):
    return fmt(100 * x, dec) + " %"


### Desarrollo de la heurística ###
# Las dos fases del caso base, igual que en cb_base.py, dentro de una función para poder repetirlas con distintos LAMBDA.

def correr(lam):
    global LAMBDA, frec_pendiente
    LAMBDA = lam

    # Fase 1: ruteo #

    demanda_pendiente = dict(demanda)
    frec_pendiente = dict(frec_min) if FRECUENCIAS_MINIMAS else {}   # vuelos que aún faltan por ruta
    lista_final = []

    for avion in aviones:
        operador = avion["operador"]
        mapa = mapas[operador]
        regreso_base = regreso[(operador, avion["base"])]
        # h_min: hora más temprana de salida con el tiempo en tierra mínimo; h_lleno: la misma si el vuelo
        # que viene sale lleno y el anterior llegó lleno (RT1). Sin TAT adaptado son iguales.
        aeropuerto, h_min, h_lleno = avion["base"], avion["ini"], avion["ini"]

        # Revisar: 
        # print(avion["id"], operador, aeropuerto, round(h_salida, 2), "→ fin", round(avion["fin"], 2))
    
        while True:
            opciones = []

            for destino in mapa.successors(aeropuerto):

                # Primero para un tramo simple
                # RT1: salida con el tiempo en tierra que corresponde (espera hasta h_lleno si se espera lleno-lleno)
                h_salida, lleno1 = proxima_salida(h_min, h_lleno, aeropuerto, destino, avion, demanda_pendiente)
                llegada = h_salida + mapa[aeropuerto][destino]["horas"]
                # Aca la regla 4 (con el tiempo en tierra mínimo, que es lo que exige el regreso a la base)
                if llegada + tat_min(destino) + regreso_base.get(destino, math.inf) > avion["fin"]:
                    # El punto get ve que no vaya a aeropuertos sin vuelta
                    continue
                # R5 con la funcion de antes
                # RF1: si la ruta tiene frecuencia pendiente, el tramo suma un bono al puntaje
                margen = (margen_tramo(aeropuerto, destino, h_salida, avion, demanda_pendiente)
                          + bono_frecuencia(aeropuerto, destino))
                # Acá va incluido el criterio de desempate
                opciones.append(([(aeropuerto, destino, h_salida, llegada)], margen, llegada - h_min))

                #Ahora para un tramo doble
                h_min2, h_lleno2 = listo_despues(destino, llegada, lleno1)

                #Todas las opciones
                for destino2 in mapa.successors(destino):
                    salida2, _ = proxima_salida(h_min2, h_lleno2, destino, destino2, avion, demanda_pendiente)
                    llegada2 = salida2 + mapa[destino][destino2]["horas"]
                    if llegada2 + tat_min(destino2) + regreso_base.get(destino2, math.inf) > avion["fin"]:
                        continue
                    margen2 = (margen_tramo(destino, destino2, salida2, avion, demanda_pendiente)
                               + bono_frecuencia(destino, destino2))
                    opciones.append(([(aeropuerto, destino, h_salida, llegada), (destino, destino2, salida2, llegada2)],
                                     margen + margen2, llegada2 - h_min))

            # RF3: viaje comprometido. Para cada ruta con frecuencia pendiente cuyo origen queda a más de un
            # tramo de distancia (el greedy de dos tramos no la ve), opción = camino más corto hasta ese origen
            # + el vuelo de la ruta. Puntaje = suma de los márgenes + bono de cada tramo con frecuencia pendiente.
            if FRECUENCIAS_MINIMAS:
                for (o_p, x_p), falta in frec_pendiente.items():
                    if (falta <= 0 or o_p == aeropuerto or o_p not in mapa or aeropuerto not in mapa
                            or not mapa.has_edge(o_p, x_p) or mapa.has_edge(aeropuerto, o_p)
                            or not nx.has_path(mapa, aeropuerto, o_p)):
                        continue
                    camino = nx.shortest_path(mapa, aeropuerto, o_p, weight="horas") + [x_p]
                    tramos_c, puntaje_c = [], 0
                    t_min, t_lleno = h_min, h_lleno
                    for u, v in zip(camino[:-1], camino[1:]):
                        t, lleno_c = proxima_salida(t_min, t_lleno, u, v, avion, demanda_pendiente)
                        lleg_c = t + mapa[u][v]["horas"]
                        puntaje_c += margen_tramo(u, v, t, avion, demanda_pendiente) + bono_frecuencia(u, v)
                        tramos_c.append((u, v, t, lleg_c))
                        t_min, t_lleno = listo_despues(v, lleg_c, lleno_c)
                    fin_c = tramos_c[-1][3]
                    if fin_c + tat_min(x_p) + regreso_base.get(x_p, math.inf) > avion["fin"]:
                        continue
                    opciones.append((tramos_c, puntaje_c, fin_c - h_min))

            # R9
            if not opciones:
                break

            # R6 elegir el mejor puntaje
            tramos, puntaje, duracion = max(opciones, key=lambda o: (o[1], -o[2]))

            # R8: si nada es rentable, esperar en la base o acercarse a ella
            if puntaje <= 0:
                if aeropuerto == avion["base"]:
                    h_min = (h_min // 24 + 1) * 24
                    h_lleno = h_min
                    if h_min > avion["fin"]:
                        break
                    continue
                camino = nx.shortest_path(mapa, aeropuerto, avion["base"], weight="horas")
                siguiente = camino[1]
                # vuelo de reposicionamiento: sale con el tiempo mínimo (lo que supone el regreso a la base)
                tramos = [(aeropuerto, siguiente, h_min, h_min + mapa[aeropuerto][siguiente]["horas"])]

            # ¿El último vuelo se espera lleno? (se mide antes de descontar la demanda de R7)
            lleno_ult = es_lleno(tramos[-1][0], tramos[-1][1], tramos[-1][2], avion, demanda_pendiente)

            # R7 volar y actualizar la demanda pendiente
            for (ori, des, sal, lleg) in tramos:
                lista_final.append({"avion": avion["id"], "origen": ori, "destino": des,
                                    "salida": sal, "llegada": lleg})
                clave = (ori, des, dia_despegue(sal))
                if clave in demanda_pendiente:
                    demanda_pendiente[clave] = max(0, demanda_pendiente[clave] - avion["capacidad"])
                registrar_frecuencia(ori, des)   # RF2: el vuelo cuenta para la frecuencia, lleve o no carga

            # Actualizar el estado del avión: dónde queda y cuándo está listo de nuevo (RT2)
            # El último vuelo cuenta como lleno si se esperaba lleno a su hora de salida.
            ori_u, des_u, sal_u, lleg_u = tramos[-1]
            aeropuerto = des_u
            h_min, h_lleno = listo_despues(des_u, lleg_u, lleno_ult)

        # R9: cierre, si el avión no quedó en su base, vuelve por el camino más corto
        # (vuelos de reposicionamiento: salen con el tiempo mínimo; la Fase 2 topa su carga si hace falta)
        if aeropuerto != avion["base"]:
            camino = nx.shortest_path(mapa, aeropuerto, avion["base"], weight="horas")
            for ori, des in zip(camino[:-1], camino[1:]):
                lleg = h_min + mapa[ori][des]["horas"]
                lista_final.append({"avion": avion["id"], "origen": ori, "destino": des,
                                    "salida": h_min, "llegada": lleg})
                registrar_frecuencia(ori, des)
                h_min = lleg + tat_min(des)

    # Resultado de la Fase 1: itinerario de cada avión (una fila por vuelo)
    info = {a["id"]: a for a in aviones}
    itinerarios = pd.DataFrame(lista_final)
    itinerarios["operador"] = itinerarios["avion"].map(lambda a: info[a]["operador"])
    itinerarios["capacidad"] = itinerarios["avion"].map(lambda a: info[a]["capacidad"])
    itinerarios["horas"] = itinerarios["llegada"] - itinerarios["salida"]
    itinerarios["dia"] = itinerarios["salida"].map(dia_despegue)
    itinerarios = itinerarios[["avion", "operador", "capacidad", "origen", "destino",
                               "salida", "llegada", "horas", "dia"]]

    # Fase 2: carga #

    # demanda real, empieza completa
    demanda_real = dict(demanda)
    # R10: orden de salida
    vuelos = itinerarios.sort_values("salida").reset_index(drop=True)

    # R11: cada vuelo lleva lo que puede de la demanda real pendiente de su ruta ese día
    # RT3: con TAT adaptado, si el avión llegó lleno y el hueco hasta su próxima salida es menor a 90 min,
    # esa salida no puede ser llena: su carga se topa en THETA × capacidad (así la regla nunca se viola).
    cargas = []
    ultimo = {}                       # por avión: (llegada, llegó lleno, aeropuerto) del vuelo anterior
    vuelos_topados, ton_topadas = 0, 0.0
    for _, v in vuelos.iterrows():
        clave = (v["origen"], v["destino"], v["dia"])
        carga = min(v["capacidad"], demanda_real.get(clave, 0))
        tope_lleno = THETA * v["capacidad"]
        if TAT_ADAPTADO and v["avion"] in ultimo:
            lleg_prev, lleno_prev, aero_prev = ultimo[v["avion"]]
            if (lleno_prev and aero_prev not in tecnicas and carga > tope_lleno + 1e-9
                    and v["salida"] - lleg_prev < tat_lleno(aero_prev) - 1e-9):
                vuelos_topados += 1
                ton_topadas += carga - tope_lleno
                carga = tope_lleno
        ultimo[v["avion"]] = (v["llegada"], carga > tope_lleno + 1e-9, v["destino"])
        if clave in demanda_real:
            demanda_real[clave] -= carga
        cargas.append(carga)
    vuelos["carga"] = cargas

    # Economía de cada vuelo (mismos componentes que margen_tramo, ahora con la carga real)
    vuelos["ingreso"] = [tarifa.get((o, x), 0) * c
                         for o, x, c in zip(vuelos["origen"], vuelos["destino"], vuelos["carga"])]
    vuelos["costo_manip"] = [manip[op] * c for op, c in zip(vuelos["operador"], vuelos["carga"])]
    vuelos["costo_vuelo"] = [mapas[op][o][x]["costo"]
                             for op, o, x in zip(vuelos["operador"], vuelos["origen"], vuelos["destino"])]
    vuelos["margen"] = vuelos["ingreso"] - vuelos["costo_manip"] - vuelos["costo_vuelo"]


    return itinerarios, vuelos, vuelos_topados, ton_topadas, demanda_real


# Cobertura de demanda de una corrida, con el denominador elegido
def cobertura(vuelos):
    return vuelos["carga"].sum() / (t_total if DENOMINADOR == "total" else t_directa_ref)


t_total = d["demanda_sem"]["tons_week"].sum()
t_directa_ref = sum(demanda.values())
meta = DEMANDA_MIN_PCT


### Búsqueda del bono de servicio ###

corridas = []      # (lambda, cobertura, margen real, aviones, vuelos)
guardadas = {}

def probar(lam):
    res = correr(lam)
    it, vu = res[0], res[1]
    corridas.append((lam, cobertura(vu), vu["margen"].sum(), vu["avion"].nunique(), len(vu)))
    guardadas[lam] = res
    return cobertura(res[1])

t0 = time.time()
# 1) rejilla creciente hasta cruzar la meta
rejilla = [0, 100, 250, 500, 1000, 2000, 4000, 8000, 16000, 32000]
cruce = None
previo = 0
for lam in rejilla:
    if probar(lam) >= meta:
        cruce = (previo, lam)
        break
    previo = lam
# 2) bisección entre el último lambda que no llega y el primero que llega (el greedy no es monótono: se guardan todas)
if cruce is not None:
    lo, hi = cruce
    for _ in range(10):
        if hi - lo < 5:
            break
        mid = (lo + hi) / 2
        if probar(mid) >= meta:
            hi = mid
        else:
            lo = mid
# 3) elegir: entre las que cumplen la meta, la de mayor margen real; si ninguna cumple, la de mayor cobertura
cumplen = [c for c in corridas if c[1] >= meta]
if cumplen:
    elegido = max(cumplen, key=lambda c: c[2])[0]
else:
    elegido = max(corridas, key=lambda c: c[1])[0]
itinerarios, vuelos, vuelos_topados, ton_topadas, demanda_real = guardadas[elegido]
LAMBDA = elegido
info = {a["id"]: a for a in aviones}

# Con restricciones nuevas los resultados van a otra carpeta para no pisar el caso base original
sufijo = ("_frecuencias" if FRECUENCIAS_MINIMAS else "") + ("_tat" if TAT_ADAPTADO else "")
sufijo += f"_demanda{round(100 * meta):d}"
carpeta = Path(__file__).resolve().parent / ("resultados" + sufijo)
carpeta.mkdir(exist_ok=True)
itinerarios.to_csv(carpeta / "fase1_itinerarios.csv", index=False)
vuelos.to_csv(carpeta / "fase2_vuelos_con_carga.csv", index=False)
busqueda = pd.DataFrame(sorted(corridas), columns=["lambda_usd_t", "cobertura", "margen_neto_usd", "aviones", "vuelos"])
busqueda["cumple_meta"] = busqueda["cobertura"] >= meta
busqueda["elegida"] = busqueda["lambda_usd_t"] == elegido
busqueda.to_csv(carpeta / "busqueda_lambda.csv", index=False)


### Comprobación ###

if __name__ == "__main__":

    # Fase 1: rutas
    sin_vuelos = [a["id"] for a in aviones if a["id"] not in set(itinerarios["avion"])]
    print(f"FASE 1: {len(itinerarios)} vuelos en {itinerarios['avion'].nunique()} aviones")
    print("Aviones sin vuelos:", ", ".join(sin_vuelos) or "ninguno")

    resumen = itinerarios.groupby("avion", sort=False).agg(
        vuelos=("horas", "size"),
        horas_vuelo=("horas", "sum"),
        termina_en=("destino", "last"),
        llegada_final=("llegada", "last"),
    )
    resumen["fin_ventana"] = resumen.index.map(lambda a: info[a]["fin"])
    resumen["ok"] = [(t == info[a]["base"]) and (l <= f)
                     for a, t, l, f in zip(resumen.index, resumen["termina_en"],
                                           resumen["llegada_final"], resumen["fin_ventana"])]
    print(resumen.to_string(float_format=lambda x: fmt(x, 1)))
    print("Todos vuelven a su base a tiempo:", resumen["ok"].all())

    # Fase 2: KPIs (mismo orden que la tabla del grupo; ↳ = variante o descomposición)
    sem = d["demanda_sem"]
    t_total = sem["tons_week"].sum()                                    # todas las rutas
    t_directa = sum(demanda.values())                                   # rutas con tramo directo
    usd_total = (sem["tons_week"] * sem["tariff_usd_per_kg"] * 1000).sum()
    usd_directa = sum(t * tarifa[(o, x)] for (o, x, _), t in demanda.items())
    carga = vuelos["carga"].sum()
    ingreso = vuelos["ingreso"].sum()
    horas = vuelos["horas"].sum()
    repos = vuelos[vuelos["carga"] == 0]

    frec = sem[sem["min_weekly_freq"] > 0]
    n_vuelos_ruta = vuelos.groupby(["origen", "destino"]).size()
    volados = [n_vuelos_ruta.get((o, x), 0) for o, x in zip(frec["origin"], frec["dest"])]
    rutas_ok = sum(n >= m for n, m in zip(volados, frec["min_weekly_freq"]))
    vuelos_cubiertos = sum(min(n, m) for n, m in zip(volados, frec["min_weekly_freq"]))
    h_disponibles = sum(a["fin"] - a["ini"] for a in aviones)

    kpis = [
        (f"Meta de demanda ({DENOMINADOR}): {pct(meta, 0)} · bono de servicio elegido", f"{fmt(LAMBDA, 0)} USD/t"),
        ("↳ ¿Se cumple la meta?", "SÍ" if cobertura(vuelos) >= meta else f"NO (máximo alcanzado {pct(cobertura(vuelos))})"),
        ("Margen neto semanal", f"USD {fmt(vuelos['margen'].sum())}"),
        ("↳ Ingreso", f"USD {fmt(ingreso)}"),
        ("↳ Costo de manipulación", f"USD {fmt(vuelos['costo_manip'].sum())}"),
        ("↳ Costo de vuelos (horas + tasas)", f"USD {fmt(vuelos['costo_vuelo'].sum())}"),
        (f"Demanda atendida (t, sobre total {fmt(t_total, 1)} t)", f"{pct(carga / t_total)}"),
        (f"↳ sobre demanda directa ({fmt(t_directa, 1)} t)", f"{pct(carga / t_directa)}"),
        ("↳ en USD, sobre ingreso potencial total", f"{pct(ingreso / usd_total)}"),
        ("↳ en USD, sobre ingreso potencial directo", f"{pct(ingreso / usd_directa)}"),
        ("↳ Toneladas transportadas", f"{fmt(carga, 1)} t"),
        ("↳ Demanda directa no atendida", f"{fmt(t_directa - carga, 1)} t"),
        ("↳ Demanda sin vuelo directo (excluida)", f"{fmt(t_total - t_directa, 1)} t"),
        ("Factor de ocupación (t / capacidad)", f"{pct(carga / vuelos['capacidad'].sum())}"),
        ("↳ ponderado por horas", f"{pct((vuelos['carga'] * vuelos['horas']).sum() / (vuelos['capacidad'] * vuelos['horas']).sum())}"),
        ("↳ solo vuelos con carga", f"{pct(carga / vuelos.loc[vuelos['carga'] > 0, 'capacidad'].sum())}"),
        ("Vuelos totales", f"{len(vuelos)}"),
        ("Vuelos de reposicionamiento (0 t)", f"{len(repos)}"),
        ("↳ en tramos sin demanda directa", f"{sum((o, x) not in tarifa for o, x in zip(repos['origen'], repos['destino']))}"),
        ("↳ tramo más repetido", "{}→{} ({})".format(*repos.groupby(["origen", "destino"]).size().idxmax(),
                                                     repos.groupby(["origen", "destino"]).size().max())),
        ("Proporción de reposicionamiento (vuelos)", f"{pct(len(repos) / len(vuelos))}"),
        ("↳ en horas de vuelo", f"{pct(repos['horas'].sum() / horas)}"),
        (f"Cumplimiento de frecuencias (rutas, {rutas_ok} de {len(frec)})", f"{pct(rutas_ok / len(frec))}"),
        (f"↳ vuelos cubiertos ({vuelos_cubiertos} de {frec['min_weekly_freq'].sum()})", f"{pct(vuelos_cubiertos / frec['min_weekly_freq'].sum())}"),
        (f"Utilización de flota (horas / {len(aviones)} × 168)", f"{pct(horas / (len(aviones) * 168))}"),
        (f"↳ sobre horas disponibles ({fmt(h_disponibles)} h)", f"{pct(horas / h_disponibles)}"),
        ("↳ Aviones que vuelan", f"{vuelos['avion'].nunique()} de {len(aviones)}"),
    ]
    if TAT_ADAPTADO:
        kpis += [
            ("Vuelos topados por tiempo en tierra lleno→lleno", f"{vuelos_topados}"),
            ("↳ toneladas no cargadas por ese tope", f"{fmt(ton_topadas, 1)} t"),
        ]
    tabla_kpis = pd.DataFrame(kpis, columns=["Indicador", "Resultado"])
    tabla_kpis.to_csv(carpeta / "kpis_caso_base.csv", index=False)
    print("\nFASE 2: KPIs")
    ancho = tabla_kpis["Indicador"].str.len().max()
    for ind, res in kpis:
        print(f"  {ind:<{ancho}}  {res:>18}")


    # Coherencia: nunca sobre la capacidad ni sobre la demanda
    print()
    print("Carga ≤ capacidad en todos los vuelos:", (vuelos["carga"] <= vuelos["capacidad"]).all())
    print("Demanda pendiente nunca negativa:", min(demanda_real.values()) >= 0)
    print("Balance carga + pendiente = demanda:",
          abs(carga + sum(demanda_real.values()) - t_directa) < 1e-6)
