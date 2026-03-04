# module_database.py — Base de datos SQLite RODAVI BAR
# REGLA: Nada se borra. Todo queda grabado para auditoría.
import sqlite3
import os
import sys
import json

from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from config import DB_PATH

def get_connection():
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def init_database():
    conn = get_connection()
    c = conn.cursor()

    # ── TABLAS EXISTENTES ──────────────────────────────────────────────────────

    # Usuarios (nunca se eliminan, solo se desactivan)
    c.execute('''CREATE TABLE IF NOT EXISTS usuarios (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        telegram_id TEXT UNIQUE NOT NULL,
        nombre TEXT,
        rol TEXT DEFAULT 'cliente',
        activo INTEGER DEFAULT 1,
        cedula TEXT,
        direccion TEXT,
        ubicacion_lat REAL,
        ubicacion_lon REAL,
        fecha_registro TEXT DEFAULT CURRENT_TIMESTAMP,
        preferencias TEXT DEFAULT '{}',
        datos_facturacion TEXT DEFAULT '{}'
    )''')

    # Pedidos
    c.execute('''CREATE TABLE IF NOT EXISTS pedidos (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        numero_orden TEXT UNIQUE,
        telegram_cliente TEXT,
        items TEXT,
        total REAL,
        tipo TEXT,
        estado TEXT DEFAULT 'pendiente',
        metodo_pago TEXT,
        comprobante_file_id TEXT,
        tiempo_estimado INTEGER,
        telegram_delivery TEXT,
        telegram_empleado TEXT,
        fecha_creacion TEXT DEFAULT CURRENT_TIMESTAMP,
        fecha_despacho TEXT,
        fecha_entrega TEXT
    )''')

    # Conversaciones completas para auditoría
    c.execute('''CREATE TABLE IF NOT EXISTS conversaciones (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        telegram_id TEXT,
        rol TEXT,
        mensaje TEXT,
        es_bot INTEGER DEFAULT 0,
        timestamp TEXT DEFAULT CURRENT_TIMESTAMP
    )''')

    # Evaluaciones de clientes
    c.execute('''CREATE TABLE IF NOT EXISTS evaluaciones (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        numero_orden TEXT,
        telegram_cliente TEXT,
        puntuacion_producto INTEGER,
        puntuacion_servicio INTEGER,
        puntuacion_delivery INTEGER,
        resena TEXT,
        timestamp TEXT DEFAULT CURRENT_TIMESTAMP
    )''')

    # Pagos
    c.execute('''CREATE TABLE IF NOT EXISTS pagos (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        numero_orden TEXT,
        metodo TEXT,
        valor REAL,
        comprobante_id TEXT,
        estado TEXT DEFAULT 'pendiente',
        confirmado_por TEXT,
        timestamp TEXT DEFAULT CURRENT_TIMESTAMP
    )''')

    # Auditoría de acciones sensibles — nunca se borra
    c.execute('''CREATE TABLE IF NOT EXISTS auditoria (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        telegram_id TEXT,
        rol TEXT,
        accion TEXT,
        detalle TEXT,
        timestamp TEXT DEFAULT CURRENT_TIMESTAMP
    )''')

    # Control de rate limiting (anti-spam)
    c.execute('''CREATE TABLE IF NOT EXISTS rate_limit (
        telegram_id TEXT PRIMARY KEY,
        contador INTEGER DEFAULT 0,
        ventana_inicio TEXT,
        bloqueado_hasta TEXT
    )''')

    # ── TABLAS NUEVAS ──────────────────────────────────────────────────────────

    # Horarios del local — editables por admin desde Telegram sin tocar código.
    # Se inicializan con los horarios actuales del negocio.
    # dias válidos: lunes, martes, miercoles, jueves, viernes, sabado, domingo, feriado
    c.execute('''CREATE TABLE IF NOT EXISTS horarios (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        dia TEXT UNIQUE NOT NULL,
        hora_apertura TEXT NOT NULL,
        hora_cierre TEXT NOT NULL,
        activo INTEGER DEFAULT 1,
        modificado_por TEXT,
        fecha_modificacion TEXT DEFAULT CURRENT_TIMESTAMP
    )''')

    # Repartidores — registro de delivery disponibles para asignación.
    # Complementa la tabla usuarios (misma persona, datos adicionales de delivery).
    c.execute('''CREATE TABLE IF NOT EXISTS repartidores (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        telegram_id TEXT UNIQUE NOT NULL,
        nombre TEXT,
        vehiculo TEXT,
        placa TEXT,
        disponible INTEGER DEFAULT 1,
        entregas_activas INTEGER DEFAULT 0,
        fecha_registro TEXT DEFAULT CURRENT_TIMESTAMP
    )''')

    # Entregas — seguimiento detallado de cada entrega a domicilio.
    # Se crea una fila por cada pedido de tipo domicilio confirmado.
    c.execute('''CREATE TABLE IF NOT EXISTS entregas (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        numero_orden TEXT UNIQUE NOT NULL,
        telegram_delivery TEXT,
        precio_delivery REAL,
        estado TEXT DEFAULT 'asignada',
        direccion_cliente TEXT,
        ubicacion_lat REAL,
        ubicacion_lon REAL,
        fecha_asignacion TEXT DEFAULT CURRENT_TIMESTAMP,
        fecha_entrega TEXT
    )''')

    # Productos config — permite al admin cambiar precios y descripciones
    # sin tocar el código. Se sincroniza con menu.json al iniciar.
    c.execute('''CREATE TABLE IF NOT EXISTS productos_config (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        codigo TEXT UNIQUE NOT NULL,
        nombre TEXT NOT NULL,
        precio REAL NOT NULL,
        descripcion TEXT,
        categoria TEXT,
        activo INTEGER DEFAULT 1,
        modificado_por TEXT,
        fecha_modificacion TEXT DEFAULT CURRENT_TIMESTAMP
    )''')

    conn.commit()

    # Insertar horarios por defecto si la tabla está vacía
    _inicializar_horarios(c, conn)

    conn.close()
    print('✅ Base de datos inicializada correctamente')


