from __future__ import annotations

import getpass
from decimal import Decimal
from typing import Optional

from mysql.connector import Error as MySQLError

from models import Destino, Paquete, Rol, Usuario
from security import validate_date_range, validate_non_negative_decimal
from services import BusinessRuleError, SecurityError, TravelService


def pedir_entero(mensaje: str) -> int:
    raw = input(mensaje).strip()
    if not raw.isdigit() and not (raw.startswith("-") and raw[1:].isdigit()):
        raise ValueError("Debes ingresar un número entero válido.")
    return int(raw)


def pedir_ids_destinos(mensaje: str) -> list[int]:
    raw = input(mensaje).strip()
    if not raw:
        raise ValueError("Debes ingresar al menos un ID de destino.")
    partes = [p.strip() for p in raw.split(",") if p.strip()]
    ids: list[int] = []
    for p in partes:
        if not p.isdigit():
            raise ValueError(f"ID de destino inválido: '{p}'. Usa números separados por coma.")
        ids.append(int(p))
    return ids


def mostrar_destinos(destinos: list[Destino]) -> None:
    if not destinos:
        print("\n[No hay destinos registrados]")
        return
    print("\n--- DESTINOS ---")
    for d in destinos:
        estado = "ACTIVO" if d.activo else "INACTIVO"
        print(
            f"[{d.id_destino}] {d.nombre} | Ubicación: {d.ubicacion} | "
            f"Costo base: ${d.costo_base:,.2f} | {estado}"
        )
        print(f"    Descripción: {d.descripcion}")


def mostrar_paquetes(paquetes: list[Paquete], service: TravelService) -> None:
    if not paquetes:
        print("\n[No hay paquetes registrados]")
        return
    print("\n--- PAQUETES TURÍSTICOS ---")
    for p in paquetes:
        estado = "ACTIVO" if p.estado else "INACTIVO"
        precio_unit = p.calcular_costo(service)
        destinos_str = (
            ", ".join(f"{d.nombre} (${d.costo_base:,.2f})" for d in p.destinos)
            or "Sin destinos"
        )
        print(
            f"[{p.id_paquete}] {p.nombre} | {p.fecha_inicio} a {p.fecha_fin} | "
            f"Cupos: {p.cupo_disponible}/{p.cupo_maximo} | Precio/persona: ${precio_unit:,.2f} | {estado}"
        )
        print(f"    Destinos incluidos: {destinos_str}")
        print(f"    Descripción: {p.descripcion}")


def flujo_calculadora(service: TravelService) -> None:
    destinos = service.listar_destinos(solo_activos=True)
    mostrar_destinos(destinos)
    if not destinos:
        return
    print(
        "\nNota: cada destino/servicio se cotiza según su costo base (por día o por actividad/servicio)."
    )
    ids = pedir_ids_destinos("Ingresa los IDs de destinos/servicios separados por coma (ej. 1,2): ")
    dias_raw = input("Cantidad de días/noches [1]: ").strip()
    dias = int(dias_raw) if dias_raw else 1
    personas = pedir_entero("Cantidad de personas: ")

    cotizacion = service.calcular_cotizacion_destinos(ids, personas, dias=dias)

    print("\n=== RESULTADO CALCULADORA DE COSTOS ===")
    for d in cotizacion["destinos"]:
        print(f"  - {d.nombre} ({d.ubicacion}): ${d.costo_base:,.2f}")
    print(f"Suma servicios (1 día):      ${cotizacion['subtotal_servicios']:,.2f}")
    print(f"Días / noches aplicados:     {cotizacion['dias']}")
    print(f"Precio unitario ({cotizacion['dias']}d): ${cotizacion['precio_unitario']:,.2f}")
    print(f"Cantidad de personas:        {cotizacion['cantidad_personas']}")
    print(f"COSTO TOTAL ESTIMADO:        ${cotizacion['costo_total']:,.2f}")


