# module_users.py — Gestión de usuarios RODAVI BAR
import sqlite3
import sys

from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from config import DB_PATH, ROL_CLIENTE

def get_connection():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def get_or_create_user(telegram_id: str, nombre: str = None, username: str = None) -> dict:
    """
    Busca el usuario, si no existe lo crea automáticamente.
    Si se pasa username, lo actualiza siempre (los usuarios pueden cambiarlo).
    """
    conn = get_connection()
    c = conn.cursor()
    c.execute('SELECT * FROM usuarios WHERE telegram_id = ?', (telegram_id,))
    user = c.fetchone()
    if not user:
        c.execute(
            'INSERT INTO usuarios (telegram_id, nombre, rol, username) VALUES (?, ?, ?, ?)',
            (telegram_id, nombre or 'Cliente', ROL_CLIENTE, username)
        )
        conn.commit()
        c.execute('SELECT * FROM usuarios WHERE telegram_id = ?', (telegram_id,))
        user = c.fetchone()
    elif username is not None:
        # Actualizar username siempre — el usuario puede haber cambiado su @handle
        conn.execute(
            'UPDATE usuarios SET username = ? WHERE telegram_id = ?',
            (username, telegram_id)
        )
        conn.commit()
    conn.close()
    return dict(user)

def get_user_rol(telegram_id: str) -> str:
    """Devuelve el rol del usuario"""
    conn = get_connection()
    c = conn.cursor()
    c.execute('SELECT rol FROM usuarios WHERE telegram_id = ?', (telegram_id,))
    row = c.fetchone()
    conn.close()
    return row['rol'] if row else ROL_CLIENTE

def update_user_field(telegram_id: str, campo: str, valor):
    """Actualiza un campo específico del usuario"""
    campos_permitidos = ['nombre', 'direccion', 'ubicacion_lat',
                         'ubicacion_lon', 'preferencias', 'datos_facturacion',
                         'cedula', 'username']
    if campo not in campos_permitidos:
        return False
    conn = get_connection()
    conn.execute(
        f'UPDATE usuarios SET {campo} = ? WHERE telegram_id = ?',
        (valor, telegram_id)
    )
    conn.commit()
    conn.close()
    return True

def log_mensaje(telegram_id: str, mensaje: str, es_bot: bool = False):
    """Guarda cada mensaje para auditoría completa"""
    conn = get_connection()
    rol = get_user_rol(telegram_id)
    conn.execute(
        'INSERT INTO conversaciones (telegram_id, rol, mensaje, es_bot) VALUES (?, ?, ?, ?)',
        (telegram_id, rol, mensaje, 1 if es_bot else 0)
    )
    conn.commit()
    conn.close()

def desactivar_usuario(telegram_id: str):
    """Desactiva un usuario sin borrarlo"""
    conn = get_connection()
    conn.execute(
        'UPDATE usuarios SET activo = 0 WHERE telegram_id = ?',
        (telegram_id,)
    )
    conn.commit()
    conn.close()

def cambiar_rol(telegram_id: str, nuevo_rol: str):
    """Cambia el rol de un usuario"""
    conn = get_connection()
    conn.execute(
        'UPDATE usuarios SET rol = ? WHERE telegram_id = ?',
        (nuevo_rol, telegram_id)
    )
    conn.commit()
    conn.close()

def update_user_name(telegram_id: str, nombre: str):
    """Guarda el nombre del cliente en la base de datos"""
    conn = get_connection()                             # ← usa get_connection() consistente
    cursor = conn.cursor()
    cursor.execute(
        "UPDATE usuarios SET nombre = ? WHERE telegram_id = ?",  # ← corregido: "usuarios"
        (nombre.strip(), str(telegram_id))
    )
    conn.commit()
    filas = cursor.rowcount                             # ← verifica que se actualizó algo
    conn.close()
    if filas > 0:
        print(f"[USER] Nombre guardado: {nombre} para {telegram_id}")
    else:
        print(f"[USER] ADVERTENCIA: no se encontró el usuario {telegram_id} para guardar nombre")