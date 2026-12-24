# Guía para publicar Estante en PythonAnywhere (gratis)

Al terminar, su app va a estar en **`https://SU_USUARIO.pythonanywhere.com`**. Podrá abrirla desde el celular o desde cualquier computadora sin tener la suya prendida.

> **Antes de empezar, tres cosas que conviene saber del plan gratis:**
> - **No incluye MySQL** (las cuentas nuevas ya no lo traen). En el servidor la app usa **SQLite**, una base de datos que es un solo archivo. Funciona igual y no hay que cambiar código.
> - **La app vence cada mes.** Hay que entrar a PythonAnywhere y darle a un botón para renovarla (paso 9).
> - **Los datos de su MySQL local no se pasan.** El sitio publicado empieza vacío: usted y los demás se crean la cuenta ahí.

En esta guía, cada vez que vea **`SU_USUARIO`**, cámbielo por el nombre de usuario que elija en PythonAnywhere.

---

## 1. Crear la cuenta

1. Entre a https://www.pythonanywhere.com y haga clic en **Pricing & signup**.
2. Elija **Create a Beginner account** (la gratis).
3. Elija bien el **nombre de usuario**: va a ser parte de la dirección del sitio (`SU_USUARIO.pythonanywhere.com`) y no se puede cambiar después.
4. Confirme el correo que le llega.

## 2. Subir el código

En su carpeta `D:\biblioteca` está el archivo **`estante_para_subir.zip`**, ya listo. Trae todo el código y deja fuera su `.env` (con sus contraseñas), el `.venv` y las fotos locales.

1. En PythonAnywhere, vaya a la pestaña **Files** (arriba a la derecha).
2. Debe estar en la carpeta `/home/SU_USUARIO/`. Haga clic en **Upload a file** y elija `estante_para_subir.zip`.

## 3. Descomprimir e instalar las librerías

1. Vaya a la pestaña **Consoles** y haga clic en **Bash**. Se abre una terminal de Linux en el navegador.
2. Escriba estos comandos **uno por uno** (Enter después de cada uno). Son comandos de Linux: se escriben en esa consola de PythonAnywhere, no en la de su computadora.

Descomprimir (crea la carpeta `biblioteca`):
```bash
unzip estante_para_subir.zip
```

Crear el entorno virtual (lo mismo que `.venv` en su computadora). Al terminar, la línea empieza con `(estante-venv)`:
```bash
mkvirtualenv --python=/usr/bin/python3.13 estante-venv
```

Instalar las librerías (tarda uno o dos minutos):
```bash
pip install -r ~/biblioteca/requirements.txt
```

Generar una clave secreta **nueva** para el servidor. Copie el texto que aparece; lo va a usar en el paso 4:
```bash
python -c "import secrets; print(secrets.token_hex(32))"
```

Crear el archivo `.env` a partir de la plantilla:
```bash
cp ~/biblioteca/.env.example ~/biblioteca/.env
```

## 4. Llenar el `.env` del servidor

1. Abra el archivo en el editor de PythonAnywhere entrando a esta dirección (cambie las dos veces `SU_USUARIO`):
   `https://www.pythonanywhere.com/user/SU_USUARIO/files/home/SU_USUARIO/biblioteca/.env`
2. Déjelo así, con sus datos:

```text
SECRET_KEY=la-clave-que-generó-en-el-paso-3

DATABASE_URL=sqlite:////home/SU_USUARIO/biblioteca/biblioteca.db

MAIL_SERVER=smtp.gmail.com
MAIL_PORT=587
MAIL_USE_TLS=true
MAIL_USERNAME=sucorreo@gmail.com
MAIL_PASSWORD=su-contraseña-de-aplicación-de-gmail
MAIL_DEFAULT_SENDER=sucorreo@gmail.com

TMDB_API_KEY=su-llave-de-tmdb
GOOGLE_BOOKS_API_KEY=su-llave-de-google
REGION=CR

COOKIES_SEGURAS=1
DEBUG=0
```

3. Haga clic en **Save** (arriba a la derecha).

Detalles importantes:
- En `DATABASE_URL` van **cuatro** barras después de `sqlite:`. El archivo `biblioteca.db` no hay que crearlo: la app lo crea sola la primera vez, con todas las tablas.
- Las llaves de TMDB y Google son las mismas que tiene en el `.env` de su computadora.
- `MAIL_PASSWORD` no es su contraseña de Gmail: es una **contraseña de aplicación**. Se crea en su cuenta de Google → Seguridad → Verificación en 2 pasos → Contraseñas de aplicaciones. Si no le interesa la recuperación de contraseña por ahora, deje `MAIL_SERVER=` vacío.

## 5. Crear la app web

1. Vaya a la pestaña **Web** y haga clic en **Add a new web app** → **Next**.
2. Elija **Manual configuration**. No elija "Flask": esa opción crea un proyecto de ejemplo que no sirve aquí.
3. Elija **Python 3.13** → **Next**.

