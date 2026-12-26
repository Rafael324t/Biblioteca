# =============================================================================
# app/services/catalogo.py
# Conexión con las APIs públicas que tienen el catálogo de obras:
#
#   Libros y cómics -> Google Books (llave opcional); de respaldo, Open Library (sin llave)
#   Mangas          -> Jikan, datos de MyAnimeList (sin llave); de respaldo, Kitsu (sin llave)
#   Películas       -> TMDB (llave gratuita obligatoria), incluye los tráilers de YouTube
#
# Cada API responde con un formato distinto. Las funciones "_xxx_a_obra" traducen
# esa respuesta a un diccionario con las MISMAS llaves que las columnas del modelo
# Obra (titulo, autores, paginas...). Así el resto de la app no sabe ni le importa
# de qué API vino cada obra.
# =============================================================================
import html
import json
import re

import requests
from flask import current_app

TIMEOUT = 8  # segundos máximos de espera por cada consulta a una API

# Una sesión reutiliza la conexión entre consultas (más rápido que requests.get suelto)
_sesion = requests.Session()
# Algunas APIs piden identificarse con un User-Agent
_sesion.headers["User-Agent"] = "BibliotecaApp/1.0 (proyecto educativo)"


class ErrorCatalogo(Exception):
    """Error propio: la API no respondió, tardó demasiado o devolvió un error."""


def _get(url, params=None, headers=None):
    """Hace un GET a la API y devuelve el JSON ya convertido a diccionario de Python."""
    try:
        r = _sesion.get(url, params=params, headers=headers, timeout=TIMEOUT)
        r.raise_for_status()  # lanza error si la respuesta es 4xx o 5xx (ej. 429 = demasiadas consultas)
        return r.json()
    except requests.RequestException as exc:
        # El mensaje del error trae la URL completa, con la llave de la API adentro:
        # se tapa antes de escribirla en el registro (que se ve en el Error log del hosting)
        mensaje = re.sub(r"((?:api_)?key=)[^&\s]+", r"\1***", str(exc))
        current_app.logger.warning("Error consultando %s: %s", url, mensaje)
        raise ErrorCatalogo("No se pudo consultar el catálogo en este momento.") from exc


def _limpiar_html(texto):
    """Google Books manda la sinopsis con etiquetas HTML (<p>, <br>...). Las quita."""
    if not texto:
        return None
    texto = re.sub(r"<\s*(br|/p|/li)\s*/?>", "\n", texto, flags=re.I)  # saltos de línea
    texto = re.sub(r"<[^>]+>", "", texto)                              # resto de etiquetas
    return html.unescape(texto).strip()                                # &amp; -> &, etc.


def _creditos(lista):
    """Convierte la lista de personas (autores, director, reparto) a texto JSON para guardarla
    en la columna obras.creditos. Cada persona: {"id", "nombre", "rol", "fuente", "personaje"}"""
    return json.dumps(lista, ensure_ascii=False) if lista else "[]"


def _nombre_natural(nombre):
    """MyAnimeList guarda los nombres como "Apellido, Nombre": "Ishida, Sui" -> "Sui Ishida"."""
    if nombre and nombre.count(",") == 1:
        apellido, propio = [x.strip() for x in nombre.split(",")]
        return f"{propio} {apellido}"
    return nombre


def _https(url):
    """Google devuelve portadas con http://; el navegador las bloquearía en un sitio https."""
    return url.replace("http://", "https://", 1) if url else None


# =========================== Google Books (libros y cómics) ===========================

GB_URL = "https://www.googleapis.com/books/v1/volumes"


def _gb_params(extra):
    """Agrega la llave de Google Books a los parámetros solo si está configurada."""
    llave = current_app.config.get("GOOGLE_BOOKS_API_KEY")
    return {**extra, **({"key": llave} if llave else {})}


