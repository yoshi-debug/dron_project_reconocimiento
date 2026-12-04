"""Resumen para decidir: junta los vuelos de un recorrido y calcula indicadores y un veredicto.

Un "recorrido" es una misión (todos sus vuelos: salida/vuelos/<mision>__<vuelo>/) o un vuelo suelto
subido con POST /api/vuelos. Todo se calcula con reglas fijas a partir de resultados_frames.csv, así
el veredicto es explicable y no depende del LLM.
"""
import json
import math
from collections import Counter
from pathlib import Path

import pandas as pd

import config
from servidor import trabajos
from src.agregacion import resumir_por_tramo

ORDEN = {"bajo": 0, "medio": 1, "alto": 2}
ALERTAS = {"LANDING_ERROR", "MANUAL_STOP", "MISSION_STOPPED"}


def _grupo_de(est) -> tuple[str, str]:
    p = est.get("parametros", {})
    if p.get("tipo") == "mision":
        return p["mision"], p["mision"]
    return est["id"], p.get("nombre") or est["id"]


def grupos() -> list[dict]:
    """Recorridos con al menos un vuelo listo, del más reciente al más antiguo."""
    out = {}
    for est in trabajos.listar():
        if not est or est.get("estado") != "listo":
            continue
        gid, nombre = _grupo_de(est)
        g = out.setdefault(gid, {"grupo": gid, "nombre": nombre, "vuelos": 0, "actualizado": ""})
        g["vuelos"] += 1
        g["actualizado"] = max(g["actualizado"], est.get("actualizado", ""))
    return sorted(out.values(), key=lambda g: g["actualizado"], reverse=True)


def _num(x):
    try:
        x = float(x)
        return None if math.isnan(x) else x
    except (TypeError, ValueError):
        return None


def _vuelo(est) -> dict | None:
    d = trabajos.dir_vuelo(est["id"])
    if not (d / "resultados_frames.csv").exists():
        return None
    df = pd.read_csv(d / "resultados_frames.csv")
    for col, val in (("precipicio", False), ("n_vehiculos", 0), ("t_vuelo_s", None)):
        if col not in df:
            df[col] = df["t_video_s"] if col == "t_vuelo_s" else val
    info = json.loads((d / "info_corrida.json").read_text(encoding="utf-8")) \
        if (d / "info_corrida.json").exists() else {}
    dv = info.get("datos_vuelo") or {}
    tramos = resumir_por_tramo(df)
    p = est.get("parametros", {})
    return {"id": est["id"], "vuelo": p.get("vuelo") or p.get("nombre") or est["id"],
            "df": df, "tramos": tramos, "datos": dv,
            "duracion_s": dv.get("duracion_s") or sum(t["duracion_s"] or 0 for t in tramos),
            "tipo_ruta": p.get("tipo_ruta", "general"), "creado": est.get("creado", "")}


