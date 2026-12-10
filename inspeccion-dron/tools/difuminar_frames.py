"""Difumina a las personas en los fotogramas YA guardados (procesados antes de la capa de privacidad).

    venv/bin/python tools/difuminar_frames.py            # solo cuenta qué cambiaría (no modifica nada)
    venv/bin/python tools/difuminar_frames.py --aplicar  # sobrescribe las imágenes (irreversible)
    venv/bin/python tools/difuminar_frames.py --aplicar --repasar   # repasa también las ya marcadas

Además de volver a detectar personas, busca los recuadros de "person" que YOLO dibujó al guardar la
imagen (color fijo) y difumina su interior: así también se cubren personas pequeñas o lejanas que
una segunda detección ya no encuentra.

Recorre salida/**/frames/*.jpg, detecta personas con YOLO y difumina cada una. Las imágenes
ya difuminadas se marcan en frames/.privacidad para no repetir el trabajo.
"""
import argparse
import sys
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import config                                         # noqa: E402
from ultralytics import YOLO                          # noqa: E402

from src.vision import Analizador                     # noqa: E402


def mascara_recuadros(img):
    """Interior de los recuadros dibujados con el color de 'person' en Ultralytics (BGR ~ 255,42,4).
    Cada recuadro es un contorno cerrado: sus huecos interiores son exactamente el área de la persona."""
    b, g, r = cv2.split(img)
    borde = ((b > 190) & (g < 100) & (r < 70)).astype(np.uint8) * 255
    contornos, jerarquia = cv2.findContours(borde, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
    interior = np.zeros(borde.shape, np.uint8)
    if jerarquia is None:
        return interior
    for c, h in zip(contornos, jerarquia[0]):
        if h[3] != -1 and cv2.contourArea(c) >= 150:          # hueco (tiene padre) y no es una letra
            cv2.drawContours(interior, [c], -1, 255, thickness=cv2.FILLED)
    return interior


def difuminar_mascara(img, mascara):
    if mascara.any():
        borroso = cv2.GaussianBlur(img, (31, 31), 0)
        img[mascara > 0] = borroso[mascara > 0]
    return img


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--aplicar", action="store_true", help="Sobrescribir las imágenes (irreversible)")
    ap.add_argument("--repasar", action="store_true", help="Procesar también las imágenes ya marcadas")
    a = ap.parse_args()
    modelo = YOLO(str(config.RUTA_DETECTOR)) if config.RUTA_DETECTOR.exists() else YOLO("yolov8n.pt")
    carpetas = sorted({p.parent for p in config.DIR_SALIDA.rglob("frames/*.jpg")})
    total_img = total_pers = 0
    for c in carpetas:
        hechas = set((c / ".privacidad").read_text().split()) if (c / ".privacidad").exists() else set()
        if a.repasar:
            hechas = set()
        for img_path in sorted(c.glob("*.jpg")):
            if img_path.name in hechas:
                continue
            img = cv2.imread(str(img_path))
            if img is None:
                continue
            r = modelo.predict(img, imgsz=1280, conf=0.10, verbose=False)[0]      # más sensible
            n = sum(1 for b in r.boxes if r.names[int(b.cls[0])].lower() in config.CLASES_PERSONA)
            mascara = mascara_recuadros(img)
            n_rect = int(cv2.connectedComponents(mascara)[0]) - 1
            if not n and not n_rect:
                continue
            total_img += 1
            total_pers += max(n, n_rect)
            if a.aplicar:
                cv2.imwrite(str(img_path), difuminar_mascara(Analizador._privacidad(img, r), mascara))
                if img_path.name not in hechas:
                    with open(c / ".privacidad", "a") as f:
                        f.write(img_path.name + "\n")
    accion = "difuminadas" if a.aplicar else "a difuminar (usa --aplicar para hacerlo)"
    print(f"{total_img} imágenes con {total_pers} personas {accion}, en {len(carpetas)} carpetas de frames.")


if __name__ == "__main__":
    main()
