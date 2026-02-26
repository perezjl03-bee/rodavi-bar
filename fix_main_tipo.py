
import sys, re
sys.path.insert(0, "C:/rodavi_bar_bot")

content = open("C:/rodavi_bar_bot/main_bot.py", "r", encoding="utf-8").read()

# Fix 1: mejorar deteccion de tipo de servicio
old = """    texto_lower = texto.lower()
    if any(p in texto_lower for p in ["para llevar", "a domicilio", "en el bar",
                                       "llevar", "domicilio", "aqui"]):
        tipo = "domicilio" if "domicilio" in texto_lower else \\
               "llevar" if "llevar" in texto_lower else "bar"
        if telegram_id not in pedidos_tmp:
            pedidos_tmp[telegram_id] = {}
        pedidos_tmp[telegram_id]["tipo"] = tipo"""

new = """    texto_lower = texto.lower()
    if any(p in texto_lower for p in ["para llevar", "a domicilio", "domicilio",
                                       "llevar", "en el bar", "aqui en el bar",
                                       "en el bar", "aqui"]):
        if "domicilio" in texto_lower:
            tipo = "domicilio"
        elif "llevar" in texto_lower:
            tipo = "llevar"
        else:
            tipo = "bar"
        if telegram_id not in pedidos_tmp:
            pedidos_tmp[telegram_id] = {}
        pedidos_tmp[telegram_id]["tipo"] = tipo
        print(f"[TIPO] Detectado: {tipo}")"""

content = content.replace(old, new)

# Fix 2: generar numero de orden cuando se pide el comprobante
old = '        numero_orden = pedidos_tmp.get(telegram_id, {}).get("numero", "S/N")'
new = """        from datetime import datetime
        if not pedidos_tmp.get(telegram_id, {}).get("numero"):
            fecha = datetime.now().strftime("%Y%m%d")
            import random
            num = random.randint(1000, 9999)
            pedidos_tmp[telegram_id]["numero"] = f"RDB-{fecha}-{num}"
        numero_orden = pedidos_tmp[telegram_id]["numero"]"""

content = content.replace(old, new)

open("C:/rodavi_bar_bot/main_bot.py", "w", encoding="utf-8").write(content)
print("main_bot.py actualizado OK")