def menu_cliente(service: TravelService, usuario: Usuario) -> None:
    while True:
        print(f"\n================ MENÚ CLIENTE ({usuario.nombre}) ================")
        print("1. Ver paquetes turísticos disponibles")
        print("2. Calculadora de costos por destinos")
        print("3. Realizar una reserva")
        print("4. Consultar mi historial de reservas")
        print("5. Cancelar una reserva propia")
        print("0. Cerrar sesión")
        opcion = input("Selecciona una opción: ").strip()

        try:
            if opcion == "1":
                paquetes = service.listar_paquetes(solo_activos=True)
                mostrar_paquetes(paquetes, service)

            elif opcion == "2":
                flujo_calculadora(service)

            elif opcion == "3":
                paquetes = service.listar_paquetes(solo_activos=True)
                mostrar_paquetes(paquetes, service)
                if not paquetes:
                    continue
                id_paquete = pedir_entero("\nID del paquete a reservar: ")
                personas = pedir_entero("Cantidad de personas: ")
                assert usuario.id_usuario is not None
                reserva = service.crear_reserva(id_paquete, usuario.id_usuario, personas)
                print(
                    f"\n[OK] Reserva #{reserva.id_reserva} creada en estado {reserva.estado.value}. "
                    f"Cupos descontados: {reserva.cantidad_personas}. "
                    f"Total: ${reserva.costo_total:,.2f}"
                )

            elif opcion == "4":
                historial = usuario.consultar_historial(service)
                if not historial:
                    print("\n[Aún no tienes reservas registradas]")
                else:
                    print("\n--- MI HISTORIAL DE RESERVAS ---")
                    for r in historial:
                        print(
                            f"Reserva #{r['id_reserva']} | Paquete: {r['paquete']} | "
                            f"Fecha: {r['fecha_reserva']} | Personas: {r['cantidad_personas']} | "
                            f"Unitario: ${Decimal(str(r['precio_unitario'])):,.2f} | "
                            f"Total: ${Decimal(str(r['costo_total'])):,.2f} | Estado: {r['estado']}"
                        )

            elif opcion == "5":
                id_reserva = pedir_entero("ID de tu reserva a cancelar: ")
                assert usuario.id_usuario is not None
                res = service.cancelar_reserva(id_reserva, actor_id=usuario.id_usuario)
                print(
                    f"\n[OK] Reserva #{res.id_reserva} marcada como {res.estado.value}. "
                    f"Se reintegraron {res.cantidad_personas} cupos al paquete."
                )

            elif opcion == "0":
                print("Sesión cerrada.")
                break
            else:
                print("Opción no válida.")
        except (ValueError, BusinessRuleError, SecurityError) as exc:
            print(f"\n[Aviso] {exc}")
        except MySQLError:
            print("\n[Error] No se pudo completar la operación en la base de datos.")