## 6. Configurar la app web

En la misma pestaña **Web**, baje hasta cada sección:

**Code:**
- **Source code:** `/home/SU_USUARIO/biblioteca`
- **Working directory:** `/home/SU_USUARIO/biblioteca`

**Virtualenv:**
- Escriba `estante-venv` y confirme. PythonAnywhere completa la ruta sola.

**WSGI configuration file:**
- Haga clic en el enlace (algo como `/var/www/SU_USUARIO_pythonanywhere_com_wsgi.py`).
- **Borre todo** lo que tiene ese archivo y pegue esto (cambie `SU_USUARIO`):

```python
# Archivo WSGI de PythonAnywhere: solo carga la app desde el proyecto
import sys

ruta = "/home/SU_USUARIO/biblioteca"
if ruta not in sys.path:
    sys.path.insert(0, ruta)

from wsgi import application  # noqa: E402,F401
```

- Haga clic en **Save** y vuelva a la pestaña **Web**.

**Static files:** sirve los estilos y las fotos de perfil directamente, más rápido. Haga clic en *Enter URL* / *Enter path* y ponga:

| URL | Directory |
|---|---|
| `/static/` | `/home/SU_USUARIO/biblioteca/app/static` |

**Security:**
- Active **Force HTTPS**. Así el sitio siempre abre con el candado (conexión cifrada), que es lo que necesitan las cookies seguras del paso 4.

## 7. Encender el sitio

1. Arriba en la pestaña **Web**, haga clic en el botón verde **Reload SU_USUARIO.pythonanywhere.com**.
2. Abra **`https://SU_USUARIO.pythonanywhere.com`**. ¡Ya está publicada!
3. Créese una cuenta nueva: es otra base de datos, distinta a la de su computadora.
4. Pruebe buscar un libro, una película (para ver que TMDB funciona) y un manga.

## 8. Si algo sale mal

En la pestaña **Web** hay enlaces a **Error log** y **Server log**. El error real siempre está ahí, en las últimas líneas.

| Lo que ve | Causa probable | Solución |
|---|---|---|
| "Something went wrong :-(" | Un error al arrancar | Revise el **Error log**. Si dice `ModuleNotFoundError`, el Virtualenv del paso 6 está mal |
| `unable to open database file` | La ruta de `DATABASE_URL` está mal | Revise que tenga 4 barras y su usuario correcto |
| Las búsquedas dicen "No se pudo consultar el catálogo" | El plan gratis solo deja conectarse a una lista de sitios permitidos | Google Books, TMDB, Open Library, Jikan y Kitsu están en esa lista; si falla, revise el Error log |
| "No pudimos enviar el correo" al recuperar contraseña | No está claro si el plan gratis deja usar el servidor de Gmail | Revise la contraseña de aplicación; si sigue igual, puede ser un límite del plan gratis |
| La página no cambia después de editar algo | El servidor no se reinició | Botón **Reload** en la pestaña Web |

Siempre que cambie algo (el `.env`, el archivo WSGI o el código), dele **Reload**.

## 9. Mantenerla encendida (cada mes)

La app gratis **vence al mes**. En la pestaña **Web** aparece hasta cuándo está activa, con un botón para extenderla. Póngase un recordatorio mensual para entrar y darle a ese botón. Si se le pasa, el sitio se apaga, pero no se borra nada: lo vuelve a activar desde ahí.

## 10. Subir cambios más adelante

Cuando cambie algo en su computadora:

1. Pídame que genere de nuevo `estante_para_subir.zip`, o genérelo usted con los mismos archivos.
2. Súbalo en **Files** a `/home/SU_USUARIO/` (reemplaza el anterior).
3. En la consola **Bash**:

Descomprimir reemplazando los archivos. No toca su `.env`, la base de datos ni las fotos que subió la gente:
```bash
cd ~ && unzip -o estante_para_subir.zip
```

Solo si se agregaron librerías nuevas a `requirements.txt`:
```bash
workon estante-venv && pip install -r ~/biblioteca/requirements.txt
```

4. En la pestaña **Web**: **Reload**.

## Límites del plan gratis

- **1 app web**, en la dirección `SU_USUARIO.pythonanywhere.com` (sin dominio propio).
- **512 MB de disco.** La app y las librerías ocupan una parte; cada foto de perfil o banner pesa entre 30 y 100 KB, así que alcanza para bastante gente.
- **Tiempo de procesador limitado por día.** Para uso personal y algunos amigos sobra.
- Si algún día la app crece, los planes pagos quitan estos límites e incluyen MySQL.

## Recordatorios de TMDB (para estar en regla)

- **No le ponga anuncios ni cobre por usarla.** Eso la vuelve uso comercial y necesitaría un acuerdo pagado con TMDB.
- **No quite el logo ni el aviso de TMDB** del pie de página: los exigen sus términos.
- Su llave de TMDB está solo en el `.env` del servidor y nunca llega al navegador de los visitantes.
