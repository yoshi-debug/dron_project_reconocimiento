"""Validación de lo que llega por la red: no se confía en el nombre ni en la extensión.

- Videos: se comprueba la firma binaria del contenedor (MP4/MOV/3GP, MKV, AVI).
- ZIP: se descomprime a disco por partes, con límites de cantidad, tamaño total y tasa de
  compresión (una "bomba ZIP" de 300 KB que se convierte en 300 MB queda rechazada antes de escribirla).
- Textos libres: longitud acotada y sin caracteres de control.
"""
import re
import shutil
import zipfile
from pathlib import Path

from fastapi import HTTPException

import config

MAX_ENTRADAS_ZIP = 300
MAX_TASA_COMPRESION = 50          # un video casi no se comprime; 50:1 ya es sospechoso
MAX_TEXTO = 80
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")


def es_video(ruta: Path) -> bool:
    with open(ruta, "rb") as f:
        cab = f.read(16)
    return (cab[4:8] == b"ftyp"                        # MP4, MOV, M4V, 3GP
            or cab[:4] == b"\x1a\x45\xdf\xa3"          # MKV / WebM
            or (cab[:4] == b"RIFF" and cab[8:12] == b"AVI "))


def exigir_video(ruta: Path, nombre: str):
    if not es_video(ruta):
        ruta.unlink(missing_ok=True)
        raise HTTPException(422, f"{nombre!r} no es un video válido (firma de archivo desconocida)")


def texto_libre(valor: str | None) -> str | None:
    if valor is None:
        return None
    return _CONTROL.sub("", valor).strip()[:MAX_TEXTO] or None


def extraer_zip(ruta_zip: Path, destino: Path, limite_mb: int) -> dict[str, dict[str, Path]]:
    """Extrae <sesion>/<archivo> a `destino` con límites. Devuelve {sesion: {archivo: ruta}}."""
    try:
        zf = zipfile.ZipFile(ruta_zip)
    except zipfile.BadZipFile:
        raise HTTPException(422, "El archivo no es un ZIP válido")
    with zf:
        entradas = [i for i in zf.infolist() if not i.is_dir()]
        if len(entradas) > MAX_ENTRADAS_ZIP:
            raise HTTPException(422, f"El ZIP tiene demasiados archivos (máx. {MAX_ENTRADAS_ZIP})")
        limite = limite_mb * 1024 * 1024
        if sum(i.file_size for i in entradas) > limite:
            raise HTTPException(413, f"El ZIP descomprimido supera {limite_mb} MB")
        grupos: dict[str, dict[str, Path]] = {}
        total = 0
        for info in entradas:
            if (info.external_attr >> 16) & 0o170000 == 0o120000:      # enlace simbólico
                raise HTTPException(422, "El ZIP contiene enlaces simbólicos")
            partes = [x for x in Path(info.filename).parts if x not in ("", ".")]
            if len(partes) < 2 or partes[-1].startswith("."):
                continue
            sesion, nombre = partes[-2], partes[-1]
            if info.file_size > 1024 * 1024 and info.compress_size \
                    and info.file_size / info.compress_size > MAX_TASA_COMPRESION:
                raise HTTPException(422, f"{nombre!r}: tasa de compresión sospechosa (posible bomba ZIP)")
            d = destino / f"{len(grupos)}_{sesion[:60]}"
            d.mkdir(parents=True, exist_ok=True)
            salida = d / f"{len(grupos.get(sesion, {}))}.bin"
            with zf.open(info) as src, open(salida, "wb") as dst:       # copia por partes, contando
                while bloque := src.read(1024 * 1024):
                    total += len(bloque)
                    if total > limite:                                   # el tamaño declarado mentía
                        raise HTTPException(413, f"El ZIP descomprimido supera {limite_mb} MB")
                    dst.write(bloque)
            grupos.setdefault(sesion, {})[nombre] = salida
    return grupos


def copiar(origen: Path, destino: Path):
    shutil.copyfile(origen, destino)


LIMITE_MB = config.MAX_SUBIDA_MB
