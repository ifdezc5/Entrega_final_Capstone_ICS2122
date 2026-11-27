## Importar los datos 

from pathlib import Path
import pandas as pd
import yaml

CARPETA_DATOS = Path(__file__).resolve().parent.parent / "data"

## funión para cargar los datos de un archivo CSV

def cargar_datos():
    d = {}
    d["aeropuertos"]    = pd.read_csv(CARPETA_DATOS / "airports.csv")
    d["flota"]          = pd.read_csv(CARPETA_DATOS / "fleet.csv")
    d["tramos"]         = pd.read_csv(CARPETA_DATOS / "legs_catalog.csv")
    d["derechos"]       = pd.read_csv(CARPETA_DATOS / "traffic_rights.csv")
    d["costos"]         = pd.read_csv(CARPETA_DATOS / "cost_params.csv")
    d["tasas"]          = pd.read_csv(CARPETA_DATOS / "landing_fees.csv")
    d["mantencion"]     = pd.read_csv(CARPETA_DATOS / "maintenance.csv",
                                      parse_dates=["start_datetime", "end_datetime"])
    d["demanda_sem"]    = pd.read_csv(CARPETA_DATOS / "demand_weekly.csv")
    d["demanda_dia"]    = pd.read_csv(CARPETA_DATOS / "demand_daily.csv")

    with open(CARPETA_DATOS / "ops_rules.yaml") as f:
        d["reglas"] = yaml.safe_load(f)
    return d



# sacar las anomalías

#no mas de 9 horas de vuelo continuo
def filtrar_tramos(d, tolerancia_h=0.0):
    limite = d["reglas"]["max_continuous_block_hours"]
    tramos = d["tramos"]
    validos = tramos[tramos["block_hours"] <= limite + tolerancia_h].copy()
    excluidos = tramos[tramos["block_hours"] > limite + tolerancia_h]
    return validos, excluidos


# Tramos por operador (no considera cambios por simplificación del caso base :)

def tramos_por_operador(d, validos):
    # 1) Traductor aeropuerto -> país
    pais = dict(zip(d["aeropuertos"]["iata"], d["aeropuertos"]["country"]))

    # 2) Tabla de permisos: (operador, país) -> True/False
    der = d["derechos"]
    permitido = {}
    for op, p, a in zip(der["operator"], der["country"], der["allowed"]):
        permitido[(op, p)] = (a == 1)

    # 3) Revisar cada tramo para cada operador
    filas = []
    operadores = sorted(d["flota"]["operator"].unique())
    for op in operadores:
        for _, t in validos.iterrows():
            p_orig = pais[t["origin"]]
            p_dest = pais[t["dest"]]
            if permitido.get((op, p_orig), False) and permitido.get((op, p_dest), False):
                filas.append({
                    "operador": op,
                    "origen": t["origin"],
                    "destino": t["dest"],
                    "horas": t["block_hours"],
                })
    return pd.DataFrame(filas)

# Costos 

# base más costo de operador por hora
def costo_por_hora(d):
    c = d["costos"]
    combustible = (c.loc[c["param"] == "fuel_burn_gal_per_hour", "value"].iloc[0]
                   * c.loc[c["param"] == "fuel_price_usd_per_gal", "value"].iloc[0])
    ex = c[c["param"] == "ex_fuel_usd_per_block_hour"].set_index("operator")["value"]
    return {op: combustible + ex[op] for op in ex.index}


# según operador los dólares por tonelada
def manipulacion(d):
    c = d["costos"]
    fila = c[c["param"] == "handling_usd_per_ton"]
    return dict(zip(fila["operator"], fila["value"]))

# sumarle los costos por hora, por las horas, más la tasa por destino
def agregar_costos(d, tramos_op):
    ch = costo_por_hora(d)
    tasa = dict(zip(d["tasas"]["airport"], d["tasas"]["fee_usd"]))
    tramos_op = tramos_op.copy()
    tramos_op["costo"] = [ch[op] * h + tasa[dest]
                          for op, h, dest in zip(tramos_op["operador"],
                                                 tramos_op["horas"],
                                                 tramos_op["destino"])]
    return tramos_op

