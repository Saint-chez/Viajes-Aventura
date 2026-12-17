from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import List, Optional, Union

from mysql.connector import Error as MySQLError
from textual import on
from textual.app import App, ComposeResult
from textual.containers import Horizontal, ScrollableContainer, Vertical
from textual.screen import Screen
from textual.widgets import (
    Button,
    DataTable,
    Footer,
    Header,
    Input,
    Label,
    Static,
)

from models import Destino, Paquete, Rol, Usuario
from services import BusinessRuleError, SecurityError, TravelService


def _fmt_money(valor: Union[Decimal, float, int, str]) -> str:
    return f"${Decimal(str(valor)).quantize(Decimal('0.01')):,.2f}"


def _parse_entero_req(raw: str, campo: str) -> int:
    texto = raw.strip()
    if not texto:
        raise ValueError(f"Debes completar el campo '{campo}'.")
    try:
        return int(texto)
    except ValueError:
        raise ValueError(f"'{campo}' debe ser un número entero válido (recibido: '{texto}').")


def _parse_decimal_req(raw: str, campo: str) -> Decimal:
    texto = raw.strip().replace(",", ".")
    if not texto:
        raise ValueError(f"Debes completar el campo '{campo}'.")
    try:
        return Decimal(texto)
    except InvalidOperation:
        raise ValueError(f"'{campo}' debe ser un monto numérico válido (recibido: '{raw.strip()}').")


def _parse_ids_coma(raw: str, campo: str = "IDs") -> List[int]:
    texto = raw.strip()
    if not texto:
        raise ValueError(f"Debes ingresar al menos un ID en '{campo}' (ej. 1,2).")
    partes = [p.strip() for p in texto.split(",") if p.strip()]
    if not partes:
        raise ValueError(f"Debes ingresar al menos un ID numérico válido en '{campo}'.")
    ids: List[int] = []
    for p in partes:
        try:
            val = int(p)
        except ValueError:
            raise ValueError(f"El ID '{p}' en '{campo}' no es un número entero válido.")
        if val <= 0:
            raise ValueError(f"Cada ID en '{campo}' debe ser mayor a 0.")
        ids.append(val)
    return ids


