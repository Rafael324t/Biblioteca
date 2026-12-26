# =============================================================================
# config.py  (carpeta raíz del proyecto)
# Lee la configuración desde el archivo .env para no escribir contraseñas
# ni llaves directamente en el código.
# =============================================================================
import os

from dotenv import load_dotenv

# Carga las variables del archivo .env (el que está junto a este config.py) como si
# fueran variables de entorno. Se da la ruta completa para que funcione igual en tu
# computadora y en el servidor, sin importar desde qué carpeta se arranque la app.
CARPETA = os.path.dirname(os.path.abspath(__file__))
load_dotenv(os.path.join(CARPETA, ".env"))


class Config:
    # Clave secreta de Flask: firma las cookies de sesión y los enlaces de recuperación.
    # Si alguien la conoce podría falsificar sesiones, así que debe ser larga y privada.
    SECRET_KEY = os.getenv("SECRET_KEY", "cambia-esto")

    # Conexión a la base de datos.
    #   En tu computadora (MySQL): mysql+pymysql://usuario:contraseña@servidor:puerto/base
    #   En PythonAnywhere (SQLite, un archivo): sqlite:////home/USUARIO/biblioteca/biblioteca.db
    SQLALCHEMY_DATABASE_URI = os.getenv(
        "DATABASE_URL", "mysql+pymysql://root:password@localhost:3306/biblioteca"
    )
    SQLALCHEMY_TRACK_MODIFICATIONS = False  # desactiva un sistema de eventos que no usamos
    # pool_pre_ping revisa que la conexión siga viva antes de usarla y pool_recycle la
    # renueva cada 280 s (los servidores MySQL cierran las conexiones inactivas a los 5 min)
    SQLALCHEMY_ENGINE_OPTIONS = {"pool_pre_ping": True, "pool_recycle": 280}

    # ---------------- Administradores ----------------
    # Nombres de usuario con corona de admin, separados por comas. Se puede cambiar
    # en el .env con ADMINS=nombre1,nombre2 (sin el @).
    ADMINS = {n.strip().lower() for n in os.getenv("ADMINS", "shuckle999").split(",") if n.strip()}

    # ---------------- Cookies ----------------
    # En el sitio publicado (con https) las cookies de sesión solo viajan cifradas.
    # Pon COOKIES_SEGURAS=1 en el .env del servidor; en tu computadora (http) déjalo vacío.
    SESSION_COOKIE_SECURE = os.getenv("COOKIES_SEGURAS") == "1"
    REMEMBER_COOKIE_SECURE = SESSION_COOKIE_SECURE
    SESSION_COOKIE_SAMESITE = "Lax"

    # ---------------- Correo (para recuperar la contraseña) ----------------
    MAIL_SERVER = os.getenv("MAIL_SERVER") or None  # vacío = el enlace sale en la consola
    MAIL_PORT = int(os.getenv("MAIL_PORT", 587))
    MAIL_USE_TLS = os.getenv("MAIL_USE_TLS", "true").lower() == "true"
    MAIL_USERNAME = os.getenv("MAIL_USERNAME")
    MAIL_PASSWORD = os.getenv("MAIL_PASSWORD")
    MAIL_DEFAULT_SENDER = os.getenv("MAIL_DEFAULT_SENDER", MAIL_USERNAME)
    RESET_TOKEN_MAX_AGE = 60 * 60  # el enlace de recuperación vence en 1 hora (en segundos)

    # ---------------- APIs externas del catálogo ----------------
    TMDB_API_KEY = os.getenv("TMDB_API_KEY", "")                 # películas (obligatoria para películas)
    GOOGLE_BOOKS_API_KEY = os.getenv("GOOGLE_BOOKS_API_KEY", "")  # libros (opcional)
    REGION = os.getenv("REGION", "CR")  # país para "dónde ver" las películas

    # Cada cuántos días se vuelven a pedir los datos de una obra guardada a la API
    CACHE_DIAS = 7

    # Tamaño máximo de lo que se puede subir (fotos de perfil y banners): 5 MB
    MAX_CONTENT_LENGTH = 5 * 1024 * 1024
