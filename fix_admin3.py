
content = open("C:/rodavi_bar_bot/main_bot.py","r",encoding="utf-8").read()

# Quitar el bloque mal ubicado
content = content.replace(
    "    # NUNCA DEBE IR AQUI - movido al inicio",
    "    # Detectar solicitud de hablar con el administrador"
)

# El bloque de admin debe estar ANTES del chequeo de estado
bloque_admin = """    # Detectar solicitud de hablar con el administrador (SIEMPRE)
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
            text="SOLICITUD DE CONTACTO\nCliente: " + nombre_cliente + "\nID Telegram: " + telegram_id + "\nOrden: " + numero_orden + "\nPor favor contactalo directamente."
        )
        await update.message.reply_text(
            "Listo! Ya notifique al administrador. El se comunicara contigo en breve.")
        return

"""

# Insertar antes del primer chequeo de estado
target = '    if estado_actual == "esperando_comprobante":'
if bloque_admin.strip() not in content:
    content = content.replace(target, bloque_admin + target)
    print("Bloque admin insertado OK")
else:
    print("Bloque admin ya existe")

open("C:/rodavi_bar_bot/main_bot.py","w",encoding="utf-8").write(content)
print("Guardado OK")