def _parse_fecha(raw: str, campo: str) -> date:
    texto = raw.strip()
    if not texto:
        raise ValueError(f"Debes ingresar '{campo}' en formato DD-MM-YYYY (ej. 15-01-2027).")
    for fmt in ("%d-%m-%Y", "%d/%m/%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(texto, fmt).date()
        except ValueError:
            continue
    raise ValueError(
        f"'{campo}' no tiene un formato válido. Usa DD-MM-YYYY (ej. 15-01-2027)."
    )


def _mensaje_amigable(exc: Exception) -> str:
    if isinstance(exc, (BusinessRuleError, SecurityError, ValueError)):
        msg = str(exc).strip()
        if msg.startswith("invalid literal for int()"):
            return "Hay un campo numérico vacío o con letras. Revisa los números ingresados."
        return msg or "Revisa los datos ingresados e inténtalo nuevamente."
    if isinstance(exc, MySQLError):
        return "No se pudo completar la operación en la base de datos MySQL."
    return f"Ocurrió un problema inesperado al procesar la solicitud ({type(exc).__name__})."


class CalculadoraScreen(Screen):
    """Pantalla de calculadora de costos con Textual."""

    BINDINGS = [("escape", "app.pop_screen", "Volver")]

    def __init__(self, service: TravelService) -> None:
        super().__init__()
        self.service = service

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        with ScrollableContainer(id="calc-container"):
            yield Static(
                "[b]COTIZADOR LIBRE — VIAJES AVENTURA[/b]\n"
                "Simula costos combinando destinos/servicios activos, días/noches y personas "
                "(no descuenta cupos ni crea reservas).",
                id="calc-note",
            )
            yield DataTable(id="tabla-destinos")
            with Horizontal(id="calc-inputs"):
                yield Input(placeholder="IDs destinos (ej. 1,2)", id="input-ids")
                yield Input(value="1", placeholder="Días/noches [1]", id="input-dias")
                yield Input(value="1", placeholder="Personas", id="input-personas")
            with Horizontal(id="calc-buttons"):
                yield Button("Calcular cotización", variant="primary", id="btn-calcular")
                yield Button("Volver", variant="default", id="btn-volver")
            yield Static(
                "Contacto y soporte: viajesaventura@gmail.cl",
                classes="contact-footer",
            )
        yield Footer()

    def on_mount(self) -> None:
        table = self.query_one("#tabla-destinos", DataTable)
        table.add_columns("ID", "Nombre", "Ubicación", "Costo base")
        try:
            destinos = self.service.listar_destinos(solo_activos=True)
            for d in destinos:
                table.add_row(
                    str(d.id_destino),
                    d.nombre,
                    d.ubicacion,
                    _fmt_money(d.costo_base),
                )
            if not destinos:
                self.query_one("#resultado-calc", Static).update(
                    "[yellow]No hay destinos activos disponibles para cotizar.[/yellow]"
                )
        except Exception as exc:
            self.query_one("#resultado-calc", Static).update(
                f"[red][Aviso][/red] {_mensaje_amigable(exc)}"
            )

    @on(Button.Pressed, "#btn-volver")
    def _on_volver(self, event: Button.Pressed) -> None:
        event.stop()
        self.app.pop_screen()

    @on(Button.Pressed, "#btn-calcular")
    def _on_calcular(self, event: Button.Pressed) -> None:
        event.stop()
        self._calcular()

    def _calcular(self) -> None:
        salida = self.query_one("#resultado-calc", Static)
        ids_raw = self.query_one("#input-ids", Input).value
        dias_raw = self.query_one("#input-dias", Input).value
        personas_raw = self.query_one("#input-personas", Input).value

        try:
            ids = _parse_ids_coma(ids_raw, "IDs de destinos")
            dias = _parse_entero_req(dias_raw or "1", "Días/noches")
            personas = _parse_entero_req(personas_raw, "Personas")
            if dias <= 0 or personas <= 0:
                raise ValueError("Días/noches y personas deben ser mayores a 0.")

            activos_por_id = {
                d.id_destino: d for d in self.service.listar_destinos(solo_activos=True)
            }
            seleccionados = []
            for did in dict.fromkeys(ids):
                if did not in activos_por_id:
                    raise BusinessRuleError(f"Destino ID {did} no existe o no está activo.")
                seleccionados.append(activos_por_id[did])

            subtotal_servicios = sum(
                (Decimal(str(d.costo_base)) for d in seleccionados),
                Decimal("0.00"),
            ).quantize(Decimal("0.01"))
            precio_unitario = (subtotal_servicios * Decimal(dias)).quantize(Decimal("0.01"))
            costo_total = (precio_unitario * Decimal(personas)).quantize(Decimal("0.01"))

            lineas = ["[b green]=== RESULTADO DE COTIZACIÓN ===[/b green]"]
            for d in seleccionados:
                lineas.append(f"• {d.nombre} ({d.ubicacion}): {_fmt_money(d.costo_base)}")
            lineas.append(f"Suma servicios (1 día/base): {_fmt_money(subtotal_servicios)}")
            lineas.append(f"Días / noches aplicados:     {dias}")
            lineas.append(f"Precio unitario ({dias}d): {_fmt_money(precio_unitario)}")
            lineas.append(f"Cantidad de personas:        {personas}")
            lineas.append(f"[b]COSTO TOTAL ESTIMADO:        {_fmt_money(costo_total)}[/b]")
            salida.update("\n".join(lineas))
        except Exception as exc:
            salida.update(f"[yellow][Aviso][/yellow] {_mensaje_amigable(exc)}")


class ClienteScreen(Screen):
    """Panel de trabajo para usuarios con rol CLIENTE."""

    BINDINGS = [("escape", "app.pop_screen", "Cerrar sesión")]

    def __init__(self, service: TravelService, usuario: Usuario) -> None:
        super().__init__()
        self.service = service
        self.usuario = usuario

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        with ScrollableContainer(id="panel-container"):
            yield Static(
                f"[b]PANEL CLIENTE — {self.usuario.nombre}[/b] ({self.usuario.correo})",
                id="panel-header",
            )
            with Horizontal(id="top-bar-actions"):
                yield Button("Actualizar datos", id="cli-refresh", variant="primary")
                yield Button("Calculadora de costos", id="cli-calc", variant="success")
                yield Button("Cerrar sesión", id="cli-logout", variant="error")

            yield Label("[b]Paquetes turísticos disponibles[/b]")
            yield DataTable(id="cli-tabla-paquetes")

            with Horizontal(id="cli-forms"):
                with Vertical(classes="sub-box"):
                    yield Label("[b]Crear reserva[/b]")
                    yield Input(placeholder="ID del paquete", id="cli-res-paq")
                    yield Input(value="1", placeholder="Cantidad de personas", id="cli-res-pers")
                    yield Button("Reservar", id="cli-btn-reservar", variant="primary")
                    yield Static("", id="cli-res-msg", classes="box-msg")

                with Vertical(classes="sub-box"):
                    yield Label("[b]Cancelar reserva propia[/b]")
                    yield Input(placeholder="ID de reserva a cancelar", id="cli-can-id")
                    yield Button("Cancelar reserva", id="cli-btn-cancelar", variant="warning")
                    yield Static("", id="cli-can-msg", classes="box-msg")

            yield Label("[b]Mis reservas[/b]")
            yield DataTable(id="cli-tabla-reservas")
            yield Static("", id="cli-msg", classes="box-msg")
        yield Footer()

    def on_mount(self) -> None:
        self.query_one("#cli-tabla-paquetes", DataTable).add_columns(
            "ID", "Nombre", "Fechas", "Cupo disp.", "Destinos"
        )
        self.query_one("#cli-tabla-reservas", DataTable).add_columns(
            "ID Res.", "Paquete", "Personas", "Unitario", "Total", "Estado"
        )
        self._cargar_datos()

    def _cargar_datos(self) -> None:
        msg = self.query_one("#cli-msg", Static)
        t_paq = self.query_one("#cli-tabla-paquetes", DataTable)
        t_res = self.query_one("#cli-tabla-reservas", DataTable)
        t_paq.clear()
        t_res.clear()

        try:
            paquetes = self.service.listar_paquetes(solo_activos=True)
            for p in paquetes:
                dest_str = ", ".join(d.nombre for d in p.destinos) or "-"
                t_paq.add_row(
                    str(p.id_paquete),
                    p.nombre,
                    f"{p.fecha_inicio.strftime('%d-%m-%Y')} -> {p.fecha_fin.strftime('%d-%m-%Y')}",
                    f"{p.cupo_disponible}/{p.cupo_maximo}",
                    dest_str,
                )

            reservas = self.service.consultar_historial_usuario(self.usuario.id_usuario)
            for r in reservas:
                t_res.add_row(
                    str(r["id_reserva"]),
                    str(r["paquete"]),
                    str(r["cantidad_personas"]),
                    _fmt_money(r["precio_unitario"]),
                    _fmt_money(r["costo_total"]),
                    str(r["estado"]),
                )
        except Exception as exc:
            msg.update(f"[yellow][Aviso][/yellow] {_mensaje_amigable(exc)}")

    @on(Button.Pressed, "#cli-refresh")
    def _on_refresh(self, event: Button.Pressed) -> None:
        event.stop()
        self._cargar_datos()
        self.query_one("#cli-msg", Static).update("[cyan]Datos actualizados.[/cyan]")

    @on(Button.Pressed, "#cli-calc")
    def _on_calc(self, event: Button.Pressed) -> None:
        event.stop()
        self.app.push_screen(CalculadoraScreen(self.service))

    @on(Button.Pressed, "#cli-logout")
    def _on_logout(self, event: Button.Pressed) -> None:
        event.stop()
        self.app.pop_screen()

    @on(Button.Pressed, "#cli-btn-reservar")
    def _on_reservar(self, event: Button.Pressed) -> None:
        event.stop()
        msg = self.query_one("#cli-res-msg", Static)
        try:
            id_paq = _parse_entero_req(self.query_one("#cli-res-paq", Input).value, "ID del paquete")
            personas = _parse_entero_req(
                self.query_one("#cli-res-pers", Input).value, "Cantidad de personas"
            )
            res = self.service.crear_reserva(
                id_paquete=id_paq,
                id_usuario=self.usuario.id_usuario,
                cantidad_personas=personas,
            )
            self.query_one("#cli-res-paq", Input).value = ""
            self._cargar_datos()
            msg.update(
                f"[green][OK][/green] Reserva #{res.id_reserva} creada ({res.estado.value}) "
                f"por {_fmt_money(res.costo_total)}."
            )
        except Exception as exc:
            msg.update(f"[yellow][Aviso][/yellow] {_mensaje_amigable(exc)}")

    @on(Button.Pressed, "#cli-btn-cancelar")
    def _on_cancelar(self, event: Button.Pressed) -> None:
        event.stop()
        msg = self.query_one("#cli-can-msg", Static)
        try:
            id_res = _parse_entero_req(
                self.query_one("#cli-can-id", Input).value, "ID de reserva"
            )
            res = self.service.cancelar_reserva(
                id_reserva=id_res,
                actor_id=self.usuario.id_usuario,
            )
            self.query_one("#cli-can-id", Input).value = ""
            self._cargar_datos()
            msg.update(
                f"[green][OK][/green] Reserva #{res.id_reserva} cancelada ({res.estado.value})."
            )
        except Exception as exc:
            msg.update(f"[yellow][Aviso][/yellow] {_mensaje_amigable(exc)}")


class AdminScreen(Screen):
    """Panel de gestión completo para usuarios con rol ADMIN."""

    BINDINGS = [("escape", "app.pop_screen", "Cerrar sesión")]

    def __init__(self, service: TravelService, usuario: Usuario) -> None:
        super().__init__()
        self.service = service
        self.usuario = usuario

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        with ScrollableContainer(id="panel-container"):
            yield Static(
                f"[b]PANEL ADMINISTRADOR — {self.usuario.nombre}[/b] ({self.usuario.correo})",
                id="panel-header",
            )
            with Horizontal(id="top-bar-actions"):
                yield Button("Refrescar todo", id="adm-refresh", variant="primary")
                yield Button("Calculadora de costos", id="adm-calc", variant="success")
                yield Button("Cerrar sesión", id="adm-logout", variant="error")

            # Fila 1: Crear Destino y Modificar / Desactivar Destino
            with Horizontal(classes="forms-row"):
                with Vertical(classes="sub-box"):
                    yield Label("[b]Crear destino / servicio[/b]")
                    yield Input(placeholder="Nombre", id="adm-dest-nombre")
                    yield Input(placeholder="Ubicación", id="adm-dest-ubic")
                    yield Input(placeholder="Costo base (ej. 25000)", id="adm-dest-costo")
                    yield Input(placeholder="Descripción", id="adm-dest-desc")
                    yield Button("Crear destino", id="adm-btn-dest", variant="primary")
                    yield Static("", id="adm-msg-crear-dest", classes="box-msg")

                with Vertical(classes="sub-box"):
                    yield Label("[b]Modificar / desactivar destino[/b]")
                    yield Input(placeholder="ID destino a editar/desactivar", id="adm-ed-dest-id")
                    yield Input(placeholder="Nuevo nombre", id="adm-ed-dest-nombre")
                    yield Input(placeholder="Nueva ubicación", id="adm-ed-dest-ubic")
                    yield Input(placeholder="Nuevo costo base", id="adm-ed-dest-costo")
                    yield Input(placeholder="Nueva descripción", id="adm-ed-dest-desc")
                    with Horizontal(classes="btn-row"):
                        yield Button("Guardar cambios", id="adm-btn-ed-dest", variant="primary")
                        yield Button("Desactivar", id="adm-btn-des-dest", variant="warning")
                    yield Static("", id="adm-msg-ed-dest", classes="box-msg")

            # Fila 2: Crear Paquete y Modificar / Desactivar Paquete
            with Horizontal(classes="forms-row"):
                with Vertical(classes="sub-box"):
                    yield Label("[b]Crear paquete[/b]")
                    yield Input(placeholder="Nombre paquete", id="adm-paq-nombre")
                    yield Input(placeholder="Fecha inicio (DD-MM-YYYY)", id="adm-paq-fini")
                    yield Input(placeholder="Fecha fin (DD-MM-YYYY)", id="adm-paq-ffin")
                    yield Input(placeholder="Cupo máximo", id="adm-paq-cupo")
                    yield Input(placeholder="IDs destinos (ej. 1,2)", id="adm-paq-ids")
                    yield Input(placeholder="Descripción", id="adm-paq-desc")
                    yield Button("Crear paquete", id="adm-btn-paq", variant="primary")
                    yield Static("", id="adm-msg-crear-paq", classes="box-msg")

                with Vertical(classes="sub-box"):
                    yield Label("[b]Modificar / desactivar paquete[/b]")
                    yield Input(placeholder="ID paquete a editar/desactivar", id="adm-ed-paq-id")
                    yield Input(placeholder="Nuevo nombre", id="adm-ed-paq-nombre")
                    yield Input(placeholder="Fecha inicio (DD-MM-YYYY)", id="adm-ed-paq-fini")
                    yield Input(placeholder="Fecha fin (DD-MM-YYYY)", id="adm-ed-paq-ffin")
                    yield Input(placeholder="Nuevo cupo máximo", id="adm-ed-paq-cupo")
                    yield Input(
                        placeholder="IDs destinos (opcional, ej. 2,3)",
                        id="adm-ed-paq-ids",
                    )
                    yield Input(placeholder="Nueva descripción", id="adm-ed-paq-desc")
                    with Horizontal(classes="btn-row"):
                        yield Button("Guardar cambios", id="adm-btn-ed-paq", variant="primary")
                        yield Button("Desactivar", id="adm-btn-des-paq", variant="warning")
                    yield Static("", id="adm-msg-ed-paq", classes="box-msg")

            # Fila 3: Gestionar Reservas
            with Horizontal(classes="forms-row"):
                with Vertical(classes="sub-box"):
                    yield Label("[b]Gestionar reserva (Confirmar / Cancelar)[/b]")
                    yield Input(placeholder="ID de reserva", id="adm-res-id")
                    with Horizontal(classes="btn-row"):
                        yield Button("Confirmar", id="adm-btn-conf", variant="success")
                        yield Button("Cancelar", id="adm-btn-canc", variant="warning")
                    yield Static("", id="adm-msg-res", classes="box-msg")

            yield Static("", id="adm-msg", classes="box-msg")

            yield Label("[b]Destinos (activos e inactivos)[/b]")
            yield DataTable(id="adm-tabla-destinos")

            yield Label("[b]Paquetes (activos e inactivos)[/b]")
            yield DataTable(id="adm-tabla-paquetes")

            yield Label("[b]Reservas[/b]")
            yield DataTable(id="adm-tabla-reservas")

            yield Label("[b]Auditoría reciente (últimos 20)[/b]")
            yield DataTable(id="adm-tabla-audit")
        yield Footer()

    def on_mount(self) -> None:
        self.query_one("#adm-tabla-destinos", DataTable).add_columns(
            "ID", "Nombre", "Ubicación", "Costo", "Activo"
        )
        self.query_one("#adm-tabla-paquetes", DataTable).add_columns(
            "ID", "Nombre", "Fechas", "Cupo", "Estado", "Destinos"
        )
        self.query_one("#adm-tabla-reservas", DataTable).add_columns(
            "ID", "Cliente", "Paquete", "Pers.", "Total", "Estado"
        )
        self.query_one("#adm-tabla-audit", DataTable).add_columns(
            "ID", "Fecha/Hora", "Usuario", "Acción", "Detalle"
        )
        self._cargar_todo()

    def _cargar_todo(self) -> None:
        msg = self.query_one("#adm-msg", Static)
        t_dest = self.query_one("#adm-tabla-destinos", DataTable)
        t_paq = self.query_one("#adm-tabla-paquetes", DataTable)
        t_res = self.query_one("#adm-tabla-reservas", DataTable)
        t_aud = self.query_one("#adm-tabla-audit", DataTable)

        for tbl in (t_dest, t_paq, t_res, t_aud):
            tbl.clear()

        try:
            for d in self.service.listar_destinos(solo_activos=False):
                t_dest.add_row(
                    str(d.id_destino),
                    d.nombre,
                    d.ubicacion,
                    _fmt_money(d.costo_base),
                    "Sí" if d.activo else "No",
                )

            for p in self.service.listar_paquetes(solo_activos=False):
                dest_str = ", ".join(d.nombre for d in p.destinos) or "-"
                t_paq.add_row(
                    str(p.id_paquete),
                    p.nombre,
                    f"{p.fecha_inicio.strftime('%d-%m-%Y')} -> {p.fecha_fin.strftime('%d-%m-%Y')}",
                    f"{p.cupo_disponible}/{p.cupo_maximo}",
                    "Activo" if p.estado else "Inactivo",
                    dest_str,
                )

            for r in self.service.listar_todas_reservas(self.usuario.id_usuario):
                t_res.add_row(
                    str(r["id_reserva"]),
                    str(r["cliente"]),
                    str(r["paquete"]),
                    str(r["cantidad_personas"]),
                    _fmt_money(r["costo_total"]),
                    str(r["estado"]),
                )

            for a in self.service.listar_auditoria(self.usuario.id_usuario, limit=20):
                t_aud.add_row(
                    str(a["id_evento"]),
                    str(a["fecha_hora"]),
                    str(a["usuario"] or "-"),
                    str(a["accion"]),
                    str(a["detalle"]),
                )
        except Exception as exc:
            msg.update(f"[yellow][Aviso][/yellow] {_mensaje_amigable(exc)}")

    @on(Button.Pressed, "#adm-refresh")
    def _on_refresh(self, event: Button.Pressed) -> None:
        event.stop()
        self._cargar_todo()
        self.query_one("#adm-msg", Static).update("[cyan]Panel actualizado.[/cyan]")

    @on(Button.Pressed, "#adm-calc")
    def _on_calc(self, event: Button.Pressed) -> None:
        event.stop()
        self.app.push_screen(CalculadoraScreen(self.service))

    @on(Button.Pressed, "#adm-logout")
    def _on_logout(self, event: Button.Pressed) -> None:
        event.stop()
        self.app.pop_screen()

    @on(Button.Pressed, "#adm-btn-dest")
    def _on_crear_destino(self, event: Button.Pressed) -> None:
        event.stop()
        msg = self.query_one("#adm-msg-crear-dest", Static)
        try:
            nombre = self.query_one("#adm-dest-nombre", Input).value.strip()
            ubic = self.query_one("#adm-dest-ubic", Input).value.strip()
            costo = _parse_decimal_req(self.query_one("#adm-dest-costo", Input).value, "Costo base")
            desc = self.query_one("#adm-dest-desc", Input).value.strip()
            destino = Destino(
                id_destino=None,
                nombre=nombre,
                descripcion=desc,
                ubicacion=ubic,
                costo_base=costo,
                activo=True,
            )
            creado = self.service.crear_destino(destino, actor_id=self.usuario.id_usuario)
            for cid in ("#adm-dest-nombre", "#adm-dest-ubic", "#adm-dest-costo", "#adm-dest-desc"):
                self.query_one(cid, Input).value = ""
            self._cargar_todo()
            msg.update(f"[green][OK][/green] Destino #{creado.id_destino} ({creado.nombre}) creado.")
        except Exception as exc:
            msg.update(f"[yellow][Aviso][/yellow] {_mensaje_amigable(exc)}")

    @on(Button.Pressed, "#adm-btn-ed-dest")
    def _on_modificar_destino(self, event: Button.Pressed) -> None:
        event.stop()
        msg = self.query_one("#adm-msg-ed-dest", Static)
        try:
            id_dest = _parse_entero_req(self.query_one("#adm-ed-dest-id", Input).value, "ID destino")
            nombre = self.query_one("#adm-ed-dest-nombre", Input).value.strip()
            ubic = self.query_one("#adm-ed-dest-ubic", Input).value.strip()
            costo = _parse_decimal_req(
                self.query_one("#adm-ed-dest-costo", Input).value, "Nuevo costo base"
            )
            desc = self.query_one("#adm-ed-dest-desc", Input).value.strip()

            actualizado = self.service.modificar_destino(
                id_destino=id_dest,
                nombre=nombre,
                descripcion=desc,
                ubicacion=ubic,
                costo_base=costo,
                actor_id=self.usuario.id_usuario,
            )
            for cid in (
                "#adm-ed-dest-id",
                "#adm-ed-dest-nombre",
                "#adm-ed-dest-ubic",
                "#adm-ed-dest-costo",
                "#adm-ed-dest-desc",
            ):
                self.query_one(cid, Input).value = ""
            self._cargar_todo()
            msg.update(
                f"[green][OK][/green] Destino #{actualizado.id_destino} ({actualizado.nombre}) actualizado."
            )
        except Exception as exc:
            msg.update(f"[yellow][Aviso][/yellow] {_mensaje_amigable(exc)}")

    @on(Button.Pressed, "#adm-btn-des-dest")
    def _on_desactivar_destino(self, event: Button.Pressed) -> None:
        event.stop()
        msg = self.query_one("#adm-msg-ed-dest", Static)
        try:
            id_dest = _parse_entero_req(self.query_one("#adm-ed-dest-id", Input).value, "ID destino")
            desactivado = self.service.desactivar_destino(
                id_destino=id_dest,
                actor_id=self.usuario.id_usuario,
            )
            self.query_one("#adm-ed-dest-id", Input).value = ""
            self._cargar_todo()
            msg.update(
                f"[green][OK][/green] Destino #{desactivado.id_destino} ({desactivado.nombre}) desactivado."
            )
        except Exception as exc:
            msg.update(f"[yellow][Aviso][/yellow] {_mensaje_amigable(exc)}")

    @on(Button.Pressed, "#adm-btn-paq")
    def _on_crear_paquete(self, event: Button.Pressed) -> None:
        event.stop()
        msg = self.query_one("#adm-msg-crear-paq", Static)
        try:
            nombre = self.query_one("#adm-paq-nombre", Input).value.strip()
            f_ini = _parse_fecha(self.query_one("#adm-paq-fini", Input).value, "Fecha inicio")
            f_fin = _parse_fecha(self.query_one("#adm-paq-ffin", Input).value, "Fecha fin")
            cupo = _parse_entero_req(self.query_one("#adm-paq-cupo", Input).value, "Cupo máximo")
            ids_dest = _parse_ids_coma(
                self.query_one("#adm-paq-ids", Input).value, "IDs destinos"
            )
            desc = self.query_one("#adm-paq-desc", Input).value.strip()

            paquete = Paquete(
                id_paquete=None,
                nombre=nombre,
                descripcion=desc,
                fecha_inicio=f_ini,
                fecha_fin=f_fin,
                cupo_maximo=cupo,
                cupo_disponible=cupo,
                estado=True,
                destinos=[],
            )
            creado = self.service.crear_paquete(
                paquete=paquete,
                ids_destinos=ids_dest,
                actor_id=self.usuario.id_usuario,
            )
            for cid in (
                "#adm-paq-nombre",
                "#adm-paq-fini",
                "#adm-paq-ffin",
                "#adm-paq-cupo",
                "#adm-paq-ids",
                "#adm-paq-desc",
            ):
                self.query_one(cid, Input).value = ""
            self._cargar_todo()
            msg.update(f"[green][OK][/green] Paquete #{creado.id_paquete} ({creado.nombre}) creado.")
        except Exception as exc:
            msg.update(f"[yellow][Aviso][/yellow] {_mensaje_amigable(exc)}")

    @on(Button.Pressed, "#adm-btn-ed-paq")
    def _on_modificar_paquete(self, event: Button.Pressed) -> None:
        event.stop()
        msg = self.query_one("#adm-msg-ed-paq", Static)
        try:
            id_paq = _parse_entero_req(self.query_one("#adm-ed-paq-id", Input).value, "ID paquete")
            nombre = self.query_one("#adm-ed-paq-nombre", Input).value.strip()
            f_ini = _parse_fecha(self.query_one("#adm-ed-paq-fini", Input).value, "Fecha inicio")
            f_fin = _parse_fecha(self.query_one("#adm-ed-paq-ffin", Input).value, "Fecha fin")
            cupo = _parse_entero_req(
                self.query_one("#adm-ed-paq-cupo", Input).value, "Nuevo cupo máximo"
            )
            ids_raw = self.query_one("#adm-ed-paq-ids", Input).value.strip()
            ids_dest = _parse_ids_coma(ids_raw, "IDs destinos") if ids_raw else None
            desc = self.query_one("#adm-ed-paq-desc", Input).value.strip()

            actualizado = self.service.modificar_paquete(
                id_paquete=id_paq,
                nombre=nombre,
                descripcion=desc,
                fecha_inicio=f_ini,
                fecha_fin=f_fin,
                cupo_maximo=cupo,
                ids_destinos=ids_dest,
                actor_id=self.usuario.id_usuario,
            )
            for cid in (
                "#adm-ed-paq-id",
                "#adm-ed-paq-nombre",
                "#adm-ed-paq-fini",
                "#adm-ed-paq-ffin",
                "#adm-ed-paq-cupo",
                "#adm-ed-paq-ids",
                "#adm-ed-paq-desc",
            ):
                self.query_one(cid, Input).value = ""
            self._cargar_todo()
            msg.update(
                f"[green][OK][/green] Paquete #{actualizado.id_paquete} ({actualizado.nombre}) actualizado."
            )
        except Exception as exc:
            msg.update(f"[yellow][Aviso][/yellow] {_mensaje_amigable(exc)}")

    @on(Button.Pressed, "#adm-btn-des-paq")
    def _on_desactivar_paquete(self, event: Button.Pressed) -> None:
        event.stop()
        msg = self.query_one("#adm-msg-ed-paq", Static)
        try:
            id_paq = _parse_entero_req(self.query_one("#adm-ed-paq-id", Input).value, "ID paquete")
            desactivado = self.service.desactivar_paquete(
                id_paquete=id_paq,
                actor_id=self.usuario.id_usuario,
            )
            self.query_one("#adm-ed-paq-id", Input).value = ""
            self._cargar_todo()
            msg.update(
                f"[green][OK][/green] Paquete #{desactivado.id_paquete} ({desactivado.nombre}) desactivado."
            )
        except Exception as exc:
            msg.update(f"[yellow][Aviso][/yellow] {_mensaje_amigable(exc)}")

    @on(Button.Pressed, "#adm-btn-conf")
    def _on_confirmar_reserva(self, event: Button.Pressed) -> None:
        event.stop()
        msg = self.query_one("#adm-msg-res", Static)
        try:
            id_res = _parse_entero_req(self.query_one("#adm-res-id", Input).value, "ID de reserva")
            res = self.service.confirmar_reserva(id_reserva=id_res, actor_id=self.usuario.id_usuario)
            self.query_one("#adm-res-id", Input).value = ""
            self._cargar_todo()
            msg.update(f"[green][OK][/green] Reserva #{res.id_reserva} confirmada.")
        except Exception as exc:
            msg.update(f"[yellow][Aviso][/yellow] {_mensaje_amigable(exc)}")

    @on(Button.Pressed, "#adm-btn-canc")
    def _on_cancelar_reserva(self, event: Button.Pressed) -> None:
        event.stop()
        msg = self.query_one("#adm-msg-res", Static)
        try:
            id_res = _parse_entero_req(self.query_one("#adm-res-id", Input).value, "ID de reserva")
            res = self.service.cancelar_reserva(id_reserva=id_res, actor_id=self.usuario.id_usuario)
            self.query_one("#adm-res-id", Input).value = ""
            self._cargar_todo()
            msg.update(f"[green][OK][/green] Reserva #{res.id_reserva} cancelada.")
        except Exception as exc:
            msg.update(f"[yellow][Aviso][/yellow] {_mensaje_amigable(exc)}")


class ViajesAventuraTUI(App):
    """Aplicación TUI principal para Viajes Aventura."""

    CSS = """
    Screen {
        background: $surface;
    }
    #main-box, #calc-container, #panel-container {
        padding: 1 2;
    }
    #banner, #panel-header {
        border: round $accent;
        padding: 1 2;
        margin-bottom: 1;
    }
    #menu-actions, #top-bar-actions {
        height: auto;
        margin-bottom: 1;
    }
    #menu-actions Button, #top-bar-actions Button {
        margin-right: 1;
    }
    #form-box {
        border: round $primary;
        padding: 1 2;
        margin-bottom: 1;
        height: auto;
    }
    #form-box Input {
        margin-bottom: 1;
    }
    .forms-row, #cli-forms {
        height: auto;
        margin-bottom: 1;
    }
    .sub-box {
        width: 1fr;
        border: round $primary;
        padding: 1;
        margin-right: 1;
        height: auto;
    }
    .sub-box Input {
        margin-bottom: 1;
    }
    .btn-row {
        height: auto;
    }
    .btn-row Button {
        margin-right: 1;
    }
    .box-msg {
        margin-top: 1;
        min-height: 1;
    }
    DataTable {
        height: 10;
        margin-bottom: 1;
    }
    #calc-inputs {
        height: auto;
        margin-bottom: 1;
    }
    #calc-inputs Input {
        width: 1fr;
        margin-right: 1;
    }
    #calc-buttons {
        height: auto;
        margin-bottom: 1;
    }
    #calc-buttons Button {
        margin-right: 1;
    }
    #estado-msg, #resultado-calc {
        padding: 1 2;
        border: round $panel;
        margin-top: 1;
        margin-bottom: 1;
    }
    .contact-footer {
        margin-top: 1;
        padding: 0 1;
        color: $text-muted;
    }
    """

    BINDINGS = [("q", "quit", "Salir")]

    def __init__(self) -> None:
        super().__init__()
        self.service = TravelService()
        self.modo_actual: str = "login"
        self.usuario_actual: Optional[Usuario] = None

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        with ScrollableContainer(id="main-box"):
            yield Static(
                "[b]VIAJES AVENTURA[/b]\n"
                "Sistema de gestión de reservas turísticas con seguridad y MySQL",
                id="banner",
            )
            with Horizontal(id="menu-actions"):
                yield Button("Iniciar sesión", id="mode-login", variant="primary")
                yield Button("Registrarse (Cliente)", id="mode-cliente")
                yield Button("Registrar Admin inicial", id="mode-admin")
                yield Button("Calculadora de costos", id="open-calc", variant="success")

            with Vertical(id="form-box"):
                yield Label("Formulario actual", id="form-title")
                yield Input(placeholder="Nombre completo", id="input-nombre")
                yield Input(placeholder="Correo electrónico", id="input-correo")
                yield Input(
                    placeholder="Contraseña (8-72 chars, 1 mayús, 1 minús, 1 número)",
                    password=True,
                    id="input-pass",
                )
                yield Input(
                    placeholder="Confirmar contraseña",
                    password=True,
                    id="input-pass2",
                )
                yield Button("Entrar", id="btn-submit", variant="primary")

            yield Static("", id="estado-msg")
        yield Footer()

    def on_mount(self) -> None:
        self._refrescar_estado_admin()
        self._aplicar_modo("login")
        self.call_after_refresh(self._limpiar_campos)

    def _refrescar_estado_admin(self) -> None:
        btn_admin = self.query_one("#mode-admin", Button)
        try:
            hay_admin = self.service.existe_admin()
            btn_admin.display = not hay_admin
        except MySQLError:
            btn_admin.display = False
            self.query_one("#estado-msg", Static).update(
                "[red][Error][/red] No se pudo verificar el estado inicial en MySQL."
            )

    def _limpiar_campos(self) -> None:
        for campo_id in ("#input-nombre", "#input-correo", "#input-pass", "#input-pass2"):
            self.query_one(campo_id, Input).value = ""
        self.query_one("#estado-msg", Static).update("")

    def _aplicar_modo(self, modo: str) -> None:
        self.modo_actual = modo
        inp_nombre = self.query_one("#input-nombre", Input)
        inp_correo = self.query_one("#input-correo", Input)
        inp_pass = self.query_one("#input-pass", Input)
        inp_pass2 = self.query_one("#input-pass2", Input)
        titulo = self.query_one("#form-title", Label)
        btn = self.query_one("#btn-submit", Button)

        inp_nombre.value = ""
        inp_correo.value = ""
        inp_pass.value = ""
        inp_pass2.value = ""

        if modo == "login":
            titulo.update("[b]1. Iniciar sesión[/b]")
            inp_nombre.display = False
            inp_pass2.display = False
            btn.label = "Entrar"
            inp_correo.focus()
        elif modo == "registro_cliente":
            titulo.update("[b]2. Registro de Cliente[/b]")
            inp_nombre.display = True
            inp_pass2.display = True
            btn.label = "Crear cuenta Cliente"
            inp_nombre.focus()
        elif modo == "registro_admin":
            titulo.update("[b]3. Registro de Administrador inicial[/b]")
            inp_nombre.display = True
            inp_pass2.display = True
            btn.label = "Crear Administrador"
            inp_nombre.focus()

    @on(Button.Pressed, "#mode-login")
    def _on_mode_login(self, event: Button.Pressed) -> None:
        event.stop()
        self._aplicar_modo("login")

    @on(Button.Pressed, "#mode-cliente")
    def _on_mode_cliente(self, event: Button.Pressed) -> None:
        event.stop()
        self._aplicar_modo("registro_cliente")

    @on(Button.Pressed, "#mode-admin")
    def _on_mode_admin(self, event: Button.Pressed) -> None:
        event.stop()
        self._aplicar_modo("registro_admin")

    @on(Button.Pressed, "#open-calc")
    def _on_open_calc(self, event: Button.Pressed) -> None:
        event.stop()
        self.push_screen(CalculadoraScreen(self.service))

    @on(Button.Pressed, "#btn-submit")
    def _on_submit_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        self._procesar_formulario()

    @on(Input.Submitted, "#input-pass")
    def _on_pass_submitted(self, event: Input.Submitted) -> None:
        event.stop()
        if self.modo_actual == "login":
            self._procesar_formulario()

    def _procesar_formulario(self) -> None:
        estado = self.query_one("#estado-msg", Static)
        nombre = self.query_one("#input-nombre", Input).value
        correo = self.query_one("#input-correo", Input).value
        password = self.query_one("#input-pass", Input).value
        pass2 = self.query_one("#input-pass2", Input).value

        try:
            if self.modo_actual == "login":
                usuario = self.service.iniciar_sesion(correo, password)
                self.usuario_actual = usuario
                self.query_one("#input-pass", Input).value = ""
                estado.update(
                    f"[green][OK][/green] Sesión iniciada como [b]{usuario.nombre}[/b] "
                    f"({usuario.rol.value})."
                )
                if usuario.rol == Rol.ADMIN:
                    self.push_screen(AdminScreen(self.service, usuario))
                else:
                    self.push_screen(ClienteScreen(self.service, usuario))
            elif self.modo_actual in ("registro_cliente", "registro_admin"):
                if password != pass2:
                    raise ValueError("Las contraseñas no coinciden.")
                rol = Rol.ADMIN if self.modo_actual == "registro_admin" else Rol.CLIENTE
                nuevo = self.service.registrar_usuario(
                    nombre=nombre,
                    correo=correo,
                    password_plana=password,
                    rol=rol,
                )
                self.query_one("#input-pass", Input).value = ""
                self.query_one("#input-pass2", Input).value = ""
                self._refrescar_estado_admin()
                estado.update(
                    f"[green][OK][/green] Usuario [b]{nuevo.nombre}[/b] ({nuevo.rol.value}) "
                    "registrado correctamente."
                )
                self._aplicar_modo("login")
        except Exception as exc:
            estado.update(f"[yellow][Aviso][/yellow] {_mensaje_amigable(exc)}")


if __name__ == "__main__":
    ViajesAventuraTUI().run()