def _inicializar_horarios(c, conn):
    """Inserta los horarios oficiales del negocio si aún no existen."""
    c.execute("SELECT COUNT(*) as total FROM horarios")
    if c.fetchone()["total"] > 0:
        return  # Ya están cargados, no sobreescribir

    horarios_default = [
        ("lunes",     "14:00", "22:00"),
        ("martes",    "14:00", "22:00"),
        ("miercoles", "14:00", "22:00"),
        ("jueves",    "14:00", "22:00"),
        ("viernes",   "14:00", "24:00"),
        ("sabado",    "14:00", "24:00"),
        ("domingo",   "14:00", "22:00"),
        ("feriado",   "14:00", "24:00"),
    ]
    conn.executemany(
        "INSERT INTO horarios (dia, hora_apertura, hora_cierre) VALUES (?, ?, ?)",
        horarios_default
    )
    conn.commit()
    print("✅ Horarios por defecto inicializados")


# ─────────────────────────────────────────────
# FUNCIONES EXISTENTES — sin cambios
# ─────────────────────────────────────────────

def guardar_evaluacion(numero_orden: str, telegram_cliente: str,
                       puntuacion_producto: int, puntuacion_servicio: int,
                       puntuacion_delivery: int = None, resena: str = None):
    """Guarda la evaluacion completa. Se mantiene por compatibilidad."""
    conn = get_connection()
    conn.execute(
        '''INSERT INTO evaluaciones
           (numero_orden, telegram_cliente, puntuacion_producto,
            puntuacion_servicio, puntuacion_delivery, resena)
           VALUES (?, ?, ?, ?, ?, ?)''',
        (numero_orden, telegram_cliente, puntuacion_producto,
         puntuacion_servicio, puntuacion_delivery, resena)
    )
    conn.commit()
    conn.close()
    print(f"[EVAL] Guardada orden {numero_orden}")

def guardar_puntuacion_parcial(numero_orden: str, telegram_cliente: str,
                                categoria: str, puntuacion: int):
    """Guarda cada puntuacion inmediatamente al presionar el boton de estrellas."""
    campos_validos = {
        "producto": "puntuacion_producto",
        "servicio": "puntuacion_servicio",
        "delivery": "puntuacion_delivery"
    }
    campo_db = campos_validos.get(categoria)
    if not campo_db:
        print(f"[EVAL] Categoria no valida: {categoria}")
        return
    conn = get_connection()
    c = conn.cursor()
    c.execute("SELECT id FROM evaluaciones WHERE numero_orden = ?", (numero_orden,))
    existe = c.fetchone()
    if existe:
        conn.execute(
            f"UPDATE evaluaciones SET {campo_db} = ? WHERE numero_orden = ?",
            (puntuacion, numero_orden)
        )
        print(f"[EVAL] Actualizado {categoria}={puntuacion} orden {numero_orden}")
    else:
        conn.execute(
            f"INSERT INTO evaluaciones (numero_orden, telegram_cliente, {campo_db}) VALUES (?, ?, ?)",
            (numero_orden, telegram_cliente, puntuacion)
        )
        print(f"[EVAL] Creado registro {categoria}={puntuacion} orden {numero_orden}")
    conn.commit()
    conn.close()