def resumen(grupo: str) -> dict | None:
    estados = [e for e in trabajos.listar()
               if e and e.get("estado") == "listo" and _grupo_de(e)[0] == grupo]
    vuelos = [v for v in (_vuelo(e) for e in sorted(estados, key=lambda e: e["id"])) if v]
    if not vuelos:
        return None

    filas_tramos, ruta, criticos = [], [], []
    terreno = Counter()
    k = Counter()
    bateria = 0.0
    alt_max = None
    incidencias = []
    for n, v in enumerate(vuelos, 1):
        df, dv = v["df"], v["datos"]
        terreno.update(df["terreno"].astype(str))
        k["fotogramas"] += len(df)
        k["con_gps"] += int((df.lat.notna() & df.lon.notna()).sum())
        k["obstaculos"] += int(df.n_obstaculos.sum())
        k["frames_vehiculos"] += int((df.n_vehiculos > 0).sum())
        k["frames_personas"] += int((df.n_personas > 0).sum())
        k["frames_aglomeracion"] += int(df.aglomeracion.astype(bool).sum())
        k["frames_precipicio"] += int(df.precipicio.astype(bool).sum())
        k["frames_terreno_peligroso"] += int(df.terreno.isin(config.TERRENO_PELIGROSO).sum())
        k["personas_max"] = max(k["personas_max"], int(df.n_personas.max()))
        if dv.get("bateria_inicio_pct") is not None and dv.get("bateria_fin_pct") is not None:
            bateria += dv["bateria_inicio_pct"] - dv["bateria_fin_pct"]
        a = _num(dv.get("altitud_max_m")) or _num(df.alt_m.max())
        alt_max = a if alt_max is None else max(alt_max, a or 0)
        incidencias += [{"vuelo": v["vuelo"], **e} for e in dv.get("eventos", []) if e["evento"] in ALERTAS]

        riesgo_tramo = {}
        for t in v["tramos"]:
            riesgo_tramo[t["tramo_id"]] = t["nivel_riesgo"]
            dom = max(t["pct_terreno"], key=t["pct_terreno"].get) if t["pct_terreno"] else "sin dato"
            filas_tramos.append({
                "vuelo": v["vuelo"], "n_vuelo": n, "tramo": t["tramo_id"], "riesgo": t["nivel_riesgo"],
                "distancia_m": t["distancia_m"], "duracion_s": t["duracion_s"],
                "personas_max": t["max_personas_por_frame"], "aglomeracion": t["frames_aglomeracion"],
                "vehiculos": t["total_vehiculos"], "obstaculos": t["total_obstaculos"],
                "precipicios": t["frames_precipicio"], "terreno": dom,
                "inicio": t["inicio"], "fin": t["fin"],
                "informe": f"/vuelos/{v['id']}"})
            for h in t["hallazgos"]:
                crit = h.get("precipicio") or h["n_personas"] >= config.UMBRAL_AGLOMERACION \
                    or h["n_obstaculos"] > 0 or h.get("terreno") in config.TERRENO_PELIGROSO
                if crit and h.get("imagen"):
                    tipo = ("precipicio" if h.get("precipicio") else
                            "aglomeración" if h["n_personas"] >= config.UMBRAL_AGLOMERACION else
                            "obstáculo" if h["n_obstaculos"] else f"terreno: {h['terreno']}")
                    criticos.append({"vuelo": v["vuelo"], "tramo": t["tramo_id"], "tipo": tipo,
                                     "t_vuelo_s": h.get("t_vuelo_s"), "lat": h["lat"], "lon": h["lon"],
                                     "personas": h["n_personas"], "riesgo": t["nivel_riesgo"],
                                     "imagen": f"/api/vuelos/{v['id']}/frames/{Path(h['imagen']).name}"})
        g = df[df.lat.notna() & df.lon.notna()]
        paso = max(1, len(g) // 600)
        ruta += [{"lat": r.lat, "lon": r.lon, "riesgo": riesgo_tramo.get(r.tramo_id, "bajo"),
                  "vuelo": n, "tramo": int(r.tramo_id)} for r in g.iloc[::paso].itertuples()]

    # ---------------- indicadores
    dur = sum(t["duracion_s"] or 0 for t in filas_tramos)
    dist = sum(t["distancia_m"] or 0 for t in filas_tramos)
    por_riesgo = Counter(t["riesgo"] for t in filas_tramos)
    seg = {r: sum(t["duracion_s"] or 0 for t in filas_tramos if t["riesgo"] == r) for r in ORDEN}
    dist_r = {r: sum(t["distancia_m"] or 0 for t in filas_tramos if t["riesgo"] == r) for r in ORDEN}
    pct_viable = round(100 * seg["bajo"] / dur, 1) if dur else 0.0
    kpis = {
        "vuelos": len(vuelos), "tramos": len(filas_tramos),
        "tiempo_vuelo_s": round(sum(v["duracion_s"] or 0 for v in vuelos), 1),
        "tiempo_analizado_s": round(dur, 1), "distancia_m": round(dist, 1),
        "tramos_por_riesgo": {r: por_riesgo.get(r, 0) for r in ORDEN},
        "segundos_por_riesgo": {r: round(s, 1) for r, s in seg.items()},
        "distancia_por_riesgo": {r: round(d, 1) for r, d in dist_r.items()},
        "pct_viable": pct_viable,
        "obstaculos": k["obstaculos"], "personas_max": k["personas_max"],
        "frames_personas": k["frames_personas"], "frames_aglomeracion": k["frames_aglomeracion"],
        "frames_vehiculos": k["frames_vehiculos"], "frames_precipicio": k["frames_precipicio"],
        "tramos_con_precipicio": sum(1 for t in filas_tramos if t["precipicios"]),
        "frames_terreno_peligroso": k["frames_terreno_peligroso"],
        "pct_gps": round(100 * k["con_gps"] / k["fotogramas"], 1) if k["fotogramas"] else 0.0,
        "fotogramas": k["fotogramas"], "bateria_consumida_pct": round(bateria, 1) if bateria else None,
        "altitud_max_m": round(alt_max, 1) if alt_max is not None else None,
        "incidencias": len(incidencias),
    }

    # ---------------- veredicto (reglas fijas)
    motivos = []
    if kpis["tramos_con_precipicio"]:
        motivos.append(f"Precipicio o acantilado confirmado en {kpis['tramos_con_precipicio']} tramo(s).")
    pct_alto = 100 * seg["alto"] / dur if dur else 0
    if por_riesgo.get("alto"):
        motivos.append(f"{por_riesgo['alto']} tramo(s) de riesgo alto ({pct_alto:.0f} % del recorrido analizado).")
    if k["frames_aglomeracion"]:
        motivos.append(f"Aglomeraciones de personas en {k['frames_aglomeracion']} fotogramas "
                       f"(hasta {k['personas_max']} a la vez).")
    if por_riesgo.get("medio"):
        motivos.append(f"{por_riesgo['medio']} tramo(s) de riesgo medio (obstáculos o terreno peligroso).")
    if k["obstaculos"]:
        motivos.append(f"{k['obstaculos']} obstáculos detectados.")
    if kpis["tramos_con_precipicio"] or pct_alto >= 30:
        veredicto, texto = "no_recomendable", "No recomendable sin verificar en campo"
    elif por_riesgo.get("alto") or por_riesgo.get("medio"):
        veredicto, texto = "precaucion", "Transitable con precaución"
    else:
        veredicto, texto = "recomendable", "Recomendable"
        motivos.append("Ningún tramo con riesgo medio o alto.")
    avisos = []
    if kpis["pct_gps"] < 50:
        avisos.append(f"Solo {kpis['pct_gps']} % de los fotogramas tiene GPS: el mapa y las distancias son parciales.")
    cobertura = [v["datos"].get("pct_vuelo_con_video") for v in vuelos if v["datos"].get("pct_vuelo_con_video") is not None]
    if cobertura and min(cobertura) < 90:
        avisos.append("Algún vuelo no tiene video en todo su recorrido: esos tramos no se evaluaron.")
    if df_metodo(vuelos) == "clip":
        avisos.append("Terreno y precipicios: clasificación automática sin entrenamiento; verificar en campo.")
    avisos.append("Las detecciones son automáticas y pueden fallar: revisa las fotos de los hallazgos.")

    return {"grupo": grupo, "nombre": _grupo_de(estados[0])[1], "tipo_ruta": vuelos[0]["tipo_ruta"],
            "decision": {"veredicto": veredicto, "texto": texto, "motivos": motivos, "avisos": avisos},
            "kpis": kpis, "tramos": filas_tramos, "ruta": ruta,
            "terreno": dict(terreno.most_common()), "criticos": criticos[:12], "incidencias": incidencias,
            "vuelos": [{"id": v["id"], "vuelo": v["vuelo"], "duracion_s": v["duracion_s"],
                        "informe": f"/vuelos/{v['id']}"} for v in vuelos]}


def df_metodo(vuelos):
    metodos = Counter(m for v in vuelos for m in v["df"]["terreno_metodo"].astype(str))
    return metodos.most_common(1)[0][0] if metodos else ""
