# =============================================================================
# app/main.py
# Rutas principales: inicio, búsqueda, ficha de cada obra, reseñas, listas y perfil.
# =============================================================================
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation

from flask import Blueprint, abort, current_app, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required
from sqlalchemy import func

from . import db
from .models import (ESTADOS, NOMBRE_TIPO, TIPOS, EntradaLista, Obra, Resena, RespuestaResena,
                     Usuario, VotoResena, seguidores)
from .services import catalogo
from .services.imagenes import ImagenInvalida, borrar_imagen, guardar_imagen
from .services.tiendas import enlaces_compra

bp = Blueprint("main", __name__)

# Fuentes de datos aceptadas en las URLs (evita que pidan fuentes inventadas)
FUENTES = ("google", "openlibrary", "jikan", "kitsu", "tmdb")


@bp.app_context_processor
def variables_globales():
    """Variables disponibles en todas las plantillas (para el menú de tipos)."""
    return {"TIPOS": TIPOS, "NOMBRE_TIPO": NOMBRE_TIPO}


# --------------------------------- Inicio ---------------------------------
@bp.route("/")
def inicio():
    # ---- Popular en Estante esta semana: las obras con más actividad en 7 días ----
    hace_7_dias = datetime.utcnow() - timedelta(days=7)
    populares = _populares(desde=hace_7_dias)
    if len(populares) < 5:  # poca actividad esta semana: completar con lo más calificado de siempre
        ids = {o.id for o, *_ in populares}
        populares += [p for p in _populares() if p[0].id not in ids][:5 - len(populares)]

    # ---- Recién calificado: las últimas obras que alguien calificó (sin repetir) ----
    recien = []
    for r in Resena.query.order_by(Resena.actualizado_en.desc()).limit(60):
        if r.obra not in recien:
            recien.append(r.obra)
        if len(recien) == 12:
            break

    # ---- Reseñas populares de la semana (más likes primero) y las de la gente que sigues ----
    recientes = _resenas_populares(desde=hace_7_dias, cantidad=8)
    if len(recientes) < 8:  # poca actividad: completar con las más recientes
        ids = {r.id for r in recientes}
        recientes += [r for r in Resena.query.filter(Resena.texto.isnot(None))
                      .order_by(Resena.actualizado_en.desc()).limit(16) if r.id not in ids][:8 - len(recientes)]
    de_seguidos = []
    if current_user.is_authenticated:
        ids = [u.id for u in current_user.siguiendo]
        if ids:
            de_seguidos = (Resena.query.filter(Resena.usuario_id.in_(ids), Resena.texto.isnot(None))
                           .order_by(Resena.actualizado_en.desc()).limit(6).all())

    # ---- Tendencias de las APIs (guardadas en memoria unas horas) ----
    filas_tendencias = [("Películas en tendencia", "pelicula", catalogo.tendencias("pelicula")),
                        ("Mangas en tendencia", "manga", catalogo.tendencias("manga")),
                        ("Libros en tendencia", "libro", catalogo.tendencias("libro"))]

    return render_template("inicio.html", populares=populares[:5], recien=recien, recientes=recientes,
                           de_seguidos=de_seguidos, filas_tendencias=[f for f in filas_tendencias if f[2]])


def _resenas_populares(desde, cantidad):
    """Reseñas con texto escritas desde esa fecha, ordenadas por cantidad de likes."""
    likes = func.coalesce(func.sum(db.case((VotoResena.valor == 1, 1), else_=0)), 0)
    return (Resena.query.outerjoin(VotoResena, VotoResena.resena_id == Resena.id)
            .filter(Resena.texto.isnot(None), Resena.actualizado_en >= desde)
            .group_by(Resena.id).order_by(likes.desc(), Resena.actualizado_en.desc()).limit(cantidad).all())


