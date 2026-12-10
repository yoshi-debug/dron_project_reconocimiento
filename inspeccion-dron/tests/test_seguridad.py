"""Pruebas de seguridad del servidor de informes (sin abrir puertos: cliente de pruebas en proceso).

    venv/bin/python tests/test_seguridad.py

Simula a un atacante en la misma red Wi-Fi (IP 192.168.43.x) y a la propia laptop (127.0.0.1).
Los datos de prueba se crean en misiones/vuelos con prefijo `zz_prueba_` y se borran al final.
"""
import io
import os
import shutil
import stat
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import config                                    # noqa: E402
from fastapi.testclient import TestClient        # noqa: E402
from servidor import app as m, seguridad, trabajos   # noqa: E402

resultados = []


def prueba(nombre, condicion):
    resultados.append((nombre, bool(condicion)))
    print(f"{'OK  ' if condicion else 'FALLA'} {nombre}")


def cliente(ip):
    return TestClient(m.app, client=(ip, 50000))


def main():
    with TestClient(m.app):                       # ejecuta el arranque (permisos, trabajador)
        pass
    atacante, local = cliente("192.168.43.66"), cliente("127.0.0.1")
    listos = [e for e in trabajos.listar() if e and e.get("estado") == "listo"]
    vid = listos[0]["id"] if listos else None
    TOKEN = seguridad.TOKEN

    # ---- 1. Autenticación
    prueba("Atacante sin token: lista de vuelos bloqueada (401)", atacante.get("/api/vuelos").status_code == 401)
    prueba("Atacante sin token: panel/coordenadas bloqueados (401)",
           atacante.get("/api/dashboard").status_code == 401)
    if vid:
        prueba("Atacante sin token: fotos bloqueadas (401)",
               atacante.get(f"/api/vuelos/{vid}/frames/x.jpg").status_code == 401)
    prueba("Token por URL (?token=) ya no se acepta", cliente("192.168.43.67").get(
        "/api/vuelos", params={"token": TOKEN}).status_code == 401)
    prueba("Cabecera X-API-Key válida: acceso permitido", cliente("192.168.43.68").get(
        "/api/vuelos", headers={"X-API-Key": TOKEN}).status_code == 200)
    prueba("La propia laptop (127.0.0.1) entra sin token", local.get("/api/vuelos").status_code == 200)
    prueba("Vía proxy/túnel (X-Forwarded-For) desde 127.0.0.1 SÍ pide token",
           local.get("/api/vuelos", headers={"X-Forwarded-For": "8.8.8.8"}).status_code == 401)

    # ---- 2. Sesión del navegador
    nav = cliente("192.168.43.69")
    r = nav.post("/api/sesion", json={"token": "incorrecto"})
    prueba("Inicio de sesión con token incorrecto rechazado (401)", r.status_code == 401)
    r = nav.post("/api/sesion", json={"token": TOKEN})
    cookie = r.headers.get("set-cookie", "")
    prueba("Inicio de sesión correcto crea cookie HttpOnly + SameSite=Strict",
           r.status_code == 200 and "httponly" in cookie.lower() and "samesite=strict" in cookie.lower())
    prueba("Con la cookie de sesión el panel es accesible", nav.get("/api/dashboard").status_code == 200)
    nav.delete("/api/sesion")
    prueba("Tras cerrar sesión el acceso vuelve a estar bloqueado", nav.get("/api/dashboard").status_code == 401)

    # ---- 3. Fuerza bruta
    bruto = cliente("192.168.43.70")
    codigos = [bruto.get("/api/vuelos", headers={"X-API-Key": f"intento{i}"}).status_code for i in range(12)]
    prueba(f"Fuerza bruta: bloqueo tras 10 fallos (códigos {codigos[8:]})", 429 in codigos)
    prueba("Una IP bloqueada no entra ni con el token correcto",
           bruto.get("/api/vuelos", headers={"X-API-Key": TOKEN}).status_code == 429)

    # ---- 4. Navegador: XSS y cabeceras
    if vid:
        r = local.get(f"/vuelos/{vid}", params={"token": '"><script>alert(1)</script>'})
        prueba("XSS reflejado eliminado (el script no aparece en la página)",
               "<script>alert(1)</script>" not in r.text)
    r = local.get("/")
    csp = r.headers.get("content-security-policy", "")
    prueba("CSP sin scripts en línea (script-src 'self')", "script-src 'self'" in csp and "unsafe-inline" not in csp.split("script-src")[1].split(";")[0])
    prueba("La página principal no tiene <script> en línea", "<script>" not in r.text)
    prueba("Cabeceras nosniff, anti-iframe y sin Referer",
           r.headers.get("x-content-type-options") == "nosniff" and r.headers.get("x-frame-options") == "DENY"
           and r.headers.get("referrer-policy") == "no-referrer")
    prueba("Datos de la API sin caché (no-store)", local.get("/api/vuelos").headers.get("cache-control") == "no-store")
    prueba("/docs y /openapi.json desactivados", local.get("/docs").status_code == 404
           and local.get("/openapi.json").status_code == 404)

    # ---- 5. Validación de entradas
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("vuelo_x/resumen.json", '{"flight_id": "vuelo_x"}')
        with z.open("vuelo_x/video.mp4", "w") as f:
            for _ in range(300):
                f.write(b"\0" * (1 << 20))
    r = local.post("/api/misiones/zz_prueba_bomba/zip", files={"archivo": ("m.zip", buf.getvalue())})
    escrito = (config.DIR_MISIONES / "zz_prueba_bomba" / "vuelo_x" / "video.mp4").exists()
    prueba(f"Bomba ZIP (0.3 MB -> 300 MB) rechazada sin escribir en disco ({r.status_code})",
           r.status_code in (413, 422) and not escrito)
    falso = [("archivos", ("resumen.json", b'{"flight_id": "vuelo_falso"}')),
             ("archivos", ("video.mp4", b"#!/bin/sh\necho no es un video\n"))]
    r = local.post("/api/misiones/zz_prueba_falso/sesiones", files=falso)
    quedo = (config.DIR_MISIONES / "zz_prueba_falso" / "vuelo_falso" / "video.mp4").exists()
    prueba(f"Archivo .mp4 que no es video rechazado y borrado ({r.status_code})", r.status_code == 422 and not quedo)
    r = local.post("/api/misiones/..%2F..%2Fetc/sesiones", files=falso)
    prueba(f"Nombre de misión con '../' rechazado ({r.status_code})", r.status_code in (404, 422))
    traversal = [("archivos", ("resumen.json", b'{"flight_id": "../../fuera"}'))]
    prueba("flight_id con '../' rechazado",
           local.post("/api/misiones/zz_prueba_tr/sesiones", files=traversal).status_code == 422)

    # ---- 6. Límite de subidas
    rafaga = cliente("192.168.43.71")
    cods = [rafaga.post("/api/misiones/zz_prueba_rafaga/sesiones", headers={"X-API-Key": TOKEN},
                        files=[("archivos", ("resumen.json", b"{}"))]).status_code for _ in range(22)]
    prueba(f"Límite de {seguridad.MAX_SUBIDAS_MINUTO} subidas/minuto por IP (última: {cods[-1]})", cods[-1] == 429)

    # ---- 7. Sincronizador: una estación maliciosa no puede escribir fuera de la misión
    import importlib.util
    spec = importlib.util.spec_from_file_location("sync", config.RAIZ / "05_sincronizar_estacion.py")
    sync = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(sync)

    class Resp:
        def __init__(self, data): self.data = data
        def json(self): return self.data

    class EstacionMaliciosa:
        def get(self, url, **kw):
            return Resp([{"id": "../../../zz_fuera_20260101_", "files": ["resumen.json"]},
                         {"id": "vuelo_20260101_000000", "files": ["../../../../zz_escape.txt", ".bashrc"]}])
    sync.log = lambda *_: None
    sync.sincronizar("http://estacion", "zz_prueba_sync", "20260101", EstacionMaliciosa())
    fuera = [p for p in (config.RAIZ.parent / "zz_escape.txt", config.RAIZ / "zz_escape.txt",
                         config.DIR_MISIONES.parent / "zz_fuera_20260101_") if p.exists()]
    prueba("Sincronizador: nombres con '../' de una estación falsa ignorados", not fuera)

    # ---- 8. Auditoría y permisos
    log = seguridad.ARCHIVO_AUDITORIA.read_text(encoding="utf-8")
    prueba("Auditoría registra fallos, bloqueos y sesiones",
           all(e in log for e in ("auth_fallida", "ip_bloqueada", "sesion_iniciada")))
    prueba("La auditoría nunca guarda el token", TOKEN not in log)
    modo = lambda p: stat.S_IMODE(os.stat(p).st_mode)
    prueba(f".env solo legible por el dueño ({oct(modo(config.RAIZ / '.env'))})",
           not (config.RAIZ / ".env").exists() or modo(config.RAIZ / ".env") == 0o600)
    prueba(f".api_token solo legible por el dueño ({oct(modo(seguridad.ARCHIVO_TOKEN))})",
           modo(seguridad.ARCHIVO_TOKEN) == 0o600)
    prueba(f"Carpetas de resultados sin acceso para otros ({oct(modo(config.DIR_SALIDA))})",
           modo(config.DIR_SALIDA) == 0o700)

    # ---- limpieza
    for d in config.DIR_MISIONES.glob("zz_prueba_*"):
        shutil.rmtree(d, ignore_errors=True)
    for d in config.DIR_VUELOS.glob("zz_prueba_*"):
        shutil.rmtree(d, ignore_errors=True)

    fallas = [n for n, ok in resultados if not ok]
    print(f"\n{len(resultados) - len(fallas)}/{len(resultados)} pruebas superadas")
    sys.exit(1 if fallas else 0)


if __name__ == "__main__":
    main()
