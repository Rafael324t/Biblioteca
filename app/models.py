# =============================================================================
# app/models.py
# Modelos de la base de datos. Cada clase es una tabla de MySQL y cada
# db.Column es una columna. SQLAlchemy traduce estas clases a SQL por nosotros.
# =============================================================================
import json
from datetime import datetime

from flask import current_app
from flask_login import UserMixin
from sqlalchemy import func
from werkzeug.security import check_password_hash, generate_password_hash

from . import db, login_manager

# Tipos de obra que maneja la app y su nombre para mostrar
TIPOS = ("libro", "comic", "manga", "pelicula")
NOMBRE_TIPO = {"libro": "Libros", "comic": "Cómics", "manga": "Mangas", "pelicula": "Películas"}

# Estados de las listas. En la BD se guardan siempre igual; solo cambia el texto mostrado.
ESTADOS = ("por_leer", "leyendo", "completado")

_ETIQUETAS = {
    "lectura": {"por_leer": "Por leer", "leyendo": "Leyendo", "completado": "Completado"},
    "pelicula": {"por_leer": "Por ver", "leyendo": "Viendo", "completado": "Vista"},
}


def etiqueta_estado(estado, tipo="libro"):
    """Devuelve el texto del estado según el tipo: 'Por leer' en libros, 'Por ver' en películas."""
    return _ETIQUETAS["pelicula" if tipo == "pelicula" else "lectura"].get(estado, estado)


# -----------------------------------------------------------------------------
# Tabla seguidores: quién sigue a quién. Es una tabla "puente" sin clase propia:
# cada fila dice "seguidor_id sigue a seguido_id". La llave primaria doble impide
# seguir dos veces a la misma persona.
# -----------------------------------------------------------------------------
seguidores = db.Table(
    "seguidores",
    db.Column("seguidor_id", db.Integer, db.ForeignKey("usuarios.id", ondelete="CASCADE"), primary_key=True),
    db.Column("seguido_id", db.Integer, db.ForeignKey("usuarios.id", ondelete="CASCADE"), primary_key=True),
    db.Column("creado_en", db.DateTime, nullable=False, default=datetime.utcnow),
)


# -----------------------------------------------------------------------------
# Tabla usuarios
# -----------------------------------------------------------------------------
class Usuario(UserMixin, db.Model):
    # UserMixin agrega lo que Flask-Login necesita (is_authenticated, get_id, etc.)
    __tablename__ = "usuarios"

    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(255), unique=True, nullable=False)
    nombre = db.Column(db.String(50), unique=True, nullable=False)  # nombre de usuario público
    password_hash = db.Column(db.String(255), nullable=False)       # nunca la contraseña real
    creado_en = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)

    # ---- Personalización del perfil ----
    nombre_mostrar = db.Column(db.String(80))   # nombre "bonito" que se muestra, ej. "Ana Rojas"
    bio = db.Column(db.String(300))             # descripción corta
    foto = db.Column(db.String(100))            # nombre del archivo en static/uploads/ (o None)
    banner = db.Column(db.String(100))          # nombre del archivo en static/uploads/ (o None)

    # Relaciones: usuario.resenas y usuario.entradas devuelven sus filas relacionadas.
    # cascade="all, delete-orphan": si se borra el usuario, se borran sus reseñas y listas.
    resenas = db.relationship("Resena", back_populates="usuario", cascade="all, delete-orphan")
    entradas = db.relationship("EntradaLista", back_populates="usuario", cascade="all, delete-orphan")

    # usuario.siguiendo = a quiénes sigue; usuario.seguidores = quiénes lo siguen.
    # lazy="dynamic" devuelve una consulta en vez de una lista, para poder contar
    # (usuario.seguidores.count()) sin cargar a todos los usuarios en memoria.
    siguiendo = db.relationship(
        "Usuario", secondary=seguidores,
        primaryjoin=lambda: seguidores.c.seguidor_id == Usuario.id,
        secondaryjoin=lambda: seguidores.c.seguido_id == Usuario.id,
        backref=db.backref("seguidores", lazy="dynamic"), lazy="dynamic")

    def set_password(self, password):
        # Guarda un hash (huella irreversible) de la contraseña, con sal aleatoria
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        # Compara la contraseña escrita con el hash guardado
        return check_password_hash(self.password_hash, password)

    @property
    def nombre_publico(self):
        """Nombre que se muestra: el personalizado o, si no tiene, el de usuario."""
        return self.nombre_mostrar or self.nombre

    @property
    def es_admin(self):
        """True si el nombre de usuario está en ADMINS (config.py / .env). Los admins
        llevan una corona junto al nombre y pueden borrar reseñas y respuestas ajenas."""
        return self.nombre.lower() in current_app.config["ADMINS"]

    # ---- Seguir a otros usuarios ----
    def sigue_a(self, otro):
        return self.siguiendo.filter(seguidores.c.seguido_id == otro.id).count() > 0

    def seguir(self, otro):
        if otro.id != self.id and not self.sigue_a(otro):  # nadie se sigue a sí mismo
            self.siguiendo.append(otro)

    def dejar_de_seguir(self, otro):
        if self.sigue_a(otro):
            self.siguiendo.remove(otro)

    # ---- Amigos: dos usuarios que se siguen mutuamente ----
    def _ids_amigos(self):
        """Consulta con los ids de mis amigos: gente que yo sigo Y que me sigue a mí."""
        me_siguen = db.select(seguidores.c.seguidor_id).where(seguidores.c.seguido_id == self.id)
        return (db.select(seguidores.c.seguido_id)
                .where(seguidores.c.seguidor_id == self.id, seguidores.c.seguido_id.in_(me_siguen)))

    @property
    def amigos(self):
        """Consulta de Usuario con mis amigos (se puede contar, ordenar o filtrar)."""
        return Usuario.query.filter(Usuario.id.in_(self._ids_amigos()))

    def es_amigo_de(self, otro):
        return self.sigue_a(otro) and otro.sigue_a(self)

    @property
    def iniciales(self):
        """Letras para el avatar cuando no hay foto, ej. 'Ana Rojas' -> 'AR'."""
        partes = self.nombre_publico.split()
        return "".join(p[0] for p in partes[:2]).upper() or "?"