# lista de aviones desde la prioridad de aviones
def ventanas_aviones(d):
    inicio = pd.Timestamp(d["reglas"]["week_start"])
    m = d["mantencion"].copy()
    m["ini_mant"] = (m["start_datetime"] - inicio).dt.total_seconds() / 3600
    m["fin_mant"] = (m["end_datetime"] - inicio).dt.total_seconds() / 3600

    prio = pd.read_csv(Path(__file__).resolve().parent / "prioridad_aviones.csv")
    av = prio.merge(m, left_on="avion", right_on="aircraft_id").sort_values("orden")

    aviones = []
    for _, r in av.iterrows():
        aviones.append({
            "id": r["avion"],
            "operador": r["operador"],
            "capacidad": r["capacidad_t"],
            "base": r["airport"],
            "ini": r["fin_mant"],          # la semana del avión empieza cuando termina su mantención
            "fin": r["ini_mant"] + 168,    # y termina cuando empieza la mantención de la semana siguiente
        })
    return aviones

def demanda_directa(d, validos):
    tramos = set(zip(validos["origin"], validos["dest"]))
    dias = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]

    tarifa = {}
    for _, r in d["demanda_sem"].iterrows():
        if (r["origin"], r["dest"]) in tramos:
            tarifa[(r["origin"], r["dest"])] = r["tariff_usd_per_kg"] * 1000   # USD por tonelada

    demanda = {}
    for _, r in d["demanda_dia"].iterrows():
        if (r["origin"], r["dest"]) in tramos:
            for i, dia in enumerate(dias):
                demanda[(r["origin"], r["dest"], i)] = r[dia]   # 0 = lunes ... 6 = domingo

    return demanda, tarifa


### revisar que cargo bien los datos ###
if __name__ == "__main__":
    d = cargar_datos()
    for nombre, tabla in d.items():
        if nombre != "reglas":
            print(f"{nombre:12s} {tabla.shape[0]:4d} filas  columnas: {list(tabla.columns)}")
    print(d["reglas"]["max_continuous_block_hours"], d["reglas"]["tat_minutes"])

    validos, excluidos = filtrar_tramos(d)
    print("\nTramos válidos:", len(validos))
    print("Tramos excluidos:")
    print(excluidos[["origin", "dest", "block_hours"]])

    validos_tol, _ = filtrar_tramos(d, tolerancia_h=0.1)
    print("Con tolerancia 0.1 h:", len(validos_tol))


    tramos_op = tramos_por_operador(d, validos)
    print("\nTramos permitidos por operador:")
    print(tramos_op.groupby("operador").size())
    print("Total filas:", len(tramos_op))

    costo_por_h = costo_por_hora(d)
    print("\nCosto por hora por operador:")
    for op, c in costo_por_h.items():
        print(f"{op:12s} {c:6.2f} USD/hora")

        tramos_op = agregar_costos(d, tramos_op)
    print("\nPrimeras filas de la tabla con costos:")
    print(tramos_op.head(10))

    print("\nChequeo SUR MIA→BOG:")
    print(tramos_op[(tramos_op["operador"] == "SUR") &
                    (tramos_op["origen"] == "MIA") &
                    (tramos_op["destino"] == "BOG")])

    aviones = ventanas_aviones(d)
    print("\nAviones en orden de prioridad:", len(aviones))
    for a in aviones:
        print(f"{a['id']}  {a['operador']}  base {a['base']}  cap {a['capacidad']} t  "
              f"ventana {a['ini']:.2f} → {a['fin']:.2f}  ({a['fin'] - a['ini']:.0f} h disponibles)")

    demanda, tarifa = demanda_directa(d, validos)
    print("\nRutas directas con tarifa:", len(tarifa))
    print("Entradas de demanda (ruta × día):", len(demanda))
    print(f"Demanda directa total: {sum(demanda.values()):,.1f} t/semana")

    print("\nChequeo BOG→MIA:")
    print("  Tarifa:", tarifa[("BOG", "MIA")], "USD/t")
    for i, nombre in enumerate(["lun", "mar", "mié", "jue", "vie", "sáb", "dom"]):
        print(f"  {nombre}: {demanda[('BOG', 'MIA', i)]} t")