def agregar_resena(numero_orden: str, resena: str):
    """Agrega la resena final a una evaluacion ya guardada en la BD."""
    conn = get_connection()
    conn.execute(
        "UPDATE evaluaciones SET resena = ? WHERE numero_orden = ?",
        (resena, numero_orden)
    )
    conn.commit()
    conn.close()
    print(f"[EVAL] Resena guardada orden {numero_orden}")


def get_evaluacion(numero_orden: str) -> dict | None:
    """
    Devuelve la evaluación completa de una orden como diccionario.
    Retorna None si no existe.

    Usado por main_bot.py para enviar al admin el resumen de evaluación
    después de que el cliente termine (especialmente en casos de inconforme).
    """
    conn = get_connection()
    c = conn.cursor()
    c.execute(
        "SELECT * FROM evaluaciones WHERE numero_orden = ?",
        (numero_orden,)
    )
    row = c.fetchone()
    conn.close()
    if row:
        return dict(row)
    return None


# ─────────────────────────────────────────────
# FUNCIONES NUEVAS — horarios
# ─────────────────────────────────────────────

def get_horarios() -> list[dict]:
    """Devuelve todos los horarios del local ordenados por día."""
    orden = ["lunes","martes","miercoles","jueves","viernes","sabado","domingo","feriado"]
    conn = get_connection()
    c = conn.cursor()
    c.execute("SELECT * FROM horarios ORDER BY id")
    rows = [dict(r) for r in c.fetchall()]
    conn.close()
    # Ordenar según la semana
    rows.sort(key=lambda x: orden.index(x["dia"]) if x["dia"] in orden else 99)
    return rows

def get_horario_dia(dia: str) -> dict | None:
    """Devuelve el horario de un día específico."""
    conn = get_connection()
    c = conn.cursor()
    c.execute("SELECT * FROM horarios WHERE dia = ?", (dia.lower(),))
    row = c.fetchone()
    conn.close()
    return dict(row) if row else None

def actualizar_horario(dia: str, hora_apertura: str, hora_cierre: str,
                       modificado_por: str) -> bool:
    """
    Actualiza el horario de un día. No borra el registro anterior.
    Devuelve True si se actualizó, False si el día no existe.
    """
    from datetime import datetime
    conn = get_connection()
    c = conn.cursor()
    c.execute("SELECT id FROM horarios WHERE dia = ?", (dia.lower(),))
    if not c.fetchone():
        conn.close()
        return False
    conn.execute(
        """UPDATE horarios
           SET hora_apertura = ?, hora_cierre = ?,
               modificado_por = ?, fecha_modificacion = ?
           WHERE dia = ?""",
        (hora_apertura, hora_cierre,
         str(modificado_por), datetime.now().isoformat(), dia.lower())
    )
    conn.commit()
    conn.close()
    return True


# ─────────────────────────────────────────────
# FUNCIONES NUEVAS — repartidores
# ─────────────────────────────────────────────

def registrar_repartidor(telegram_id: str, nombre: str,
                          vehiculo: str = None, placa: str = None) -> bool:
    """
    Registra un nuevo repartidor. Si ya existe lo reactiva.
    Devuelve True si se creó/reactivó correctamente.
    """
    conn = get_connection()
    c = conn.cursor()
    c.execute("SELECT id FROM repartidores WHERE telegram_id = ?", (str(telegram_id),))
    existe = c.fetchone()
    if existe:
        conn.execute(
            "UPDATE repartidores SET disponible = 1, nombre = ?, vehiculo = ?, placa = ? "
            "WHERE telegram_id = ?",
            (nombre, vehiculo, placa, str(telegram_id))
        )
    else:
        conn.execute(
            "INSERT INTO repartidores (telegram_id, nombre, vehiculo, placa) "
            "VALUES (?, ?, ?, ?)",
            (str(telegram_id), nombre, vehiculo, placa)
        )
    conn.commit()
    conn.close()
    return True