@login_manager.user_loader
def cargar_usuario(user_id):
    """Flask-Login llama a esto en cada petición para saber qué usuario tiene la sesión."""
    return db.session.get(Usuario, int(user_id))


# -----------------------------------------------------------------------------
# Tabla obras: libros, cómics, mangas y películas en una sola tabla.
# Funciona como caché: solo se guarda lo que alguien abrió, no todo el catálogo.
# -----------------------------------------------------------------------------
class Obra(db.Model):
    __tablename__ = "obras"
    # Una obra se identifica por de dónde vino (fuente) y su id allá (id_externo).
    # Esta restricción impide guardar la misma obra dos veces.
    __table_args__ = (db.UniqueConstraint("fuente", "id_externo", name="uq_obra_fuente"),)

    id = db.Column(db.Integer, primary_key=True)
    tipo = db.Column(db.Enum(*TIPOS, name="tipo_obra"), nullable=False, index=True)
    fuente = db.Column(db.String(20), nullable=False)      # google, openlibrary, jikan, kitsu, tmdb
    id_externo = db.Column(db.String(64), nullable=False)  # id de la obra en esa fuente
    titulo = db.Column(db.String(500), nullable=False)
    autores = db.Column(db.String(500))                    # en películas: el director
    paginas = db.Column(db.Integer)                        # en películas: duración en minutos
    anio = db.Column(db.String(10))
    sinopsis = db.Column(db.Text)
    portada_url = db.Column(db.String(1000))
    fondo_url = db.Column(db.String(1000))                 # imagen panorámica para el banner ("" = la fuente no tiene)
    isbn = db.Column(db.String(20))
    trailer_youtube = db.Column(db.String(32))             # id del video de YouTube
    donde_ver_url = db.Column(db.String(1000))             # compra en Google Play / dónde ver la película
    info_extra = db.Column(db.String(200))                 # ej. "12 tomos · 98 capítulos" o los géneros
    creditos = db.Column(db.Text)                          # JSON: autores / director / reparto con su id
    actualizado_en = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)

    # obra.resenas devuelve sus reseñas, las más nuevas primero
    resenas = db.relationship("Resena", back_populates="obra", cascade="all, delete-orphan",
                              order_by="Resena.creado_en.desc()")

    # Columnas que se llenan con los datos que trae la API
    CAMPOS = ("tipo", "fuente", "id_externo", "titulo", "autores", "paginas", "anio",
              "sinopsis", "portada_url", "fondo_url", "isbn", "trailer_youtube", "donde_ver_url", "info_extra", "creditos")

    @property
    def lista_creditos(self):
        """Los créditos como lista de diccionarios (vacía si no hay)."""
        try:
            return json.loads(self.creditos) if self.creditos else []
        except ValueError:
            return []

    def personas(self, *roles):
        """Personas de la obra con esos roles, ej. obra.personas("director")."""
        return [c for c in self.lista_creditos if c.get("rol") in roles]

    def actualizar_desde(self, datos):
        """Copia a esta obra los valores de un diccionario que vino de la API."""
        for campo in self.CAMPOS:
            if campo in datos:
                setattr(self, campo, datos[campo])
        self.actualizado_en = datetime.utcnow()

    def estadisticas(self):
        """Devuelve (promedio de estrellas, cantidad de reseñas) calculados en MySQL."""
        promedio, total = db.session.query(func.avg(Resena.puntuacion), func.count(Resena.id)) \
            .filter(Resena.obra_id == self.id).one()
        return (round(float(promedio), 1) if promedio else None), total


