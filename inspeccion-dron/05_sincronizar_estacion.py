"""Trae por Wi-Fi los vuelos de la estación de tierra (drone-ground-station) y genera los informes.

Las dos laptops conectadas a la MISMA zona Wi-Fi (la del celular). La estación de tierra de tu
compañero expone sus carpetas de vuelo por HTTP; este script las copia a vuelos/<mision>/ con el
mismo formato (tierra_*/vuelo_* con resumen.json, telemetria.csv, video*.mp4).

    # comprobar la conexión y copiar una vez
    venv/bin/python 05_sincronizar_estacion.py --estacion http://192.168.43.120:8000 --mision ruta_1500

    # durante el recorrido: revisar cada 20 s y generar el informe de cada tramo al llegar su video
    venv/bin/python 05_sincronizar_estacion.py --estacion http://192.168.43.120:8000 --mision ruta_1500 \\
        --cada 20 --procesar --sin-llm

Si la estación usa token: --token <token> (o variable STATION_TOKEN). Ctrl+C para detenerlo. Volver a ejecutarlo es seguro: solo descarga lo nuevo o lo que cambió.
"""
import argparse
import os
import time
from datetime import date
from email.utils import parsedate_to_datetime
from pathlib import Path

import requests

import config
from src.mision import NOMBRE_VALIDO

TIMEOUT = (5, 60)          # (conectar, leer) en segundos
EXT_PERMITIDAS = {".json", ".csv", ".mp4", ".mov", ".mkv", ".avi"}
MAX_BYTES = config.MAX_SUBIDA_MB * 1024 * 1024


def nombre_seguro(nombre) -> bool:
    """La estación es otra máquina: sus ids y nombres de archivo no se usan sin validar
    (evita escribir fuera de la carpeta de la misión con nombres como '../../.bashrc')."""
    return isinstance(nombre, str) and bool(NOMBRE_VALIDO.match(nombre)) and nombre not in (".", "..")


def log(msg):
    print(time.strftime("%H:%M:%S"), msg, flush=True)


def descargar(sesion, url, destino: Path, tam_local=None) -> bool:
    """Descarga si no existe o cambió de tamaño. Escribe en .part y renombra al final."""
    with sesion.get(url, stream=True, timeout=TIMEOUT) as r:
        r.raise_for_status()
        tam = int(r.headers.get("content-length", -1))
        if tam_local is not None and tam == tam_local:
            return False
        if tam > MAX_BYTES:
            raise ValueError(f"{destino.name}: {tam} bytes supera el límite")
        tmp = destino.with_name(destino.name + ".part")
        total = 0
        with open(tmp, "wb") as f:
            for bloque in r.iter_content(1024 * 1024):
                total += len(bloque)
                if total > MAX_BYTES:                     # el servidor podría mentir en content-length
                    f.close()
                    tmp.unlink(missing_ok=True)
                    raise ValueError(f"{destino.name}: supera el límite de {config.MAX_SUBIDA_MB} MB")
                f.write(bloque)
        tmp.replace(destino)
        fecha = r.headers.get("last-modified")
        if fecha:                       # conserva la fecha original (sirve para estimar el inicio del video)
            ts = parsedate_to_datetime(fecha).timestamp()
            os.utime(destino, (ts, ts))
    return True


def sincronizar(estacion, mision, fecha, sesion) -> list[str]:
    vuelos = sesion.get(f"{estacion}/api/flights", timeout=TIMEOUT).json()
    elegidos = [v for v in vuelos if f"_{fecha}_" in v["id"] and v.get("files")]
    cambios = []
    base = (config.DIR_MISIONES / mision).resolve()
    for v in sorted(elegidos, key=lambda x: x.get("started_at_ms") or 0):
        if not nombre_seguro(v.get("id")):
            log(f"AVISO: se ignora un vuelo con id no válido: {str(v.get('id'))[:40]!r}")
            continue
        d = (base / v["id"]).resolve()
        if d.parent != base:
            continue
        d.mkdir(parents=True, exist_ok=True)
        nuevos = []
        archivos = [f for f in v["files"] if f != "resumen.json"] + ["resumen.json"]   # resumen al final
        for nombre in archivos:
            if nombre not in v["files"]:
                continue
            if not nombre_seguro(nombre) or Path(nombre).suffix.lower() not in EXT_PERMITIDAS:
                log(f"AVISO: se ignora el archivo {str(nombre)[:40]!r} de {v['id']} (nombre o tipo no permitido)")
                continue
            local = d / nombre
            tam_local = local.stat().st_size if local.exists() and nombre.endswith(".mp4") else None
            url = f"{estacion}/api/flights/{v['id']}/files/{nombre}"
            if descargar(sesion, url, local, tam_local) and nombre.endswith(".mp4"):
                nuevos.append(nombre)
        if nuevos:
            cambios.append(f"{v['id']}: {', '.join(nuevos)}")
    return cambios


