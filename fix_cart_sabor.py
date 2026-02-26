
import sys
sys.path.insert(0, "C:/rodavi_bar_bot")

content = open("C:/rodavi_bar_bot/modules/module_cart.py", "r", encoding="utf-8").read()

# Reemplazar agregar_item para que actualice sabor en lugar de duplicar
old = """def agregar_item(telegram_id: str, nombre: str, precio: float,
                 cantidad: int, categoria: str, sabor: str = None) -> dict:
    if telegram_id not in _carritos:
        _carritos[telegram_id] = []
    for item in _carritos[telegram_id]:
        if item["nombre"].lower() == nombre.lower() and item.get("sabor") == sabor:
            item["cantidad"] += cantidad
            return item
    item = {"nombre": nombre, "precio": precio, "cantidad": cantidad,
            "categoria": categoria, "sabor": sabor}
    _carritos[telegram_id].append(item)
    return item"""

new = """def agregar_item(telegram_id: str, nombre: str, precio: float,
                 cantidad: int, categoria: str, sabor: str = None) -> dict:
    if telegram_id not in _carritos:
        _carritos[telegram_id] = []
    # Si ya existe el mismo producto sin sabor y ahora llega con sabor, actualizar
    for item in _carritos[telegram_id]:
        if item["nombre"].lower() == nombre.lower():
            if sabor and not item.get("sabor"):
                item["sabor"] = sabor
                print(f"[CARRITO] Sabor asignado a existente: {nombre} -> {sabor}")
                return item
            if item.get("sabor") == sabor:
                item["cantidad"] += cantidad
                return item
    item = {"nombre": nombre, "precio": precio, "cantidad": cantidad,
            "categoria": categoria, "sabor": sabor}
    _carritos[telegram_id].append(item)
    return item"""

if old in content:
    content = content.replace(old, new)
    print("agregar_item actualizado OK")
else:
    print("ERROR: no se encontro el texto a reemplazar en agregar_item")

open("C:/rodavi_bar_bot/modules/module_cart.py", "w", encoding="utf-8").write(content)
print("module_cart.py guardado")