# -----------------------------------------------------------------------------
# Tabla resenas: una puntuación (y texto opcional) por usuario y obra
# -----------------------------------------------------------------------------
class Resena(db.Model):
    __tablename__ = "resenas"
    # Un usuario solo puede tener una reseña por obra (si vuelve a reseñar, se actualiza)
    __table_args__ = (db.UniqueConstraint("usuario_id", "obra_id", name="uq_resena"),)

    id = db.Column(db.Integer, primary_key=True)
    usuario_id = db.Column(db.Integer, db.ForeignKey("usuarios.id", ondelete="CASCADE"), nullable=False)
    obra_id = db.Column(db.Integer, db.ForeignKey("obras.id", ondelete="CASCADE"), nullable=False)
    puntuacion = db.Column(db.Numeric(2, 1), nullable=False)  # de 0.5 a 5.0, en medias estrellas
    texto = db.Column(db.Text)                                  # la reseña escrita es opcional
    creado_en = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    actualizado_en = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)

    usuario = db.relationship("Usuario", back_populates="resenas")
    obra = db.relationship("Obra", back_populates="resenas")
    # Si se borra la reseña, se borran sus votos y respuestas
    votos = db.relationship("VotoResena", back_populates="resena", cascade="all, delete-orphan")
    respuestas = db.relationship("RespuestaResena", back_populates="resena", cascade="all, delete-orphan",
                                 order_by="RespuestaResena.creado_en")

    @property
    def likes(self):
        return sum(1 for v in self.votos if v.valor == 1)

    @property
    def dislikes(self):
        return sum(1 for v in self.votos if v.valor == -1)

    def voto_de(self, usuario):
        """1 si el usuario le dio like, -1 si dislike, 0 si no ha votado."""
        if not getattr(usuario, "is_authenticated", False):
            return 0
        return next((v.valor for v in self.votos if v.usuario_id == usuario.id), 0)


# -----------------------------------------------------------------------------
# Tabla votos_resena: like (+1) o dislike (-1) de un usuario a una reseña.
# Un usuario solo tiene un voto por reseña; si cambia de opinión, se actualiza.
# -----------------------------------------------------------------------------
class VotoResena(db.Model):
    __tablename__ = "votos_resena"
    __table_args__ = (db.UniqueConstraint("usuario_id", "resena_id", name="uq_voto"),)

    id = db.Column(db.Integer, primary_key=True)
    usuario_id = db.Column(db.Integer, db.ForeignKey("usuarios.id", ondelete="CASCADE"), nullable=False)
    resena_id = db.Column(db.Integer, db.ForeignKey("resenas.id", ondelete="CASCADE"), nullable=False)
    valor = db.Column(db.SmallInteger, nullable=False)  # 1 = like, -1 = dislike

    resena = db.relationship("Resena", back_populates="votos")


# -----------------------------------------------------------------------------
# Tabla respuestas_resena: comentarios que otros usuarios dejan en una reseña
# -----------------------------------------------------------------------------
class RespuestaResena(db.Model):
    __tablename__ = "respuestas_resena"

    id = db.Column(db.Integer, primary_key=True)
    resena_id = db.Column(db.Integer, db.ForeignKey("resenas.id", ondelete="CASCADE"), nullable=False, index=True)
    usuario_id = db.Column(db.Integer, db.ForeignKey("usuarios.id", ondelete="CASCADE"), nullable=False)
    texto = db.Column(db.String(1000), nullable=False)
    creado_en = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)

    resena = db.relationship("Resena", back_populates="respuestas")
    usuario = db.relationship("Usuario")


# -----------------------------------------------------------------------------
# Tabla listas: en qué lista tiene cada usuario cada obra (por leer, leyendo, completado)
# -----------------------------------------------------------------------------
class EntradaLista(db.Model):
    __tablename__ = "listas"
    # Una obra solo puede estar en una lista a la vez por usuario
    __table_args__ = (db.UniqueConstraint("usuario_id", "obra_id", name="uq_lista"),)

    id = db.Column(db.Integer, primary_key=True)
    usuario_id = db.Column(db.Integer, db.ForeignKey("usuarios.id", ondelete="CASCADE"), nullable=False)
    obra_id = db.Column(db.Integer, db.ForeignKey("obras.id", ondelete="CASCADE"), nullable=False)
    estado = db.Column(db.Enum(*ESTADOS, name="estado_lista"), nullable=False)
    agregado_en = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)

    usuario = db.relationship("Usuario", back_populates="entradas")
    obra = db.relationship("Obra")
