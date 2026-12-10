#!/usr/bin/env bash
# Arranca TODO el sistema en esta laptop:
#   1. Estación de tierra (drone-ground-station) en :8000  ← la app del celular se conecta aquí
#   2. Servidor de informes (inspeccion-dron)      en :8001  ← ver informes en el navegador
#   3. Sincronizador: cada vuelo que aterriza se copia a inspeccion-dron/vuelos/<mision>/ y se genera su informe
#
# Uso:
#   ./iniciar_sistema.sh                      # misión ruta_AAAAMMDD, informes con Gemini
#   ./iniciar_sistema.sh ruta_1500            # nombre de misión propio
#   SIN_LLM=1 ./iniciar_sistema.sh ruta_1500  # sin Internet: informes con plantillas
#   TIPO_RUTA=a_pie ./iniciar_sistema.sh      # a_pie | vehiculo | general
#
# Requiere drone-ground-station junto a esta carpeta (o ESTACION_DIR=/ruta/a/drone-ground-station).
# Ctrl+C detiene los tres procesos.
set -euo pipefail

RAIZ="$(cd "$(dirname "$0")" && pwd)"
INSPECCION="$RAIZ/inspeccion-dron"
ESTACION="${ESTACION_DIR:-$(dirname "$RAIZ")/drone-ground-station}"
MISION="${1:-ruta_$(date +%Y%m%d)}"
TIPO_RUTA="${TIPO_RUTA:-general}"
LOGS="$RAIZ/logs"
umask 077
mkdir -p "$LOGS"

[ -x "$INSPECCION/venv/bin/python" ] || { echo "Falta el entorno de inspeccion-dron ($INSPECCION/venv)"; exit 1; }
[ -d "$ESTACION/backend" ] || { echo "No encuentro drone-ground-station en $ESTACION (usa ESTACION_DIR=...)"; exit 1; }
if [ ! -x "$ESTACION/backend/.venv/bin/python" ]; then
  echo "Instalando la estación de tierra (una sola vez)..."
  python3 -m venv "$ESTACION/backend/.venv"
  "$ESTACION/backend/.venv/bin/python" -m pip install -q --upgrade pip
  "$ESTACION/backend/.venv/bin/python" -m pip install -q -r "$ESTACION/backend/requirements.txt"
fi

PIDS=()
terminar() { echo; echo "Deteniendo..."; kill "${PIDS[@]}" 2>/dev/null || true; wait 2>/dev/null || true; }
trap terminar EXIT INT TERM

# 1. Estación de tierra, conectada al análisis (su botón GENERAR INFORME usa inspeccion-dron)
( cd "$ESTACION/backend" && INSPECCION_DIR="$INSPECCION" INSPECCION_PYTHON="$INSPECCION/venv/bin/python" \
    exec .venv/bin/python -m uvicorn app.main:app --host 0.0.0.0 --port 8000 ) > "$LOGS/estacion.log" 2>&1 &
PIDS+=($!)

# 2. Servidor de informes (HTTPS si existe certificado: inspeccion-dron/tools/generar_certificado.sh)
TLS=()
ESQUEMA=http
if [ -f "$INSPECCION/certs/servidor.crt" ] && [ -f "$INSPECCION/certs/servidor.key" ]; then
  TLS=(--ssl-certfile certs/servidor.crt --ssl-keyfile certs/servidor.key)
  ESQUEMA=https
fi
( cd "$INSPECCION" && exec venv/bin/uvicorn servidor.app:app --host 0.0.0.0 --port 8001 "${TLS[@]}" ) > "$LOGS/informes.log" 2>&1 &
PIDS+=($!)

for _ in $(seq 60); do curl -s -o /dev/null http://127.0.0.1:8000/api/health && break; sleep 1; done
curl -s -o /dev/null http://127.0.0.1:8000/api/health || { echo "La estación no arrancó; revisa $LOGS/estacion.log"; exit 1; }

TOKEN=""
[ -f "$ESTACION/backend/station_token.txt" ] && TOKEN="$(tr -d '[:space:]' < "$ESTACION/backend/station_token.txt")"
[ -n "${STATION_TOKEN:-}" ] && TOKEN="$STATION_TOKEN"

IP="$(hostname -I 2>/dev/null | awk '{print $1}')"
echo "================================================================"
echo " Estación de tierra : http://$IP:8000   ← poner esta dirección en la app (botón PC)"
echo " Panel de la estación: http://localhost:8000"
echo " Informes            : $ESQUEMA://$IP:8001   (desde otro equipo: token en inspeccion-dron/.api_token)"
[ "$ESQUEMA" = http ] && echo " AVISO: informes sin cifrar en la red. Para HTTPS: inspeccion-dron/tools/generar_certificado.sh"
echo " Misión              : inspeccion-dron/vuelos/$MISION   (tipo de ruta: $TIPO_RUTA)"
echo " Logs                : $LOGS/"
[ -n "$TOKEN" ] && echo " Token de la estación: activo (station_token.txt)"
echo "================================================================"

# 3. Sincronizador (primer plano): copia cada vuelo nuevo y genera su informe
ARGS=(--estacion http://127.0.0.1:8000 --mision "$MISION" --tipo-ruta "$TIPO_RUTA" --cada 15 --procesar)
[ -n "${SIN_LLM:-}" ] && ARGS+=(--sin-llm)
cd "$INSPECCION"
# el token va por variable de entorno, no como argumento (los argumentos se ven con `ps`)
STATION_TOKEN="$TOKEN" venv/bin/python 05_sincronizar_estacion.py "${ARGS[@]}" 2>&1 | grep --line-buffered -vE "fotogramas analizados|HF Hub|^Video "
