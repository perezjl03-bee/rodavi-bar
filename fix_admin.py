content = open("C:/rodavi_bar_bot/main_bot.py","r",encoding="utf-8").read()
old = "    # Detectar si el mensaje es solo un sabor"
new = """    # Detectar solicitud de hablar con el administrador
    frases_admin = ["hablar con el administrador", "hablar con admin",
                    "comunicarme con el administrador", "quiero hablar con el admin",
                    "necesito hablar con el administrador"]
    if any(f in texto.lower() for f in frases_admin):
        cliente_data = get_or_create_user(telegram_id, user.first_name)
        nombre_cliente = cliente_data.get("nombre", "Cliente")
        pedido = pedidos_tmp.get(telegram_id, {})
        numero_orden = pedido.get("numero", "Sin orden")
        await context.bot.send_message(
            chat_id=ADMIN_CHAT_ID,
            text=f"SOLICITUD DE CONTACTO\\nEl cliente {nombre_cliente} (ID: {telegram_id}) solicita hablar con el administrador.\\nOrden: {numero_orden}\\nPor favor contactalo directamente por Telegram."
        )
        await update.message.reply_text(
            "Listo! Ya notifique al administrador. El se comunicara contigo en breve.")
        return

    # Detectar si el mensaje es solo un sabor"""
content = content.replace(old, new)
open("C:/rodavi_bar_bot/main_bot.py","w",encoding="utf-8").write(content)
print("OK" if "SOLICITUD DE CONTACTO" in open("C:/rodavi_bar_bot/main_bot.py","r",encoding="utf-8").read() else "ERROR: no se aplico el fix")