def _gb_a_obra(item, tipo):
    """Traduce un libro de Google Books al formato de Obra."""
    info = item.get("volumeInfo", {})
    # Lista de ISBN -> diccionario {"ISBN_13": "978...", "ISBN_10": "..."}
    isbns = {i["type"]: i["identifier"] for i in info.get("industryIdentifiers", [])}
    imagenes = info.get("imageLinks", {})
    portada = imagenes.get("thumbnail") or imagenes.get("smallThumbnail")
    titulo = info.get("title", "Sin título")
    if info.get("subtitle"):
        titulo = f"{titulo}: {info['subtitle']}"
    return {
        "tipo": tipo,
        "fuente": "google",
        "id_externo": item["id"],
        "titulo": titulo[:500],  # [:500] recorta al tamaño de la columna en MySQL
        "autores": ", ".join(info.get("authors", []))[:500] or None,
        "paginas": info.get("pageCount") or None,
        "anio": (info.get("publishedDate") or "")[:4] or None,  # "1965-08-01" -> "1965"
        "sinopsis": _limpiar_html(info.get("description")),
        "portada_url": _https(portada),
        "isbn": isbns.get("ISBN_13") or isbns.get("ISBN_10"),
        "donde_ver_url": item.get("saleInfo", {}).get("buyLink"),  # compra en Google Play, si existe
        "info_extra": info.get("publisher"),  # editorial
    }


def buscar_google(q, tipo):
    # Para cómics se filtra por la categoría exacta que usa Google Books.
    # (Ojo: "subject:comics" casi no devuelve nada; la categoría real es "Comics & Graphic Novels")
    consulta = f'{q} subject:"Comics & Graphic Novels"' if tipo == "comic" else q
    datos = _get(GB_URL, _gb_params({"q": consulta, "maxResults": 24, "printType": "books"}))
    return [_gb_a_obra(i, tipo) for i in datos.get("items", [])]


def detalle_google(id_externo, tipo):
    return _gb_a_obra(_get(f"{GB_URL}/{id_externo}", _gb_params({})), tipo)


# ====================== Open Library (respaldo de libros y cómics) ======================
# Se usa cuando Google Books falla o responde 429 (límite de consultas sin llave).

OL_URL = "https://openlibrary.org"
# Pedimos solo los campos que usamos, para que la respuesta sea más liviana
OL_CAMPOS = "key,title,subtitle,author_name,first_publish_year,cover_i,number_of_pages_median,isbn,publisher"


def _ol_a_obra(d, tipo, descripcion=None, tamano="M"):
    """Traduce un libro de Open Library al formato de Obra.
    tamano: "M" portada mediana (resultados de búsqueda), "L" grande (ficha)."""
    titulo = d.get("title", "Sin título")
    if d.get("subtitle"):
        titulo = f"{titulo}: {d['subtitle']}"
    return {
        "tipo": tipo,
        "fuente": "openlibrary",
        "id_externo": d["key"].rsplit("/", 1)[-1],  # "/works/OL893415W" -> "OL893415W"
        "titulo": titulo[:500],
        "autores": ", ".join(d.get("author_name", [])[:5])[:500] or None,
        "paginas": d.get("number_of_pages_median"),  # promedio de páginas entre ediciones
        "anio": str(d["first_publish_year"]) if d.get("first_publish_year") else None,
        "sinopsis": descripcion,
        "portada_url": f"https://covers.openlibrary.org/b/id/{d['cover_i']}-{tamano}.jpg" if d.get("cover_i") else None,
        "isbn": next((i for i in d.get("isbn", []) if len(i) == 13), None),  # primer ISBN de 13 dígitos
        "donde_ver_url": f"{OL_URL}{d['key']}",
        "info_extra": (d.get("publisher") or [None])[0],
    }


def buscar_openlibrary(q, tipo):
    consulta = f"{q} subject:comics" if tipo == "comic" else q
    datos = _get(f"{OL_URL}/search.json", {"q": consulta, "limit": 24, "fields": OL_CAMPOS})
    return [_ol_a_obra(d, tipo) for d in datos.get("docs", [])]


