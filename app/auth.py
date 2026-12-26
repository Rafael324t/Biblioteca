# =============================================================================
# app/auth.py
# Todo lo de cuentas: registro con correo, inicio y cierre de sesión,
# y recuperación de contraseña por correo electrónico.
# =============================================================================
import re

from flask import Blueprint, current_app, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required, login_user, logout_user
from flask_mail import Message
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

from . import db, mail
from .models import Usuario

# Blueprint = grupo de rutas. Se registra en app/__init__.py
bp = Blueprint("auth", __name__)

# Expresiones regulares para validar lo que escribe el usuario
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")  # algo@algo.algo
NOMBRE_RE = re.compile(r"^[A-Za-z0-9_.]{3,50}$")      # letras, números, _ y . (3 a 50)


def _validar_password(password, confirmar):
    """Devuelve un mensaje de error, o None si la contraseña es válida."""
    if len(password) < 8:
        return "La contraseña debe tener al menos 8 caracteres."
    if password != confirmar:
        return "Las contraseñas no coinciden."
    return None


def _url_segura(destino):
    """Solo permite volver a páginas de esta misma app después del login.
    Evita que un enlace malicioso (?next=https://otro-sitio) redirija fuera."""
    return destino if destino and destino.startswith("/") and not destino.startswith("//") else None


# ------------------------------- Registro -------------------------------
@bp.route("/registro", methods=["GET", "POST"])
def registro():
    if current_user.is_authenticated:  # si ya tiene sesión, no necesita registrarse
        return redirect(url_for("main.inicio"))

    if request.method == "POST":  # el usuario envió el formulario
        email = request.form.get("email", "").strip().lower()
        nombre = request.form.get("nombre", "").strip()
        password = request.form.get("password", "")

        # Validaciones, de la más simple a la que consulta la BD
        error = None
        if not EMAIL_RE.match(email):
            error = "Correo electrónico no válido."
        elif not NOMBRE_RE.match(nombre):
            error = "El nombre de usuario debe tener 3-50 caracteres: letras, números, _ o ."
        else:
            error = _validar_password(password, request.form.get("confirmar", ""))
        if not error and Usuario.query.filter_by(email=email).first():
            error = "Ya existe una cuenta con ese correo."
        if not error and Usuario.query.filter_by(nombre=nombre).first():
            error = "Ese nombre de usuario ya está en uso."

        if error:
            flash(error, "error")  # mensaje que se muestra arriba de la página
            # se devuelven email y nombre para que no tenga que escribirlos otra vez
            return render_template("auth/registro.html", email=email, nombre=nombre)

        # Todo bien: crear el usuario y guardarlo en MySQL
        usuario = Usuario(email=email, nombre=nombre)
        usuario.set_password(password)
        db.session.add(usuario)
        db.session.commit()
        login_user(usuario)  # inicia sesión de una vez
        flash(f"¡Bienvenido, {nombre}!", "ok")
        return redirect(url_for("main.inicio"))

    # GET: solo mostrar el formulario vacío
    return render_template("auth/registro.html")


# ---------------------------- Inicio de sesión ----------------------------
@bp.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("main.inicio"))

    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        usuario = Usuario.query.filter_by(email=email).first()
        if usuario and usuario.check_password(request.form.get("password", "")):
            # remember=True mantiene la sesión aunque se cierre el navegador
            login_user(usuario, remember=bool(request.form.get("recordar")))
            # vuelve a la página donde estaba antes de que le pidieran iniciar sesión
            return redirect(_url_segura(request.args.get("next")) or url_for("main.inicio"))
        # Mismo mensaje si el correo no existe o la contraseña es mala (no da pistas)
        flash("Correo o contraseña incorrectos.", "error")
        return render_template("auth/login.html", email=email)

    return render_template("auth/login.html")


# ----------------------------- Cerrar sesión -----------------------------
# Es POST (un botón en un formulario) y no un enlace, para que otro sitio
# no pueda cerrarle la sesión al usuario con solo poner un link.
@bp.route("/logout", methods=["POST"])
@login_required
def logout():
    logout_user()
    return redirect(url_for("main.inicio"))


# ===================== Recuperación de contraseña =====================
# Funcionamiento:
#   1. El usuario escribe su correo en /recuperar.
#   2. Se genera un "token": un texto firmado con SECRET_KEY que dice qué usuario es.
#   3. Se envía por correo un enlace /restablecer/<token>.
#   4. Al abrirlo se verifica la firma, que no haya vencido (1 hora) y que no se haya usado.