def _populares(desde=None, cantidad=5):
    """Obras con más calificaciones (desde una fecha, o de siempre), con sus números:
    [(obra, promedio, calificaciones, completados, reseñas con texto), ...]"""
    consulta = db.session.query(Obra, func.avg(Resena.puntuacion), func.count(Resena.id)).join(Resena)
    if desde:
        consulta = consulta.filter(Resena.actualizado_en >= desde)
    filas = (consulta.group_by(Obra.id)
             .order_by(func.count(Resena.id).desc(), func.avg(Resena.puntuacion).desc()).limit(cantidad).all())
    if not filas:
        return []
    ids = [o.id for o, *_ in filas]
    completados = dict(db.session.query(EntradaLista.obra_id, func.count())
                       .filter(EntradaLista.obra_id.in_(ids), EntradaLista.estado == "completado")
                       .group_by(EntradaLista.obra_id).all())
    con_texto = dict(db.session.query(Resena.obra_id, func.count())
                     .filter(Resena.obra_id.in_(ids), Resena.texto.isnot(None)).group_by(Resena.obra_id).all())
    # El promedio de la semana no sirve para mostrar: se usa el de siempre
    return [(o, o.estadisticas()[0], o.estadisticas()[1], completados.get(o.id, 0), con_texto.get(o.id, 0))
            for o, _prom, _n in filas]


# -------------------------------- Búsqueda --------------------------------
@bp.route("/buscar")
def buscar():
    q = request.args.get("q", "").strip()     # texto buscado, ej. "Dune"
    tipo = request.args.get("tipo", "libro")  # libro, comic, manga, pelicula o usuarios
    if tipo == "usuarios":
        return redirect(url_for("main.buscar_usuarios", q=q))
    if tipo not in TIPOS:
        tipo = "libro"

    resultados, error = [], None
    if q:
        try:
            # Los resultados vienen directo de la API; todavía no se guardan en MySQL
            resultados = catalogo.buscar(tipo, q)
        except catalogo.ErrorCatalogo as exc:
            error = str(exc)
        return render_template("buscar.html", q=q, tipo=tipo, resultados=resultados, error=error)

    # Sin texto de búsqueda: página Explorar de ese tipo (lo mejor de Estante + listas de las APIs)
    mejores = (db.session.query(Obra).join(Resena).filter(Obra.tipo == tipo)
               .group_by(Obra.id).having(func.count(Resena.id) >= 1)
               .order_by(func.avg(Resena.puntuacion).desc(), func.count(Resena.id).desc()).limit(20).all())
    return render_template("buscar.html", q=q, tipo=tipo, resultados=[], error=None,
                           mejores_estante=mejores, filas=catalogo.explorar(tipo))


def _obtener_o_actualizar(tipo, fuente, id_externo):
    """Busca la obra en MySQL. Si no está, o sus datos tienen más de CACHE_DIAS días,
    la pide a la API y la guarda. Así la base solo tiene lo que la gente realmente abre."""
    obra = Obra.query.filter_by(fuente=fuente, id_externo=id_externo).first()
    limite = datetime.utcnow() - timedelta(days=current_app.config["CACHE_DIAS"])
    vencida = obra is not None and obra.actualizado_en < limite

    if obra is None or vencida:
        try:
            datos = catalogo.detalle(tipo, fuente, id_externo)
        except catalogo.ErrorCatalogo as exc:
            if obra:  # la API falló, pero tenemos una copia guardada: la usamos aunque sea vieja
                return obra
            flash(str(exc), "error")
            return None

        if obra is None:  # obra nueva: crear la fila
            obra = Obra()
            db.session.add(obra)
        else:  # obra existente: conservar el tipo con el que se guardó la primera vez
            datos.pop("tipo", None)
        obra.actualizar_desde(datos)
        db.session.commit()
    return obra


