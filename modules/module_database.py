# module_database.py — Base de datos SQLite RODAVI BAR
# REGLA: Nada se borra. Todo queda grabado para auditoría.
import sqlite3
import os
import sys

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

    conn.commit()
    conn.close()
    print('✅ Base de datos inicializada correctamente')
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
    """Guarda cada puntuacion inmediatamente al presionar el boton de estrellas.
    Si ya existe registro para esa orden lo actualiza, si no lo crea.
    Asi no se pierden datos si el cliente cierra Telegram a mitad de la evaluacion."""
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
if __name__ == '__main__':
    init_database()