def menu_admin(service: TravelService, admin: Usuario) -> None:
    assert admin.id_usuario is not None
    while True:
        print(f"\n================ MENÚ ADMIN ({admin.nombre}) ================")
        print("1. Listar destinos (todos)")
        print("2. Crear destino")
        print("3. Modificar destino")
        print("4. Desactivar destino")
        print("5. Listar paquetes (todos)")
        print("6. Crear paquete turístico")
        print("7. Modificar paquete turístico")
        print("8. Desactivar paquete turístico")
        print("9. Calculadora de costos por destinos")
        print("10. Ver todas las reservas")
        print("11. Confirmar reserva (PENDIENTE -> CONFIRMADA)")
        print("12. Cancelar reserva (reintegra cupos)")
        print("13. Ver registro de auditoría de seguridad")
        print("0. Cerrar sesión")
        opcion = input("Selecciona una opción: ").strip()

        try:
            if opcion == "1":
                mostrar_destinos(service.listar_destinos(solo_activos=False))

            elif opcion == "2":
                nombre = input("Nombre del destino: ")
                descripcion = input("Descripción: ")
                ubicacion = input("Ubicación: ")
                costo = validate_non_negative_decimal(input("Costo base: "), "Costo base")
                nuevo = Destino(None, nombre, descripcion, ubicacion, costo, True).crear(
                    service, actor_id=admin.id_usuario
                )
                print(f"\n[OK] Destino #{nuevo.id_destino} '{nuevo.nombre}' creado.")

            elif opcion == "3":
                mostrar_destinos(service.listar_destinos(solo_activos=False))
                id_dest = pedir_entero("\nID del destino a modificar: ")
                actual = service.obtener_destino_por_id(id_dest)
                if not actual:
                    print("Destino no encontrado.")
                    continue
                nombre = input(f"Nuevo nombre [{actual.nombre}]: ").strip() or actual.nombre
                desc = (
                    input(f"Nueva descripción [{actual.descripcion}]: ").strip()
                    or actual.descripcion
                )
                ubic = (
                    input(f"Nueva ubicación [{actual.ubicacion}]: ").strip() or actual.ubicacion
                )
                costo_raw = input(f"Nuevo costo base [{actual.costo_base}]: ").strip()
                costo = (
                    validate_non_negative_decimal(costo_raw, "Costo base")
                    if costo_raw
                    else actual.costo_base
                )
                actual.modificar(
                    service,
                    nombre=nombre,
                    descripcion=desc,
                    ubicacion=ubic,
                    costo_base=costo,
                    actor_id=admin.id_usuario,
                )
                print(f"\n[OK] Destino #{id_dest} actualizado.")

            elif opcion == "4":
                mostrar_destinos(service.listar_destinos(solo_activos=True))
                id_dest = pedir_entero("\nID del destino a desactivar: ")
                service.desactivar_destino(id_dest, actor_id=admin.id_usuario)
                print(f"\n[OK] Destino #{id_dest} desactivado.")

            elif opcion == "5":
                mostrar_paquetes(service.listar_paquetes(solo_activos=False), service)

            elif opcion == "6":
                mostrar_destinos(service.listar_destinos(solo_activos=True))
                nombre = input("\nNombre del paquete: ")
                descripcion = input("Descripción: ")
                f_ini, f_fin = validate_date_range(
                    input("Fecha inicio (YYYY-MM-DD): "),
                    input("Fecha fin (YYYY-MM-DD): "),
                )
                cupo_max = pedir_entero("Cupo máximo: ")
                ids_dest = pedir_ids_destinos("IDs de destinos incluidos (ej. 1,2): ")
                pkg = Paquete(
                    None, nombre, descripcion, f_ini, f_fin, cupo_max, cupo_max, True
                ).crear(service, ids_destinos=ids_dest, actor_id=admin.id_usuario)
                precio = pkg.calcular_costo(service)
                print(
                    f"\n[OK] Paquete #{pkg.id_paquete} '{pkg.nombre}' creado. "
                    f"Costo unitario calculado: ${precio:,.2f}"
                )

            elif opcion == "7":
                mostrar_paquetes(service.listar_paquetes(solo_activos=False), service)
                id_pkg = pedir_entero("\nID del paquete a modificar: ")
                actual = service.obtener_paquete_por_id(id_pkg)
                if not actual:
                    print("Paquete no encontrado.")
                    continue
                nombre = input(f"Nuevo nombre [{actual.nombre}]: ").strip() or actual.nombre
                desc = (
                    input(f"Nueva descripción [{actual.descripcion}]: ").strip()
                    or actual.descripcion
                )
                f_ini_raw = input(f"Nueva fecha inicio [{actual.fecha_inicio}]: ").strip()
                f_fin_raw = input(f"Nueva fecha fin [{actual.fecha_fin}]: ").strip()
                f_ini, f_fin = validate_date_range(
                    f_ini_raw or actual.fecha_inicio,
                    f_fin_raw or actual.fecha_fin,
                )
                cupo_raw = input(f"Nuevo cupo máximo [{actual.cupo_maximo}]: ").strip()
                cupo_max = int(cupo_raw) if cupo_raw else actual.cupo_maximo

                cambiar_dest = input("¿Actualizar destinos asociados? (s/n): ").strip().lower()
                ids_dest: Optional[list[int]] = None
                if cambiar_dest == "s":
                    mostrar_destinos(service.listar_destinos(solo_activos=True))
                    ids_dest = pedir_ids_destinos("Nuevos IDs de destinos (ej. 1,3): ")

                actual.modificar(
                    service,
                    nombre=nombre,
                    descripcion=desc,
                    fecha_inicio=f_ini,
                    fecha_fin=f_fin,
                    cupo_maximo=cupo_max,
                    ids_destinos=ids_dest,
                    actor_id=admin.id_usuario,
                )
                print(f"\n[OK] Paquete #{id_pkg} actualizado.")

            elif opcion == "8":
                mostrar_paquetes(service.listar_paquetes(solo_activos=True), service)
                id_pkg = pedir_entero("\nID del paquete a desactivar: ")
                service.desactivar_paquete(id_pkg, actor_id=admin.id_usuario)
                print(f"\n[OK] Paquete #{id_pkg} desactivado.")

            elif opcion == "9":
                flujo_calculadora(service)

            elif opcion == "10":
                reservas = service.listar_todas_reservas(admin.id_usuario)
                if not reservas:
                    print("\n[No hay reservas registradas]")
                else:
                    print("\n--- TODAS LAS RESERVAS ---")
                    for r in reservas:
                        print(
                            f"#{r['id_reserva']} | Cliente: {r['cliente']} ({r['correo']}) | "
                            f"Paquete: {r['paquete']} | Personas: {r['cantidad_personas']} | "
                            f"Total: ${Decimal(str(r['costo_total'])):,.2f} | Estado: {r['estado']}"
                        )

            elif opcion == "11":
                id_res = pedir_entero("ID de la reserva a confirmar: ")
                res = service.confirmar_reserva(id_res, actor_id=admin.id_usuario)
                print(f"\n[OK] Reserva #{res.id_reserva} confirmada ({res.estado.value}).")

            elif opcion == "12":
                id_res = pedir_entero("ID de la reserva a cancelar: ")
                res = service.cancelar_reserva(id_res, actor_id=admin.id_usuario)
                print(
                    f"\n[OK] Reserva #{res.id_reserva} cancelada ({res.estado.value}). "
                    f"Cupos reintegrados: {res.cantidad_personas}."
                )

            elif opcion == "13":
                eventos = service.listar_auditoria(admin.id_usuario, limit=30)
                print("\n--- AUDITORÍA DE SEGURIDAD (ÚLTIMOS 30 EVENTOS) ---")
                for ev in eventos:
                    actor = ev["usuario"] or "ANÓNIMO/SISTEMA"
                    print(
                        f"[{ev['id_evento']}] {ev['fecha_hora']} | {actor} | "
                        f"{ev['accion']} -> {ev['detalle']}"
                    )

            elif opcion == "0":
                print("Sesión de administrador cerrada.")
                break
            else:
                print("Opción no válida.")
        except (ValueError, BusinessRuleError, SecurityError) as exc:
            print(f"\n[Aviso] {exc}")
        except MySQLError:
            print("\n[Error] Error de base de datos al procesar la solicitud.")

