"""Clasificación del terreno y detector de precipicios sin entrenamiento (zero-shot) con OpenCLIP.

Cada clase de terreno se describe con varias frases; el fotograma se compara con todas y gana la
clase más parecida. No requiere imágenes de entrenamiento, pero puede equivocarse: por eso las
clases peligrosas (acantilado, barranco…) solo se asignan si superan un umbral de confianza.

La primera vez descarga los pesos del modelo (~600 MB) desde Hugging Face y los deja en caché.
"""
import cv2
import torch

import config


class ClasificadorTerrenoCLIP:
    def __init__(self):
        import open_clip
        from PIL import Image  # noqa: F401  (lo usa preprocess)

        torch.set_grad_enabled(False)
        self.modelo, _, self.preprocess = open_clip.create_model_and_transforms(
            config.CLIP_MODELO, pretrained=config.CLIP_PESOS)
        self.modelo.eval()
        tokenizer = open_clip.get_tokenizer(config.CLIP_MODELO)
        self.clases = list(config.TERRENO_CLASES)
        embs = []
        for clase in self.clases:                       # promedio de las frases de cada clase
            t = self.modelo.encode_text(tokenizer(config.TERRENO_CLASES[clase]))
            t = t / t.norm(dim=-1, keepdim=True)
            m = t.mean(dim=0)
            embs.append(m / m.norm())
        self.texto = torch.stack(embs)
        # Detector de precipicios: frases positivas (borde con caída) frente a negativas (terreno seguro)
        frases = config.PRECIPICIO_POSITIVAS + config.PRECIPICIO_NEGATIVAS
        t = self.modelo.encode_text(tokenizer(frases))
        self.texto_precipicio = t / t.norm(dim=-1, keepdim=True)
        self.n_positivas = len(config.PRECIPICIO_POSITIVAS)

    def _codificar(self, frame_bgr):
        from PIL import Image
        img = Image.fromarray(cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB))
        v = self.modelo.encode_image(self.preprocess(img).unsqueeze(0))
        return v / v.norm(dim=-1, keepdim=True)

    def _probs_terreno(self, v) -> dict:
        p = (100.0 * v @ self.texto.T).softmax(dim=-1)[0]
        return {c: float(p[i]) for i, c in enumerate(self.clases)}

    def _prob_precipicio(self, v) -> float:
        p = (100.0 * v @ self.texto_precipicio.T).softmax(dim=-1)[0]
        return float(p[:self.n_positivas].sum())

    def probabilidades(self, frame_bgr) -> dict:
        return self._probs_terreno(self._codificar(frame_bgr))

    def analizar(self, frame_bgr):
        """-> (clase_terreno, confianza, probabilidad_precipicio) con una sola pasada del modelo."""
        v = self._codificar(frame_bgr)
        clase, conf = self._elegir(self._probs_terreno(v))
        return clase, conf, self._prob_precipicio(v)

    def clasificar(self, frame_bgr):
        return self._elegir(self.probabilidades(frame_bgr))

    @staticmethod
    def _elegir(probs):
        """-> (clase, confianza). Una clase peligrosa con poca confianza queda como 'indeterminado'."""
        clase = max(probs, key=probs.get)
        conf = probs[clase]
        if clase in config.TERRENO_PELIGROSO and conf < config.UMBRAL_TERRENO_PELIGROSO:
            return "indeterminado", conf
        return clase, conf
