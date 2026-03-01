import sys
import logging
import os
from datetime import datetime

from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))

from telegram import (Update, InlineKeyboardButton, InlineKeyboardMarkup,
                      ReplyKeyboardMarkup, ReplyKeyboardRemove)
from telegram.ext import (ApplicationBuilder, CommandHandler, MessageHandler,
                           CallbackQueryHandler, filters, ContextTypes)
from config import (TELEGRAM_TOKEN, ADMIN_CHAT_ID, PAGO_ESPERA_INICIAL,
                    PAGO_RECORDATORIO, PAGO_MAX_INTENTOS, DESPACHO_RECORDATORIO,
                    MEDIA_PATH)
from modules.module_database import init_database, guardar_evaluacion, guardar_puntuacion_parcial, agregar_resena
from modules.module_users import get_or_create_user, log_mensaje, update_user_field
from modules.module_ai_waiter import chat_with_ai
from modules.module_payments import registrar_pago, confirmar_pago, rechazar_pago
from modules.module_orders import generar_numero_orden
from modules.module_cart import (iniciar_carrito, agregar_desde_mensaje,
                                  actualizar_sabor, get_contexto_para_ia,
                                  get_total, get_resumen_carrito,
                                  limpiar_carrito, carrito_vacio, SABORES,
                                  detectar_cantidad_sola, actualizar_cantidad_ultimo)
from modules import module_notifications as notif
from modules.module_security import (
    check_rate_limit, puede_confirmar_pago, puede_despachar,
    msg_acceso_denegado, msg_spam_bloqueado, log_accion
)
# ── CAMBIO 1: Import module_admin ─────────────────────────────────────────────
from modules.module_admin import (handle_admin_command,
                                   handle_admin_callback,
                                   handle_admin_mensaje)
# ── FIN CAMBIO 1 ──────────────────────────────────────────────────────────────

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
FRASES_CONFIRMACION = [
    "si", "sí", "si es", "si la misma", "misma direccion", "misma dirección",
    "correcta", "es correcta", "esa misma", "esa", "mismo lugar"
]

# ── BUG 3 FIX: Frases que indican fin de pedido → Python toma control ──────
# Cuando el cliente dice esto Y el carrito no está vacío, se muestra el resumen
# desde Python (no desde la IA) junto con el teclado de tipo de servicio.
# Se evitan frases ambiguas como "listo" o "con eso" solas.
FRASES_CIERRE_PEDIDO = [
    "nada mas", "nada más", "con eso esta", "con eso está", "eso es todo",
    "solo eso", "eso nomas", "eso nomás", "ya es todo", "es todo",
    "ya no quiero nada", "eso seria todo", "eso sería todo",
    "no quiero nada mas", "no quiero nada más", "eso es lo que quiero",
    "eso seria todo", "con eso me alcanza", "nada más gracias", "nada mas gracias"
]

DATOS_BANCO = (
    "El pago es por transferencia bancaria:\n"
    "- Banco Pichincha\n"
    "- Cuenta: 2209790808\n"
    "- Titular: Francia Ávila\n\n"
    "Envíame la foto del comprobante."
)

MSG_PAGO_BAR = (
    "Como deseas pagar?\n"
    "1 - Efectivo - pagas directamente al administrador\n"
    "2 - Transferencia bancaria\n"
    "3 - De Una! - escanea el QR del letrero en el mostrador"
)

MSG_PEDIR_DATOS_DOMICILIO = (
    "Para coordinar tu delivery necesito los siguientes datos:\n\n"
    "1. Nombre completo\n"
    "2. Cedula (para facturacion)\n"
    "3. Direccion exacta con una referencia cercana\n\n"
    "Enviame todo en un solo mensaje, por favor."
)

MSG_PEDIR_UBICACION = (
    "Perfecto! Ahora comparte tu ubicacion desde Telegram para que el repartidor "
    "llegue exactamente donde estas.\n\n"
    "Presiona el clip 📎 -> Ubicacion -> Enviar mi ubicacion actual"
)