def detalle_openlibrary(id_externo, tipo):
    # 1) La búsqueda trae autores, páginas e ISBN
    docs = _get(f"{OL_URL}/search.json", {"q": f"key:/works/{id_externo}", "fields": OL_CAMPOS}).get("docs", [])
    if not docs:
        raise ErrorCatalogo("No encontramos esa obra en Open Library.")
    # 2) La ficha de la obra trae la sinopsis
    obra = _get(f"{OL_URL}/works/{id_externo}.json")
    desc = obra.get("description")
    if isinstance(desc, dict):  # a veces viene como {"type": ..., "value": "texto"}
        desc = desc.get("value")
    return _ol_a_obra(docs[0], tipo, desc, tamano="L")


MINIMO_RESULTADOS = 3  # con menos que esto, se prueba también Open Library


def buscar_libros(q, tipo):
    """Intenta con Google Books; si falla o trae muy pocos resultados, usa Open Library."""
    try:
        resultados = buscar_google(q, tipo)
        if len(resultados) >= MINIMO_RESULTADOS:
            return resultados
        try:  # pocos resultados: se completan con los de Open Library
            return resultados + buscar_openlibrary(q, tipo)
        except ErrorCatalogo:
            if resultados:
                return resultados
    except ErrorCatalogo:
        pass
    return buscar_openlibrary(q, tipo)


# =========================== Jikan / MyAnimeList (mangas) ===========================

JIKAN_URL = "https://api.jikan.moe/v4"


def _jikan_a_obra(m):
    """Traduce un manga de Jikan al formato de Obra."""
    # Los mangas no tienen "páginas": se muestran tomos, capítulos y estado
    partes = []
    if m.get("volumes"):
        partes.append(f"{m['volumes']} tomos")
    if m.get("chapters"):
        partes.append(f"{m['chapters']} capítulos")
    if m.get("status"):
        partes.append(m["status"])
    autores = [_nombre_natural(a["name"]) for a in m.get("authors", [])]
    creditos = [{"id": str(a["mal_id"]) if a.get("mal_id") else None, "nombre": _nombre_natural(a["name"]), "rol": "autor", "fuente": "jikan"}
                for a in m.get("authors", [])]
    # El año viene anidado: published -> prop -> from -> year
    anio = ((m.get("published") or {}).get("prop", {}).get("from", {}) or {}).get("year")
    return {
        "tipo": "manga",
        "fuente": "jikan",
        "id_externo": str(m["mal_id"]),
        "titulo": (m.get("title_english") or m.get("title") or "Sin título")[:500],
        "autores": ", ".join(autores)[:500] or None,
        "paginas": None,
        "anio": str(anio) if anio else None,
        "sinopsis": m.get("synopsis"),
        "portada_url": m.get("images", {}).get("jpg", {}).get("large_image_url"),
        "isbn": None,
        "donde_ver_url": m.get("url"),  # página en MyAnimeList
        "info_extra": " · ".join(partes)[:200] or None,
        "creditos": _creditos(creditos),
    }


def buscar_jikan(q):
    # order_by=members: los más populares primero
    datos = _get(f"{JIKAN_URL}/manga", {"q": q, "limit": 24, "sfw": "true", "order_by": "members", "sort": "desc"})
    return [_jikan_a_obra(m) for m in datos.get("data", [])]


def detalle_jikan(id_externo):
    return _jikan_a_obra(_get(f"{JIKAN_URL}/manga/{id_externo}/full")["data"])


# ============================ Kitsu (respaldo de mangas) ============================
# Se usa cuando Jikan está caído o no responde (pasa con cierta frecuencia).

KITSU_URL = "https://kitsu.io/api/edge"
KITSU_ESTADO = {"finished": "Finalizado", "current": "En publicación", "tba": "Por anunciar",
                "unreleased": "Sin publicar", "upcoming": "Próximamente"}
# Kitsu mezcla varios formatos bajo "manga"; se muestran para distinguir obras con el mismo título
KITSU_SUBTIPO = {"manga": "Manga", "novel": "Novela ligera", "oneshot": "One-shot", "manhwa": "Manhwa",
                 "manhua": "Manhua", "doujin": "Doujin", "oel": "Manga occidental"}


