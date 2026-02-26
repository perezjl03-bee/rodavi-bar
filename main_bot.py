import sys
import logging
import random
from datetime import datetime

sys.path.insert(0, "C:\\rodavi_bar_bot")

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (ApplicationBuilder, CommandHandler, MessageHandler,
                           CallbackQueryHandler, filters, ContextTypes)
from config import (TELEGRAM_TOKEN, ADMIN_CHAT_ID, PAGO_ESPERA_INICIAL,
                    PAGO_RECORDATORIO, PAGO_MAX_INTENTOS, DESPACHO_RECORDATORIO)
from modules.module_database import init_database
from modules.module_users import get_or_create_user, log_mensaje
from modules.module_ai_waiter import chat_with_ai
from modules.module_payments import registrar_pago, confirmar_pago, rechazar_pago
from modules.module_cart import (iniciar_carrito, agregar_desde_mensaje,
                                  actualizar_sabor, get_contexto_para_ia,
                                  get_total, get_resumen_carrito,
                                  limpiar_carrito, SABORES)
from modules import module_notifications as notif

logging.basicConfig(level=logging.INFO)

historiales = {}
estados     = {}
pedidos_tmp = {}

FRASES_ADMIN = [
    "hablar con el administrador", "hablar con admin",
    "comunicarme con el administrador", "quiero hablar con el admin",
    "necesito hablar con el administrador", "contactar al administrador"
]
FRASES_DESPEDIDA = [
    "gracias", "ok", "okey", "hasta luego", "bye", "chao",
    "de acuerdo", "entendido", "listo", "perfecto", "bien",
    "esta bien", "no hay problema", "claro"
]
FRASES_SALUDO = [
    "hola", "buenas", "buenos dias", "buenas tardes", "buenas noches",
    "hey", "hi", "saludos", "buen dia", "que tal", "como estan"
]

DATOS_BANCO = (
    "El pago es por transferencia bancaria:\n"
    "- Banco Pichincha\n"
    "- Cuenta: 2209790808\n"
    "- Titular: Francia Avila\n"
    "Enviame la foto del comprobante."
)

MSG_PAGO_BAR = (
    "Como deseas pagar?\n"
    "1 - Efectivo - pagas directamente al administrador\n"
    "2 - Transferencia bancaria\n"
    "3 - De Una! - escanea el QR del letrero en el mostrador"
)


def nueva_sesion(telegram_id: str):
    historiales[telegram_id] = []
    estados[telegram_id] = "conversando"
    pedidos_tmp[telegram_id] = {}
    iniciar_carrito(telegram_id)


def generar_numero_orden():
    fecha = datetime.now().strftime("%Y%m%d")
    num   = random.randint(1000, 9999)
    return f"RDB-{fecha}-{num}"


def teclado_confirmar_pago(numero_orden, telegram_id):
    return InlineKeyboardMarkup([[
        InlineKeyboardButton("Confirmado",    callback_data=f"pago_ok|{numero_orden}|{telegram_id}"),
        InlineKeyboardButton("Error en pago", callback_data=f"pago_error|{numero_orden}|{telegram_id}")
    ]])

def teclado_confirmar_despacho(numero_orden, telegram_id):
    return InlineKeyboardMarkup([[
        InlineKeyboardButton("Pedido despachado", callback_data=f"despachado|{numero_orden}|{telegram_id}")
    ]])


async def recordatorio_comprobante(context: ContextTypes.DEFAULT_TYPE):
    data         = context.job.data
    telegram_id  = data["telegram_id"]
    numero_orden = data["numero_orden"]
    intento      = data["intento"]
    if estados.get(telegram_id) != "esperando_comprobante":
        return
    if intento >= PAGO_MAX_INTENTOS:
        await context.bot.send_message(
            chat_id=int(telegram_id),
            text="Tu pedido quedo pendiente. Cuando quieras retomarlo escribe /start."
        )
        estados[telegram_id] = "conversando"
        return
    await context.bot.send_message(
        chat_id=int(telegram_id),
        text="Recuerda enviarnos el comprobante para procesar tu orden " + numero_orden + "."
    )
    context.job_queue.run_once(
        recordatorio_comprobante,
        when=PAGO_RECORDATORIO,
        data={"telegram_id": telegram_id, "numero_orden": numero_orden, "intento": intento + 1},
        name=f"recordatorio_{telegram_id}"
    )


