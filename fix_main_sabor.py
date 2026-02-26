
import sys, re
sys.path.insert(0, "C:/rodavi_bar_bot")

content = open("C:/rodavi_bar_bot/main_bot.py", "r", encoding="utf-8").read()

# Fix 1: solo llamar agregar_desde_mensaje si el mensaje no es exclusivamente un sabor
old = """    # Detectar y agregar items al carrito desde el mensaje del usuario
    agregar_desde_mensaje(telegram_id, texto)

    # Detectar si el mensaje es solo un sabor
    texto_norm = texto.lower().strip()
    for sabor in SABORES:
        if texto_norm in [sabor, sabor.capitalize(), sabor.upper()]:
            actualizar_sabor(telegram_id, sabor)
            break"""

new = """    # Detectar si el mensaje es solo un sabor (sin nombre de producto)
    texto_norm = texto.lower().strip()
    es_solo_sabor = False
    for sabor in SABORES:
        variantes = [sabor, sabor.capitalize(), sabor.upper(),
                     "de " + sabor, "de " + sabor.capitalize(),
                     sabor + " por favor", "quiero " + sabor]
        if texto_norm in variantes:
            actualizar_sabor(telegram_id, sabor)
            es_solo_sabor = True
            break

    # Solo agregar al carrito si no es una respuesta de sabor
    if not es_solo_sabor:
        agregar_desde_mensaje(telegram_id, texto)"""

if old in content:
    content = content.replace(old, new)
    print("Deteccion de sabor actualizada OK")
else:
    print("AVISO: no se encontro bloque de sabor, buscando alternativa...")
    # Buscar patron alternativo
    if "agregar_desde_mensaje(telegram_id, texto)" in content:
        content = content.replace(
            "agregar_desde_mensaje(telegram_id, texto)",
            """texto_norm_sabor = texto.lower().strip()
    es_solo_sabor = False
    for sabor in SABORES:
        if texto_norm_sabor in [sabor, "de "+sabor, sabor.capitalize(), "de "+sabor.capitalize()]:
            actualizar_sabor(telegram_id, sabor)
            es_solo_sabor = True
            break
    if not es_solo_sabor:
        agregar_desde_mensaje(telegram_id, texto)"""
        )
        print("Fix alternativo aplicado OK")

# Fix 2: mensaje de error en pago con opcion de admin
old2 = """            await context.bot.send_message(
                chat_id=int(telegram_cliente),
                text="Hubo un problema con tu comprobante.\\nPor favor verifica el monto y vuelve a enviarnos la foto."
            )"""

new2 = """            await context.bot.send_message(
                chat_id=int(telegram_cliente),
                text="Hubo un problema con tu comprobante de pago.\nPor favor verifica el monto y vuelve a enviarnos la foto del comprobante.\n\nSi necesitas ayuda puedes escribir: hablar con el administrador"
            )"""

if old2 in content:
    content = content.replace(old2, new2)
    print("Mensaje error pago actualizado OK")
else:
    print("AVISO: no se encontro mensaje de error pago")

open("C:/rodavi_bar_bot/main_bot.py", "w", encoding="utf-8").write(content)
print("main_bot.py guardado")