def _kitsu_a_obra(item, autores=None):
    """Traduce un manga de Kitsu al formato de Obra.
    autores: lista de (id, nombre); solo viene en el detalle, no en la búsqueda."""
    a = item["attributes"]
    titulos = a.get("titles") or {}
    partes = [f"{a['volumeCount']} tomos" if a.get("volumeCount") else "",
              f"{a['chapterCount']} capítulos" if a.get("chapterCount") else "",
              KITSU_ESTADO.get(a.get("status"), "")]
    return {
        "tipo": "manga",
        "fuente": "kitsu",
        "id_externo": item["id"],
        "titulo": (titulos.get("en") or a.get("canonicalTitle") or "Sin título")[:500],
        "autores": ", ".join(n for _, n in autores or [])[:500] or None,
        "paginas": None,
        "anio": (a.get("startDate") or "")[:4] or None,
        "sinopsis": a.get("synopsis"),
        "portada_url": (a.get("posterImage") or {}).get("large"),
        # coverImage es la imagen panorámica de Kitsu (no todos los mangas la tienen)
        "fondo_url": (a.get("coverImage") or {}).get("original") or (a.get("coverImage") or {}).get("large") or "",
        "isbn": None,
        "donde_ver_url": f"https://kitsu.app/manga/{a.get('slug') or item['id']}",
        "info_extra": " · ".join(x for x in [KITSU_SUBTIPO.get(a.get("subtype"), "") if a.get("subtype") != "manga" else ""] + partes if x)[:200] or None,
        "detalle": KITSU_SUBTIPO.get(a.get("subtype")),  # solo se muestra en listas, no se guarda
        **({"creditos": _creditos([{"id": i, "nombre": n, "rol": "autor", "fuente": "kitsu"} for i, n in autores])}
           if autores is not None else {}),
    }


def buscar_kitsu(q):
    datos = _get(f"{KITSU_URL}/manga", {"filter[text]": q, "page[limit]": 20})
    return [_kitsu_a_obra(i) for i in datos.get("data", [])]


def detalle_kitsu(id_externo):
    # include=staff.person trae en la misma respuesta el equipo (mediaStaff) y las personas (people)
    datos = _get(f"{KITSU_URL}/manga/{id_externo}", {"include": "staff.person"})
    incluidos = datos.get("included", [])
    personas = {i["id"]: i["attributes"].get("name") for i in incluidos if i["type"] == "people"}
    autores = []
    for i in incluidos:
        if i["type"] == "mediaStaff":
            # cada mediaStaff apunta a una persona por su id
            pid = ((i.get("relationships") or {}).get("person") or {}).get("data", {}) or {}
            nombre = personas.get(pid.get("id"))
            if nombre and (pid["id"], nombre) not in autores:
                autores.append((pid["id"], nombre))
    return _kitsu_a_obra(datos["data"], autores)


def buscar_mangas(q):
    """Intenta con Jikan; si falla, usa Kitsu."""
    try:
        return buscar_jikan(q)
    except ErrorCatalogo:
        return buscar_kitsu(q)


# ============================ TMDB (películas y tráilers) ============================

TMDB_URL = "https://api.themoviedb.org/3"
TMDB_IMG = "https://image.tmdb.org/t/p/w500"  # prefijo de las imágenes (w500 = 500 px de ancho)
TMDB_FONDO = "https://image.tmdb.org/t/p/w1280"  # imágenes panorámicas para el banner


def _tmdb(ruta, params):
    """Consulta TMDB. Acepta los dos tipos de llave que da TMDB."""
    llave = current_app.config.get("TMDB_API_KEY")
    if not llave:
        raise ErrorCatalogo("Falta configurar TMDB_API_KEY en el archivo .env para buscar películas.")
    params = {"language": "es-ES", **params}  # títulos y sinopsis en español
    headers = None
    if llave.startswith("eyJ"):  # "Token de lectura" (v4): va en el encabezado Authorization
        headers = {"Authorization": f"Bearer {llave}"}
    else:  # "API Key" (v3): va como parámetro en la URL
        params["api_key"] = llave
    return _get(f"{TMDB_URL}{ruta}", params, headers)