async def recordatorio_despacho(context: ContextTypes.DEFAULT_TYPE):
    data         = context.job.data
    numero_orden = data["numero_orden"]
    telegram_id  = data["telegram_id"]
    if pedidos_tmp.get(telegram_id, {}).get("estado") == "despachado":
        return
    await context.bot.send_message(
        chat_id=ADMIN_CHAT_ID,
        text="Recordatorio: orden " + numero_orden + " esperando confirmacion de despacho.",
        reply_markup=teclado_confirmar_despacho(numero_orden, telegram_id)
    )
    context.job_queue.run_once(
        recordatorio_despacho,
        when=DESPACHO_RECORDATORIO,
        data=data,
        name=f"despacho_{numero_orden}"
    )


async def enviar_orden_admin_despacho(context, telegram_id, numero_orden, tipo):
    resumen = get_resumen_carrito(telegram_id, numero_orden)
    await context.bot.send_message(
        chat_id=ADMIN_CHAT_ID,
        text="ORDEN PARA DESPACHO\n" + resumen + "\nTipo: " + tipo,
        reply_markup=teclado_confirmar_despacho(numero_orden, telegram_id)
    )
    context.job_queue.run_once(
        recordatorio_despacho,
        when=DESPACHO_RECORDATORIO,
        data={"telegram_id": telegram_id, "numero_orden": numero_orden},
        name=f"despacho_{numero_orden}"
    )


async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user        = update.effective_user
    telegram_id = str(user.id)
    cliente     = get_or_create_user(telegram_id, user.first_name)
    nueva_sesion(telegram_id)
    nombre = cliente.get("nombre", "")
    msg = ("Hola " + nombre + "! Bienvenido a RODAVI BAR! Soy tu asistente virtual. "
           "Puedes pedirme el menu o dime directamente que deseas." if nombre else
           "Hola! Bienvenido a RODAVI BAR! Como te llamas para atenderte mejor?")
    await update.message.reply_text(msg)
    log_mensaje(telegram_id, msg, es_bot=True)