# Mapa de palabras clave del producto a su archivo de imagen
IMAGENES = {
    "michelada tradicional": "michelada_tradicional.jpg",
    "tradicional grande":    "michelada_tradicional.jpg",
    "tradicional pequeña":   "michelada_tradicional.jpg",
    "michelada rusa":        "michelada_rusa.jpg",
    "rusa":                  "michelada_rusa.jpg",
    "michelada glacial":     "michelada_glacial.jpg",
    "glacial":               "michelada_glacial.jpg",
    "luna azul":             "michelada_luna_azul.jpg",
    "michelada luna azul":   "michelada_luna_azul.jpg",
    "luna morada":           "michelada_luna_morada.jpg",
    "michelada luna morada": "michelada_luna_morada.jpg",
    "sin alcohol":           "michelada_sin_alcohol.jpg",
    "michelada sin alcohol": "michelada_sin_alcohol.jpg",
    "granizado coco":        "granizado_coco.jpg",
    "granizado fresa":       "granizado_fresa.jpg",
    "granizado mango":       "granizado_mango.jpg",
    "granizado piña":        "granizado_piña.jpg",
    "granizado pina":        "granizado_piña.jpg",
    "granizado maracuya":    "granizado_maracuya.jpg",
    "granizado maracuyá":    "granizado_maracuya.jpg",
    "granizado mora":        "granizado_mora.jpg",
    "granizado guanabana":   "granizado_guanabana.jpg",
    "granizado guanábana":   "granizado_guanabana.jpg",
    "granizado cafe":        "granizado_cafe.jpg",
    "granizado café":        "granizado_cafe.jpg",
    "granizado chocolate":   "granizado_chocolate.jpg",
    "granizado tamarindo":   "granizado_tamarindo.jpg",
    "granizado":             "granizado_mango.jpg",
    "jugo":                  "Jugo.JPG",
    "jugo natural":          "Jugo.JPG",
    "batido":                "Batido.JPG",
    "batido con leche":      "Batido.JPG",
    "batido con yogurt":     "Batido.JPG",
    "cafe caliente":         "Taza_cafe.png",
    "cafe":                  "Taza_cafe.png",
    "chocolate caliente":    "Taza_chocolate.jpg",
    "chocolate":             "Taza_chocolate.jpg",
    "te caliente":           "taza_te.jpg",
    "te":                    "taza_te.jpg",
    "empanada":              "empanada.jpg",
    "tostada":               "Tostada.jpg",
}

# ── BUG 1 FIX: Se agregan patrones de seguimiento contextual ────────────────
# "Y la rusa?", "Y el glacial?" ahora se detectan como preguntas informativas.
PREGUNTAS_IMAGEN = [
    "que tiene", "que lleva", "como es", "que ingredientes", "cuales son",
    "que es la", "que es el", "de que es", "como esta hecha", "como esta hecho",
    "me puedes decir", "cuentame", "explicame", "que contiene",
    "que trae", "que le ponen", "como se prepara", "muestrame", "muéstrame",
    "tienes foto", "puedo ver",
    # Patrones de seguimiento: "Y la rusa?", "Y el glacial?", "Y esa?"
    "y la", "y el", "y esa", "y ese",
]


def detectar_imagen(texto: str) -> str | None:
    """Devuelve la ruta de la imagen si el mensaje pregunta por un producto específico.

    Detecta dos casos:
    1. Frases informativas directas: "que tiene la michelada rusa?"
    2. Seguimiento contextual INICIO de mensaje: "Y la rusa?", "Y el glacial?"
       — usa re.match para evitar falsos positivos en pedidos reales
         como "quiero una rusa y la luna azul" (no empieza con "y la").
    """
    import re as _re
    texto_norm = texto.lower().strip()

    es_informativa = any(p in texto_norm for p in PREGUNTAS_IMAGEN)

    # Caso 2: mensaje que EMPIEZA con "y/también + la/el/esa/ese + algo"
    if not es_informativa:
        if _re.match(r'^(y|también|tambien)\s+(la|el|esa|ese|las|los)\s+\S', texto_norm):
            es_informativa = True

    if not es_informativa:
        return None

    # Buscar el producto mencionado — primero los más específicos (más palabras)
    for clave in sorted(IMAGENES.keys(), key=lambda x: len(x), reverse=True):
        if clave in texto_norm:
            ruta = MEDIA_PATH + IMAGENES[clave]
            if os.path.exists(ruta):
                return ruta
            else:
                print(f"[IMAGEN] Archivo no encontrado: {ruta}")
                return None
    return None