def _tmdb_a_obra(p):
    """Datos básicos de una película (los que vienen en la búsqueda)."""
    return {
        "tipo": "pelicula",
        "fuente": "tmdb",
        "id_externo": str(p["id"]),
        "titulo": (p.get("title") or p.get("original_title") or "Sin título")[:500],
        "anio": (p.get("release_date") or "")[:4] or None,
        "sinopsis": p.get("overview") or None,
        "portada_url": f"{TMDB_IMG}{p['poster_path']}" if p.get("poster_path") else None,
        # "" (y no None) significa "ya se revisó y no tiene", para no volver a pedirla
        "fondo_url": f"{TMDB_FONDO}{p['backdrop_path']}" if p.get("backdrop_path") else "",
    }


def _elegir_trailer(videos):
    """De todos los videos de la película, elige el mejor tráiler de YouTube."""
    youtube = [v for v in videos if v.get("site") == "YouTube"]
    # Orden de preferencia: tráiler en español > tráiler oficial > cualquier tráiler > teaser > lo que haya
    for filtro in (
        lambda v: v["type"] == "Trailer" and v.get("iso_639_1") == "es",
        lambda v: v["type"] == "Trailer" and v.get("official"),
        lambda v: v["type"] == "Trailer",
        lambda v: v["type"] == "Teaser",
        lambda v: True,
    ):
        candidatos = [v for v in youtube if filtro(v)]
        if candidatos:
            return candidatos[0]["key"]  # "key" es el id del video, ej. youtube.com/watch?v=KEY
    return None


def buscar_tmdb(q):
    datos = _tmdb("/search/movie", {"query": q, "include_adult": "false"})
    return [_tmdb_a_obra(p) for p in datos.get("results", [])[:24]]


def detalle_tmdb(id_externo):
    # append_to_response trae en UNA sola consulta: videos, créditos y plataformas
    p = _tmdb(f"/movie/{id_externo}", {
        "append_to_response": "videos,credits,watch/providers",
        "include_video_language": "es,en,null",  # videos en español, inglés o sin idioma
    })
    obra = _tmdb_a_obra(p)
    crew = p.get("credits", {}).get("crew", [])
    directores = [c for c in crew if c.get("job") == "Director"]
    reparto = p.get("credits", {}).get("cast", [])[:10]  # 10 actores principales
    # Plataformas donde se puede ver en el país configurado (REGION en .env)
    proveedores = p.get("watch/providers", {}).get("results", {}).get(current_app.config["REGION"], {})
    generos = ", ".join(g["name"] for g in p.get("genres", []))
    obra.update({
        "autores": ", ".join(d["name"] for d in directores)[:500] or None,  # en películas, "autores" = director(es)
        "paginas": p.get("runtime") or None,             # en películas, "paginas" = minutos
        "trailer_youtube": _elegir_trailer(p.get("videos", {}).get("results", [])),
        "donde_ver_url": proveedores.get("link"),
        "info_extra": generos[:200] or None,
        # Director(es) y reparto con su id de TMDB, para enlazar a sus otras películas
        "creditos": _creditos(
            # Si faltara el id, el nombre se enlaza buscándolo por nombre
            [{"id": str(d["id"]) if d.get("id") else None, "nombre": d["name"], "rol": "director", "fuente": "tmdb"}
             for d in directores] +
            [{"id": str(c["id"]) if c.get("id") else None, "nombre": c["name"], "rol": "reparto", "fuente": "tmdb",
              "personaje": c.get("character") or None} for c in reparto]),
    })
    return obra


# ===================== Personas: autores, directores y actores =====================
# Cada función devuelve un diccionario:
#   {"nombre", "foto", "bio", "secciones": [{"titulo": "Dirigidas", "obras": [...]}, ...]}
# Las obras tienen el mismo formato de siempre (como los resultados de búsqueda).

