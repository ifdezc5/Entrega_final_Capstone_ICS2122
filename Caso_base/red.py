import networkx as nx
import pandas as pd
from pathlib import Path
from datos import ventanas_aviones, demanda_directa
from datos import cargar_datos, filtrar_tramos, tramos_por_operador, agregar_costos

### Este archivo fue creado con uso de Inteligencia Artificial. Nosotros lo fuimos revisando y corrigiendo.

# Tiempo en tierra mínimo
# adaptado=False (caso base original): 90 min en todo, salvo 50 en las escalas técnicas.
# adaptado=True: el mínimo es el tiempo por defecto (70 min); los 90 min solo se exigen si el avión
# llega lleno y sale lleno, y eso lo decide el greedy (ver tat_lleno en greedy_tere.py).
def tiempo_tierra(aeropuerto, reglas, adaptado=False):
    if aeropuerto in reglas["technical_stop_airports"]:
        return reglas["tat_minutes"]["technical_stop"] / 60      # 50 min en PTY y SID
    if adaptado:
        return reglas["tat_minutes"]["default"] / 60              # 70 min
    return reglas["tat_minutes"]["full_in_full_out"] / 60         # 90 min en el resto


# Mapas para cada operador
def construir_mapas(tramos_op):
    mapas = {}
    for op, grupo in tramos_op.groupby("operador"):
        G = nx.DiGraph()
        for _, t in grupo.iterrows():
            G.add_edge(t["origen"], t["destino"], horas=t["horas"], costo=t["costo"])
        mapas[op] = G
    return mapas


# Si un aeropuerto no tieen vuelta a la base, se saca - Solo hay podas en PAC
def podar(G, base):
    se_llega = nx.descendants(G, base) | {base}
    se_vuelve = nx.ancestors(G, base) | {base}
    return G.subgraph(se_llega & se_vuelve).copy()


# Calcular las horas de regreso a la base para cada aeropuerto por el camino más rápido
def tabla_regreso(G, base, reglas, adaptado=False):
    R = G.reverse(copy=True)
    for u, v, datos in R.edges(data=True):
        datos["peso"] = datos["horas"] + tiempo_tierra(u, reglas, adaptado)
    return nx.single_source_dijkstra_path_length(R, base, weight="peso")


# JUNTAR todo wujuuuu 
def preparar_red(adaptado=False):
    d = cargar_datos()
    validos, _ = filtrar_tramos(d)
    tramos_op = agregar_costos(d, tramos_por_operador(d, validos))
    mapas = construir_mapas(tramos_op)

    regreso = {}
    for op in mapas:
        mapas[op] = podar(mapas[op], "MIA")
        regreso[(op, "MIA")] = tabla_regreso(mapas[op], "MIA", d["reglas"], adaptado)
    regreso[("BRA", "GRU")] = tabla_regreso(mapas["BRA"], "GRU", d["reglas"], adaptado)
    return d, validos, mapas, regreso


def exportar(d, validos, mapas, regreso):
    carpeta = Path(__file__).resolve().parent / "resultados" / "insumos"
    carpeta.mkdir(parents=True, exist_ok=True)

    # 1. Tramos de cada operador (después de podar), con horas y costo
    filas = [{"operador": op, "origen": o, "destino": dd, "horas": a["horas"], "costo": a["costo"]}
             for op, G in mapas.items() for o, dd, a in G.edges(data=True)]
    pd.DataFrame(filas).to_csv(carpeta / "tramos_por_operador.csv", index=False)

    # 2. Horas de regreso a la base desde cada aeropuerto
    filas = [{"operador": op, "base": base, "aeropuerto": a, "horas_regreso": h}
             for (op, base), tabla in regreso.items() for a, h in tabla.items()]
    pd.DataFrame(filas).to_csv(carpeta / "tiempos_regreso.csv", index=False)

    # 3. Aviones en orden de prioridad, con sus ventanas
    pd.DataFrame(ventanas_aviones(d)).to_csv(carpeta / "aviones.csv", index=False)

    # 4. Demanda directa por ruta y día, con su tarifa
    demanda, tarifa = demanda_directa(d, validos)
    filas = [{"origen": o, "destino": dd, "dia": dia, "toneladas": t, "tarifa_usd_t": tarifa[(o, dd)]}
             for (o, dd, dia), t in demanda.items()]
    pd.DataFrame(filas).to_csv(carpeta / "demanda_directa.csv", index=False)

    print("Insumos exportados en", carpeta)

if __name__ == "__main__":
    d, validos, mapas, regreso = preparar_red()

    print("Mapas por operador (después de podar):")
    for op, G in mapas.items():
        print(f"  {op}: {G.number_of_nodes()} aeropuertos, {G.number_of_edges()} flechas")

    print("\nHoras para volver a MIA con SUR:")
    for aeropuerto in ["BOG", "LAX", "SCL", "GRU", "FRA"]:
        print(f"  desde {aeropuerto}: {regreso[('SUR', 'MIA')][aeropuerto]:.2f} h")

    print(f"\nBRA volviendo a GRU desde MIA: {regreso[('BRA', 'GRU')]['MIA']:.2f} h")

    print("\nFlecha SUR MIA→BOG:", mapas["SUR"]["MIA"]["BOG"])

    exportar(d, validos, mapas, regreso)