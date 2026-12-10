# Seguridad del sistema de reconocimiento

Qué se protege: **fotos con personas, coordenadas GPS de los recorridos, informes y claves de API**.
Quién podría atacar: cualquier equipo conectado a la misma zona Wi‑Fi del celular, un servicio
mal configurado (túnel/proxy), una estación de tierra falsa o manipulada, o un descuido al subir el
repositorio público a GitHub.

## 1. Vulnerabilidades encontradas (y comprobadas)

| # | Vulnerabilidad | Impacto | Estado |
|---|---|---|---|
| 1 | El servidor corría **sin autenticación** (`API_TOKEN` vacío) en `0.0.0.0` | Cualquiera en el Wi‑Fi veía vuelos, coordenadas GPS y descargaba fotos de personas | Corregida |
| 2 | Token aceptado en la **URL** (`?token=`) | Queda en logs, historial del navegador y cabecera Referer | Corregida |
| 3 | **XSS reflejado** en `/vuelos/{id}?token=…` | Ejecutar código en el navegador de quien abre el enlace (robar datos/sesión) | Corregida |
| 4 | Sin límite de intentos de token | Adivinar el token por fuerza bruta | Corregida |
| 5 | **Bomba ZIP**: 0.3 MB se descomprimían a 300 MB en memoria y disco | Llenar memoria/disco y tumbar el servidor | Corregida |
| 6 | Se aceptaban archivos `.mp4` que no eran video | Guardar contenido arbitrario; atacar al decodificador de video | Corregida |
| 7 | Sincronizador confiaba en los nombres de la estación (`../../`) | Una estación falsa podía escribir archivos fuera de la misión | Corregida |
| 8 | `/docs` y `/openapi.json` públicos | Mapa completo de la API para un atacante | Corregida |
| 9 | Sin cabeceras de seguridad (CSP, nosniff, anti‑iframe…) | Facilita XSS, clickjacking y filtración de URLs | Corregida |
| 10 | Sin límite de subidas ni de cola | Saturar la PC con trabajos | Corregida |
| 11 | `.env` con claves **legible por otros usuarios** (permisos 664) | Robo de las claves de Gemini/Groq | Corregida (600) |
| 12 | Fotos guardadas con **rostros** identificables | Datos personales (Ley 29733) expuestos ante cualquier filtración | Corregida para vuelos nuevos; herramienta para los anteriores |
| 13 | Token de la estación pasado como argumento de comando | Visible con `ps` para otros usuarios | Corregida (variable de entorno) |
| 14 | Tráfico HTTP sin cifrar | Captura de fotos, coordenadas y cookie en el Wi‑Fi | HTTPS opcional agregado |
| 15 | Repositorio público sin control de secretos | Subir una clave por error | Hook pre-commit agregado |

**Pendiente fuera de este proyecto:** la estación de tierra (`drone-ground-station`) y la app Android
usan HTTP sin token por defecto: cualquiera en el Wi‑Fi puede enviar telemetría falsa o descargar
vuelos de la estación. La app aún no envía token. Ver «Recomendaciones».

## 2. Pipeline del flujo protegido

```
 Dron ──radio──► Control ──USB──► Celular (app) ──Wi-Fi──► Estación de tierra (:8000)
                                                                   │  HTTP + token opcional (repo del compañero)
                                                                   ▼
 ┌──────────────────────── 05_sincronizar_estacion.py ─────────────────────────┐
 │ [V] ids y nombres validados (sin ../), solo .json/.csv/.mp4…, tamaño máximo   │
 │ [S] token por variable de entorno (no visible en `ps`)                        │
 └──────────────────────────────────────┬───────────────────────────────────────┘
                                        ▼
 Petición HTTP(S) a servidor de informes (:8001) desde navegador, celular o curl
   │
   ├─ [T] Capa de transporte   HTTPS con certificado propio (tools/generar_certificado.sh)
   ├─ [L] Límite de intentos   10 fallos en 10 min ⇒ IP bloqueada 10 min (429)
   ├─ [A] Autenticación        ¿127.0.0.1 sin proxy? → sí · ¿X-API-Key válida? → sí
   │                           ¿cookie de sesión HttpOnly válida? → sí · si no → 401
   ├─ [Q] Límites de uso       20 subidas/min por IP · cola máx. 50 (429/503)
   ├─ [V] Validación           firma real del video · ZIP con límites de tamaño, cantidad
   │                           y compresión · nombres sin ../ · textos acotados
   ▼
 Procesamiento (YOLO + OpenCLIP + telemetría)
   ├─ [P] Privacidad           personas difuminadas en las fotos que se guardan
   ├─ [P] Datos al LLM         solo JSON (nunca imágenes); coordenadas opcionales
   ▼
 Almacenamiento   salida/ y vuelos/ con permisos 700 · .env/.api_token 600 · umask 077
   ▼
 Respuesta al navegador
   ├─ [H] Cabeceras            CSP sin scripts en línea · nosniff · X-Frame-Options DENY
   │                           Referrer-Policy no-referrer · Cache-Control no-store
   ├─ [X] Salida escapada      informe Markdown escapado; ids y nombres escapados
   ▼
 [R] Auditoría  logs/auditoria.jsonl: inicios de sesión, fallos, bloqueos, subidas (sin secretos)
 [G] Repositorio  hook pre-commit: bloquea .env, tokens, claves privadas y valores de tu .env
```