@bp.route("/obra/<tipo>/<fuente>/<id_externo>")
def obra_externa(tipo, fuente, id_externo):
    """Ruta a la que llevan los resultados de búsqueda. Guarda la obra y redirige
    a su ficha con el id interno de MySQL, ej. /obra/15"""
    if tipo not in TIPOS or fuente not in FUENTES:
        abort(404)
    obra = _obtener_o_actualizar(tipo, fuente, id_externo)
    if obra is None:
        return redirect(url_for("main.buscar", tipo=tipo))
    return redirect(url_for("main.obra", obra_id=obra.id))


# ----------------------------- Ficha de la obra -----------------------------
# Fuentes que dan créditos con id (director, reparto, autores de manga)
FUENTES_CON_CREDITOS = ("tmdb", "jikan", "kitsu")


def _completar_creditos(obra):
    """Las obras guardadas antes de que existiera la columna "creditos" no la tienen.
    Se piden otra vez a la API para poder mostrar autores y reparto como enlaces."""
    # También se piden otra vez las películas y mangas de Kitsu guardados antes de que
    # existiera el banner (fondo_url en None = nunca se revisó; "" = la fuente no tiene)
    sin_fondo = obra.fondo_url is None and obra.fuente in ("tmdb", "kitsu")
    if (obra.creditos is not None and not sin_fondo) or obra.fuente not in FUENTES_CON_CREDITOS:
        return
    try:
        datos = catalogo.detalle(obra.tipo, obra.fuente, obra.id_externo)
    except catalogo.ErrorCatalogo:
        return  # sin conexión: se muestran los nombres sin enlace a su página
    datos.pop("tipo", None)
    obra.actualizar_desde(datos)
    db.session.commit()


@bp.route("/obra/<int:obra_id>")
def obra(obra_id):
    obra = db.get_or_404(Obra, obra_id)  # si no existe, página 404
    _completar_creditos(obra)
    promedio, total = obra.estadisticas()

    # Si hay sesión, buscar la reseña y la lista del usuario para marcarlas en la página
    mi_resena = mi_entrada = None
    if current_user.is_authenticated:
        mi_resena = Resena.query.filter_by(usuario_id=current_user.id, obra_id=obra.id).first()
        mi_entrada = EntradaLista.query.filter_by(usuario_id=current_user.id, obra_id=obra.id).first()

    # Solo las que tienen texto se muestran como reseñas; las demás son solo estrellas
    resenas = [r for r in obra.resenas if r.texto]
    return render_template("obra.html", obra=obra, promedio=promedio, total=total,
                           mi_resena=mi_resena, mi_entrada=mi_entrada, resenas=resenas,
                           enlaces=enlaces_compra(obra), distribucion=_distribucion(obra),
                           amigos=_amigos_con_la_obra(obra))


# Valores posibles de una calificación, de media en media estrella
VALORES_ESTRELLAS = [x / 2 for x in range(1, 11)]  # 0.5, 1.0, ... 5.0


def _distribucion(obra):
    """Para la gráfica: cuántas calificaciones tiene cada valor y cómo se escribe,
    ej. [(0.5, 0, "½"), (1.0, 2, "1"), (1.5, 0, "1½"), ..., (5.0, 7, "5")]."""
    filas = db.session.query(Resena.puntuacion, func.count()).filter(Resena.obra_id == obra.id) \
        .group_by(Resena.puntuacion).all()
    conteo = {float(p): n for p, n in filas}
    def escribir(v):
        enteras = int(v)
        return (str(enteras) if enteras else "") + ("½" if v % 1 else "")
    return [(v, conteo.get(v, 0), escribir(v)) for v in VALORES_ESTRELLAS]


# Orden en que se muestran los amigos: primero los que ya la terminaron
_ORDEN_ESTADO = {"completado": 0, "leyendo": 1, "por_leer": 2, None: 3}