def nueva_sesion(telegram_id: str):
    historiales[telegram_id] = []
    estados[telegram_id] = "conversando"
    pedidos_tmp[telegram_id] = {}
    iniciar_carrito(telegram_id)


def teclado_confirmar_pago(numero_orden, telegram_id):
    return InlineKeyboardMarkup([[
        InlineKeyboardButton("Confirmado",    callback_data=f"pago_ok|{numero_orden}|{telegram_id}"),
        InlineKeyboardButton("Error en pago", callback_data=f"pago_error|{numero_orden}|{telegram_id}")
    ]])

def teclado_confirmar_despacho(numero_orden, telegram_id):
    return InlineKeyboardMarkup([[
        InlineKeyboardButton("Pedido despachado", callback_data=f"despachado|{numero_orden}|{telegram_id}")
    ]])

def teclado_calificacion(categoria: str, numero_orden: str, telegram_id: str):
    """Genera teclado inline con estrellas del 1 al 5 para evaluar"""
    estrellas = ["⭐", "⭐⭐", "⭐⭐⭐", "⭐⭐⭐⭐", "⭐⭐⭐⭐⭐"]
    botones = [
        InlineKeyboardButton(
            estrellas[i],
            callback_data=f"eval_{categoria}|{i+1}|{numero_orden}|{telegram_id}"
        )
        for i in range(5)
    ]
    return InlineKeyboardMarkup([botones])

# ── BUG 3 FIX: Teclado de tipo de servicio ──────────────────────────────────
def teclado_tipo_servicio():
    """Muestra las 3 opciones de servicio como botones de teclado.
    El cliente solo necesita tocar un botón, no escribir nada."""
    return ReplyKeyboardMarkup(
        [["🍺 En el bar", "🥡 Para llevar", "🛵 A domicilio"]],
        one_time_keyboard=True,
        resize_keyboard=True
    )


async def enviar_pregunta_evaluacion(context, telegram_id: str,
                                     numero_orden: str, categoria: str):
    """Envía la pregunta de evaluación correspondiente con botones de estrellas"""
    preguntas = {
        "producto":  "Como calificas nuestros productos en este pedido?",
        "servicio":  "Como calificas la atencion que recibiste?",
        "delivery":  "Como calificas el servicio de delivery?"
    }
    pregunta = preguntas.get(categoria, "")
    await context.bot.send_message(
        chat_id=int(telegram_id),
        text=pregunta,
        reply_markup=teclado_calificacion(categoria, numero_orden, telegram_id)
    )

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