def main() -> None:
    service = TravelService()
    print("====================================================")
    print("   VIAJES AVENTURA - SISTEMA DE GESTIÓN SEGURA     ")
    print("====================================================")

    while True:
        try:
            hay_admin = service.existe_admin()
        except MySQLError:
            print(
                "\n[Error] No se pudo conectar con MySQL. Verifica que el servidor esté activo "
                "y las variables MYSQL_HOST, MYSQL_USER, MYSQL_PASSWORD y MYSQL_DATABASE."
            )
            return

        print("\n--- MENÚ PRINCIPAL ---")
        opciones: dict[str, str] = {}
        idx = 1

        opciones[str(idx)] = "login"
        print(f"{idx}. Iniciar sesión")
        idx += 1

        opciones[str(idx)] = "registro_cliente"
        print(f"{idx}. Registrarse como Cliente")
        idx += 1

        if not hay_admin:
            opciones[str(idx)] = "registro_admin"
            print(f"{idx}. Registrar Administrador inicial")
            idx += 1

        opciones[str(idx)] = "calculadora"
        print(f"{idx}. Calculadora rápida de costos (simulador)")
        idx += 1

        print("0. Salir")
        seleccion = input("Selecciona una opción: ").strip()

        if seleccion == "0":
            print("Hasta pronto.")
            break

        accion = opciones.get(seleccion)
        if not accion:
            print("Opción no válida.")
            continue

        try:
            if accion == "login":
                correo = input("Correo: ")
                password = getpass.getpass("Contraseña: ")
                usuario = service.iniciar_sesion(correo, password)
                print(f"\nBienvenido/a, {usuario.nombre} (Rol: {usuario.rol.value}).")
                if usuario.rol == Rol.ADMIN:
                    menu_admin(service, usuario)
                else:
                    menu_cliente(service, usuario)

            elif accion == "registro_cliente":
                nombre = input("Nombre completo: ")
                correo = input("Correo electrónico: ")
                print(
                    "Requisitos contraseña: 8-72 caracteres, al menos 1 mayúscula, "
                    "1 minúscula y 1 número."
                )
                password = getpass.getpass("Contraseña: ")
                confirm = getpass.getpass("Confirmar contraseña: ")
                if password != confirm:
                    raise ValueError("Las contraseñas no coinciden.")
                nuevo = Usuario(None, nombre, correo, "", Rol.CLIENTE, True).registrarse(
                    service, password
                )
                print(f"\n[OK] Cuenta creada para {nuevo.nombre}. Ya puedes iniciar sesión.")

            elif accion == "registro_admin":
                nombre = input("Nombre del administrador: ")
                correo = input("Correo del administrador: ")
                print(
                    "Requisitos contraseña: 8-72 caracteres, al menos 1 mayúscula, "
                    "1 minúscula y 1 número."
                )
                password = getpass.getpass("Contraseña: ")
                confirm = getpass.getpass("Confirmar contraseña: ")
                if password != confirm:
                    raise ValueError("Las contraseñas no coinciden.")
                admin = Usuario(None, nombre, correo, "", Rol.ADMIN, True).registrarse(
                    service, password
                )
                print(
                    f"\n[OK] Administrador inicial '{admin.nombre}' registrado. "
                    "Inicia sesión con la opción 1."
                )

            elif accion == "calculadora":
                flujo_calculadora(service)

        except (ValueError, BusinessRuleError, SecurityError) as exc:
            print(f"\n[Aviso] {exc}")
        except MySQLError:
            print("\n[Error] No se pudo completar la operación en la base de datos.")

if __name__ == "__main__":
    main()