def _amigos_con_la_obra(obra):
    """Amigos del usuario (seguimiento mutuo) que tienen esta obra en una lista o la
    calificaron. Devuelve [(amigo, estado, puntuacion), ...]."""
    if not current_user.is_authenticated:
        return []
    amigos = current_user.amigos.all()
    if not amigos:
        return []
    ids = [a.id for a in amigos]
    estados = dict(db.session.query(EntradaLista.usuario_id, EntradaLista.estado)
                   .filter(EntradaLista.obra_id == obra.id, EntradaLista.usuario_id.in_(ids)).all())
    notas = dict(db.session.query(Resena.usuario_id, Resena.puntuacion)
                 .filter(Resena.obra_id == obra.id, Resena.usuario_id.in_(ids)).all())
    lista = [(a, estados.get(a.id), notas.get(a.id)) for a in amigos if a.id in estados or a.id in notas]
    return sorted(lista, key=lambda x: (_ORDEN_ESTADO.get(x[1], 3), x[0].nombre_publico.lower()))


# ------------------------- Calificaciones y reseñas -------------------------
# Una fila de la tabla resenas = las estrellas de un usuario para una obra, con o sin texto.
#   - /puntuar       pone o quita las estrellas (sin escribir nada)
#   - /resena        guarda el texto de la reseña (usa las estrellas que ya tenga)
#   - /resena/borrar borra solo el texto; las estrellas se quedan

def _leer_puntuacion(valor):
    """Convierte el valor del formulario en Decimal válido (0.5 a 5, de 0.5 en 0.5) o None.
    Decimal evita los errores de redondeo de float."""
    try:
        p = Decimal(valor or "")
    except InvalidOperation:
        return None
    if not (Decimal("0.5") <= p <= 5) or (p * 2) % 1:
        return None
    return p


def _marcar_completado(obra_id):
    """Calificar algo lo pasa a "Completado" automáticamente (igual que en Letterboxd)."""
    entrada = EntradaLista.query.filter_by(usuario_id=current_user.id, obra_id=obra_id).first()
    if entrada is None:
        db.session.add(EntradaLista(usuario_id=current_user.id, obra_id=obra_id, estado="completado"))
    else:
        entrada.estado = "completado"


@bp.route("/obra/<int:obra_id>/puntuar", methods=["POST"])
@login_required
def puntuar(obra_id):
    """Pone las estrellas con un clic, sin necesidad de escribir una reseña."""
    obra = db.get_or_404(Obra, obra_id)
    resena = Resena.query.filter_by(usuario_id=current_user.id, obra_id=obra.id).first()

    if request.form.get("puntuacion") == "quitar":
        if resena:  # quitar la calificación borra también la reseña (no hay reseña sin estrellas)
            db.session.delete(resena)
            db.session.commit()
            flash("Calificación quitada.", "ok")
        return redirect(url_for("main.obra", obra_id=obra.id))

    puntuacion = _leer_puntuacion(request.form.get("puntuacion"))
    if puntuacion is None:
        flash("Elige una puntuación entre 0.5 y 5 estrellas.", "error")
        return redirect(url_for("main.obra", obra_id=obra.id))

    if resena is None:
        resena = Resena(usuario_id=current_user.id, obra_id=obra.id, texto=None)
        db.session.add(resena)
    resena.puntuacion = puntuacion
    _marcar_completado(obra.id)
    db.session.commit()
    flash(f"Calificación guardada: {puntuacion} ★", "ok")
    return redirect(url_for("main.obra", obra_id=obra.id))


@bp.route("/obra/<int:obra_id>/resena", methods=["POST"])
@login_required
def guardar_resena(obra_id):
    """Guarda el texto de la reseña. Si el formulario trae estrellas las usa; si no,
    se queda con las que el usuario ya había puesto."""
    obra = db.get_or_404(Obra, obra_id)
    resena = Resena.query.filter_by(usuario_id=current_user.id, obra_id=obra.id).first()
    puntuacion = _leer_puntuacion(request.form.get("puntuacion"))
    if puntuacion is None and resena is None:
        flash("Ponle estrellas antes de publicar tu reseña.", "error")
        return redirect(url_for("main.obra", obra_id=obra.id))
    texto = request.form.get("texto", "").strip()[:5000] or None  # máximo 5000 caracteres

    if resena is None:
        resena = Resena(usuario_id=current_user.id, obra_id=obra.id)
        db.session.add(resena)
    if puntuacion is not None:
        resena.puntuacion = puntuacion
    resena.texto = texto
    _marcar_completado(obra.id)
    db.session.commit()
    flash("Reseña guardada.", "ok")
    return redirect(url_for("main.obra", obra_id=obra.id))