def obras_de_autor(tipo, nombre):
    """Libros, cómics (o mangas, de respaldo) escritos por esa persona, buscando por nombre."""
    comic = tipo in ("comic", "manga")
    obras = []
    try:  # Google Books: inauthor:"Nombre" busca solo en el campo de autor
        consulta = f'inauthor:"{nombre}"' + (' subject:"Comics & Graphic Novels"' if comic else "")
        datos = _get(GB_URL, _gb_params({"q": consulta, "maxResults": 40, "printType": "books"}))
        obras = [_gb_a_obra(i, tipo) for i in datos.get("items", [])]
    except ErrorCatalogo:
        pass
    if len(obras) < MINIMO_RESULTADOS:  # respaldo: Open Library
        params = {"author": nombre, "limit": 40, "fields": OL_CAMPOS, "sort": "editions"}
        if comic:
            params["subject"] = "comics"
        try:
            obras += [_ol_a_obra(d, tipo) for d in _get(f"{OL_URL}/search.json", params).get("docs", [])]
        except ErrorCatalogo:
            if not obras:
                raise
    return obras


def persona_tmdb(id_persona):
    """Películas que dirigió y en las que actuó una persona (TMDB)."""
    d = _tmdb(f"/person/{id_persona}", {"append_to_response": "movie_credits"})
    creditos = d.get("movie_credits", {})

    def ordenar(peliculas, con_personaje=False):
        # Las más populares primero, sin repetir (alguien puede tener dos créditos en la misma película)
        vistas, salida = set(), []
        for m in sorted(peliculas, key=lambda m: m.get("popularity") or 0, reverse=True):
            if m["id"] in vistas:
                continue
            vistas.add(m["id"])
            obra = _tmdb_a_obra(m)
            if con_personaje and m.get("character"):
                obra["detalle"] = f"como {m['character']}"
            salida.append(obra)
        return salida[:60]

    dirigidas = ordenar([m for m in creditos.get("crew", []) if m.get("job") == "Director"])
    actuadas = ordenar(creditos.get("cast", []), con_personaje=True)
    secciones = [{"titulo": "Películas que dirigió", "obras": dirigidas},
                 {"titulo": "Películas en las que actuó", "obras": actuadas}]
    if d.get("known_for_department") != "Directing":  # actores: primero sus actuaciones
        secciones.reverse()
    return {
        "nombre": d.get("name"),
        "foto": f"{TMDB_IMG}{d['profile_path']}" if d.get("profile_path") else None,
        "bio": d.get("biography") or None,
        "secciones": [s for s in secciones if s["obras"]],
    }


def buscar_id_persona_tmdb(nombre):
    resultados = _tmdb("/search/person", {"query": nombre}).get("results", [])
    return str(resultados[0]["id"]) if resultados else None


def persona_jikan(id_persona):
    """Mangas en los que trabajó una persona (MyAnimeList)."""
    d = _get(f"{JIKAN_URL}/people/{id_persona}/full")["data"]
    obras, vistas = [], set()
    for item in d.get("manga", []):
        m = item["manga"]
        if m["mal_id"] in vistas:
            continue
        vistas.add(m["mal_id"])
        imagenes = m.get("images", {}).get("jpg", {})
        obras.append({"tipo": "manga", "fuente": "jikan", "id_externo": str(m["mal_id"]), "titulo": m.get("title"),
                      "portada_url": imagenes.get("large_image_url") or imagenes.get("image_url"),
                      "detalle": item.get("position")})  # ej. "Story & Art"
    return {"nombre": _nombre_natural(d.get("name")), "foto": d.get("images", {}).get("jpg", {}).get("image_url"),
            "bio": d.get("about"), "secciones": [{"titulo": "Mangas", "obras": obras}]}


def buscar_id_persona_jikan(nombre):
    datos = _get(f"{JIKAN_URL}/people", {"q": nombre, "limit": 1, "order_by": "favorites", "sort": "desc"})
    return str(datos["data"][0]["mal_id"]) if datos.get("data") else None


def persona_kitsu(id_persona):
    """Mangas en los que trabajó una persona (Kitsu). Kitsu no deja buscar personas por
    nombre, pero sí traer sus obras si se conoce su id (viene en cada manga)."""
    d = _get(f"{KITSU_URL}/people/{id_persona}", {"include": "staff.media"})
    a = d["data"]["attributes"]
    obras = [_kitsu_a_obra(i) for i in d.get("included", []) if i["type"] == "manga"]  # ignora los animes
    return {"nombre": a.get("name"), "foto": (a.get("image") or {}).get("original"),
            "bio": _limpiar_html(a.get("description")), "secciones": [{"titulo": "Mangas", "obras": obras}]}


