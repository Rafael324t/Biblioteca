# =============================================================================
# wsgi.py  (carpeta raíz del proyecto)
# Arranque EN EL SERVIDOR (PythonAnywhere u otro hosting). El servidor importa la
# variable "application" de este archivo; aquí nunca se activa el modo debug.
# =============================================================================
import os
import sys

# Agrega la carpeta del proyecto al camino de Python para que "import app" funcione
CARPETA = os.path.dirname(os.path.abspath(__file__))
if CARPETA not in sys.path:
    sys.path.insert(0, CARPETA)

from werkzeug.middleware.proxy_fix import ProxyFix  # noqa: E402

from app import create_app  # noqa: E402

application = create_app()

# El hosting recibe las visitas por https y se las pasa a la app por dentro. ProxyFix
# hace que la app sepa que la visita original era https, para que los enlaces que
# genera (como el del correo de recuperación) empiecen con https://
application.wsgi_app = ProxyFix(application.wsgi_app, x_proto=1, x_host=1)