@bp.route("/obra/<int:obra_id>/resena/borrar", methods=["POST"])
@login_required
def borrar_resena(obra_id):
    """Borra el texto de la reseña; la calificación con estrellas se mantiene.
    Solo busca reseñas del usuario actual: nadie puede borrar la de otro."""
    resena = Resena.query.filter_by(usuario_id=current_user.id, obra_id=obra_id).first_or_404()
    resena.texto = None
    resena.votos.clear()       # sin texto ya no hay reseña que votar ni responder
    resena.respuestas.clear()
    db.session.commit()
    flash("Reseña eliminada. Tu calificación se mantiene.", "ok")
    return redirect(url_for("main.obra", obra_id=obra_id))


# ---------------------- Likes, dislikes y respuestas ----------------------
def _volver(predeterminado):
    """Regresa a la página desde donde se envió el formulario (campo oculto "volver").
    Solo acepta rutas internas ("/algo"), nunca otro sitio ("//otro.com", "https://...")."""
    destino = request.form.get("volver", "")
    if destino.startswith("/") and not destino.startswith("//") and "\\" not in destino:
        return redirect(destino)
    return redirect(predeterminado)


@bp.route("/resena/<int:resena_id>/votar", methods=["POST"])
@login_required
def votar_resena(resena_id):
    """Like (1) o dislike (-1). Votar lo mismo otra vez quita el voto."""
    resena = db.get_or_404(Resena, resena_id)
    destino = url_for("main.obra", obra_id=resena.obra_id) + f"#resena-{resena.id}"
    try:
        valor = int(request.form.get("valor", ""))
    except ValueError:
        valor = 0
    if valor not in (1, -1) or not resena.texto:
        return _volver(destino)
    if resena.usuario_id == current_user.id:
        flash("No puedes votar tu propia reseña.", "error")
        return _volver(destino)

    voto = VotoResena.query.filter_by(usuario_id=current_user.id, resena_id=resena.id).first()
    if voto is None:
        db.session.add(VotoResena(usuario_id=current_user.id, resena_id=resena.id, valor=valor))
    elif voto.valor == valor:
        db.session.delete(voto)   # segundo clic en el mismo botón = quitar el voto
    else:
        voto.valor = valor        # cambió de like a dislike o al revés
    db.session.commit()
    return _volver(destino)


@bp.route("/resena/<int:resena_id>/responder", methods=["POST"])
@login_required
def responder_resena(resena_id):
    resena = db.get_or_404(Resena, resena_id)
    texto = request.form.get("texto", "").strip()[:1000]  # máximo 1000 caracteres
    if texto and resena.texto:
        db.session.add(RespuestaResena(resena_id=resena.id, usuario_id=current_user.id, texto=texto))
        db.session.commit()
    return redirect(url_for("main.obra", obra_id=resena.obra_id) + f"#resena-{resena.id}")


@bp.route("/respuesta/<int:respuesta_id>/borrar", methods=["POST"])
@login_required
def borrar_respuesta(respuesta_id):
    """La borra quien la escribió, el dueño de la reseña o un admin."""
    r = db.get_or_404(RespuestaResena, respuesta_id)
    if current_user.id not in (r.usuario_id, r.resena.usuario_id) and not current_user.es_admin:
        abort(403)
    obra_id, resena_id = r.resena.obra_id, r.resena_id
    db.session.delete(r)
    db.session.commit()
    flash("Respuesta eliminada.", "ok")
    return redirect(url_for("main.obra", obra_id=obra_id) + f"#resena-{resena_id}")