def _serializador():
    # El "salt" separa estos tokens de cualquier otro que firme la app
    return URLSafeTimedSerializer(current_app.config["SECRET_KEY"], salt="restablecer-password")


def generar_token(usuario):
    # Incluye los últimos caracteres del hash actual de la contraseña. Cuando la
    # contraseña cambia, el hash cambia y el enlace deja de servir: es de un solo uso.
    return _serializador().dumps({"id": usuario.id, "h": usuario.password_hash[-12:]})


def verificar_token(token):
    """Devuelve el usuario si el token es válido; None si es falso, viejo o ya se usó."""
    try:
        datos = _serializador().loads(token, max_age=current_app.config["RESET_TOKEN_MAX_AGE"])
    except (SignatureExpired, BadSignature):  # vencido o alterado
        return None
    usuario = db.session.get(Usuario, datos.get("id"))
    if usuario and usuario.password_hash[-12:] == datos.get("h"):
        return usuario
    return None


def enviar_correo_recuperacion(usuario):
    # _external=True genera la URL completa (https://...), necesaria dentro de un correo
    enlace = url_for("auth.restablecer", token=generar_token(usuario), _external=True)
    nombre = usuario.nombre_publico

    # Versión en texto plano (la leen los programas de correo que no muestran HTML)
    cuerpo = (f"Hola {nombre},\n\n"
              "Recibimos una solicitud para cambiar la contraseña de tu cuenta de Estante "
              f"(@{usuario.nombre}).\n\n"
              f"Para crear una contraseña nueva, abre este enlace. Vence en 1 hora y solo sirve una vez:\n"
              f"{enlace}\n\n"
              "Si no fuiste tú, ignora este correo: tu contraseña actual sigue funcionando.\n\n"
              "— Estante")

    # Modo desarrollo: si no configuraste el correo en .env, se imprime en la terminal
    if not current_app.config.get("MAIL_SERVER"):
        print("\n=== CORREO DE RECUPERACIÓN (modo desarrollo, sin MAIL_SERVER) ===")
        print(f"Para: {usuario.email}\n{cuerpo}\n" + "=" * 60 + "\n")
        return

    # Los filtros de spam desconfían de los correos vacíos, sin nombre de remitente o
    # solo con un enlace. Por eso va con nombre ("Estante"), un asunto claro y una
    # versión HTML sencilla además del texto plano.
    remitente = current_app.config.get("MAIL_DEFAULT_SENDER") or current_app.config.get("MAIL_USERNAME")
    html = render_template("auth/correo_recuperacion.html", nombre=nombre, usuario=usuario, enlace=enlace)
    mail.send(Message("Restablece tu contraseña de Estante", sender=("Estante", remitente),
                      recipients=[usuario.email], body=cuerpo, html=html, reply_to=remitente))


@bp.route("/recuperar", methods=["GET", "POST"])
def recuperar():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        usuario = Usuario.query.filter_by(email=email).first()
        if usuario:
            try:
                enviar_correo_recuperacion(usuario)
            except Exception as exc:  # falla del servidor de correo (SMTP)
                current_app.logger.error("No se pudo enviar el correo: %s", exc)
                flash("No pudimos enviar el correo. Intenta más tarde.", "error")
                return render_template("auth/recuperar.html")
        # Mismo mensaje exista o no la cuenta: así nadie puede averiguar qué correos están registrados
        flash("Si ese correo está registrado, te enviamos un enlace para restablecer la contraseña.", "ok")
        return redirect(url_for("auth.login"))

    return render_template("auth/recuperar.html")


@bp.route("/restablecer/<token>", methods=["GET", "POST"])
def restablecer(token):
    usuario = verificar_token(token)
    if not usuario:
        flash("El enlace no es válido o ya venció. Pide uno nuevo.", "error")
        return redirect(url_for("auth.recuperar"))

    if request.method == "POST":
        password = request.form.get("password", "")
        error = _validar_password(password, request.form.get("confirmar", ""))
        if error:
            flash(error, "error")
        else:
            usuario.set_password(password)  # al cambiar el hash, el enlace queda inválido
            db.session.commit()
            flash("Contraseña actualizada. Ya puedes iniciar sesión.", "ok")
            return redirect(url_for("auth.login"))

    return render_template("auth/restablecer.html")