def get_repartidor(telegram_id: str) -> dict | None:
    """Devuelve los datos de un repartidor por su telegram_id."""
    conn = get_connection()
    c = conn.cursor()
    c.execute("SELECT * FROM repartidores WHERE telegram_id = ?", (str(telegram_id),))
    row = c.fetchone()
    conn.close()
    return dict(row) if row else None

def get_repartidores_disponibles() -> list[dict]:
    """
    Devuelve repartidores activos ordenados por carga (menos entregas primero).
    Usado por module_delivery.py para asignación automática.
    """
    conn = get_connection()
    c = conn.cursor()
    c.execute(
        "SELECT * FROM repartidores WHERE disponible = 1 "
        "ORDER BY entregas_activas ASC"
    )
    rows = [dict(r) for r in c.fetchall()]
    conn.close()
    return rows

def actualizar_disponibilidad_repartidor(telegram_id: str,
                                          disponible: bool) -> None:
    """Activa o desactiva un repartidor sin borrarlo."""
    conn = get_connection()
    conn.execute(
        "UPDATE repartidores SET disponible = ? WHERE telegram_id = ?",
        (1 if disponible else 0, str(telegram_id))
    )
    conn.commit()
    conn.close()

def incrementar_entregas_activas(telegram_id: str, delta: int = 1) -> None:
    """Suma o resta del contador de entregas activas del repartidor."""
    conn = get_connection()
    conn.execute(
        "UPDATE repartidores SET entregas_activas = MAX(0, entregas_activas + ?) "
        "WHERE telegram_id = ?",
        (delta, str(telegram_id))
    )
    conn.commit()
    conn.close()


# ─────────────────────────────────────────────
# FUNCIONES NUEVAS — entregas
# ─────────────────────────────────────────────

def crear_entrega(numero_orden: str, telegram_delivery: str,
                  direccion: str, lat: float = None,
                  lon: float = None) -> bool:
    """Crea el registro de entrega al confirmar asignación de delivery."""
    conn = get_connection()
    try:
        conn.execute(
            """INSERT INTO entregas
               (numero_orden, telegram_delivery, direccion_cliente,
                ubicacion_lat, ubicacion_lon)
               VALUES (?, ?, ?, ?, ?)""",
            (numero_orden, str(telegram_delivery), direccion, lat, lon)
        )
        conn.commit()
        return True
    except Exception as e:
        print(f"[DB] Error creando entrega: {e}")
        return False
    finally:
        conn.close()

def actualizar_estado_entrega(numero_orden: str, nuevo_estado: str,
                               precio: float = None) -> None:
    """
    Actualiza el estado de una entrega.
    estados válidos: asignada → en_camino → entregada
    """
    from datetime import datetime
    conn = get_connection()
    if nuevo_estado == "entregada":
        conn.execute(
            "UPDATE entregas SET estado = ?, fecha_entrega = ? WHERE numero_orden = ?",
            (nuevo_estado, datetime.now().isoformat(), numero_orden)
        )
    elif precio is not None:
        conn.execute(
            "UPDATE entregas SET estado = ?, precio_delivery = ? WHERE numero_orden = ?",
            (nuevo_estado, precio, numero_orden)
        )
    else:
        conn.execute(
            "UPDATE entregas SET estado = ? WHERE numero_orden = ?",
            (nuevo_estado, numero_orden)
        )
    conn.commit()
    conn.close()

def get_entrega(numero_orden: str) -> dict | None:
    """Devuelve los datos de una entrega por número de orden."""
    conn = get_connection()
    c = conn.cursor()
    c.execute("SELECT * FROM entregas WHERE numero_orden = ?", (numero_orden,))
    row = c.fetchone()
    conn.close()
    return dict(row) if row else None


# ─────────────────────────────────────────────
# FUNCIONES NUEVAS — productos_config
# ─────────────────────────────────────────────

def get_productos_config(solo_activos: bool = True) -> list[dict]:
    """
    Devuelve los productos de la BD.
    Si solo_activos=True, solo los que están disponibles.
    """
    conn = get_connection()
    c = conn.cursor()
    if solo_activos:
        c.execute("SELECT * FROM productos_config WHERE activo = 1 ORDER BY categoria, nombre")
    else:
        c.execute("SELECT * FROM productos_config ORDER BY categoria, nombre")
    rows = [dict(r) for r in c.fetchall()]
    conn.close()
    return rows