@bp.route("/resena/<int:resena_id>/moderar", methods=["POST"])
@login_required
def moderar_resena(resena_id):
    """Solo admins: borra el texto de una reseña ajena (las estrellas se quedan)."""
    if not current_user.es_admin:
        abort(403)
    resena = db.get_or_404(Resena, resena_id)
    resena.texto = None
    resena.votos.clear()
    resena.respuestas.clear()
    db.session.commit()
    flash("Reseña eliminada por moderación.", "ok")
    return _volver(url_for("main.obra", obra_id=resena.obra_id))


# --------------------------------- Listas ---------------------------------
@bp.route("/obra/<int:obra_id>/lista", methods=["POST"])
@login_required
def cambiar_lista(obra_id):
    """Pone la obra en 'por_leer', 'leyendo' o 'completado', o la quita ('quitar')."""
    obra = db.get_or_404(Obra, obra_id)
    estado = request.form.get("estado")
    entrada = EntradaLista.query.filter_by(usuario_id=current_user.id, obra_id=obra.id).first()

    if estado == "quitar":
        if entrada:
            db.session.delete(entrada)
    elif estado in ESTADOS:
        if entrada is None:
            entrada = EntradaLista(usuario_id=current_user.id, obra_id=obra.id, estado=estado)
            db.session.add(entrada)
        else:
            entrada.estado = estado  # moverla de una lista a otra
    else:
        abort(400)  # valor inválido

    db.session.commit()
    return redirect(url_for("main.obra", obra_id=obra.id))


# ------------------- Personas: autores, directores y actores -------------------
@bp.route("/persona")
def persona_por_nombre():
    """Busca a una persona por su nombre, ej. /persona?nombre=Frank Herbert&tipo=libro.
    Si la API tiene una página para esa persona (TMDB, MyAnimeList), redirige a ella."""
    nombre = request.args.get("nombre", "").strip()
    tipo = request.args.get("tipo", "libro")
    if tipo not in TIPOS:
        tipo = "libro"
    if not nombre:
        return redirect(url_for("main.buscar", tipo=tipo))
    try:
        resultado = catalogo.buscar_persona(tipo, nombre)
    except catalogo.ErrorCatalogo as exc:
        return render_template("persona.html", persona=None, error=str(exc), nombre=nombre, tipo=tipo)
    if isinstance(resultado, tuple):  # ("tmdb", "137427")
        fuente, id_persona = resultado
        return redirect(url_for("main.persona", fuente=fuente, id_persona=id_persona))
    return render_template("persona.html", persona=resultado, nombre=nombre, tipo=tipo,
                           error=None if resultado else f"No encontramos obras de “{nombre}”.")


@bp.route("/persona/<fuente>/<id_persona>")
def persona(fuente, id_persona):
    """Página de una persona según su id: /persona/tmdb/137427 (Denis Villeneuve)."""
    if fuente not in FUENTES_CON_CREDITOS or not id_persona.isdigit():
        abort(404)
    tipo = "pelicula" if fuente == "tmdb" else "manga"
    try:
        datos = catalogo.persona(fuente, id_persona)
    except catalogo.ErrorCatalogo as exc:
        return render_template("persona.html", persona=None, error=str(exc), nombre="", tipo=tipo)
    return render_template("persona.html", persona=datos, error=None, nombre=datos["nombre"], tipo=tipo)


# --------------------------------- Perfil ---------------------------------
# Cuántas portadas se muestran en cada estante del resumen del perfil
POR_ESTANTE = 12


