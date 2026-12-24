# =============================================================================
# app/services/imagenes.py
# Guarda las fotos de perfil y los banners que suben los usuarios.
#
# Por seguridad NUNCA se guarda el archivo tal como llega:
#   1. Pillow lo abre; si no es una imagen real, se rechaza (aunque diga .jpg).
#   2. Se recorta y redimensiona al tamaño que usa la página (pesa mucho menos).
#   3. Se guarda como .webp con un nombre aleatorio (nadie puede elegir el nombre
#      del archivo ni sobrescribir el de otro usuario).
# =============================================================================
import os
import uuid

from flask import current_app
from PIL import Image, ImageOps, UnidentifiedImageError

# (ancho, alto) final de cada tipo de imagen
TAMANOS = {
    "foto": (400, 400),     # cuadrada
    "banner": (1500, 500),  # 3:1, como la portada de un perfil
}
EXTENSIONES = {".jpg", ".jpeg", ".png", ".webp", ".gif"}


class ImagenInvalida(Exception):
    pass


def carpeta_uploads():
    ruta = os.path.join(current_app.static_folder, "uploads")
    os.makedirs(ruta, exist_ok=True)
    return ruta


def guardar_imagen(archivo, tipo):
    """Procesa el archivo subido y devuelve el nombre con el que quedó guardado."""
    nombre_original = (archivo.filename or "").lower()
    if os.path.splitext(nombre_original)[1] not in EXTENSIONES:
        raise ImagenInvalida("Formato no permitido. Usa JPG, PNG, WEBP o GIF.")
    try:
        img = Image.open(archivo.stream)
        img.load()  # fuerza a leer la imagen completa (detecta archivos dañados o falsos)
    except (UnidentifiedImageError, OSError):
        raise ImagenInvalida("El archivo no es una imagen válida.")

    img = ImageOps.exif_transpose(img)  # respeta la rotación de las fotos tomadas con el celular
    img = img.convert("RGB")
    # ImageOps.fit recorta al centro para llenar el tamaño exacto sin deformar la imagen
    img = ImageOps.fit(img, TAMANOS[tipo], Image.Resampling.LANCZOS)

    nombre = f"{tipo}_{uuid.uuid4().hex}.webp"
    img.save(os.path.join(carpeta_uploads(), nombre), "WEBP", quality=85)
    return nombre


def borrar_imagen(nombre):
    """Borra una imagen vieja del disco (al cambiarla o quitarla)."""
    if not nombre:
        return
    ruta = os.path.join(carpeta_uploads(), os.path.basename(nombre))
    if os.path.exists(ruta):
        os.remove(ruta)