def persona(fuente, id_persona):
    """Página de una persona a partir de su id en una fuente."""
    if fuente == "tmdb":
        return persona_tmdb(id_persona)
    if fuente == "jikan":
        return persona_jikan(id_persona)
    if fuente == "kitsu":
        return persona_kitsu(id_persona)
    raise ValueError(fuente)


def buscar_persona(tipo, nombre):
    """Busca a una persona por su nombre. Devuelve:
       - ("tmdb" o "jikan", id) si se encontró a la persona en una API con páginas de persona
       - un diccionario de persona (libros y cómics: las obras que llevan su nombre de autor)
       - None si no se encontró nada"""
    if tipo == "pelicula":
        id_persona = buscar_id_persona_tmdb(nombre)
        return ("tmdb", id_persona) if id_persona else None
    if tipo == "manga":
        try:
            id_persona = buscar_id_persona_jikan(nombre)
            if id_persona:
                return ("jikan", id_persona)
        except ErrorCatalogo:
            pass  # Jikan caído: se buscan sus mangas en Google Books / Open Library
    obras = obras_de_autor(tipo, nombre)
    if not obras:
        return None
    return {"nombre": nombre, "foto": None, "bio": None, "secciones": [{"titulo": "Obras", "obras": obras}]}


# ============================ Punto de entrada único ============================
# main.py solo llama a estas dos funciones; aquí se decide a qué API ir.

# ===================== Colecciones: tendencias y listas para explorar =====================
# Listas ya armadas (lo más visto de la semana, lo mejor valorado...) para el inicio y las
# páginas de Explorar. Se guardan en memoria unas horas para no consultar las APIs en cada
# visita (y gastar menos CPU del hosting gratis).
import time  # noqa: E402

_CACHE_COLECCIONES = {}      # {"pelicula:tendencia": (vence, [obras])}
HORAS_COLECCIONES = 3


def _lista_tmdb(ruta, **params):
    datos = _tmdb(ruta, params)
    return [_tmdb_a_obra(p) for p in datos.get("results", []) if p.get("poster_path")]


def _lista_kitsu(ruta, **params):
    datos = _get(f"{KITSU_URL}{ruta}", params)
    return [_kitsu_a_obra(i) for i in datos.get("data", []) if (i["attributes"].get("posterImage") or {}).get("large")]


def _lista_ol_tendencia(periodo):
    datos = _get(f"{OL_URL}/trending/{periodo}.json", {"limit": 24})
    return [_ol_a_obra(d, "libro") for d in datos.get("works", []) if d.get("cover_i")]


def _lista_ol_tema(tema, tipo):
    """Libros de un tema de Open Library (ej. "science_fiction"). Vienen en otro formato:
    se pasan al de la búsqueda para reutilizar _ol_a_obra."""
    datos = _get(f"{OL_URL}/subjects/{tema}.json", {"limit": 24})
    return [_ol_a_obra({"key": w["key"], "title": w.get("title", "Sin título"), "cover_i": w.get("cover_id"),
                        "author_name": [a["name"] for a in w.get("authors", [])],
                        "first_publish_year": w.get("first_publish_year")}, tipo)
            for w in datos.get("works", []) if w.get("cover_id")]


def _lista_busqueda(tipo, q):
    """Una búsqueda normal convertida en colección (para cómics, que no tienen 'tendencias')."""
    return [o for o in buscar(tipo, q) if o.get("portada_url")]