@bp.route("/u/<nombre>")
def perfil(nombre):
    """Perfil público. Tres pestañas:
       - resumen: estantes de libros/cómics/mangas leídos y películas vistas, y "leyendo ahora"
       - listas:  cuadrícula completa filtrable por estado y tipo
       - resenas: todas sus reseñas"""
    usuario = Usuario.query.filter_by(nombre=nombre).first_or_404()
    pestana = request.args.get("ver", "resumen")

    # Conteo de completados por tipo, ej. {"libro": 12, "pelicula": 30}
    completados = dict(db.session.query(Obra.tipo, func.count())
                       .join(EntradaLista, EntradaLista.obra_id == Obra.id)
                       .filter(EntradaLista.usuario_id == usuario.id, EntradaLista.estado == "completado")
                       .group_by(Obra.tipo).all())
    con_texto = Resena.query.filter(Resena.usuario_id == usuario.id, Resena.texto.isnot(None))
    total_resenas = con_texto.count()
    total_calificaciones = Resena.query.filter_by(usuario_id=usuario.id).count()

    datos = dict(usuario=usuario, pestana=pestana, completados=completados,
                 total_resenas=total_resenas, total_calificaciones=total_calificaciones,
                 total_seguidores=usuario.seguidores.count(), total_siguiendo=usuario.siguiendo.count(),
                 lo_sigo=current_user.is_authenticated and current_user.sigue_a(usuario),
                 me_sigue=current_user.is_authenticated and usuario.sigue_a(current_user),
                 total_amigos=usuario.amigos.count())

    if pestana == "resenas":
        datos["resenas"] = con_texto.order_by(Resena.actualizado_en.desc()).all()

    elif pestana == "listas":
        estado = request.args.get("estado", "completado")
        tipo = request.args.get("tipo", "")  # vacío = todos los tipos
        consulta = EntradaLista.query.join(Obra).filter(EntradaLista.usuario_id == usuario.id)
        if tipo in TIPOS:
            consulta = consulta.filter(Obra.tipo == tipo)
        # Cuántas obras hay en cada lista, ej. {"por_leer": 3, "completado": 10}
        datos["conteos"] = dict(consulta.with_entities(EntradaLista.estado, func.count())
                                .group_by(EntradaLista.estado).all())
        datos["entradas"] = consulta.filter(EntradaLista.estado == estado) \
            .order_by(EntradaLista.agregado_en.desc()).all() if estado in ESTADOS else []
        datos.update(estado=estado, tipo=tipo)

    else:  # resumen
        datos["pestana"] = "resumen"
        # Un estante por tipo con lo último que completó
        estantes = []
        for t in TIPOS:
            entradas = (EntradaLista.query.join(Obra)
                        .filter(EntradaLista.usuario_id == usuario.id, EntradaLista.estado == "completado",
                                Obra.tipo == t)
                        .order_by(EntradaLista.agregado_en.desc()).limit(POR_ESTANTE).all())
            estantes.append((t, entradas))
        datos["estantes"] = estantes
        datos["leyendo"] = (EntradaLista.query.filter_by(usuario_id=usuario.id, estado="leyendo")
                            .order_by(EntradaLista.agregado_en.desc()).limit(POR_ESTANTE).all())
        # Mis puntuaciones, para mostrarlas debajo de cada portada: {obra_id: puntuacion}
        datos["mis_notas"] = dict(db.session.query(Resena.obra_id, Resena.puntuacion)
                                  .filter(Resena.usuario_id == usuario.id).all())

    return render_template("perfil.html", **datos)


@bp.route("/u/<nombre>/seguir", methods=["POST"])
@login_required
def seguir(nombre):
    """Botón Seguir / Dejar de seguir del perfil (alterna)."""
    usuario = Usuario.query.filter_by(nombre=nombre).first_or_404()
    if usuario.id == current_user.id:
        flash("No puedes seguirte a ti mismo.", "error")
    elif current_user.sigue_a(usuario):
        current_user.dejar_de_seguir(usuario)
        db.session.commit()
    else:
        current_user.seguir(usuario)
        db.session.commit()
    return redirect(url_for("main.perfil", nombre=usuario.nombre))


