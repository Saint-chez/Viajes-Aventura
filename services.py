from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any, Optional

from mysql.connector import IntegrityError
from mysql.connector.connection import MySQLConnection

from db import transaction
from models import Destino, EstadoReserva, Paquete, Reserva, Rol, Usuario
from security import (
    hash_password,
    validate_date_range,
    validate_email,
    validate_non_empty_text,
    validate_non_negative_decimal,
    validate_positive_int,
    verify_password,
)


class SecurityError(PermissionError):
    """Error de autorización o acceso denegado."""


class BusinessRuleError(ValueError):
    """Error por incumplimiento de reglas de negocio (cupos, estados, etc.)."""


class TravelService:
    # ------------------------------------------------------------------
    # Helpers internos de auditoría y autorización
    # ------------------------------------------------------------------
    def _log_audit(
        self,
        conn: MySQLConnection,
        id_usuario: Optional[int],
        accion: str,
        detalle: str,
    ) -> None:
        cursor = conn.cursor()
        try:
            cursor.execute(
                """
                INSERT INTO auditoria (id_usuario, accion, detalle)
                VALUES (%s, %s, %s)
                """,
                (id_usuario, accion[:80], detalle),
            )
        finally:
            cursor.close()

    def _require_active_user(self, conn: MySQLConnection, id_usuario: int) -> Usuario:
        cursor = conn.cursor(dictionary=True)
        try:
            cursor.execute(
                """
                SELECT id_usuario, nombre, correo, password_hash, rol, activo, fecha_registro
                FROM usuarios
                WHERE id_usuario = %s
                """,
                (id_usuario,),
            )
            row = cursor.fetchone()
            if not row or not bool(row["activo"]):
                raise SecurityError("Usuario no válido o inactivo.")
            return Usuario(
                id_usuario=row["id_usuario"],
                nombre=row["nombre"],
                correo=row["correo"],
                password_hash=row["password_hash"],
                rol=Rol(row["rol"]),
                activo=bool(row["activo"]),
                fecha_registro=row["fecha_registro"],
            )
        finally:
            cursor.close()

    def _require_admin(self, conn: MySQLConnection, actor_id: Optional[int]) -> Usuario:
        if actor_id is None:
            raise SecurityError("Se requiere autenticación de administrador.")
        user = self._require_active_user(conn, actor_id)
        if user.rol != Rol.ADMIN:
            self._log_audit(
                conn,
                actor_id,
                "ACCESO_DENEGADO",
                f"Intento de operación ADMIN por usuario rol={user.rol.value}",
            )
            raise SecurityError("Acceso denegado: se requiere rol ADMIN.")
        return user

    # ------------------------------------------------------------------
    # Usuarios y Autenticación
    # ------------------------------------------------------------------

    def existe_admin(self) -> bool:
        with transaction() as conn:
            cursor = conn.cursor()
            try:
                cursor.execute("SELECT 1 FROM usuarios WHERE rol = 'ADMIN' LIMIT 1")
                return cursor.fetchone() is not None
            finally:
                cursor.close()

    def registrar_usuario(
        self,
        nombre: str,
        correo: str,
        password_plana: str,
        rol: Rol = Rol.CLIENTE,
        actor_id: Optional[int] = None,
    ) -> Usuario:
        clean_nombre = validate_non_empty_text(nombre, "Nombre", min_len=2, max_len=120)
        clean_correo = validate_email(correo)
        pwd_hash = hash_password(password_plana)

        with transaction() as conn:
            if rol == Rol.ADMIN:
                # Permitir crear el primer ADMIN si aún no existe ninguno en el sistema
                cursor_check = conn.cursor()
                try:
                    cursor_check.execute("SELECT COUNT(*) FROM usuarios WHERE rol = 'ADMIN'")
                    admin_count = cursor_check.fetchone()[0]
                finally:
                    cursor_check.close()
                if admin_count > 0:
                    self._require_admin(conn, actor_id)

            cursor = conn.cursor()
            try:
                cursor.execute(
                    """
                    INSERT INTO usuarios (nombre, correo, password_hash, rol, activo)
                    VALUES (%s, %s, %s, %s, 1)
                    """,
                    (clean_nombre, clean_correo, pwd_hash, rol.value),
                )
                new_id = cursor.lastrowid
            except IntegrityError as exc:
                raise BusinessRuleError("El correo ya se encuentra registrado.") from exc
            finally:
                cursor.close()

            self._log_audit(
                conn,
                actor_id or new_id,
                "USUARIO_REGISTRADO",
                f"Usuario id={new_id} correo={clean_correo} rol={rol.value}",
            )
            return self._require_active_user(conn, new_id)

    def iniciar_sesion(self, correo: str, password_plana: str) -> Usuario:
        clean_correo = validate_email(correo)
        with transaction() as conn:
            cursor = conn.cursor(dictionary=True)
            try:
                cursor.execute(
                    """
                    SELECT id_usuario, nombre, correo, password_hash, rol, activo, fecha_registro
                    FROM usuarios
                    WHERE correo = %s
                    """,
                    (clean_correo,),
                )
                row = cursor.fetchone()
            finally:
                cursor.close()

            if not row or not verify_password(password_plana, row["password_hash"]):
                self._log_audit(
                    conn,
                    row["id_usuario"] if row else None,
                    "LOGIN_FALLIDO",
                    f"Intento fallido para correo={clean_correo}",
                )
                raise SecurityError("Credenciales inválidas.")

            if not bool(row["activo"]):
                self._log_audit(
                    conn,
                    row["id_usuario"],
                    "LOGIN_BLOQUEADO",
                    f"Usuario inactivo intentó iniciar sesión id={row['id_usuario']}",
                )
                raise SecurityError("La cuenta se encuentra desactivada.")

            self._log_audit(
                conn,
                row["id_usuario"],
                "LOGIN_EXITOSO",
                f"Inicio de sesión correcto correo={clean_correo}",
            )
            return Usuario(
                id_usuario=row["id_usuario"],
                nombre=row["nombre"],
                correo=row["correo"],
                password_hash=row["password_hash"],
                rol=Rol(row["rol"]),
                activo=bool(row["activo"]),
                fecha_registro=row["fecha_registro"],
            )

    # ------------------------------------------------------------------
    # Gestión de Destinos (CRUD)
    # ------------------------------------------------------------------
    def crear_destino(self, destino: Destino, actor_id: Optional[int] = None) -> Destino:
        nombre = validate_non_empty_text(destino.nombre, "Nombre del destino", 2, 120)
        descripcion = validate_non_empty_text(destino.descripcion, "Descripción", 5, 2000)
        ubicacion = validate_non_empty_text(destino.ubicacion, "Ubicación", 2, 160)
        costo_base = validate_non_negative_decimal(destino.costo_base, "Costo base")

        with transaction() as conn:
            self._require_admin(conn, actor_id)
            cursor = conn.cursor()
            try:
                cursor.execute(
                    """
                    INSERT INTO destinos (nombre, descripcion, ubicacion, costo_base, activo)
                    VALUES (%s, %s, %s, %s, 1)
                    """,
                    (nombre, descripcion, ubicacion, costo_base),
                )
                new_id = cursor.lastrowid
            except IntegrityError as exc:
                raise BusinessRuleError("Ya existe un destino con ese nombre.") from exc
            finally:
                cursor.close()

            self._log_audit(conn, actor_id, "DESTINO_CREADO", f"Destino id={new_id} ({nombre})")
            return Destino(new_id, nombre, descripcion, ubicacion, costo_base, True)

    def listar_destinos(self, solo_activos: bool = True) -> list[Destino]:
        with transaction() as conn:
            cursor = conn.cursor(dictionary=True)
            try:
                if solo_activos:
                    cursor.execute(
                        "SELECT * FROM destinos WHERE activo = 1 ORDER BY id_destino ASC"
                    )
                else:
                    cursor.execute("SELECT * FROM destinos ORDER BY id_destino ASC")
                rows = cursor.fetchall()
            finally:
                cursor.close()

            return [
                Destino(
                    id_destino=r["id_destino"],
                    nombre=r["nombre"],
                    descripcion=r["descripcion"],
                    ubicacion=r["ubicacion"],
                    costo_base=Decimal(str(r["costo_base"])),
                    activo=bool(r["activo"]),
                )
                for r in rows
            ]

    def obtener_destino_por_id(self, id_destino: int) -> Optional[Destino]:
        validate_positive_int(id_destino, "ID de destino")
        with transaction() as conn:
            cursor = conn.cursor(dictionary=True)
            try:
                cursor.execute("SELECT * FROM destinos WHERE id_destino = %s", (id_destino,))
                r = cursor.fetchone()
            finally:
                cursor.close()
            if not r:
                return None
            return Destino(
                id_destino=r["id_destino"],
                nombre=r["nombre"],
                descripcion=r["descripcion"],
                ubicacion=r["ubicacion"],
                costo_base=Decimal(str(r["costo_base"])),
                activo=bool(r["activo"]),
            )

    def modificar_destino(
        self,
        id_destino: Optional[int],
        nombre: str,
        descripcion: str,
        ubicacion: str,
        costo_base: Decimal,
        actor_id: Optional[int] = None,
    ) -> Destino:
        if id_destino is None:
            raise BusinessRuleError("ID de destino requerido.")
        validate_positive_int(id_destino, "ID de destino")
        clean_nombre = validate_non_empty_text(nombre, "Nombre del destino", 2, 120)
        clean_desc = validate_non_empty_text(descripcion, "Descripción", 5, 2000)
        clean_ubic = validate_non_empty_text(ubicacion, "Ubicación", 2, 160)
        clean_costo = validate_non_negative_decimal(costo_base, "Costo base")

        with transaction() as conn:
            self._require_admin(conn, actor_id)
            cursor = conn.cursor()
            try:
                cursor.execute(
                    """
                    UPDATE destinos
                    SET nombre = %s, descripcion = %s, ubicacion = %s, costo_base = %s
                    WHERE id_destino = %s
                    """,
                    (clean_nombre, clean_desc, clean_ubic, clean_costo, id_destino),
                )
                if cursor.rowcount == 0:
                    raise BusinessRuleError("Destino no encontrado.")
            except IntegrityError as exc:
                raise BusinessRuleError("Ya existe otro destino con ese nombre.") from exc
            finally:
                cursor.close()

            self._log_audit(
                conn, actor_id, "DESTINO_MODIFICADO", f"Destino id={id_destino} ({clean_nombre})"
            )

        updated = self.obtener_destino_por_id(id_destino)
        assert updated is not None
        return updated

    def desactivar_destino(
        self, id_destino: Optional[int], actor_id: Optional[int] = None
    ) -> Destino:
        if id_destino is None:
            raise BusinessRuleError("ID de destino requerido.")
        validate_positive_int(id_destino, "ID de destino")

        with transaction() as conn:
            self._require_admin(conn, actor_id)
            cursor = conn.cursor()
            try:
                cursor.execute(
                    "UPDATE destinos SET activo = 0 WHERE id_destino = %s",
                    (id_destino,),
                )
                if cursor.rowcount == 0:
                    raise BusinessRuleError("Destino no encontrado.")
            finally:
                cursor.close()

            self._log_audit(conn, actor_id, "DESTINO_DESACTIVADO", f"Destino id={id_destino}")

        updated = self.obtener_destino_por_id(id_destino)
        assert updated is not None
        return updated

    # ------------------------------------------------------------------
    # Gestión de Paquetes Turísticos y Calculadora
    # ------------------------------------------------------------------
    def _validate_and_load_destinos(
        self, conn: MySQLConnection, ids_destinos: list[int]
    ) -> list[Destino]:
        unique_ids = list(dict.fromkeys(ids_destinos))
        if not unique_ids:
            raise BusinessRuleError("Un paquete debe incluir al menos un destino (1..*).")
        for did in unique_ids:
            validate_positive_int(did, "ID de destino")

        placeholders = ", ".join(["%s"] * len(unique_ids))
        cursor = conn.cursor(dictionary=True)
        try:
            cursor.execute(
                f"SELECT * FROM destinos WHERE id_destino IN ({placeholders}) AND activo = 1",
                tuple(unique_ids),
            )
            rows = cursor.fetchall()
        finally:
            cursor.close()

        if len(rows) != len(unique_ids):
            raise BusinessRuleError("Uno o más destinos no existen o están desactivados.")

        return [
            Destino(
                id_destino=r["id_destino"],
                nombre=r["nombre"],
                descripcion=r["descripcion"],
                ubicacion=r["ubicacion"],
                costo_base=Decimal(str(r["costo_base"])),
                activo=bool(r["activo"]),
            )
            for r in rows
        ]

    def _cargar_destinos_de_paquete(self, conn: MySQLConnection, id_paquete: int) -> list[Destino]:
        cursor = conn.cursor(dictionary=True)
        try:
            cursor.execute(
                """
                SELECT d.*
                FROM destinos d
                INNER JOIN paquete_destino pd ON pd.id_destino = d.id_destino
                WHERE pd.id_paquete = %s
                ORDER BY d.id_destino ASC
                """,
                (id_paquete,),
            )
            rows = cursor.fetchall()
        finally:
            cursor.close()

        return [
            Destino(
                id_destino=r["id_destino"],
                nombre=r["nombre"],
                descripcion=r["descripcion"],
                ubicacion=r["ubicacion"],
                costo_base=Decimal(str(r["costo_base"])),
                activo=bool(r["activo"]),
            )
            for r in rows
        ]

    def crear_paquete(
        self,
        paquete: Paquete,
        ids_destinos: list[int],
        actor_id: Optional[int] = None,
    ) -> Paquete:
        nombre = validate_non_empty_text(paquete.nombre, "Nombre del paquete", 2, 140)
        descripcion = validate_non_empty_text(paquete.descripcion, "Descripción", 5, 2000)
        f_inicio, f_fin = validate_date_range(paquete.fecha_inicio, paquete.fecha_fin)
        cupo_max = validate_positive_int(paquete.cupo_maximo, "Cupo máximo")

        with transaction() as conn:
            self._require_admin(conn, actor_id)
            destinos = self._validate_and_load_destinos(conn, ids_destinos)

            cursor = conn.cursor()
            try:
                cursor.execute(
                    """
                    INSERT INTO paquetes
                        (nombre, descripcion, fecha_inicio, fecha_fin, cupo_maximo, cupo_disponible, estado)
                    VALUES (%s, %s, %s, %s, %s, %s, 1)
                    """,
                    (nombre, descripcion, f_inicio, f_fin, cupo_max, cupo_max),
                )
                id_paquete = cursor.lastrowid
                cursor.executemany(
                    "INSERT INTO paquete_destino (id_paquete, id_destino) VALUES (%s, %s)",
                    [(id_paquete, d.id_destino) for d in destinos],
                )
            except IntegrityError as exc:
                raise BusinessRuleError("Ya existe un paquete con ese nombre.") from exc
            finally:
                cursor.close()

            self._log_audit(
                conn,
                actor_id,
                "PAQUETE_CREADO",
                f"Paquete id={id_paquete} ({nombre}) con {len(destinos)} destinos",
            )
            return Paquete(
                id_paquete=id_paquete,
                nombre=nombre,
                descripcion=descripcion,
                fecha_inicio=f_inicio,
                fecha_fin=f_fin,
                cupo_maximo=cupo_max,
                cupo_disponible=cupo_max,
                estado=True,
                destinos=destinos,
            )

    def listar_paquetes(self, solo_activos: bool = True) -> list[Paquete]:
        with transaction() as conn:
            cursor = conn.cursor(dictionary=True)
            try:
                if solo_activos:
                    cursor.execute(
                        "SELECT * FROM paquetes WHERE estado = 1 ORDER BY fecha_inicio ASC"
                    )
                else:
                    cursor.execute("SELECT * FROM paquetes ORDER BY fecha_inicio ASC")
                rows = cursor.fetchall()
            finally:
                cursor.close()

            paquetes: list[Paquete] = []
            for r in rows:
                destinos = self._cargar_destinos_de_paquete(conn, r["id_paquete"])
                paquetes.append(
                    Paquete(
                        id_paquete=r["id_paquete"],
                        nombre=r["nombre"],
                        descripcion=r["descripcion"],
                        fecha_inicio=r["fecha_inicio"],
                        fecha_fin=r["fecha_fin"],
                        cupo_maximo=r["cupo_maximo"],
                        cupo_disponible=r["cupo_disponible"],
                        estado=bool(r["estado"]),
                        destinos=destinos,
                    )
                )
            return paquetes

    def obtener_paquete_por_id(self, id_paquete: int) -> Optional[Paquete]:
        validate_positive_int(id_paquete, "ID de paquete")
        with transaction() as conn:
            cursor = conn.cursor(dictionary=True)
            try:
                cursor.execute("SELECT * FROM paquetes WHERE id_paquete = %s", (id_paquete,))
                r = cursor.fetchone()
            finally:
                cursor.close()
            if not r:
                return None
            destinos = self._cargar_destinos_de_paquete(conn, r["id_paquete"])
            return Paquete(
                id_paquete=r["id_paquete"],
                nombre=r["nombre"],
                descripcion=r["descripcion"],
                fecha_inicio=r["fecha_inicio"],
                fecha_fin=r["fecha_fin"],
                cupo_maximo=r["cupo_maximo"],
                cupo_disponible=r["cupo_disponible"],
                estado=bool(r["estado"]),
                destinos=destinos,
            )

    def modificar_paquete(
        self,
        id_paquete: Optional[int],
        nombre: str,
        descripcion: str,
        fecha_inicio: date | str,
        fecha_fin: date | str,
        cupo_maximo: int,
        ids_destinos: Optional[list[int]] = None,
        actor_id: Optional[int] = None,
    ) -> Paquete:
        if id_paquete is None:
            raise BusinessRuleError("ID de paquete requerido.")
        validate_positive_int(id_paquete, "ID de paquete")
        clean_nombre = validate_non_empty_text(nombre, "Nombre del paquete", 2, 140)
        clean_desc = validate_non_empty_text(descripcion, "Descripción", 5, 2000)
        f_inicio, f_fin = validate_date_range(fecha_inicio, fecha_fin)
        nuevo_cupo_max = validate_positive_int(cupo_maximo, "Cupo máximo")

        with transaction() as conn:
            self._require_admin(conn, actor_id)
            cursor = conn.cursor(dictionary=True)
            try:
                cursor.execute(
                    "SELECT cupo_maximo, cupo_disponible FROM paquetes WHERE id_paquete = %s FOR UPDATE",
                    (id_paquete,),
                )
                row = cursor.fetchone()
                if not row:
                    raise BusinessRuleError("Paquete no encontrado.")

                reservados = row["cupo_maximo"] - row["cupo_disponible"]
                if nuevo_cupo_max < reservados:
                    raise BusinessRuleError(
                        f"El cupo máximo no puede ser menor que los cupos ya reservados ({reservados})."
                    )
                nuevo_disponible = nuevo_cupo_max - reservados

                cursor.execute(
                    """
                    UPDATE paquetes
                    SET nombre = %s, descripcion = %s, fecha_inicio = %s, fecha_fin = %s,
                        cupo_maximo = %s, cupo_disponible = %s
                    WHERE id_paquete = %s
                    """,
                    (
                        clean_nombre,
                        clean_desc,
                        f_inicio,
                        f_fin,
                        nuevo_cupo_max,
                        nuevo_disponible,
                        id_paquete,
                    ),
                )

                if ids_destinos is not None:
                    destinos = self._validate_and_load_destinos(conn, ids_destinos)
                    cursor.execute(
                        "DELETE FROM paquete_destino WHERE id_paquete = %s",
                        (id_paquete,),
                    )
                    cursor.executemany(
                        "INSERT INTO paquete_destino (id_paquete, id_destino) VALUES (%s, %s)",
                        [(id_paquete, d.id_destino) for d in destinos],
                    )
            except IntegrityError as exc:
                raise BusinessRuleError("Ya existe otro paquete con ese nombre.") from exc
            finally:
                cursor.close()

            self._log_audit(conn, actor_id, "PAQUETE_MODIFICADO", f"Paquete id={id_paquete}")

        updated = self.obtener_paquete_por_id(id_paquete)
        assert updated is not None
        return updated

    def desactivar_paquete(
        self, id_paquete: Optional[int], actor_id: Optional[int] = None
    ) -> Paquete:
        if id_paquete is None:
            raise BusinessRuleError("ID de paquete requerido.")
        validate_positive_int(id_paquete, "ID de paquete")

        with transaction() as conn:
            self._require_admin(conn, actor_id)
            cursor = conn.cursor()
            try:
                cursor.execute(
                    "UPDATE paquetes SET estado = 0 WHERE id_paquete = %s",
                    (id_paquete,),
                )
                if cursor.rowcount == 0:
                    raise BusinessRuleError("Paquete no encontrado.")
            finally:
                cursor.close()

            self._log_audit(conn, actor_id, "PAQUETE_DESACTIVADO", f"Paquete id={id_paquete}")

        updated = self.obtener_paquete_por_id(id_paquete)
        assert updated is not None
        return updated

    def calcular_costo_paquete(self, id_paquete: int) -> Decimal:
        """Calculadora: suma costoBase de destinos activos asociados al paquete."""
        validate_positive_int(id_paquete, "ID de paquete")
        with transaction() as conn:
            cursor = conn.cursor()
            try:
                cursor.execute(
                    """
                    SELECT COALESCE(SUM(d.costo_base), 0)
                    FROM destinos d
                    INNER JOIN paquete_destino pd ON pd.id_destino = d.id_destino
                    WHERE pd.id_paquete = %s AND d.activo = 1
                    """,
                    (id_paquete,),
                )
                total = cursor.fetchone()[0]
            finally:
                cursor.close()
        return Decimal(str(total)).quantize(Decimal("0.01"))

    def calcular_cotizacion_destinos(
        self,
        ids_destinos: list[int],
        cantidad_personas: int,
        dias: int = 1,
    ) -> dict[str, Any]:
        personas = validate_positive_int(cantidad_personas, "Cantidad de personas")
        cant_dias = validate_positive_int(dias, "Cantidad de días/noches")
        destinos = self._obtener_destinos_activos_por_ids(ids_destinos)

        subtotal_servicios = sum(
            (d.costo_base for d in destinos),
            Decimal("0.00"),
        ).quantize(Decimal("0.01"))

        precio_unitario = (subtotal_servicios * Decimal(cant_dias)).quantize(Decimal("0.01"))
        costo_total = (precio_unitario * Decimal(personas)).quantize(Decimal("0.01"))

        return {
            "destinos": destinos,
            "subtotal_servicios": subtotal_servicios,
            "dias": cant_dias,
            "precio_unitario": precio_unitario,
            "cantidad_personas": personas,
            "costo_total": costo_total,
        }

    def consultar_disponibilidad_paquete(self, id_paquete: int) -> int:
        validate_positive_int(id_paquete, "ID de paquete")
        with transaction() as conn:
            cursor = conn.cursor(dictionary=True)
            try:
                cursor.execute(
                    "SELECT cupo_disponible, estado FROM paquetes WHERE id_paquete = %s",
                    (id_paquete,),
                )
                row = cursor.fetchone()
            finally:
                cursor.close()
            if not row:
                raise BusinessRuleError("Paquete no encontrado.")
            return int(row["cupo_disponible"]) if bool(row["estado"]) else 0

    # ------------------------------------------------------------------
    # Gestión de Reservas (Descuento en PENDIENTE y reintegro en CANCELADA)
    # ------------------------------------------------------------------
    def crear_reserva(
        self,
        id_paquete: int,
        id_usuario: int,
        cantidad_personas: int,
    ) -> Reserva:
        validate_positive_int(id_paquete, "ID de paquete")
        validate_positive_int(id_usuario, "ID de usuario")
        personas = validate_positive_int(cantidad_personas, "Cantidad de personas")

        with transaction() as conn:
            self._require_active_user(conn, id_usuario)

            cursor = conn.cursor(dictionary=True)
            try:
                # Bloqueo pesimista sobre el paquete para evitar sobreventa concurrente
                cursor.execute(
                    """
                    SELECT id_paquete, nombre, cupo_disponible, estado
                    FROM paquetes
                    WHERE id_paquete = %s
                    FOR UPDATE
                    """,
                    (id_paquete,),
                )
                pkg = cursor.fetchone()
                if not pkg or not bool(pkg["estado"]):
                    raise BusinessRuleError("El paquete no existe o no está disponible.")

                if pkg["cupo_disponible"] < personas:
                    raise BusinessRuleError(
                        f"Cupo insuficiente. Disponible: {pkg['cupo_disponible']}, solicitado: {personas}."
                    )

                cursor.execute(
                    """
                    SELECT COALESCE(SUM(d.costo_base), 0) AS precio_unitario
                    FROM destinos d
                    INNER JOIN paquete_destino pd ON pd.id_destino = d.id_destino
                    WHERE pd.id_paquete = %s AND d.activo = 1
                    """,
                    (id_paquete,),
                )
                precio_unitario = Decimal(str(cursor.fetchone()["precio_unitario"])).quantize(
                    Decimal("0.01")
                )
                if precio_unitario <= Decimal("0.00"):
                    raise BusinessRuleError(
                        "El paquete no tiene destinos activos válidos para calcular precio."
                    )

                costo_total = (precio_unitario * Decimal(personas)).quantize(Decimal("0.01"))

                # Descuento inmediato del cupo al quedar en estado PENDIENTE
                cursor.execute(
                    """
                    UPDATE paquetes
                    SET cupo_disponible = cupo_disponible - %s
                    WHERE id_paquete = %s
                    """,
                    (personas, id_paquete),
                )

                cursor.execute(
                    """
                    INSERT INTO reservas
                        (id_paquete, id_usuario, cantidad_personas, precio_unitario, costo_total, estado)
                    VALUES (%s, %s, %s, %s, %s, 'PENDIENTE')
                    """,
                    (id_paquete, id_usuario, personas, precio_unitario, costo_total),
                )
                id_reserva = cursor.lastrowid

                cursor.execute("SELECT * FROM reservas WHERE id_reserva = %s", (id_reserva,))
                res_row = cursor.fetchone()
            finally:
                cursor.close()

            self._log_audit(
                conn,
                id_usuario,
                "RESERVA_CREADA",
                f"Reserva id={id_reserva} paquete={id_paquete} personas={personas} total={costo_total} (PENDIENTE)",
            )
            return Reserva(
                id_reserva=res_row["id_reserva"],
                id_paquete=res_row["id_paquete"],
                id_usuario=res_row["id_usuario"],
                fecha_reserva=res_row["fecha_reserva"],
                cantidad_personas=res_row["cantidad_personas"],
                precio_unitario=Decimal(str(res_row["precio_unitario"])),
                costo_total=Decimal(str(res_row["costo_total"])),
                estado=EstadoReserva(res_row["estado"]),
            )

    def confirmar_reserva(
        self, id_reserva: int, actor_id: Optional[int] = None
    ) -> Reserva:
        validate_positive_int(id_reserva, "ID de reserva")
        with transaction() as conn:
            self._require_admin(conn, actor_id)
            cursor = conn.cursor(dictionary=True)
            try:
                cursor.execute(
                    "SELECT * FROM reservas WHERE id_reserva = %s FOR UPDATE",
                    (id_reserva,),
                )
                row = cursor.fetchone()
                if not row:
                    raise BusinessRuleError("Reserva no encontrada.")

                estado_actual = EstadoReserva(row["estado"])
                if estado_actual != EstadoReserva.PENDIENTE:
                    raise BusinessRuleError(
                        f"Solo se pueden confirmar reservas PENDIENTES (estado actual: {estado_actual.value})."
                    )

                cursor.execute(
                    "UPDATE reservas SET estado = 'CONFIRMADA' WHERE id_reserva = %s",
                    (id_reserva,),
                )
                cursor.execute("SELECT * FROM reservas WHERE id_reserva = %s", (id_reserva,))
                updated = cursor.fetchone()
            finally:
                cursor.close()

            self._log_audit(
                conn,
                actor_id,
                "RESERVA_CONFIRMADA",
                f"Reserva id={id_reserva} confirmada por admin={actor_id}",
            )
            return Reserva(
                id_reserva=updated["id_reserva"],
                id_paquete=updated["id_paquete"],
                id_usuario=updated["id_usuario"],
                fecha_reserva=updated["fecha_reserva"],
                cantidad_personas=updated["cantidad_personas"],
                precio_unitario=Decimal(str(updated["precio_unitario"])),
                costo_total=Decimal(str(updated["costo_total"])),
                estado=EstadoReserva(updated["estado"]),
            )

    def cancelar_reserva(
        self, id_reserva: int, actor_id: Optional[int] = None
    ) -> Reserva:
        validate_positive_int(id_reserva, "ID de reserva")
        if actor_id is None:
            raise SecurityError("Se requiere usuario autenticado.")

        with transaction() as conn:
            actor = self._require_active_user(conn, actor_id)
            cursor = conn.cursor(dictionary=True)
            try:
                cursor.execute(
                    "SELECT * FROM reservas WHERE id_reserva = %s FOR UPDATE",
                    (id_reserva,),
                )
                row = cursor.fetchone()
                if not row:
                    raise BusinessRuleError("Reserva no encontrada.")

                if actor.rol != Rol.ADMIN and row["id_usuario"] != actor.id_usuario:
                    self._log_audit(
                        conn,
                        actor_id,
                        "ACCESO_DENEGADO",
                        f"Intento de cancelar reserva ajena id={id_reserva}",
                    )
                    raise SecurityError("No tienes permisos para cancelar esta reserva.")

                estado_actual = EstadoReserva(row["estado"])
                if estado_actual == EstadoReserva.CANCELADA:
                    raise BusinessRuleError("La reserva ya se encuentra cancelada.")

                # Bloquear paquete y reintegrar el cupo descontado al crear la reserva
                cursor.execute(
                    "SELECT cupo_disponible, cupo_maximo FROM paquetes WHERE id_paquete = %s FOR UPDATE",
                    (row["id_paquete"],),
                )
                pkg = cursor.fetchone()
                nuevo_cupo = min(
                    pkg["cupo_maximo"], pkg["cupo_disponible"] + row["cantidad_personas"]
                )

                cursor.execute(
                    "UPDATE paquetes SET cupo_disponible = %s WHERE id_paquete = %s",
                    (nuevo_cupo, row["id_paquete"]),
                )
                cursor.execute(
                    "UPDATE reservas SET estado = 'CANCELADA' WHERE id_reserva = %s",
                    (id_reserva,),
                )
                cursor.execute("SELECT * FROM reservas WHERE id_reserva = %s", (id_reserva,))
                updated = cursor.fetchone()
            finally:
                cursor.close()

            self._log_audit(
                conn,
                actor_id,
                "RESERVA_CANCELADA",
                f"Reserva id={id_reserva} cancelada; cupos reintegrados={row['cantidad_personas']}",
            )
            return Reserva(
                id_reserva=updated["id_reserva"],
                id_paquete=updated["id_paquete"],
                id_usuario=updated["id_usuario"],
                fecha_reserva=updated["fecha_reserva"],
                cantidad_personas=updated["cantidad_personas"],
                precio_unitario=Decimal(str(updated["precio_unitario"])),
                costo_total=Decimal(str(updated["costo_total"])),
                estado=EstadoReserva(updated["estado"]),
            )

    def consultar_historial_usuario(self, id_usuario: int) -> list[dict[str, Any]]:
        validate_positive_int(id_usuario, "ID de usuario")
        with transaction() as conn:
            cursor = conn.cursor(dictionary=True)
            try:
                cursor.execute(
                    """
                    SELECT r.id_reserva, p.nombre AS paquete, r.fecha_reserva,
                           r.cantidad_personas, r.precio_unitario, r.costo_total, r.estado
                    FROM reservas r
                    INNER JOIN paquetes p ON p.id_paquete = r.id_paquete
                    WHERE r.id_usuario = %s
                    ORDER BY r.fecha_reserva DESC
                    """,
                    (id_usuario,),
                )
                return cursor.fetchall()
            finally:
                cursor.close()

    def listar_todas_reservas(self, actor_id: int) -> list[dict[str, Any]]:
        with transaction() as conn:
            self._require_admin(conn, actor_id)
            cursor = conn.cursor(dictionary=True)
            try:
                cursor.execute(
                    """
                    SELECT r.id_reserva, u.nombre AS cliente, u.correo, p.nombre AS paquete,
                           r.fecha_reserva, r.cantidad_personas, r.precio_unitario,
                           r.costo_total, r.estado
                    FROM reservas r
                    INNER JOIN usuarios u ON u.id_usuario = r.id_usuario
                    INNER JOIN paquetes p ON p.id_paquete = r.id_paquete
                    ORDER BY r.fecha_reserva DESC
                    """
                )
                return cursor.fetchall()
            finally:
                cursor.close()

    def listar_auditoria(self, actor_id: int, limit: int = 30) -> list[dict[str, Any]]:
        safe_limit = max(1, min(int(limit), 200))
        with transaction() as conn:
            self._require_admin(conn, actor_id)
            cursor = conn.cursor(dictionary=True)
            try:
                cursor.execute(
                    """
                    SELECT a.id_evento, a.fecha_hora, u.correo AS usuario, a.accion, a.detalle
                    FROM auditoria a
                    LEFT JOIN usuarios u ON u.id_usuario = a.id_usuario
                    ORDER BY a.id_evento DESC
                    LIMIT %s
                    """,
                    (safe_limit,),
                )
                return cursor.fetchall()
            finally:
                cursor.close()