def procesar(mision, tipo_ruta, usar_llm):
    from servidor import trabajos
    for jid in trabajos.encolar_mision(mision, tipo_ruta, usar_llm=usar_llm):
        log(f"Generando informe de {jid} ...")
        est = trabajos.procesar_ahora(jid)
        if est["estado"] == "listo":
            log(f"  listo ({est.get('metodo_informe')}), riesgo {est.get('niveles_riesgo')} -> "
                f"salida/vuelos/{jid}/reporte.md")
        else:
            log(f"  ERROR: {est.get('error')}")


def main():
    ap = argparse.ArgumentParser(description="Copia los vuelos de la estación de tierra y genera informes")
    ap.add_argument("--estacion", required=True, help="URL de la estación, p. ej. http://192.168.43.120:8000")
    ap.add_argument("--mision", required=True, help="Nombre de la misión, p. ej. ruta_1500")
    ap.add_argument("--fecha", default=date.today().strftime("%Y%m%d"),
                    help="Solo vuelos de esta fecha AAAAMMDD (por defecto, hoy)")
    ap.add_argument("--cada", type=int, default=0, help="Repetir cada N segundos (0 = una sola vez)")
    ap.add_argument("--procesar", action="store_true", help="Generar el informe de cada vuelo con video")
    ap.add_argument("--tipo-ruta", choices=["a_pie", "vehiculo", "general"], default="general")
    ap.add_argument("--sin-llm", action="store_true", help="Informe con plantillas (sin Internet)")
    ap.add_argument("--token", default="",
                    help="Token de la estación. Mejor usa la variable STATION_TOKEN: los argumentos "
                         "de un comando son visibles para otros usuarios del sistema (ps)")
    a = ap.parse_args()
    estacion = a.estacion.rstrip("/")

    if a.token:
        log("AVISO: --token es visible en la lista de procesos; prefiere la variable STATION_TOKEN.")
    a.token = a.token or os.getenv("STATION_TOKEN", "")
    if estacion.startswith("http://") and a.token:
        log("AVISO: el token viaja sin cifrar (http). Úsalo solo en una red de confianza.")
    sesion = requests.Session()
    if a.token:
        sesion.headers["X-Station-Token"] = a.token
    try:
        sesion.get(f"{estacion}/api/health", timeout=TIMEOUT).raise_for_status()
        r = sesion.get(f"{estacion}/api/flights", timeout=TIMEOUT)
        if r.status_code == 401:
            raise SystemExit("La estación pide token: usa --token <token de station_token.txt de tu compañero>")
        r.raise_for_status()
        log(f"Conectado a la estación {estacion}. Misión: vuelos/{a.mision} · fecha {a.fecha}")
        (config.DIR_MISIONES / a.mision).mkdir(parents=True, exist_ok=True)
    except requests.RequestException as e:
        raise SystemExit(f"No se pudo conectar con {estacion}: {e}\n"
                         "Revisa: misma zona Wi-Fi, IP correcta, estación encendida y firewall de Windows.")

    while True:
        try:
            cambios = sincronizar(estacion, a.mision, a.fecha, sesion)
            for c in cambios:
                log(f"Nuevo video: {c}")
            if not cambios and not a.cada:
                log("Sin videos nuevos.")
            if a.procesar:
                procesar(a.mision, a.tipo_ruta, not a.sin_llm)
        except requests.RequestException as e:
            log(f"Sin conexión con la estación ({type(e).__name__}); se reintenta.")
        except Exception as e:                       # un vuelo con datos raros no detiene el recorrido
            log(f"ERROR: {type(e).__name__}: {e}")
            if not a.cada:
                raise
        if not a.cada:
            break
        time.sleep(a.cada)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nDetenido.")