## 3. Qué se agregó, por qué y cómo

| Capa | Qué | Por qué | Dónde |
|---|---|---|---|
| **[A] Autenticación** | Token obligatorio para quien no esté en la misma PC. Se genera solo (`.api_token`, permisos 600) si no defines `API_TOKEN`. Comparación en tiempo constante | Sin esto, cualquiera del Wi‑Fi veía todo | `servidor/seguridad.py` |
| **[A] Sesión del navegador** | Pantalla de acceso → cookie `HttpOnly` + `SameSite=Strict` (12 h). El token ya no va en URLs ni en `localStorage` | El JavaScript (y un XSS) no puede leer la cookie; `SameSite` bloquea peticiones desde otros sitios (CSRF) | `/api/sesion`, `static/app.js` |
| **Túnel/proxy** | Si llega `X-Forwarded-For` o similar, 127.0.0.1 deja de ser de confianza (`CONFIAR_LOCAL=0` para forzarlo) | Con cloudflared/ngrok todo llega como 127.0.0.1 | `seguridad.es_local` |
| **[L] Fuerza bruta** | Bloqueo por IP tras 10 fallos | Adivinar un token de 32 caracteres se vuelve imposible en la práctica | `registrar_fallo` |
| **[Q] Límites** | 20 subidas/min por IP, cola máx. 50 | Disponibilidad (DoS) | `limitar_subidas` |
| **[V] Validación** | Firma binaria de video, ZIP extraído por partes con límites, sin enlaces simbólicos, nombres seguros | Bomba ZIP, archivos disfrazados, recorrido de directorios | `servidor/validacion.py`, `05_sincronizar_estacion.py` |
| **[H] Cabeceras** | CSP `script-src 'self'` (JS movido a `/app.js`), nosniff, DENY, no-referrer, no-store, HSTS con HTTPS | Aunque se colara HTML malicioso, el navegador no lo ejecuta | `cabeceras_seguridad` |
| **Docs** | `/docs` solo con `DOCS=1` | No regalar el mapa de la API | `servidor/app.py` |
| **[P] Privacidad** | Personas difuminadas en las imágenes guardadas; `LLM_ENVIAR_COORDENADAS=0` para no enviar GPS al LLM | Minimizar datos personales (rostros, ubicación) | `src/vision.py`, `src/reporte.py` |
| **Permisos** | `.env`, `.api_token` → 600; `salida/`, `vuelos/`, `logs/` → 700; `umask 077` | Otros usuarios de la PC no pueden leer claves ni fotos | `endurecer_permisos` |
| **[T] HTTPS** | Certificado autofirmado para la red local; `iniciar_sistema.sh` lo usa si existe | Cifra fotos, coordenadas y la cookie en el Wi‑Fi | `tools/generar_certificado.sh` |
| **[R] Auditoría** | JSON Lines con fecha, IP y evento; nunca el token | Detectar intentos y reconstruir incidentes | `logs/auditoria.jsonl` |
| **[G] Repositorio** | Hook que bloquea commits con secretos | El repo es público | `tools/hooks/pre-commit` |

## 4. Uso

```bash
# token para entrar desde otro equipo (se crea solo al primer arranque)
cat inspeccion-dron/.api_token

# HTTPS en la red local (una vez; repetir si cambia la IP)
inspeccion-dron/tools/generar_certificado.sh

# scripts y celular: cabecera X-API-Key
curl -H "X-API-Key: $(cat inspeccion-dron/.api_token)" http://<ip>:8001/api/vuelos

# difuminar personas en fotos guardadas antes de esta versión (irreversible)
inspeccion-dron/venv/bin/python inspeccion-dron/tools/difuminar_frames.py --aplicar

# activar el hook anti-secretos (una vez por clon)
git config core.hooksPath inspeccion-dron/tools/hooks

# verificar todas las capas (30 pruebas)
inspeccion-dron/venv/bin/python inspeccion-dron/tests/test_seguridad.py
```

Variables: `API_TOKEN`, `CONFIAR_LOCAL` (1), `MAX_SUBIDAS_MINUTO` (20), `MAX_COLA` (50),
`PRIVACIDAD_DIFUMINAR_PERSONAS` (1), `LLM_ENVIAR_COORDENADAS` (1), `DOCS` (0).

## 5. Recomendaciones pendientes

1. **Rotar la clave de Gemini** (se mostró una vez en un registro de sesión) y la de Groq si se compartió.
2. **Repositorio público:** `Informe_dron.pdf` (rostros) y `vuelos/no_way_points/*/telemetria.csv`
   (GPS del campus con fecha y hora) están publicados. Si no deben ser públicos, hacer el repo privado
   o retirarlos también del historial.
3. **Estación de tierra:** crear `station_token.txt` cuando la app soporte enviar `X-Station-Token`;
   hasta entonces usarla solo en una red Wi‑Fi con contraseña fuerte y sin invitados.
4. **Zona Wi‑Fi del celular:** WPA2/WPA3 con contraseña larga; apagarla al terminar.
5. **Mantener actualizados** OpenCV, ffmpeg, PyTorch y Ultralytics (procesan archivos que llegan por la red).
