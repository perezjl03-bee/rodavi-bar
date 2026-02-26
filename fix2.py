content = open("C:/rodavi_bar_bot/main_bot.py","r",encoding="utf-8").read()

# Agregar numero de orden al contexto del carrito
old = '    contexto_carrito = get_contexto_para_ia(telegram_id)'
new = '''    contexto_carrito = get_contexto_para_ia(telegram_id)
    numero_orden_actual = pedidos_tmp.get(telegram_id, {}).get("numero", "")
    if numero_orden_actual:
        contexto_carrito += f"\\nNumero de orden: {numero_orden_actual}"'''
content = content.replace(old, new)

# Repetir instrucciones de transferencia al detectar domicilio o llevar
old = '        print(f"[TIPO] Detectado: {tipo}")'
new = '''        print(f"[TIPO] Detectado: {tipo}")
        if tipo in ["domicilio", "llevar"]:
            pedidos_tmp[telegram_id]["recordar_transferencia"] = True'''
content = content.replace(old, new)

open("C:/rodavi_bar_bot/main_bot.py","w",encoding="utf-8").write(content)
print("Fix 2 OK")
