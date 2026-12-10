"""Capas de seguridad del servidor de informes.

1. Autenticación   token obligatorio para quien NO está en esta misma PC. Se acepta por cabecera
                   (X-API-Key, para scripts y el celular) o por cookie de sesión HttpOnly (navegador).
                   Nunca por la URL: los tokens en URLs quedan en logs, historial y cabecera Referer.
2. Anti fuerza bruta tras 10 intentos fallidos en 10 min, esa IP queda bloqueada 10 min (429).
3. Límites de uso   cantidad de subidas por minuto por IP y tamaño máximo de la cola de trabajo.
4. Cabeceras        CSP, nosniff, anti-iframe, sin Referer, sin caché en datos sensibles.
5. Auditoría        logs/auditoria.jsonl: quién (IP), cuándo y qué (sin guardar secretos).

El token se toma de API_TOKEN (.env) o, si no existe, se genera uno aleatorio y se guarda en
inspeccion-dron/.api_token con permisos 600 (solo el usuario dueño puede leerlo).
"""
import hmac
import ipaddress
import json
import os
import secrets
import threading
import time
from collections import defaultdict, deque
from pathlib import Path

from fastapi import HTTPException, Request

import config

ARCHIVO_TOKEN = config.RAIZ / ".api_token"
ARCHIVO_AUDITORIA = config.RAIZ / "logs" / "auditoria.jsonl"
COOKIE = "sesion_dron"
DURACION_SESION_S = 12 * 3600
MAX_FALLOS, VENTANA_FALLOS_S, BLOQUEO_S = 10, 600, 600
MAX_SUBIDAS_MINUTO = int(os.getenv("MAX_SUBIDAS_MINUTO", "20"))
MAX_COLA = int(os.getenv("MAX_COLA", "50"))
# Desde esta misma PC (127.0.0.1) no se pide token. Ponlo en 0 si publicas el servidor con un
# túnel o proxy (cloudflared, ngrok, nginx): ahí TODO llega como 127.0.0.1.
CONFIAR_LOCAL = os.getenv("CONFIAR_LOCAL", "1") == "1"
CABECERAS_PROXY = ("x-forwarded-for", "x-real-ip", "forwarded", "cf-connecting-ip")

_lock = threading.Lock()
_sesiones: dict[str, float] = {}                    # id de sesión -> expira (epoch s)
_fallos: dict[str, deque] = defaultdict(deque)       # ip -> instantes de fallos
_bloqueos: dict[str, float] = {}                     # ip -> bloqueada hasta
_subidas: dict[str, deque] = defaultdict(deque)      # ip -> instantes de subidas


# ------------------------------------------------------------------ token
def _cargar_token() -> str:
    if config.API_TOKEN:
        return config.API_TOKEN
    if ARCHIVO_TOKEN.exists():
        return ARCHIVO_TOKEN.read_text(encoding="utf-8").strip()
    tok = secrets.token_urlsafe(24)
    fd = os.open(ARCHIVO_TOKEN, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(tok + "\n")
    return tok


TOKEN = _cargar_token()


def token_valido(valor: str | None) -> bool:
    """Comparación en tiempo constante (evita deducir el token midiendo tiempos de respuesta)."""
    return bool(valor) and hmac.compare_digest(valor.encode(), TOKEN.encode())


# ------------------------------------------------------------------ utilidades
def ip_cliente(request: Request) -> str:
    return request.client.host if request.client else "desconocida"


def es_local(request: Request) -> bool:
    if not CONFIAR_LOCAL or any(h in request.headers for h in CABECERAS_PROXY):
        return False                                 # vía proxy/túnel: no se confía en 127.0.0.1
    try:
        return ipaddress.ip_address(ip_cliente(request)).is_loopback
    except ValueError:
        return False


def auditar(request: Request | None, evento: str, **detalle):
    """Registro de seguridad en JSON Lines. Nunca incluir tokens ni contraseñas en `detalle`."""
    ARCHIVO_AUDITORIA.parent.mkdir(parents=True, exist_ok=True)
    linea = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "evento": evento,
             "ip": ip_cliente(request) if request else None, **detalle}
    with _lock, open(ARCHIVO_AUDITORIA, "a", encoding="utf-8") as f:
        f.write(json.dumps(linea, ensure_ascii=False) + "\n")


def _bloqueada(ip: str) -> bool:
    hasta = _bloqueos.get(ip)
    if hasta and hasta > time.time():
        return True
    _bloqueos.pop(ip, None)
    return False


