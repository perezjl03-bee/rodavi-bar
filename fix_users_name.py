
import sqlite3
import sys
sys.path.insert(0, "C:/rodavi_bar_bot")
from config import DB_PATH

# Verificar si update_user_name ya existe
content = open("C:/rodavi_bar_bot/modules/module_users.py","r",encoding="utf-8").read()
if "update_user_name" in content:
    print("update_user_name ya existe OK")
else:
    # Agregar al final del archivo
    funcion = """

def update_user_name(telegram_id: str, nombre: str):
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute(
        "UPDATE users SET nombre = ? WHERE telegram_id = ?",
        (nombre.strip(), str(telegram_id))
    )
    conn.commit()
    conn.close()
    print(f"[USER] Nombre guardado: {nombre} para {telegram_id}")
"""
    with open("C:/rodavi_bar_bot/modules/module_users.py","a",encoding="utf-8") as f:
        f.write(funcion)
    print("update_user_name agregado OK")

# Verificar
content2 = open("C:/rodavi_bar_bot/modules/module_users.py","r",encoding="utf-8").read()
print("Verificacion:", "update_user_name" in content2)