@bp.route("/u/<nombre>/<any(seguidores, siguiendo, amigos):modo>")
def lista_seguidores(nombre, modo):
    """Lista de quienes siguen a este usuario, o de a quienes sigue él."""
    usuario = Usuario.query.filter_by(nombre=nombre).first_or_404()
    if modo == "amigos":  # amigos = se siguen mutuamente
        personas = usuario.amigos.order_by(Usuario.nombre).limit(200).all()
    else:
        consulta = usuario.siguiendo if modo == "siguiendo" else usuario.seguidores
        # Los más recientes primero (por la fecha en que empezó a seguir)
        personas = consulta.order_by(seguidores.c.creado_en.desc()).limit(200).all()
    return render_template("seguidores.html", usuario=usuario, modo=modo, personas=personas)


@bp.route("/perfil/editar", methods=["GET", "POST"])
@login_required
def editar_perfil():
    """El usuario cambia su nombre visible, bio, foto de perfil y banner."""
    if request.method == "POST":
        # Solo se cambian los campos que vienen en el formulario
        if "nombre_mostrar" in request.form:
            current_user.nombre_mostrar = request.form["nombre_mostrar"].strip()[:80] or None
        if "bio" in request.form:
            current_user.bio = request.form["bio"].strip()[:300] or None

        hubo_error = False
        # Foto y banner funcionan igual: se puede subir una nueva o quitar la actual
        for campo in ("foto", "banner"):
            archivo = request.files.get(campo)
            if archivo and archivo.filename:  # subió un archivo nuevo
                try:
                    nuevo = guardar_imagen(archivo, campo)
                except ImagenInvalida as exc:
                    flash(f"{'Foto' if campo == 'foto' else 'Banner'}: {exc}", "error")
                    hubo_error = True
                    continue
                borrar_imagen(getattr(current_user, campo))  # borra la anterior del disco
                setattr(current_user, campo, nuevo)
            elif request.form.get(f"quitar_{campo}"):  # marcó "quitar"
                borrar_imagen(getattr(current_user, campo))
                setattr(current_user, campo, None)

        db.session.commit()  # lo demás se guarda aunque una imagen haya fallado
        if hubo_error:
            return redirect(url_for("main.editar_perfil"))
        flash("Perfil actualizado.", "ok")
        return redirect(url_for("main.perfil", nombre=current_user.nombre))

    return render_template("editar_perfil.html")


@bp.app_errorhandler(413)
def archivo_muy_grande(_error):
    """Flask responde 413 si el archivo supera MAX_CONTENT_LENGTH (5 MB)."""
    flash("La imagen es demasiado grande (máximo 5 MB).", "error")
    return redirect(url_for("main.editar_perfil"))


# --------------------------- Búsqueda de usuarios ---------------------------
@bp.route("/usuarios")
def buscar_usuarios():
    q = request.args.get("q", "").strip()
    usuarios = []
    if q:
        # Escapa % y _ para que se busquen como texto normal y no como comodines de LIKE
        patron = "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        usuarios = (Usuario.query
                    .filter(db.or_(Usuario.nombre.ilike(patron, escape="\\"),
                                   Usuario.nombre_mostrar.ilike(patron, escape="\\")))
                    .order_by(Usuario.nombre).limit(50).all())
    # Cuántas obras completó cada usuario encontrado: {usuario_id: total}
    totales = {}
    if usuarios:
        totales = dict(db.session.query(EntradaLista.usuario_id, func.count())
                       .filter(EntradaLista.usuario_id.in_([u.id for u in usuarios]),
                               EntradaLista.estado == "completado")
                       .group_by(EntradaLista.usuario_id).all())
    return render_template("usuarios.html", q=q, usuarios=usuarios, totales=totales, tipo="usuarios")


@bp.route("/mis-listas")
@login_required
def mis_listas():
    """Atajo al perfil propio."""
    return redirect(url_for("main.perfil", nombre=current_user.nombre))