def registrar_fallo(request: Request, motivo: str):
    ip, ahora = ip_cliente(request), time.time()
    with _lock:
        q = _fallos[ip]
        q.append(ahora)
        while q and q[0] < ahora - VENTANA_FALLOS_S:
            q.popleft()
        bloquear = len(q) >= MAX_FALLOS
        if bloquear:
            _bloqueos[ip] = ahora + BLOQUEO_S
            q.clear()
    auditar(request, "auth_fallida", motivo=motivo, ruta=request.url.path)
    if bloquear:
        auditar(request, "ip_bloqueada", segundos=BLOQUEO_S)


# ------------------------------------------------------------------ sesiones (navegador)
def crear_sesion() -> str:
    sid = secrets.token_urlsafe(32)
    with _lock:
        ahora = time.time()
        for k in [k for k, v in _sesiones.items() if v < ahora]:
            del _sesiones[k]
        _sesiones[sid] = ahora + DURACION_SESION_S
    return sid


def sesion_valida(sid: str | None) -> bool:
    if not sid:
        return False
    with _lock:
        exp = _sesiones.get(sid)
        return bool(exp and exp > time.time())


def cerrar_sesion(sid: str | None):
    with _lock:
        _sesiones.pop(sid or "", None)


def poner_cookie(response, sid: str, https: bool):
    response.set_cookie(COOKIE, sid, max_age=DURACION_SESION_S, httponly=True,
                        samesite="strict", secure=https, path="/")


# ------------------------------------------------------------------ dependencias FastAPI
def autorizar(request: Request):
    """Permite: esta misma PC, cabecera X-API-Key válida o cookie de sesión válida."""
    ip = ip_cliente(request)
    if _bloqueada(ip):
        raise HTTPException(429, "Demasiados intentos fallidos; espera unos minutos.")
    if es_local(request) or sesion_valida(request.cookies.get(COOKIE)):
        return
    clave = request.headers.get("x-api-key")
    if token_valido(clave):
        return
    registrar_fallo(request, "token incorrecto" if clave else "sin credenciales")
    raise HTTPException(401, "Se requiere autenticación (cabecera X-API-Key o iniciar sesión).")


def limitar_subidas(request: Request):
    """Máximo MAX_SUBIDAS_MINUTO subidas por IP y minuto, y cola de trabajo acotada."""
    from servidor import trabajos
    ip, ahora = ip_cliente(request), time.time()
    with _lock:
        q = _subidas[ip]
        while q and q[0] < ahora - 60:
            q.popleft()
        if len(q) >= MAX_SUBIDAS_MINUTO:
            exceso = True
        else:
            exceso = False
            q.append(ahora)
    if exceso:
        auditar(request, "limite_subidas")
        raise HTTPException(429, "Demasiadas subidas en un minuto; espera un momento.")
    if trabajos.tamano_cola() >= MAX_COLA:
        raise HTTPException(503, "La cola de procesamiento está llena; reintenta más tarde.")


# ------------------------------------------------------------------ cabeceras HTTP
CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
       "connect-src 'self'; object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'")


async def cabeceras_seguridad(request: Request, call_next):
    resp = await call_next(request)
    h = resp.headers
    h["Content-Security-Policy"] = CSP            # el navegador no ejecuta scripts inyectados
    h["X-Content-Type-Options"] = "nosniff"       # no "adivinar" tipos (evita ejecutar subidas)
    h["X-Frame-Options"] = "DENY"                 # nadie puede incrustar el panel (clickjacking)
    h["Referrer-Policy"] = "no-referrer"          # no filtrar URLs a otros sitios
    h["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    h["Cross-Origin-Opener-Policy"] = "same-origin"
    h["Cross-Origin-Resource-Policy"] = "same-origin"
    if request.url.path.startswith(("/api/", "/vuelos/")):
        h["Cache-Control"] = "no-store"           # fotos/coordenadas no quedan en cachés
    if request.url.scheme == "https":
        h["Strict-Transport-Security"] = "max-age=31536000"
    return resp


# ------------------------------------------------------------------ permisos de archivos
def endurecer_permisos():
    """Archivos nuevos solo legibles por el dueño; .env, datos y resultados sin acceso de otros usuarios."""
    os.umask(0o077)
    for ruta, modo in ((config.RAIZ / ".env", 0o600), (ARCHIVO_TOKEN, 0o600),
                       (config.DIR_SALIDA, 0o700), (config.DIR_MISIONES, 0o700),
                       (ARCHIVO_AUDITORIA.parent, 0o700)):
        try:
            if Path(ruta).exists():
                os.chmod(ruta, modo)
        except OSError:
            pass
