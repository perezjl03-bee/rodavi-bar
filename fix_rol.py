import sqlite3

conn = sqlite3.connect('data/rodavi.db')

# Cambiar rol a admin_negocio
conn.execute("UPDATE usuarios SET rol = 'admin_negocio' WHERE telegram_id = '1979920742'")
conn.commit()

# Verificar
c = conn.cursor()
c.execute("SELECT telegram_id, nombre, rol FROM usuarios WHERE telegram_id = '1979920742'")
row = c.fetchone()
print("Resultado:", row)
conn.close()
print("Listo!")