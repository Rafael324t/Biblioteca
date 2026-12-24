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
from .models import ESTADOS, NOMBRE_TIPO, TIPOS, EntradaLista, Obra, Resena, Usuario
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
    # Las 12 reseñas más recientes de toda la comunidad
    recientes = Resena.query.filter(Resena.texto.isnot(None)) \
        .order_by(Resena.actualizado_en.desc()).limit(12).all()

    # Las 12 obras con más calificaciones, con su promedio.
    # Equivale a: SELECT obras.*, AVG(puntuacion), COUNT(*) FROM obras JOIN resenas
    #             GROUP BY obras.id ORDER BY COUNT(*) DESC, AVG(puntuacion) DESC LIMIT 12
    populares = (db.session.query(Obra, func.avg(Resena.puntuacion), func.count(Resena.id))
                 .join(Resena).group_by(Obra.id)
                 .order_by(func.count(Resena.id).desc(), func.avg(Resena.puntuacion).desc())
                 .limit(12).all())
    return render_template("inicio.html", recientes=recientes, populares=populares)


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
    if obra.creditos is not None or obra.fuente not in FUENTES_CON_CREDITOS:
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
                           enlaces=enlaces_compra(obra))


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
    db.session.commit()
    flash("Reseña eliminada. Tu calificación se mantiene.", "ok")
    return redirect(url_for("main.obra", obra_id=obra_id))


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
                 total_resenas=total_resenas, total_calificaciones=total_calificaciones)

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
