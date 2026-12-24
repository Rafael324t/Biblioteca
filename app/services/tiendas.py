# =============================================================================
# app/services/tiendas.py
# Enlaces de compra para cada libro, cómic o manga.
# Ninguna de estas tiendas tiene una API pública para consultar su inventario,
# así que se enlaza a su buscador con el título y el autor. Se usa el título y no
# el ISBN porque el ISBN cambia según la edición y casi nunca coincide.
# Para agregar otra tienda, añade una línea a TIENDAS con su URL de búsqueda.
# =============================================================================
from urllib.parse import quote_plus

TIENDAS = [
    # (nombre que se muestra, URL de búsqueda; {q} se reemplaza por el texto a buscar)
    ("Librería Internacional", "https://www.libreriainternacional.com/catalogsearch/result/?q={q}"),
    ("Amazon", "https://www.amazon.com/s?k={q}&i=stripbooks"),
    ("Buscalibre", "https://www.buscalibre.com/libros/search?q={q}"),
]


def enlaces_compra(obra):
    """Devuelve una lista de (nombre de la tienda, enlace) para la obra."""
    if obra.tipo == "pelicula":  # las películas usan "Dónde verla" en lugar de tiendas
        return []
    autor = (obra.autores or "").split(",")[0]  # solo el primer autor
    # Título sin subtítulo + autor, codificado para URL ("Dune Frank Herbert" -> "Dune+Frank+Herbert")
    q = quote_plus(f"{obra.titulo.split(':')[0]} {autor}".strip())
    enlaces = [(nombre, plantilla.format(q=q)) for nombre, plantilla in TIENDAS]

    # Enlace extra según de dónde vino la obra
    if obra.fuente == "google" and obra.donde_ver_url:
        enlaces.append(("Google Play Libros", obra.donde_ver_url))
    elif obra.fuente == "openlibrary" and obra.donde_ver_url:
        enlaces.append(("Open Library", obra.donde_ver_url))
    return enlaces
