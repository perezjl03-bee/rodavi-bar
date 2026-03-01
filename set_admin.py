import sqlite3

conn = sqlite3.connect('data/rodavi.db')
c = conn.cursor()

print("\n=== USUARIOS REGISTRADOS ===")
for row in c.execute('SELECT telegram_id, nombre, rol FROM usuarios'):
    print(f"  ID: {row[0]} | Nombre: {row[1]} | Rol: {row[2]}")

print("\n¿Qué telegram_id quieres convertir en admin_tecnico?")
tid = input("Pega el ID aquí: ").strip()

c.execute("UPDATE usuarios SET rol = 'admin_tecnico' WHERE telegram_id = ?", (tid,))
conn.commit()

row = c.execute("SELECT telegram_id, nombre, rol FROM usuarios WHERE telegram_id = ?", (tid,)).fetchone()
if row:
    print(f"\n✅ Listo! {row[1]} ahora tiene rol: {row[2]}")
else:
    print("\n❌ No se encontró ese usuario.")

conn.close()
