from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from enum import Enum
from typing import TYPE_CHECKING, Any, Optional

if TYPE_CHECKING:
    from services import TravelService


class Rol(str, Enum):
    CLIENTE = "CLIENTE"
    ADMIN = "ADMIN"


class EstadoReserva(str, Enum):
    PENDIENTE = "PENDIENTE"
    CONFIRMADA = "CONFIRMADA"
    CANCELADA = "CANCELADA"


@dataclass
class Destino:
    id_destino: Optional[int]
    nombre: str
    descripcion: str
    ubicacion: str
    costo_base: Decimal
    activo: bool = True

    def crear(self, service: TravelService, actor_id: Optional[int] = None) -> Destino:
        return service.crear_destino(self, actor_id=actor_id)

    def consultar(self, service: TravelService) -> Optional[Destino]:
        if self.id_destino is None:
            return None
        return service.obtener_destino_por_id(self.id_destino)

    def modificar(
        self,
        service: TravelService,
        nombre: Optional[str] = None,
        descripcion: Optional[str] = None,
        ubicacion: Optional[str] = None,
        costo_base: Optional[Decimal] = None,
        actor_id: Optional[int] = None,
    ) -> Destino:
        return service.modificar_destino(
            id_destino=self.id_destino,
            nombre=nombre if nombre is not None else self.nombre,
            descripcion=descripcion if descripcion is not None else self.descripcion,
            ubicacion=ubicacion if ubicacion is not None else self.ubicacion,
            costo_base=costo_base if costo_base is not None else self.costo_base,
            actor_id=actor_id,
        )

    def desactivar(self, service: TravelService, actor_id: Optional[int] = None) -> Destino:
        return service.desactivar_destino(self.id_destino, actor_id=actor_id)


@dataclass
class Paquete:
    id_paquete: Optional[int]
    nombre: str
    descripcion: str
    fecha_inicio: date
    fecha_fin: date
    cupo_maximo: int
    cupo_disponible: int
    estado: bool = True
    destinos: list[Destino] = field(default_factory=list)

    def crear(
        self,
        service: TravelService,
        ids_destinos: list[int],
        actor_id: Optional[int] = None,
    ) -> Paquete:
        return service.crear_paquete(self, ids_destinos=ids_destinos, actor_id=actor_id)

    def consultar(self, service: TravelService) -> Optional[Paquete]:
        if self.id_paquete is None:
            return None
        return service.obtener_paquete_por_id(self.id_paquete)

    def modificar(
        self,
        service: TravelService,
        nombre: Optional[str] = None,
        descripcion: Optional[str] = None,
        fecha_inicio: Optional[date] = None,
        fecha_fin: Optional[date] = None,
        cupo_maximo: Optional[int] = None,
        ids_destinos: Optional[list[int]] = None,
        actor_id: Optional[int] = None,
    ) -> Paquete:
        return service.modificar_paquete(
            id_paquete=self.id_paquete,
            nombre=nombre if nombre is not None else self.nombre,
            descripcion=descripcion if descripcion is not None else self.descripcion,
            fecha_inicio=fecha_inicio if fecha_inicio is not None else self.fecha_inicio,
            fecha_fin=fecha_fin if fecha_fin is not None else self.fecha_fin,
            cupo_maximo=cupo_maximo if cupo_maximo is not None else self.cupo_maximo,
            ids_destinos=ids_destinos,
            actor_id=actor_id,
        )

    def desactivar(self, service: TravelService, actor_id: Optional[int] = None) -> Paquete:
        return service.desactivar_paquete(self.id_paquete, actor_id=actor_id)

    def calcular_costo(self, service: TravelService) -> Decimal:
        """Calcula el precio unitario sumando el costoBase de los destinos activos asociados."""
        if self.id_paquete is not None:
            return service.calcular_costo_paquete(self.id_paquete)
        total = sum((d.costo_base for d in self.destinos if d.activo), Decimal("0.00"))
        return Decimal(total).quantize(Decimal("0.01"))

    def consultar_disponibilidad(self, service: TravelService) -> int:
        if self.id_paquete is not None:
            return service.consultar_disponibilidad_paquete(self.id_paquete)
        return max(0, int(self.cupo_disponible)) if self.estado else 0


@dataclass
class Usuario:
    id_usuario: Optional[int]
    nombre: str
    correo: str
    password_hash: str
    rol: Rol = Rol.CLIENTE
    activo: bool = True
    fecha_registro: Optional[datetime] = None

    def registrarse(self, service: TravelService, password_plana: str) -> Usuario:
        return service.registrar_usuario(
            nombre=self.nombre,
            correo=self.correo,
            password_plana=password_plana,
            rol=self.rol,
        )

    def iniciar_sesion(self, service: TravelService, password_plana: str) -> Optional[Usuario]:
        return service.iniciar_sesion(correo=self.correo, password_plana=password_plana)

    def consultar_historial(self, service: TravelService) -> list[dict[str, Any]]:
        if self.id_usuario is None:
            return []
        return service.consultar_historial_usuario(self.id_usuario)


@dataclass
class Reserva:
    id_reserva: Optional[int]
    id_paquete: int
    id_usuario: int
    fecha_reserva: Optional[datetime]
    cantidad_personas: int
    precio_unitario: Decimal
    costo_total: Decimal
    estado: EstadoReserva = EstadoReserva.PENDIENTE

    def crear(self, service: TravelService) -> Reserva:
        return service.crear_reserva(
            id_paquete=self.id_paquete,
            id_usuario=self.id_usuario,
            cantidad_personas=self.cantidad_personas,
        )

    def calcular_costo_total(self) -> Decimal:
        total = Decimal(self.precio_unitario) * Decimal(self.cantidad_personas)
        return total.quantize(Decimal("0.01"))

    def confirmar(self, service: TravelService, actor_id: Optional[int] = None) -> Reserva:
        if self.id_reserva is None:
            raise ValueError("La reserva debe existir antes de confirmarse.")
        return service.confirmar_reserva(self.id_reserva, actor_id=actor_id)

    def cancelar(self, service: TravelService, actor_id: Optional[int] = None) -> Reserva:
        if self.id_reserva is None:
            raise ValueError("La reserva debe existir antes de cancelarse.")
        return service.cancelar_reserva(self.id_reserva, actor_id=actor_id)