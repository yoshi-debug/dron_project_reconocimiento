"""Resumen por tramo y nivel de riesgo (reglas deterministas)."""
import math

import config


def nivel_riesgo(t):
    pct = t["pct_terreno"]
    inestable = pct.get("inestable", 0.0)
    precipicio = pct.get("acantilado", 0.0) + pct.get("barranco", 0.0)
    peligroso = sum(pct.get(c, 0.0) for c in config.TERRENO_PELIGROSO)
    if t.get("frames_terreno_peligroso", 0) < config.MIN_FRAMES_TERRENO_PELIGROSO:
        precipicio = peligroso = 0.0          # un fotograma aislado se reporta, pero no sube el riesgo
    if (t["frames_aglomeracion"] > 0
            or t.get("frames_precipicio", 0) > 0            # precipicio confirmado (fotogramas seguidos)
            or t["max_obstaculos_por_frame"] >= config.RIESGO_ALTO_ROCAS_MAX
            or inestable >= config.RIESGO_ALTO_PCT_INESTABLE
            or precipicio >= config.RIESGO_ALTO_PCT_PRECIPICIO):
        return "alto"
    if t["total_obstaculos"] > 0 or inestable > 0 or peligroso >= config.RIESGO_MEDIO_PCT_PELIGROSO:
        return "medio"
    return "bajo"


def _f(x, n=7):
    """float redondeado, o None si falta (NaN) — así el JSON nunca lleva NaN."""
    try:
        x = float(x)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(x) else round(x, n)


def _pos(fila):
    return {"lat": _f(fila.lat), "lon": _f(fila.lon)}


def distancia_m(g):
    """Distancia recorrida (m) sumando los saltos entre fotogramas consecutivos con GPS."""
    pts = g[g.lat.notna() & g.lon.notna()][["lat", "lon"]].to_numpy(dtype=float)
    total = 0.0
    for (la1, lo1), (la2, lo2) in zip(pts[:-1], pts[1:]):
        x = math.radians(lo2 - lo1) * math.cos(math.radians((la1 + la2) / 2))
        total += 6_371_000 * math.hypot(x, math.radians(la2 - la1))
    return round(total, 1)


def resumir_por_tramo(df):
    df = df.copy()
    for col, defecto in (("n_vehiculos", 0), ("sin_gps", False), ("video", ""), ("t_vuelo_s", None),
                         ("precipicio", False), ("precipicio_prob", float("nan"))):
        if col not in df:
            df[col] = df["t_video_s"] if col == "t_vuelo_s" else defecto
    tramos = []
    for tramo_id, g in df.groupby("tramo_id"):
        g = g.sort_values("ts_ms").copy()
        con_gps = g[g.lat.notna() & g.lon.notna()]
        t = {"tramo_id": int(tramo_id), "n_fotogramas": len(g),
             "t_vuelo_s": {"desde": _f(g.t_vuelo_s.min(), 1), "hasta": _f(g.t_vuelo_s.max(), 1)},
             "inicio": _pos(con_gps.iloc[0]) if len(con_gps) else {"lat": None, "lon": None},
             "fin": _pos(con_gps.iloc[-1]) if len(con_gps) else {"lat": None, "lon": None},
             "pct_sin_gps": round(100 * (1 - len(con_gps) / len(g)), 1),
             "altitud_m": {"min": _f(g.alt_m.min(), 2), "max": _f(g.alt_m.max(), 2)},
             "total_obstaculos": int(g.n_obstaculos.sum()),
             "max_obstaculos_por_frame": int(g.n_obstaculos.max()),
             "frames_con_personas": int((g.n_personas > 0).sum()),
             "max_personas_por_frame": int(g.n_personas.max()),
             "frames_aglomeracion": int(g.aglomeracion.sum()),
             "total_vehiculos": int(g.n_vehiculos.sum()),
             "pct_terreno": (g.terreno.value_counts(normalize=True) * 100).round(1).to_dict(),
             "metodo_terreno": g.terreno_metodo.mode()[0],
             "frames_terreno_peligroso": int(g.terreno.isin(config.TERRENO_PELIGROSO).sum()),
             "frames_precipicio": int(g.precipicio.astype(bool).sum()),
             "precipicio_prob_max": _f(g.precipicio_prob.max(), 2),
             "distancia_m": distancia_m(g),
             "duracion_s": _f(g.t_vuelo_s.max() - g.t_vuelo_s.min() + 1, 1)}
        g["peligro_terreno"] = g.terreno.isin(config.TERRENO_PELIGROSO)
        g["precipicio"] = g.precipicio.astype(bool)
        g["puntaje"] = (g.precipicio.astype(int) * 200 + g.aglomeracion.astype(int) * 100
                        + g.peligro_terreno.astype(int) * 60 + g.n_obstaculos * 10
                        + g.n_vehiculos + g.n_personas)
        c = g[(g.n_obstaculos > 0) | g.aglomeracion | (g.n_vehiculos > 0) | (g.n_personas > 0)
              | g.peligro_terreno | g.precipicio]
        t["hallazgos"] = [{"video": f.video if isinstance(f.video, str) else "",
                           "t_video_s": float(f.t_video_s), "t_vuelo_s": _f(f.t_vuelo_s, 1),
                           "lat": _f(f.lat), "lon": _f(f.lon),
                           "n_obstaculos": int(f.n_obstaculos), "n_personas": int(f.n_personas),
                           "n_vehiculos": int(f.n_vehiculos),
                           "terreno": f.terreno, "terreno_conf": _f(f.terreno_conf, 2),
                           "precipicio": bool(f.precipicio), "precipicio_prob": _f(f.precipicio_prob, 2),
                           "imagen": f.imagen if isinstance(f.imagen, str) else ""}
                          for f in c.sort_values("puntaje", ascending=False).head(5).itertuples()]
        t["nivel_riesgo"] = nivel_riesgo(t)
        tramos.append(t)
    return tramos