def get_producto_config(codigo: str) -> dict | None:
    """Devuelve la configuración de un producto por su código."""
    conn = get_connection()
    c = conn.cursor()
    c.execute("SELECT * FROM productos_config WHERE codigo = ?", (codigo,))
    row = c.fetchone()
    conn.close()
    return dict(row) if row else None

def actualizar_precio_producto(codigo: str, nuevo_precio: float,
                                modificado_por: str) -> bool:
    """
    Actualiza el precio de un producto.
    Devuelve True si se actualizó, False si el código no existe.
    """
    from datetime import datetime
    conn = get_connection()
    c = conn.cursor()
    c.execute("SELECT id FROM productos_config WHERE codigo = ?", (codigo,))
    if not c.fetchone():
        conn.close()
        return False
    conn.execute(
        """UPDATE productos_config
           SET precio = ?, modificado_por = ?, fecha_modificacion = ?
           WHERE codigo = ?""",
        (nuevo_precio, str(modificado_por), datetime.now().isoformat(), codigo)
    )
    conn.commit()
    conn.close()
    return True

def actualizar_descripcion_producto(codigo: str, nueva_descripcion: str,
                                     modificado_por: str) -> bool:
    """Actualiza la descripción/ingredientes de un producto."""
    from datetime import datetime
    conn = get_connection()
    c = conn.cursor()
    c.execute("SELECT id FROM productos_config WHERE codigo = ?", (codigo,))
    if not c.fetchone():
        conn.close()
        return False
    conn.execute(
        """UPDATE productos_config
           SET descripcion = ?, modificado_por = ?, fecha_modificacion = ?
           WHERE codigo = ?""",
        (nueva_descripcion, str(modificado_por), datetime.now().isoformat(), codigo)
    )
    conn.commit()
    conn.close()
    return True

def activar_desactivar_producto(codigo: str, activo: bool,
                                 modificado_por: str) -> bool:
    """Activa o desactiva un producto sin borrarlo."""
    from datetime import datetime
    conn = get_connection()
    c = conn.cursor()
    c.execute("SELECT id FROM productos_config WHERE codigo = ?", (codigo,))
    if not c.fetchone():
        conn.close()
        return False
    conn.execute(
        """UPDATE productos_config
           SET activo = ?, modificado_por = ?, fecha_modificacion = ?
           WHERE codigo = ?""",
        (1 if activo else 0, str(modificado_por), datetime.now().isoformat(), codigo)
    )
    conn.commit()
    conn.close()
    return True

def sincronizar_productos_desde_menu(menu_path: str = None) -> int:
    """
    Carga los productos desde menu.json a productos_config si no existen aún.
    Solo inserta productos nuevos, nunca sobreescribe precios editados por admin.
    Devuelve la cantidad de productos insertados.
    """
    import json
    from config import MENU_PATH
    ruta = menu_path or MENU_PATH
    if not os.path.exists(ruta):
        print(f"[DB] menu.json no encontrado en {ruta}")
        return 0

    with open(ruta, "r", encoding="utf-8") as f:
        menu = json.load(f)

    conn = get_connection()
    c = conn.cursor()
    insertados = 0

    for categoria, productos in menu.items():
        if not isinstance(productos, list):
            continue
        for p in productos:
            codigo = p.get("codigo") or _generar_codigo(p.get("nombre", ""), categoria)
            c.execute("SELECT id FROM productos_config WHERE codigo = ?", (codigo,))
            if c.fetchone():
                continue  # Ya existe, no sobreescribir
            conn.execute(
                """INSERT INTO productos_config
                   (codigo, nombre, precio, descripcion, categoria)
                   VALUES (?, ?, ?, ?, ?)""",
                (codigo, p.get("nombre", ""), p.get("precio", 0),
                 p.get("descripcion", ""), categoria)
            )
            insertados += 1

    conn.commit()
    conn.close()
    print(f"[DB] Sincronizados {insertados} productos desde menu.json")
    return insertados

def _generar_codigo(nombre: str, categoria: str) -> str:
    """Genera un código simple a partir del nombre y categoría del producto."""
    import re
    base = f"{categoria}_{nombre}".lower()
    base = re.sub(r'[^a-z0-9_]', '_', base)
    base = re.sub(r'_+', '_', base).strip('_')
    return base[:50]


if __name__ == '__main__':
    init_database()
    print("\n📋 Horarios cargados:")
    for h in get_horarios():
        estado = "✅" if h["activo"] else "❌"
        print(f"  {estado} {h['dia']:12} {h['hora_apertura']} - {h['hora_cierre']}")