async def handle_texto(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user        = update.effective_user
    telegram_id = str(user.id)
    texto       = update.message.text or ""
    log_mensaje(telegram_id, texto, es_bot=False)

    if telegram_id not in historiales:
        nueva_sesion(telegram_id)

    # PRIORIDAD 1: contacto con admin (cualquier estado)
    if any(f in texto.lower() for f in FRASES_ADMIN):
        cliente_data   = get_or_create_user(telegram_id, user.first_name)
        nombre_cliente = cliente_data.get("nombre", "Cliente")
        numero_orden   = pedidos_tmp.get(telegram_id, {}).get("numero", "Sin orden")
        await context.bot.send_message(
            chat_id=ADMIN_CHAT_ID,
            text=("SOLICITUD DE CONTACTO\n"
                  "Cliente: " + nombre_cliente + "\n"
                  "ID: " + telegram_id + "\n"
                  "Orden: " + numero_orden)
        )
        await update.message.reply_text(
            "Listo! Ya notifique al administrador. El se comunicara contigo en breve.")
        return

    estado_actual = estados.get(telegram_id, "conversando")
    texto_norm    = texto.lower().strip()

    # PRIORIDAD 2: saludo = nueva sesion
    if any(texto_norm == s or texto_norm.startswith(s + " ") for s in FRASES_SALUDO):
        nueva_sesion(telegram_id)
        cliente = get_or_create_user(telegram_id, user.first_name)
        nombre  = cliente.get("nombre", "")
        msg = ("Hola " + nombre + "! Que gusto verte de nuevo. En que te puedo ayudar?" if nombre
               else "Hola! Bienvenido a RODAVI BAR! Como te llamas para atenderte mejor?")
        await update.message.reply_text(msg)
        log_mensaje(telegram_id, msg, es_bot=True)
        return

    # PRIORIDAD 3: capturar nombre si no tiene
    cliente = get_or_create_user(telegram_id, user.first_name)
    if not cliente.get("nombre") and 1 < len(texto.strip()) < 40:
        if len(historiales.get(telegram_id, [])) <= 2:
            try:
                from modules.module_users import update_user_name
                update_user_name(telegram_id, texto.strip())
                nombre = texto.strip()
                msg = ("Mucho gusto " + nombre + "! Bienvenido a RODAVI BAR! "
                       "Puedes pedirme el menu o dime directamente que deseas.")
                await update.message.reply_text(msg)
                log_mensaje(telegram_id, msg, es_bot=True)
                historiales[telegram_id].append({"role": "user", "content": texto})
                historiales[telegram_id].append({"role": "assistant", "content": msg})
                return
            except Exception:
                pass

    # ── ESTADOS CONTROLADOS POR CODIGO (sin IA) ──────────────────────────

    # Esperando comprobante
    if estado_actual == "esperando_comprobante":
        if any(f in texto_norm for f in FRASES_DESPEDIDA):
            await update.message.reply_text(
                "Con gusto! Tu orden queda pendiente hasta que nos envies el comprobante. "
                "Cuando quieras retomarlo escribe /start. Que tengas un buen dia!")
        else:
            await update.message.reply_text(
                "Necesito que me envies la foto del comprobante para continuar. "
                "Si necesitas ayuda escribe: hablar con el administrador")
        return

    # Esperando ubicacion
    if estado_actual == "esperando_ubicacion":
        await update.message.reply_text(
            "Por favor comparte tu ubicacion desde Telegram. "
            "Presiona el clip -> Ubicacion -> Enviar mi ubicacion actual")
        return

    # Esperando metodo de pago en el bar
    if estado_actual == "esperando_metodo_pago_bar":
        t = texto_norm
        if any(p in t for p in ["efectivo", "1", "pago en efectivo"]):
            pedidos_tmp[telegram_id]["metodo_pago"] = "efectivo"
            numero_orden = pedidos_tmp[telegram_id].get("numero") or generar_numero_orden()
            pedidos_tmp[telegram_id]["numero"] = numero_orden
            estados[telegram_id] = "pedido_completo"
            await update.message.reply_text(
                "Perfecto! Paga directamente al administrador cuando pases a retirar tu pedido. "
                "En breve te avisamos cuando este listo.")
            await enviar_orden_admin_despacho(context, telegram_id, numero_orden, "bar")
        elif any(p in t for p in ["transferencia", "2", "banco"]):
            pedidos_tmp[telegram_id]["metodo_pago"] = "transferencia"
            numero_orden = pedidos_tmp[telegram_id].get("numero") or generar_numero_orden()
            pedidos_tmp[telegram_id]["numero"] = numero_orden
            estados[telegram_id] = "esperando_comprobante"
            await update.message.reply_text(DATOS_BANCO)
            context.job_queue.run_once(
                recordatorio_comprobante,
                when=PAGO_ESPERA_INICIAL,
                data={"telegram_id": telegram_id, "numero_orden": numero_orden, "intento": 1},
                name=f"recordatorio_{telegram_id}"
            )
        elif any(p in t for p in ["de una", "deuna", "3", "qr"]):
            pedidos_tmp[telegram_id]["metodo_pago"] = "de_una"
            numero_orden = pedidos_tmp[telegram_id].get("numero") or generar_numero_orden()
            pedidos_tmp[telegram_id]["numero"] = numero_orden
            estados[telegram_id] = "esperando_comprobante"
            await update.message.reply_text(
                "Escanea el codigo QR del letrero en el mostrador para pagar con De Una!\n"
                "Una vez completado el pago, enviame la foto del comprobante.")
            context.job_queue.run_once(
                recordatorio_comprobante,
                when=PAGO_ESPERA_INICIAL,
                data={"telegram_id": telegram_id, "numero_orden": numero_orden, "intento": 1},
                name=f"recordatorio_{telegram_id}"
            )
        else:
            await update.message.reply_text(MSG_PAGO_BAR)
        return

    # ── FLUJO NORMAL CON IA ───────────────────────────────────────────────

    # Detectar sabor solo
    es_solo_sabor = False
    for sabor in SABORES:
        variantes = [sabor, sabor.capitalize(), sabor.upper(),
                     "de " + sabor, "de " + sabor.capitalize()]
        if texto_norm in variantes:
            actualizar_sabor(telegram_id, sabor)
            es_solo_sabor = True
            break
    if not es_solo_sabor:
        agregar_desde_mensaje(telegram_id, texto)

    numero_orden_actual = pedidos_tmp.get(telegram_id, {}).get("numero", "")
    contexto_carrito    = get_contexto_para_ia(telegram_id, numero_orden_actual)
    cliente             = get_or_create_user(telegram_id, user.first_name)
    respuesta           = chat_with_ai(texto, historiales[telegram_id], dict(cliente), contexto_carrito)

    historiales[telegram_id].append({"role": "user", "content": texto})
    historiales[telegram_id].append({"role": "assistant", "content": respuesta})
    log_mensaje(telegram_id, respuesta, es_bot=True)

    # Detectar tipo de servicio ANTES de enviar respuesta
    texto_lower = texto.lower()
    if any(p in texto_lower for p in ["a domicilio", "domicilio"]):
        pedidos_tmp.setdefault(telegram_id, {})["tipo"] = "domicilio"
        print("[TIPO] Detectado: domicilio")
    elif any(p in texto_lower for p in ["para llevar", "llevar"]):
        pedidos_tmp.setdefault(telegram_id, {})["tipo"] = "llevar"
        print("[TIPO] Detectado: llevar")
    elif any(p in texto_lower for p in ["en el bar", "aqui en el bar", "en el bar", "aqui", "ahi"]):
        pedidos_tmp.setdefault(telegram_id, {})["tipo"] = "bar"
        print("[TIPO] Detectado: bar")

    tipo_actual = pedidos_tmp.get(telegram_id, {}).get("tipo", "")

    # Si tipo es "bar" -> tomar control del pago
    if tipo_actual == "bar" and estado_actual == "conversando":
        # Verificar si la IA ya mostro el resumen (tiene el tipo de servicio)
        respuesta_lower = respuesta.lower()
        if any(p in respuesta_lower for p in ["aqui en el bar", "en el bar", "disfrutar", "como deseas pagar", "pago"]):
            pedidos_tmp.setdefault(telegram_id, {})
            if not pedidos_tmp[telegram_id].get("numero"):
                pedidos_tmp[telegram_id]["numero"] = generar_numero_orden()
            pedidos_tmp[telegram_id]["total"] = get_total(telegram_id)
            estados[telegram_id] = "esperando_metodo_pago_bar"
            # Reemplazar respuesta de la IA con el menu de pago controlado
            await update.message.reply_text(MSG_PAGO_BAR)
            return

    # Si tipo es llevar/domicilio y la IA pide comprobante -> tomar control
    if tipo_actual in ["llevar", "domicilio"]:
        respuesta_lower = respuesta.lower()
        if "comprobante" in respuesta_lower and ("envia" in respuesta_lower or "foto" in respuesta_lower):
            await update.message.reply_text(respuesta)
            pedidos_tmp.setdefault(telegram_id, {})
            if not pedidos_tmp[telegram_id].get("numero"):
                pedidos_tmp[telegram_id]["numero"] = generar_numero_orden()
            pedidos_tmp[telegram_id]["total"] = get_total(telegram_id)
            estados[telegram_id] = "esperando_comprobante"
            context.job_queue.run_once(
                recordatorio_comprobante,
                when=PAGO_ESPERA_INICIAL,
                data={"telegram_id": telegram_id,
                      "numero_orden": pedidos_tmp[telegram_id]["numero"], "intento": 1},
                name=f"recordatorio_{telegram_id}"
            )
            return

    await update.message.reply_text(respuesta)


async def handle_foto(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user        = update.effective_user
    telegram_id = str(user.id)
    if estados.get(telegram_id) != "esperando_comprobante":
        await update.message.reply_text("Gracias por la imagen. En que mas te puedo ayudar?")
        return

    pedido       = pedidos_tmp.get(telegram_id, {})
    numero_orden = pedido.get("numero", "S/N")
    total        = pedido.get("total", get_total(telegram_id))
    metodo       = pedido.get("metodo_pago", "transferencia")
    tipo         = pedido.get("tipo", "bar")
    resumen      = get_resumen_carrito(telegram_id, numero_orden)
    file_id      = update.message.photo[-1].file_id

    pedidos_tmp[telegram_id]["comprobante_file_id"] = file_id
    registrar_pago(numero_orden, metodo, total)
    await update.message.reply_text(
        "Recibi tu comprobante, verificando con el administrador. En breve te confirmo.")

    caption = ("COMPROBANTE DE PAGO\nOrden: " + numero_orden +
               "\nTotal: $" + f"{total:.2f}" +
               "\nMetodo: " + metodo +
               "\nTipo: " + tipo +
               "\nCliente ID: " + telegram_id +
               "\n---\n" + resumen)
    await context.bot.send_photo(
        chat_id=ADMIN_CHAT_ID,
        photo=file_id,
        caption=caption[:1024],
        reply_markup=teclado_confirmar_pago(numero_orden, telegram_id)
    )
    estados[telegram_id] = "pago_verificando"
    for job in context.job_queue.get_jobs_by_name(f"recordatorio_{telegram_id}"):
        job.schedule_removal()


async def handle_ubicacion(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user        = update.effective_user
    telegram_id = str(user.id)
    if estados.get(telegram_id) != "esperando_ubicacion":
        await update.message.reply_text("Gracias por tu ubicacion. En que mas te ayudo?")
        return

    location     = update.message.location
    pedido       = pedidos_tmp.get(telegram_id, {})
    numero_orden = pedido.get("numero", "S/N")
    pedidos_tmp[telegram_id]["ubicacion_lat"] = location.latitude
    pedidos_tmp[telegram_id]["ubicacion_lon"] = location.longitude

    await update.message.reply_text(
        "Ubicacion recibida! Coordinando tu delivery. En breve te informamos.")

    maps_link = f"https://maps.google.com/?q={location.latitude},{location.longitude}"
    resumen   = get_resumen_carrito(telegram_id, numero_orden)
    await context.bot.send_message(
        chat_id=ADMIN_CHAT_ID,
        text=("UBICACION DE ENTREGA\nOrden: " + numero_orden +
              "\nCliente ID: " + telegram_id +
              "\nGoogle Maps: " + maps_link +
              "\n---\n" + resumen),
        reply_markup=teclado_confirmar_despacho(numero_orden, telegram_id)
    )
    estados[telegram_id] = "pedido_completo"
    context.job_queue.run_once(
        recordatorio_despacho,
        when=DESPACHO_RECORDATORIO,
        data={"telegram_id": telegram_id, "numero_orden": numero_orden},
        name=f"despacho_{numero_orden}"
    )


async def handle_botones(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query  = update.callback_query
    await query.answer()
    partes          = query.data.split("|")
    accion          = partes[0]
    numero_orden    = partes[1]
    telegram_cliente = partes[2] if len(partes) > 2 else None

    if not telegram_cliente:
        for tid, p in pedidos_tmp.items():
            if p.get("numero") == numero_orden:
                telegram_cliente = tid
                break

    if accion == "pago_ok":
        confirmar_pago(numero_orden, str(query.from_user.id))
        try:
            await query.edit_message_caption(
                caption=(query.message.caption or "") + "\n\nPAGO CONFIRMADO")
        except Exception:
            pass
        if telegram_cliente:
            tipo = pedidos_tmp.get(telegram_cliente, {}).get("tipo", "bar")
            if tipo == "domicilio":
                estados[telegram_cliente] = "esperando_ubicacion"
                await context.bot.send_message(
                    chat_id=int(telegram_cliente),
                    text="Pago confirmado! Comparte tu ubicacion desde Telegram: "
                         "presiona el clip -> Ubicacion -> Enviar mi ubicacion actual")
            else:
                estados[telegram_cliente] = "pedido_completo"
                await context.bot.send_message(
                    chat_id=int(telegram_cliente),
                    text="Pago confirmado! Estamos preparando tu pedido. Te avisamos cuando este listo.")
                await enviar_orden_admin_despacho(context, telegram_cliente, numero_orden, tipo)

    elif accion == "pago_error":
        rechazar_pago(numero_orden)
        try:
            await query.edit_message_caption(
                caption=(query.message.caption or "") + "\n\nERROR EN PAGO")
        except Exception:
            pass
        if telegram_cliente:
            estados[telegram_cliente] = "esperando_comprobante"
            await context.bot.send_message(
                chat_id=int(telegram_cliente),
                text="Hubo un problema con tu comprobante. Verifica el monto y envianos la foto nuevamente. "
                     "Si necesitas ayuda escribe: hablar con el administrador")

    elif accion == "despachado":
        try:
            await query.edit_message_text(
                text=(query.message.text or "") + "\n\nDESPACHADO")
        except Exception:
            pass
        for job in context.job_queue.get_jobs_by_name(f"despacho_{numero_orden}"):
            job.schedule_removal()
        if telegram_cliente:
            pedidos_tmp.get(telegram_cliente, {})["estado"] = "despachado"
            tipo         = pedidos_tmp.get(telegram_cliente, {}).get("tipo", "bar")
            cliente_data = get_or_create_user(telegram_cliente, "")
            nombre       = cliente_data.get("nombre", "")
            limpiar_carrito(telegram_cliente)
            if tipo in ["bar", "llevar"]:
                msg_final = "Tu pedido esta listo! Pasa a la barra a retirarlo."
            else:
                msg_final = "Tu pedido esta en camino! En breve llega tu repartidor."
            if nombre:
                msg_final += " Gracias " + nombre + ", fue un placer atenderte!"
            msg_final += " Cuando quieras hacer otro pedido escribe /start."
            await context.bot.send_message(chat_id=int(telegram_cliente), text=msg_final)
        else:
            print(f"[ERROR] despachado sin telegram_cliente para orden {numero_orden}")


def main():
    init_database()
    app = ApplicationBuilder().token(TELEGRAM_TOKEN).build()
    notif.set_bot(app)
    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_texto))
    app.add_handler(MessageHandler(filters.PHOTO, handle_foto))
    app.add_handler(MessageHandler(filters.LOCATION, handle_ubicacion))
    app.add_handler(CallbackQueryHandler(handle_botones))
    print("RODAVI BAR Bot iniciado correctamente...")
    print("Presiona Ctrl+C para detener")
    app.run_polling()


if __name__ == "__main__":
    main()
