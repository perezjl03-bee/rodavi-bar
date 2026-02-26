content = open("C:/rodavi_bar_bot/main_bot.py","r",encoding="utf-8").read()
old = "    # Detectar solicitud de hablar con el administrador"
new = "    # NUNCA DEBE IR AQUI - movido al inicio"
content = content.replace(old, new)

# Insertar ANTES de los chequeos de estado
old2 = "    if estado_actual == \"esperando_comprobante\":"
new2 = """    # Detectar solicitud de hablar con el administrador (SIEMPRE, sin importar el estado)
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
            text=f"SOLICITUD DE CONTACTO\\nCliente: {nombre_cliente}\\nID Telegram: {telegram_id}\\nOrden: {numero_orden}\\nPor favor contactalo directamente."
        )
        await update.message.reply_text(
            "Listo! Ya notifique al administrador. El se comunicara contigo en breve.")
        return

    if estado_actual == \"esperando_comprobante\":"

content = content.replace(old2, new2)
open("C:/rodavi_bar_bot/main_bot.py","w",encoding="utf-8").write(content)
print("OK" if "SOLICITUD DE CONTACTO" in content and "NUNCA DEBE IR AQUI" in content else "ERROR")