# clave: (título que se muestra, función que trae las obras)
COLECCIONES = {
    "pelicula:tendencia": ("En tendencia esta semana", lambda: _lista_tmdb("/trending/movie/week")),
    "pelicula:cines": ("En cines", lambda: _lista_tmdb("/movie/now_playing", region=current_app.config["REGION"])),
    "pelicula:populares": ("Populares", lambda: _lista_tmdb("/movie/popular")),
    "pelicula:mejores": ("Mejor valoradas de la historia", lambda: _lista_tmdb("/movie/top_rated")),
    "manga:tendencia": ("En tendencia esta semana", lambda: _lista_kitsu("/trending/manga", limit=20)),
    "manga:populares": ("Los más populares", lambda: _lista_kitsu("/manga", **{"sort": "popularityRank", "page[limit]": 20})),
    "manga:mejores": ("Mejor valorados", lambda: _lista_kitsu("/manga", **{"sort": "ratingRank", "page[limit]": 20})),
    "libro:tendencia": ("En tendencia esta semana", lambda: _lista_ol_tendencia("weekly")),
    "libro:mes": ("Lo más leído del mes", lambda: _lista_ol_tendencia("monthly")),
    "libro:anio": ("Lo más leído del año", lambda: _lista_ol_tendencia("yearly")),
    "libro:ciencia_ficcion": ("Ciencia ficción", lambda: _lista_ol_tema("science_fiction", "libro")),
    "comic:batman": ("Batman y DC", lambda: _lista_busqueda("comic", "Batman")),
    "comic:spiderman": ("Spider-Man", lambda: _lista_busqueda("comic", "Spider-Man")),
    "comic:marvel": ("Marvel", lambda: _lista_busqueda("comic", "Marvel")),
    "comic:clasicos": ("Clásicos del cómic", lambda: _lista_ol_tema("comic_books_strips_etc", "comic")),
}

# Qué filas lleva la página Explorar de cada tipo, en orden
EXPLORAR = {
    "pelicula": ["pelicula:tendencia", "pelicula:cines", "pelicula:populares", "pelicula:mejores"],
    "manga": ["manga:tendencia", "manga:populares", "manga:mejores"],
    "libro": ["libro:tendencia", "libro:mes", "libro:anio", "libro:ciencia_ficcion"],
    "comic": ["comic:batman", "comic:spiderman", "comic:marvel", "comic:clasicos"],
}


def coleccion(clave, cantidad=20):
    """Obras de una colección. Si la API falla devuelve [] (la página se ve igual, sin
    esa fila) y lo vuelve a intentar en 10 minutos."""
    ahora = time.time()
    guardado = _CACHE_COLECCIONES.get(clave)
    if guardado and guardado[0] > ahora:
        return guardado[1][:cantidad]
    try:
        obras = COLECCIONES[clave][1]()
        vence = ahora + HORAS_COLECCIONES * 3600
    except (ErrorCatalogo, KeyError, ValueError, TypeError):
        obras, vence = [], ahora + 600
    _CACHE_COLECCIONES[clave] = (vence, obras)
    return obras[:cantidad]


def explorar(tipo):
    """Filas de la página Explorar: [(título, [obras]), ...] sin las que vinieron vacías."""
    filas = [(COLECCIONES[c][0], coleccion(c)) for c in EXPLORAR.get(tipo, [])]
    return [f for f in filas if f[1]]


def tendencias(tipo, cantidad=16):
    """Lo más visto de la semana de un tipo (para el inicio)."""
    return coleccion(f"{tipo}:tendencia", cantidad)


def buscar(tipo, q):
    """Busca obras de un tipo. Devuelve una lista de diccionarios."""
    if tipo in ("libro", "comic"):
        return buscar_libros(q, tipo)
    if tipo == "manga":
        return buscar_mangas(q)
    if tipo == "pelicula":
        return buscar_tmdb(q)
    raise ValueError(tipo)


def detalle(tipo, fuente, id_externo):
    """Trae todos los datos de una obra desde la fuente de donde vino."""
    if fuente == "google":
        return detalle_google(id_externo, tipo)
    if fuente == "openlibrary":
        return detalle_openlibrary(id_externo, tipo)
    if fuente == "jikan":
        return detalle_jikan(id_externo)
    if fuente == "kitsu":
        return detalle_kitsu(id_externo)
    if fuente == "tmdb":
        return detalle_tmdb(id_externo)
    raise ValueError(fuente)
