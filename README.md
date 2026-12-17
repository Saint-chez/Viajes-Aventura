VIAJES AVENTURA

Sistema de gestion de reservas turisticas en linea de comandos (CLI) desarrollado en Python con persistencia en MySQL, validacion de entradas, hashing de contrasenas con bcrypt, operaciones transaccionales y registro de auditoria.

CARACTERISTICAS PRINCIPALES

1. Autenticacion y roles (ADMIN / CLIENTE): contrasenas validadas y hasheadas con bcrypt; el registro inicial de administrador solo aparece cuando aun no existe un administrador en el sistema.
2. Gestion de catalogo: creacion, edicion, listado y desactivacion de destinos/servicios y paquetes turisticos (relacion muchos a muchos mediante paquete_destino).
3. Reservas transaccionales: descuento y reintegro atomico de cupos al crear o cancelar reservas, ademas de confirmacion por parte de administracion.
4. Calculadora de costos: cotizacion por combinacion de destinos/servicios, cantidad de dias/noches y numero de personas.
5. Auditoria de seguridad: registro cronologico de eventos relevantes (mas recientes primero) consultable por administradores.

SUPUESTO DE CALCULO DE TARIFAS

- El costo_base de cada destino representa la tarifa base por dia o por servicio/actividad (por ejemplo, alojamiento, comida, restaurante o entrada a un evento).
- En la calculadora de costos, la suma de servicios seleccionados se multiplica por la cantidad de dias/noches (por defecto 1) y luego por la cantidad de personas.

REQUISITOS Y EJECUCION

1. Crear y activar el entorno virtual e instalar dependencias:
   python3 -m venv .venv
   source .venv/bin/activate
   pip install -r requirements.txt

2. Preparar la base de datos en MySQL (viajes_aventura) con sus tablas (usuarios, destinos, paquetes, paquete_destino, reservas, auditoria).

3. Exportar las variables de entorno en la terminal antes de iniciar:
   export MYSQL_HOST="localhost"
   export MYSQL_PORT="3306"
   export MYSQL_USER="root"
   export MYSQL_PASSWORD="tu_password"
   export MYSQL_DATABASE="viajes_aventura"

4. Ejecutar la aplicacion:
   python main.py