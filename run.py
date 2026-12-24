# =============================================================================
# run.py  (carpeta raíz del proyecto)
# Arranque EN TU COMPUTADORA. Ejecuta:  python run.py   y abre http://127.0.0.1:5000
# En el servidor (PythonAnywhere) este archivo no se usa: se usa wsgi.py.
# =============================================================================
import os

from app import create_app

app = create_app()

if __name__ == "__main__":
    # El modo debug recarga el servidor al guardar cambios y muestra los errores en el
    # navegador. Es cómodo para programar, pero NUNCA debe estar activo en un sitio
    # público: dejaría a cualquiera ejecutar código en el servidor.
    # Está activo por defecto aquí; para apagarlo pon DEBUG=0 en el .env.
    app.run(debug=os.getenv("DEBUG", "1") == "1")
