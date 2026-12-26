# =============================================================================
# app/__init__.py
# Crea la aplicación Flask y conecta todas sus piezas: base de datos, sesiones,
# correo y protección CSRF. El archivo __init__.py convierte la carpeta "app"
# en un paquete de Python, por eso se puede hacer "from app import create_app".
# =============================================================================
from flask import Flask
from flask_login import LoginManager
from flask_mail import Mail
from flask_sqlalchemy import SQLAlchemy
from flask_wtf.csrf import CSRFProtect

from config import Config

# Las extensiones se crean aquí "vacías" y se conectan a la app dentro de create_app().
# Así otros archivos pueden importarlas (from . import db) sin importaciones circulares.
db = SQLAlchemy()             # ORM: trabaja con las tablas de MySQL como clases de Python
login_manager = LoginManager()  # maneja quién inició sesión
mail = Mail()                 # envía correos
csrf = CSRFProtect()          # evita que otro sitio envíe formularios en nombre del usuario


def create_app(config_class=Config):
    """Fábrica de la aplicación: arma y devuelve la app lista para usar."""
    app = Flask(__name__)
    app.config.from_object(config_class)

    # Conectar cada extensión con esta app
    db.init_app(app)
    login_manager.init_app(app)
    mail.init_app(app)
    csrf.init_app(app)

    # Si alguien entra a una página con @login_required sin sesión, lo manda al login
    login_manager.login_view = "auth.login"
    login_manager.login_message = "Inicia sesión para continuar."
    login_manager.login_message_category = "info"

    # Los blueprints agrupan rutas: auth = cuentas, main = el resto de la app
    from .auth import bp as auth_bp
    from .main import bp as main_bp
    from .models import ESTADOS, etiqueta_estado

    app.register_blueprint(auth_bp)
    app.register_blueprint(main_bp)

    # Funciones y constantes disponibles en todas las plantillas HTML
    app.jinja_env.globals.update(etiqueta_estado=etiqueta_estado, ESTADOS=ESTADOS)

    # Crea las tablas si no existen (si ya corriste schema.sql, no hace nada)
    with app.app_context():
        db.create_all()
        _agregar_columnas_nuevas()

    return app


# Columnas que se agregaron después de la primera versión. db.create_all() crea tablas
# nuevas, pero NO agrega columnas a una tabla que ya existe; esto lo hace por nosotros
# para que no tengas que correr ALTER TABLE a mano en Workbench.
COLUMNAS_NUEVAS = {
    "usuarios": {
        "nombre_mostrar": "VARCHAR(80)",
        "bio": "VARCHAR(300)",
        "foto": "VARCHAR(100)",
        "banner": "VARCHAR(100)",
    },
    "obras": {
        "creditos": "TEXT",  # autores / director / reparto con su id (JSON)
        "fondo_url": "VARCHAR(1000)",  # imagen del banner de la obra
    },
}


def _agregar_columnas_nuevas():
    from sqlalchemy import inspect, text

    inspector = inspect(db.engine)
    for tabla, columnas in COLUMNAS_NUEVAS.items():
        existentes = {c["name"] for c in inspector.get_columns(tabla)}
        for nombre, tipo in columnas.items():
            if nombre not in existentes:
                db.session.execute(text(f"ALTER TABLE {tabla} ADD COLUMN {nombre} {tipo}"))
    db.session.commit()
