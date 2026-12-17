CREATE DATABASE IF NOT EXISTS viajes_aventura
  CHARACTER SET utf8mb4
  COLLATE utf8mb4_unicode_ci;

USE viajes_aventura;
CREATE TABLE IF NOT EXISTS usuarios (
    id_usuario INT AUTO_INCREMENT PRIMARY KEY,
    nombre VARCHAR(120) NOT NULL,
    correo VARCHAR(180) NOT NULL UNIQUE,
    password_hash VARCHAR(255) NOT NULL,
    rol ENUM('CLIENTE', 'ADMIN') NOT NULL DEFAULT 'CLIENTE',
    activo TINYINT(1) NOT NULL DEFAULT 1,
    fecha_registro DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS destinos (
    id_destino INT AUTO_INCREMENT PRIMARY KEY,
    nombre VARCHAR(120) NOT NULL UNIQUE,
    descripcion TEXT NOT NULL,
    ubicacion VARCHAR(160) NOT NULL,
    costo_base DECIMAL(12, 2) NOT NULL CHECK (costo_base >= 0),
    activo TINYINT(1) NOT NULL DEFAULT 1
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS paquetes (
    id_paquete INT AUTO_INCREMENT PRIMARY KEY,
    nombre VARCHAR(140) NOT NULL UNIQUE,
    descripcion TEXT NOT NULL,
    fecha_inicio DATE NOT NULL,
    fecha_fin DATE NOT NULL,
    cupo_maximo INT NOT NULL CHECK (cupo_maximo > 0),
    cupo_disponible INT NOT NULL CHECK (cupo_disponible >= 0),
    estado TINYINT(1) NOT NULL DEFAULT 1,
    CONSTRAINT chk_fechas_paquete CHECK (fecha_inicio <= fecha_fin),
    CONSTRAINT chk_cupo_paquete CHECK (cupo_disponible <= cupo_maximo)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS paquete_destino (
    id_paquete INT NOT NULL,
    id_destino INT NOT NULL,
    PRIMARY KEY (id_paquete, id_destino),
    CONSTRAINT fk_pd_paquete FOREIGN KEY (id_paquete)
        REFERENCES paquetes(id_paquete) ON DELETE RESTRICT,
    CONSTRAINT fk_pd_destino FOREIGN KEY (id_destino)
        REFERENCES destinos(id_destino) ON DELETE RESTRICT
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS reservas (
    id_reserva INT AUTO_INCREMENT PRIMARY KEY,
    id_paquete INT NOT NULL,
    id_usuario INT NOT NULL,
    fecha_reserva DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    cantidad_personas INT NOT NULL CHECK (cantidad_personas > 0),
    precio_unitario DECIMAL(12, 2) NOT NULL CHECK (precio_unitario >= 0),
    costo_total DECIMAL(12, 2) NOT NULL CHECK (costo_total >= 0),
    estado ENUM('PENDIENTE', 'CONFIRMADA', 'CANCELADA') NOT NULL DEFAULT 'PENDIENTE',
    CONSTRAINT fk_reserva_paquete FOREIGN KEY (id_paquete)
        REFERENCES paquetes(id_paquete) ON DELETE RESTRICT,
    CONSTRAINT fk_reserva_usuario FOREIGN KEY (id_usuario)
        REFERENCES usuarios(id_usuario) ON DELETE RESTRICT
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS auditoria (
    id_evento INT AUTO_INCREMENT PRIMARY KEY,
    fecha_hora DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    id_usuario INT NULL,
    accion VARCHAR(80) NOT NULL,
    detalle TEXT NOT NULL,
    CONSTRAINT fk_auditoria_usuario FOREIGN KEY (id_usuario)
        REFERENCES usuarios(id_usuario) ON DELETE SET NULL
) ENGINE=InnoDB;