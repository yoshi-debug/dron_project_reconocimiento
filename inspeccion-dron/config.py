"""Configuración central del proyecto. Si quieres cambiar un umbral, se cambia aquí."""
import os
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()                                   # lee el archivo .env

RAIZ = Path(__file__).resolve().parent
DIR_ENTRADA = RAIZ / "data" / "entrada"
DIR_SALIDA = RAIZ / "salida"
DIR_MODELOS = RAIZ / "modelos"

# ---------- Muestreo ----------
FPS_MUESTREO = 1.0            # fotogramas por segundo que se analizan

# ---------- Modelos ----------
# Si el archivo no existe, el detector usa yolov8n.pt (COCO) y el terreno una heurística de color.
RUTA_DETECTOR = DIR_MODELOS / "detector_obstaculos.pt"
RUTA_CLASIFICADOR = DIR_MODELOS / "clasificador_terreno.pt"
CONF_MIN = 0.25               # confianza mínima para aceptar una detección
IMG_SIZE = 640                # tamaño de entrada de YOLO

# ---------- Qué cuenta como obstáculo / persona (nombres de clase en minúsculas) ----------
CLASES_OBSTACULO = {"roca", "rock", "stone", "boulder", "debris", "escombro"}
CLASES_PERSONA = {"person", "persona"}
CLASES_VEHICULO = {"car", "truck", "bus", "motorcycle", "bicycle", "train"}
UMBRAL_AGLOMERACION = 3       # >= N personas en un fotograma = aglomeración

# ---------- Reglas de riesgo por tramo ----------
RIESGO_ALTO_ROCAS_MAX = 5     # rocas en un solo fotograma
RIESGO_ALTO_PCT_INESTABLE = 30.0   # % de fotogramas con terreno inestable

# ---------- LLM ----------
LLM_PROVIDER = os.getenv("LLM_PROVIDER", "gemini")
MODELO_GEMINI = os.getenv("MODELO_GEMINI", "gemini-2.5-flash")
MODELO_GROQ = os.getenv("MODELO_GROQ", "llama-3.3-70b-versatile")
PAUSA_ENTRE_LLAMADAS_S = 5    # respeta los límites por minuto del plan gratuito

# ---------- Servidor ----------
DIR_VUELOS = DIR_SALIDA / "vuelos"           # cada envío del celular queda en salida/vuelos/<id>/
API_TOKEN = os.getenv("API_TOKEN", "")       # si se define, el celular debe mandar X-API-Key
MAX_SUBIDA_MB = int(os.getenv("MAX_SUBIDA_MB", "2048"))

# ---------- Telemetría sin waypoints ----------
TRAMO_MAX_S = 30              # se abre un tramo nuevo cada 30 s de vuelo...
TRAMO_MAX_M = 25              # ...o cada 25 m recorridos (lo que ocurra primero)
GPS_MAX_BRECHA_MS = 5000      # si no hay GPS a menos de 5 s del fotograma, la posición es "sin dato"

# ---------- Misiones enviadas por la app (carpetas tierra_*/vuelo_*) ----------
DIR_MISIONES = RAIZ / "vuelos"               # vuelos/<mision>/<sesion>/{resumen.json,telemetria.csv,video*.mp4}

# ---------- Terreno: clasificación de escena con OpenCLIP (sin entrenamiento) ----------
# TERRENO_METODO = clip (por defecto) | heuristico. Si hay modelos/clasificador_terreno.pt, se usa ese.
TERRENO_METODO = os.getenv("TERRENO_METODO", "clip")
CLIP_MODELO = "ViT-B-32"
CLIP_PESOS = "laion2b_s34b_b79k"
TERRENO_CLASES = {          # clase -> frases que la describen (el modelo funciona mejor en inglés)
    "acantilado": ["an aerial drone photo of a cliff edge with a steep vertical drop",
                   "a steep rocky cliff face seen from above",
                   "a precipice at the edge of a mountain path"],
    "barranco": ["an aerial drone photo of a deep ravine or gully",
                 "a canyon or gorge with steep walls seen from a drone",
                 "a dry ravine with eroded steep sides"],
    "pendiente_fuerte": ["a very steep hillside seen from a drone",
                         "a steep mountain slope with loose soil and rocks",
                         "a landslide on a steep hill"],
    "agua": ["a river or stream seen from a drone", "a lake or pond seen from above",
             "flooded ground with water"],
    "camino_pavimentado": ["an asphalt road seen from a drone", "a paved street or highway from above"],
    "sendero_tierra": ["a dirt path or unpaved trail seen from a drone", "a gravel track in the countryside"],
    "vegetacion": ["grass, bushes and trees seen from a drone", "a green park or garden",
                   "farm fields seen from above"],
    "zona_urbana": ["buildings and houses seen from a drone", "a city street with buildings",
                    "the wall of a building close up"],
    "terreno_arido": ["flat dry desert ground seen from a drone", "flat sandy or stony terrain"],
    "suelo_cercano": ["a close-up photo of grass and dirt on the ground",
                      "a camera on the ground looking at grass and soil",
                      "a blurry close-up of the ground during takeoff or landing"],
}
TERRENO_PELIGROSO = {"acantilado", "barranco", "pendiente_fuerte", "agua"}
UMBRAL_TERRENO_PELIGROSO = 0.45     # confianza mínima para afirmar un terreno peligroso
RIESGO_ALTO_PCT_PRECIPICIO = 10.0   # % de fotogramas con acantilado/barranco -> riesgo alto
RIESGO_MEDIO_PCT_PELIGROSO = 5.0    # % con cualquier terreno peligroso -> riesgo medio
MIN_FRAMES_TERRENO_PELIGROSO = 2       # un solo fotograma no basta para subir el riesgo
ALTURA_MIN_TERRENO_M = 3.0          # por debajo (despegue/aterrizaje) no se afirma terreno peligroso

# ---------- Detector de precipicios / acantilados (OpenCLIP, mismo modelo que el terreno) ----------
# Probabilidad = parecido con frases de "borde con caída" frente a frases de "terreno seguro".
PRECIPICIO_POSITIVAS = [
    "an aerial drone photo looking over the edge of a cliff with a steep drop",
    "a sheer cliff face dropping down to the ground far below",
    "the edge of a precipice next to a trail",
    "a deep ravine with near vertical walls seen from above",
    "a steep drop-off at the edge of a mountain road",
    "a canyon rim with a long fall below",
]
PRECIPICIO_NEGATIVAS = [
    "flat ground seen from a drone", "a paved road seen from above", "a grassy park or garden",
    "buildings and a street seen from a drone", "a gentle hillside with grass",
    "a close-up of grass and soil", "the wall of a building close up", "a dirt trail on flat terrain",
    "people standing on flat ground", "farm fields seen from above",
]
UMBRAL_PRECIPICIO = 0.60       # probabilidad mínima para considerar un fotograma "posible precipicio"
MIN_FRAMES_PRECIPICIO = 2      # fotogramas SEGUIDOS necesarios para confirmarlo

# ---------- Privacidad ----------
# Difumina a las personas en las imágenes que se GUARDAN (el análisis usa la imagen original).
PRIVACIDAD_DIFUMINAR_PERSONAS = os.getenv("PRIVACIDAD_DIFUMINAR_PERSONAS", "1") == "1"
# Si es 0, al LLM no se le envían coordenadas GPS (el informe usa "sin dato" en su lugar).
LLM_ENVIAR_COORDENADAS = os.getenv("LLM_ENVIAR_COORDENADAS", "1") == "1"
