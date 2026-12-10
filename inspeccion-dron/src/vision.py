"""Visión: detección de obstáculos/personas con YOLOv8 y clasificación del terreno."""
from collections import Counter

import cv2
import numpy as np
from ultralytics import YOLO

import config


def terreno_heuristico(frame):
    """Plan B sin modelo entrenado: % de píxeles con color de arena (HSV).
    Solo distingue 'arenoso' de 'otro'. NO puede detectar 'inestable'."""
    hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
    # En OpenCV el matiz va de 0 a 179: 10-35 ≈ amarillo/anaranjado (arena)
    mascara = cv2.inRange(hsv, (10, 30, 100), (35, 160, 255))
    proporcion = float(np.count_nonzero(mascara)) / mascara.size
    if proporcion >= 0.45:
        return "arenoso", proporcion, "heuristico"
    return "otro", 1.0 - proporcion, "heuristico"


class Analizador:
    def __init__(self):
        if config.RUTA_DETECTOR.exists():
            self.detector = YOLO(str(config.RUTA_DETECTOR))
            self.detector_propio = True
        else:
            print("AVISO: no hay detector propio; se usa yolov8n.pt (COCO: solo personas, vehículos...).")
            self.detector = YOLO("yolov8n.pt")        # se descarga solo la primera vez (~6 MB)
            self.detector_propio = False

        self.clasificador = None
        self.clip = None
        if config.RUTA_CLASIFICADOR.exists():
            self.clasificador = YOLO(str(config.RUTA_CLASIFICADOR))
        elif config.TERRENO_METODO == "clip":
            try:
                from src.terreno_clip import ClasificadorTerrenoCLIP
                self.clip = ClasificadorTerrenoCLIP()
                print("Terreno: clasificación de escena con OpenCLIP (acantilado, barranco, pendiente…).")
            except Exception as e:
                print(f"AVISO: OpenCLIP no disponible ({type(e).__name__}: {e}); se usa la heurística de color.")
        else:
            print("AVISO: no hay clasificador de terreno; se usa la heurística de color.")

    def analizar(self, frame) -> dict:
        r = self.detector.predict(frame, imgsz=config.IMG_SIZE,
                                  conf=config.CONF_MIN, verbose=False)[0]
        conteo, conf_max = Counter(), 0.0
        for caja in r.boxes:
            nombre = r.names[int(caja.cls[0])].lower()
            conteo[nombre] += 1
            conf_max = max(conf_max, float(caja.conf[0]))

        n_obst = sum(n for c, n in conteo.items() if c in config.CLASES_OBSTACULO)
        n_pers = sum(n for c, n in conteo.items() if c in config.CLASES_PERSONA)
        n_veh = sum(n for c, n in conteo.items() if c in config.CLASES_VEHICULO)
        terreno, t_conf, metodo, p_prec = self._terreno(frame)
        peligro = terreno in config.TERRENO_PELIGROSO or (p_prec or 0) >= config.UMBRAL_PRECIPICIO
        hay_algo = (n_obst + n_pers + n_veh) > 0 or peligro
        return {
            "conteo": dict(conteo),
            "n_obstaculos": n_obst,
            "n_personas": n_pers,
            "n_vehiculos": n_veh,
            "aglomeracion": n_pers >= config.UMBRAL_AGLOMERACION,   # regla de negocio
            "conf_max": conf_max,
            "terreno": terreno, "terreno_conf": t_conf, "terreno_metodo": metodo,
            "precipicio_prob": p_prec,
            "anotado": self._anotar(r.plot(img=self._privacidad(frame, r)), terreno, t_conf, p_prec)
                       if hay_algo else None,
        }

    @staticmethod
    def _privacidad(frame, r):
        """Copia del fotograma con las personas difuminadas (no se guardan rostros identificables)."""
        img = frame.copy()
        if not config.PRIVACIDAD_DIFUMINAR_PERSONAS:
            return img
        h, w = img.shape[:2]
        for caja in r.boxes:
            if r.names[int(caja.cls[0])].lower() not in config.CLASES_PERSONA:
                continue
            x1, y1, x2, y2 = (int(v) for v in caja.xyxy[0])
            x1, y1, x2, y2 = max(0, x1), max(0, y1), min(w, x2), min(h, y2)
            if x2 - x1 < 2 or y2 - y1 < 2:
                continue
            zona = img[y1:y2, x1:x2]
            k = max(15, (min(x2 - x1, y2 - y1) // 3) | 1)          # núcleo impar proporcional al tamaño
            img[y1:y2, x1:x2] = cv2.GaussianBlur(zona, (k, k), 0)
        return img

    @staticmethod
    def _anotar(img, terreno, conf, p_prec=None):
        """Rótulo de terreno peligroso / precipicio sobre la imagen (además de las cajas de YOLO)."""
        texto = None
        if (p_prec or 0) >= config.UMBRAL_PRECIPICIO:
            texto = f"POSIBLE PRECIPICIO ({p_prec:.0%})"
        elif terreno in config.TERRENO_PELIGROSO:
            texto = f"TERRENO: {terreno.upper()} ({conf:.0%})"
        if texto:
            cv2.rectangle(img, (0, img.shape[0] - 46), (min(img.shape[1], 24 + 19 * len(texto)), img.shape[0]),
                          (0, 0, 200), -1)
            cv2.putText(img, texto, (12, img.shape[0] - 14), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (255, 255, 255), 2)
        return img

    def _terreno(self, frame):
        if self.clip is not None:
            clase, conf, p_prec = self.clip.analizar(frame)
            return clase, conf, "clip", p_prec
        if self.clasificador is None:
            return (*terreno_heuristico(frame), None)
        r = self.clasificador.predict(frame, imgsz=224, verbose=False)[0]
        return r.names[int(r.probs.top1)].lower(), float(r.probs.top1conf), "modelo", None