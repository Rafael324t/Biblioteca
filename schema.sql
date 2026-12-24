-- Ejecuta este script en MySQL Workbench 8.0 (o deja que la app cree las tablas sola).
CREATE DATABASE IF NOT EXISTS biblioteca CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
USE biblioteca;

CREATE TABLE IF NOT EXISTS usuarios (
    id            INT AUTO_INCREMENT PRIMARY KEY,
    email         VARCHAR(255) NOT NULL UNIQUE,
    nombre        VARCHAR(50)  NOT NULL UNIQUE,
    password_hash VARCHAR(255) NOT NULL,
    creado_en     DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
    -- Personalización del perfil
    nombre_mostrar VARCHAR(80),                 -- nombre que se muestra, ej. "Ana Rojas"
    bio            VARCHAR(300),                -- descripción corta
    foto           VARCHAR(100),                -- archivo en app/static/uploads/
    banner         VARCHAR(100)                 -- archivo en app/static/uploads/
);

-- Si ya tenías la tabla usuarios creada, la app agrega estas columnas sola al arrancar.
-- Si prefieres hacerlo a mano en Workbench:
--   ALTER TABLE usuarios ADD COLUMN nombre_mostrar VARCHAR(80), ADD COLUMN bio VARCHAR(300),
--                        ADD COLUMN foto VARCHAR(100), ADD COLUMN banner VARCHAR(100);
--   ALTER TABLE obras ADD COLUMN creditos TEXT;

-- Solo se guardan las obras que alguien abrió, puntuó o agregó a una lista.
-- El catálogo completo vive en las APIs (Google Books, Jikan, TMDB).
CREATE TABLE IF NOT EXISTS obras (
    id              INT AUTO_INCREMENT PRIMARY KEY,
    tipo            ENUM('libro','comic','manga','pelicula') NOT NULL,
    fuente          VARCHAR(20)  NOT NULL,          -- google, openlibrary, jikan, kitsu, tmdb
    id_externo      VARCHAR(64)  NOT NULL,          -- id en esa fuente
    titulo          VARCHAR(500) NOT NULL,
    autores         VARCHAR(500),
    paginas         INT,                            -- páginas, o minutos si es película
    anio            VARCHAR(10),
    sinopsis        TEXT,
    portada_url     VARCHAR(1000),
    isbn            VARCHAR(20),
    trailer_youtube VARCHAR(32),
    donde_ver_url   VARCHAR(1000),                  -- compra en Google Play o dónde ver (películas)
    info_extra      VARCHAR(200),                   -- tomos/capítulos de manga, géneros, etc.
    creditos        TEXT,                           -- JSON: autores, director y reparto con su id
    actualizado_en  DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE KEY uq_obra_fuente (fuente, id_externo),
    KEY ix_obras_tipo (tipo)
);

CREATE TABLE IF NOT EXISTS resenas (
    id             INT AUTO_INCREMENT PRIMARY KEY,
    usuario_id     INT NOT NULL,
    obra_id        INT NOT NULL,
    puntuacion     DECIMAL(2,1) NOT NULL,           -- 0.5 a 5.0 (medias estrellas)
    texto          TEXT,
    creado_en      DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    actualizado_en DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    UNIQUE KEY uq_resena (usuario_id, obra_id),
    CONSTRAINT fk_resena_usuario FOREIGN KEY (usuario_id) REFERENCES usuarios(id) ON DELETE CASCADE,
    CONSTRAINT fk_resena_obra    FOREIGN KEY (obra_id)    REFERENCES obras(id)    ON DELETE CASCADE,
    CONSTRAINT ck_puntuacion CHECK (puntuacion BETWEEN 0.5 AND 5.0)
);

CREATE TABLE IF NOT EXISTS listas (
    id          INT AUTO_INCREMENT PRIMARY KEY,
    usuario_id  INT NOT NULL,
    obra_id     INT NOT NULL,
    estado      ENUM('por_leer','leyendo','completado') NOT NULL,
    agregado_en DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE KEY uq_lista (usuario_id, obra_id),
    CONSTRAINT fk_lista_usuario FOREIGN KEY (usuario_id) REFERENCES usuarios(id) ON DELETE CASCADE,
    CONSTRAINT fk_lista_obra    FOREIGN KEY (obra_id)    REFERENCES obras(id)    ON DELETE CASCADE
);