async def solicitar_datos_domicilio(context, telegram_id: str):
    """Revisa si el cliente ya tiene dirección guardada y pregunta en consecuencia."""
    cliente = get_or_create_user(telegram_id)
    direccion_guardada = cliente.get("direccion", "")

    if direccion_guardada:
        msg = (
            "Tu ultima direccion de entrega fue:\n\n"
            "📍 " + direccion_guardada + "\n\n"
            "Es la misma direccion? Responde SI o enviame los nuevos datos:\n"
            "- Nombre completo\n"
            "- Cedula (para facturacion)\n"
            "- Direccion exacta con referencia"
        )
    else:
        msg = MSG_PEDIR_DATOS_DOMICILIO

    estados[telegram_id] = "esperando_datos_domicilio"
    await context.bot.send_message(chat_id=int(telegram_id), text=msg)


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

    # ── SECURITY: anti-spam ───────────────────────────────────────────────
    permitido, segundos = check_rate_limit(telegram_id)
    if not permitido:
        await update.message.reply_text(msg_spam_bloqueado(segundos))
        return
    # ── FIN SECURITY ──────────────────────────────────────────────────────

    # ── CAMBIO 4: Flujos del panel admin tienen prioridad ─────────────────
    if await handle_admin_mensaje(update, context):
        return
    # ── FIN CAMBIO 4 ──────────────────────────────────────────────────────

    if telegram_id not in historiales:
        nueva_sesion(telegram_id)

    estado_actual = estados.get(telegram_id, "conversando")
    texto_norm    = texto.lower().strip()

    # ── PRIORIDAD 1: hablar con admin ──────────────────────────────────────
    if any(f in texto_norm for f in FRASES_ADMIN):
        await update.message.reply_text(
            "Con gusto! El administrador se comunicara contigo en breve.")
        await context.bot.send_message(
            chat_id=ADMIN_CHAT_ID,
            text="SOLICITUD DE CONTACTO\nCliente ID: " + telegram_id +
                 " solicita hablar con el administrador.")
        log_mensaje(telegram_id,
                    "Ya notifique al administrador. El se comunicara contigo en breve.",
                    es_bot=True)
        return

    # ── PRIORIDAD 2: saludo = nueva sesion ─────────────────────────────────
    if any(texto_norm == s or texto_norm.startswith(s + " ") for s in FRASES_SALUDO):
        nueva_sesion(telegram_id)
        estado_actual = "conversando"
        cliente = get_or_create_user(telegram_id, user.first_name)
        nombre  = cliente.get("nombre", "")
        msg = ("Hola " + nombre + "! Que gusto verte de nuevo. En que te puedo ayudar?" if nombre
               else "Hola! Bienvenido a RODAVI BAR! Como te llamas para atenderte mejor?")
        await update.message.reply_text(msg)
        log_mensaje(telegram_id, msg, es_bot=True)
        return

    # ── PRIORIDAD 3: capturar nombre si no tiene ───────────────────────────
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

    # ── ESTADOS CONTROLADOS POR CÓDIGO (sin IA) ───────────────────────────

    if estado_actual == "evaluando":
        pedido       = pedidos_tmp.get(telegram_id, {})
        numero_orden = pedido.get("numero", "")
        resena       = None
        FRASES_SIN_COMENTARIO = ["no", "nada", "ninguno", "ninguna", "todo bien",
                                  "esta bien", "no tengo", "no hay"]
        if not any(f in texto_norm for f in FRASES_SIN_COMENTARIO):
            resena = texto.strip()
        if resena and numero_orden:
            agregar_resena(numero_orden, resena)
        estados[telegram_id] = "conversando"
        msg = "Muchas gracias por tu evaluacion! Nos ayuda mucho a mejorar. "
        if resena:
            msg += "Tomamos nota de tu comentario. "
        msg += "Cuando quieras hacer otro pedido escribe /start."
        await update.message.reply_text(msg)
        return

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

    if estado_actual == "esperando_datos_domicilio":
        cliente_actual     = get_or_create_user(telegram_id)
        direccion_guardada = cliente_actual.get("direccion", "")
        if direccion_guardada and any(texto_norm == f or texto_norm.startswith(f)
                                      for f in FRASES_CONFIRMACION):
            print(f"[DOMICILIO] Usando direccion guardada para {telegram_id}: {direccion_guardada}")
            await update.message.reply_text(MSG_PEDIR_UBICACION)
            estados[telegram_id] = "esperando_ubicacion"
        else:
            update_user_field(telegram_id, "direccion", texto.strip())
            update_user_field(telegram_id, "datos_facturacion", texto.strip())
            print(f"[DOMICILIO] Datos guardados para {telegram_id}: {texto[:60]}...")
            await update.message.reply_text("Datos guardados! " + MSG_PEDIR_UBICACION)
            estados[telegram_id] = "esperando_ubicacion"
        return

    if estado_actual == "esperando_ubicacion":
        await update.message.reply_text(
            "Por favor comparte tu ubicacion desde Telegram. "
            "Presiona el clip 📎 -> Ubicacion -> Enviar mi ubicacion actual")
        return

    # ── BUG 3 FIX: Estado esperando_tipo_servicio ──────────────────────────
    if estado_actual == "esperando_tipo_servicio":
        t = texto_norm
        tipo_elegido = None

        if any(p in t for p in ["bar", "aqui", "ahi", "aca", "🍺", "1"]):
            tipo_elegido = "bar"
        elif any(p in t for p in ["llevar", "para llevar", "🥡", "2"]):
            tipo_elegido = "llevar"
        elif any(p in t for p in ["domicilio", "a domicilio", "🛵", "3"]):
            tipo_elegido = "domicilio"

        if not tipo_elegido:
            await update.message.reply_text(
                "Por favor elige una opcion tocando uno de los botones:",
                reply_markup=teclado_tipo_servicio()
            )
            return

        pedidos_tmp.setdefault(telegram_id, {})["tipo"] = tipo_elegido
        numero_orden = pedidos_tmp[telegram_id].get("numero") or generar_numero_orden()
        pedidos_tmp[telegram_id]["numero"] = numero_orden
        pedidos_tmp[telegram_id]["total"]  = get_total(telegram_id)
        print(f"[TIPO] Elegido: {tipo_elegido}")
        log_accion(telegram_id, "tipo_servicio_elegido",
                   {"tipo": tipo_elegido, "numero_orden": numero_orden})

        if tipo_elegido == "bar":
            estados[telegram_id] = "esperando_metodo_pago_bar"
            await update.message.reply_text(MSG_PAGO_BAR,
                                             reply_markup=ReplyKeyboardRemove())
        else:
            # Para llevar y domicilio: solo transferencia bancaria
            estados[telegram_id] = "esperando_comprobante"
            await update.message.reply_text(DATOS_BANCO,
                                             reply_markup=ReplyKeyboardRemove())
            context.job_queue.run_once(
                recordatorio_comprobante,
                when=PAGO_ESPERA_INICIAL,
                data={"telegram_id": telegram_id, "numero_orden": numero_orden, "intento": 1},
                name=f"recordatorio_{telegram_id}"
            )
        return
    # ── FIN esperando_tipo_servicio ────────────────────────────────────────

    if estado_actual == "esperando_metodo_pago_bar":
        t = texto_norm
        numero_orden = pedidos_tmp[telegram_id].get("numero") or generar_numero_orden()
        pedidos_tmp[telegram_id]["numero"] = numero_orden

        if any(p in t for p in ["efectivo", "1", "pago en efectivo"]):
            pedidos_tmp[telegram_id]["metodo_pago"] = "efectivo"
            pedidos_tmp[telegram_id]["total"]       = get_total(telegram_id)
            estados[telegram_id] = "pedido_completo"
            await update.message.reply_text(
                "Perfecto! Acercate a la barra y paga directamente al administrador. "
                "En cuanto confirme el pago te avisamos cuando tu pedido este listo.")
            resumen = get_resumen_carrito(telegram_id, numero_orden)
            await context.bot.send_message(
                chat_id=ADMIN_CHAT_ID,
                text=("PAGO EN EFECTIVO\n"
                      "Cliente ID: " + telegram_id + "\n\n" +
                      resumen +
                      "\n\nConfirma cuando el cliente haya pagado en caja."),
                reply_markup=teclado_confirmar_pago(numero_orden, telegram_id)
            )
            log_accion(telegram_id, "pedido_efectivo", {"numero_orden": numero_orden})

        elif any(p in t for p in ["transferencia", "2", "banco"]):
            pedidos_tmp[telegram_id]["metodo_pago"] = "transferencia"
            estados[telegram_id] = "esperando_comprobante"
            await update.message.reply_text(DATOS_BANCO)
            context.job_queue.run_once(
                recordatorio_comprobante,
                when=PAGO_ESPERA_INICIAL,
                data={"telegram_id": telegram_id, "numero_orden": numero_orden, "intento": 1},
                name=f"recordatorio_{telegram_id}"
            )

        elif any(p in t for p in ["de una", "deuna", "3", "qr"]):
            pedidos_tmp[telegram_id]["metodo_pago"] = "deuna"
            estados[telegram_id] = "esperando_comprobante"
            await update.message.reply_text(
                "Perfecto! Escanea el codigo QR del letrero en el mostrador y "
                "enviame la foto del comprobante cuando hayas pagado.")
            context.job_queue.run_once(
                recordatorio_comprobante,
                when=PAGO_ESPERA_INICIAL,
                data={"telegram_id": telegram_id, "numero_orden": numero_orden, "intento": 1},
                name=f"recordatorio_{telegram_id}"
            )
        else:
            await update.message.reply_text(MSG_PAGO_BAR)
        return

    # ── FLUJO NORMAL CON IA ────────────────────────────────────────────────

    # BUG 2 FIX: Auto-reset si el cliente escribe después de un pedido completado
    if estado_actual == "pedido_completo":
        nueva_sesion(telegram_id)
        estado_actual = "conversando"

    # ── BUG 3 FIX: Interceptar cierre de pedido ANTES de llamar a la IA ───
    if not carrito_vacio(telegram_id) and any(f in texto_norm for f in FRASES_CIERRE_PEDIDO):
        pedidos_tmp.setdefault(telegram_id, {})
        if not pedidos_tmp[telegram_id].get("numero"):
            pedidos_tmp[telegram_id]["numero"] = generar_numero_orden()
        numero_orden = pedidos_tmp[telegram_id]["numero"]
        resumen      = get_resumen_carrito(telegram_id, numero_orden)
        estados[telegram_id] = "esperando_tipo_servicio"
        msg_resumen = resumen + "\n\n¿Cómo vas a disfrutar tu pedido?"
        await update.message.reply_text(msg_resumen, reply_markup=teclado_tipo_servicio())
        log_mensaje(telegram_id, msg_resumen, es_bot=True)
        historiales[telegram_id].append({"role": "user",      "content": texto})
        historiales[telegram_id].append({"role": "assistant", "content": msg_resumen})
        return
    # ── FIN INTERCEPCIÓN ──────────────────────────────────────────────────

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
        cantidad_sola = detectar_cantidad_sola(texto)
        if cantidad_sola is not None:
            actualizado = actualizar_cantidad_ultimo(telegram_id, cantidad_sola)
            if actualizado:
                print(f"[CART] Cantidad sola detectada: {cantidad_sola} → último item actualizado")
            else:
                agregar_desde_mensaje(telegram_id, texto)
        else:
            agregar_desde_mensaje(telegram_id, texto)

    numero_orden_actual = pedidos_tmp.get(telegram_id, {}).get("numero", "")
    contexto_carrito    = get_contexto_para_ia(telegram_id, numero_orden_actual)
    cliente             = get_or_create_user(telegram_id, user.first_name)
    respuesta           = chat_with_ai(texto, historiales[telegram_id], dict(cliente), contexto_carrito)

    historiales[telegram_id].append({"role": "user",      "content": texto})
    historiales[telegram_id].append({"role": "assistant", "content": respuesta})
    log_mensaje(telegram_id, respuesta, es_bot=True)

    texto_lower = texto.lower()
    if any(p in texto_lower for p in ["a domicilio", "domicilio"]):
        pedidos_tmp.setdefault(telegram_id, {})["tipo"] = "domicilio"
        print("[TIPO] Detectado: domicilio")
    elif any(p in texto_lower for p in ["para llevar", "llevar"]):
        pedidos_tmp.setdefault(telegram_id, {})["tipo"] = "llevar"
        print("[TIPO] Detectado: llevar")
    elif any(p in texto_lower for p in ["en el bar", "aqui en el bar"]):
        pedidos_tmp.setdefault(telegram_id, {})["tipo"] = "bar"
        print("[TIPO] Detectado: bar")

    tipo_actual = pedidos_tmp.get(telegram_id, {}).get("tipo", "")

    respuesta_lower = respuesta.lower()
    if (estado_actual == "conversando"
            and not carrito_vacio(telegram_id)
            and "disfrutar" in respuesta_lower
            and "pedido" in respuesta_lower):
        estados[telegram_id] = "esperando_tipo_servicio"
        print("[FLUJO] IA preguntó tipo de servicio → estado cambiado")

    elif tipo_actual in ["llevar", "domicilio"]:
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

    # Enviar imagen si el cliente preguntó por un producto específico
    ruta_imagen = detectar_imagen(texto)
    if ruta_imagen:
        try:
            with open(ruta_imagen, "rb") as img:
                await update.message.reply_photo(photo=img)
            print(f"[IMAGEN] Enviada: {ruta_imagen}")
        except Exception as e:
            print(f"[IMAGEN] Error al enviar: {e}")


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

    update_user_field(telegram_id, "ubicacion_lat", location.latitude)
    update_user_field(telegram_id, "ubicacion_lon", location.longitude)

    await update.message.reply_text(
        "Ubicacion recibida! Coordinando tu delivery. En breve te informamos.")

    cliente   = get_or_create_user(telegram_id)
    direccion = cliente.get("direccion", "No especificada")
    maps_link = f"https://maps.google.com/?q={location.latitude},{location.longitude}"
    resumen   = get_resumen_carrito(telegram_id, numero_orden)

    await context.bot.send_message(
        chat_id=ADMIN_CHAT_ID,
        text=("DATOS DE ENTREGA A DOMICILIO\n"
              "Orden: " + numero_orden + "\n"
              "Cliente ID: " + telegram_id + "\n"
              "Direccion: " + direccion + "\n"
              "Google Maps: " + maps_link +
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
    query       = update.callback_query
    await query.answer()

    # ── CAMBIO 3: Desviar callbacks del panel admin ────────────────────────
    if query.data.startswith("adm_"):
        await handle_admin_callback(update, context)
        return
    # ── FIN CAMBIO 3 ──────────────────────────────────────────────────────

    partes           = query.data.split("|")
    accion           = partes[0]
    numero_orden     = partes[1]
    telegram_cliente = partes[2] if len(partes) > 2 else None
    quien_presiona   = str(query.from_user.id)

    if not telegram_cliente:
        for tid, p in pedidos_tmp.items():
            if p.get("numero") == numero_orden:
                telegram_cliente = tid
                break

    # ── SECURITY: verificar quién puede confirmar pago ────────────────────
    if accion in ["pago_ok", "pago_error"]:
        if not puede_confirmar_pago(quien_presiona):
            await query.answer(msg_acceso_denegado(), show_alert=True)
            log_accion(quien_presiona, "acceso_denegado",
                       {"accion": accion, "numero_orden": numero_orden})
            return

    # ── SECURITY: verificar quién puede marcar despacho ───────────────────
    if accion == "despachado":
        if not puede_despachar(quien_presiona):
            await query.answer(msg_acceso_denegado(), show_alert=True)
            log_accion(quien_presiona, "acceso_denegado",
                       {"accion": "despachado", "numero_orden": numero_orden})
            return
    # ── FIN SECURITY ──────────────────────────────────────────────────────

    if accion.startswith("eval_"):
        categoria        = accion.replace("eval_", "")
        puntuacion       = int(partes[1])
        numero_orden     = partes[2]
        telegram_cliente = partes[3]

        guardar_puntuacion_parcial(numero_orden, telegram_cliente, categoria, puntuacion)
        if telegram_cliente not in pedidos_tmp:
            pedidos_tmp[telegram_cliente] = {}
        pedidos_tmp[telegram_cliente]["numero"] = numero_orden

        estrellas = "⭐" * puntuacion
        try:
            await query.edit_message_text(
                text=query.message.text + "\n\n" + estrellas + " Gracias!")
        except Exception:
            pass

        tipo = pedidos_tmp.get(telegram_cliente, {}).get("tipo", "bar")

        if categoria == "producto":
            await enviar_pregunta_evaluacion(context, telegram_cliente, numero_orden, "servicio")
        elif categoria == "servicio":
            if tipo == "domicilio":
                await enviar_pregunta_evaluacion(context, telegram_cliente, numero_orden, "delivery")
            else:
                estados[telegram_cliente] = "evaluando"
                await context.bot.send_message(
                    chat_id=int(telegram_cliente),
                    text="Tienes alguna sugerencia o comentario para nosotros? "
                         "(Escribe lo que quieras o di 'no' si no tienes)")
        elif categoria == "delivery":
            estados[telegram_cliente] = "evaluando"
            await context.bot.send_message(
                chat_id=int(telegram_cliente),
                text="Tienes alguna sugerencia o comentario para nosotros? "
                     "(Escribe lo que quieras o di 'no' si no tienes)")
        return

    if accion == "pago_ok":
        confirmar_pago(numero_orden, str(query.from_user.id))
        log_accion(quien_presiona, "pago_confirmado", {"numero_orden": numero_orden})
        try:
            await query.edit_message_caption(
                caption=(query.message.caption or "") + "\n\nPAGO CONFIRMADO")
        except Exception:
            try:
                await query.edit_message_text(
                    text=(query.message.text or "") + "\n\nPAGO CONFIRMADO")
            except Exception:
                pass
        if telegram_cliente:
            tipo = pedidos_tmp.get(telegram_cliente, {}).get("tipo", "bar")
            if tipo == "domicilio":
                await context.bot.send_message(
                    chat_id=int(telegram_cliente),
                    text="Pago confirmado! Ahora necesito coordinar tu entrega.")
                await solicitar_datos_domicilio(context, telegram_cliente)
            else:
                estados[telegram_cliente] = "pedido_completo"
                await context.bot.send_message(
                    chat_id=int(telegram_cliente),
                    text="Pago confirmado! Estamos preparando tu pedido. Te avisamos cuando este listo.")
                await enviar_orden_admin_despacho(context, telegram_cliente, numero_orden, tipo)

    elif accion == "pago_error":
        rechazar_pago(numero_orden)
        log_accion(quien_presiona, "pago_error", {"numero_orden": numero_orden})
        try:
            await query.edit_message_caption(
                caption=(query.message.caption or "") + "\n\nERROR EN PAGO")
        except Exception:
            try:
                await query.edit_message_text(
                    text=(query.message.text or "") + "\n\nERROR EN PAGO")
            except Exception:
                pass
        if telegram_cliente:
            estados[telegram_cliente] = "esperando_comprobante"
            await context.bot.send_message(
                chat_id=int(telegram_cliente),
                text="Hubo un problema con tu pago. Por favor verifica con el administrador. "
                     "Si necesitas ayuda escribe: hablar con el administrador")

    elif accion == "despachado":
        log_accion(quien_presiona, "pedido_despachado", {"numero_orden": numero_orden})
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
            await enviar_pregunta_evaluacion(context, telegram_cliente, numero_orden, "producto")
        else:
            print(f"[ERROR] despachado sin telegram_cliente para orden {numero_orden}")


def main():
    init_database()
    app = ApplicationBuilder().token(TELEGRAM_TOKEN).build()
    notif.set_bot(app)
    app.add_handler(CommandHandler("start", cmd_start))
    # ── CAMBIO 2: Registrar comando /admin ────────────────────────────────
    app.add_handler(CommandHandler("admin", handle_admin_command))
    # ── FIN CAMBIO 2 ──────────────────────────────────────────────────────
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_texto))
    app.add_handler(MessageHandler(filters.PHOTO, handle_foto))
    app.add_handler(MessageHandler(filters.LOCATION, handle_ubicacion))
    app.add_handler(CallbackQueryHandler(handle_botones))
    print("RODAVI BAR Bot iniciado correctamente...")
    print("Presiona Ctrl+C para detener")
    app.run_polling()


if __name__ == "__main__":
    main()
