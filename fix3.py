content = open("C:/rodavi_bar_bot/main_bot.py","r",encoding="utf-8").read()
old = '                await context.bot.send_message(\n                    chat_id=ADMIN_CHAT_ID,\n                    text=f"ORDEN PARA DESPACHO\\\\nOrden: {numero_orden}\\\\nTipo: {tipo}",\n                    reply_markup=teclado_confirmar_despacho(numero_orden)\n                )'
new = '                resumen_despacho = get_resumen_carrito(telegram_cliente, numero_orden)\n                await context.bot.send_message(\n                    chat_id=ADMIN_CHAT_ID,\n                    text=f"ORDEN PARA DESPACHO\\n{resumen_despacho}\\nTipo: {tipo}",\n                    reply_markup=teclado_confirmar_despacho(numero_orden)\n                )'
content = content.replace(old, new)
open("C:/rodavi_bar_bot/main_bot.py","w",encoding="utf-8").write(content)
print("Fix 3 OK" if old in open("C:/rodavi_bar_bot/main_bot.py","r",encoding="utf-8").read() == False else "Fix 3 aplicado")
