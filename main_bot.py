# main_bot.py — Bot principal RODAVI BAR
# Punto de entrada. Registra todos los handlers y arranca el polling.
#
# CAMBIOS EN ESTA VERSIÓN (integración module_delivery):
#   - Import de module_delivery
#   - handle_ubicacion(): reemplaza el envío incorrecto al admin por asignar_delivery()
#   - handle_texto(): agrega estado "esperando_precio_delivery" para repartidores
#   - handle_botones(): enruta callbacks delivery_acepto / delivery_entregado / cliente_recibio
#   - handle_botones() > despachado: llama notificar_delivery_pedido_listo() si es domicilio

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
from modules.module_database import (init_database, guardar_evaluacion,
                                      guardar_puntuacion_parcial, agregar_resena,
                                      get_evaluacion)
from modules.module_users import get_or_create_user, log_mensaje, update_user_field
from modules.module_ai_waiter import chat_with_ai
from modules.module_payments import (registrar_pago, confirmar_pago, rechazar_pago,
                                      get_instrucciones_pago, get_opciones_pago_texto)
from modules.module_orders import generar_numero_orden, crear_pedido, get_pedido
from modules.module_cart import (iniciar_carrito, get_carrito,
                                  actualizar_sabor, get_contexto_para_ia,
                                  get_total, get_resumen_carrito,
                                  limpiar_carrito, carrito_vacio, SABORES,
                                  parsear_confirmaciones_ia, sincronizar_carrito_desde_ia,
                                  parsear_resumen_y_construir_carrito)
from modules import module_notifications as notif
from modules.module_security import (
    check_rate_limit, puede_confirmar_pago, puede_despachar,
    msg_acceso_denegado, msg_spam_bloqueado, log_accion
)
from modules.module_admin import (handle_admin_command,
                                   handle_admin_callback,
                                   handle_admin_mensaje,
                                   handle_cancelar_command)
from modules.module_reports import handle_reportes_command, handle_reportes_callback
# ── DELIVERY: nuevo módulo ────────────────────────────────────────────────────
from modules.module_delivery import (
    asignar_delivery,
    handle_precio_delivery,
    notificar_delivery_pedido_listo,
    handle_callback_delivery_acepto,
    handle_callback_delivery_entregado,
    handle_callback_cliente_recibio,
    handle_callback_cliente_inconforme,
    handle_callback_cliente_no_recibio
)
# ── FIN DELIVERY ──────────────────────────────────────────────────────────────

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

# Frases que indican que el cliente terminó de pedir → Python toma control
FRASES_CIERRE_PEDIDO = [
    # Frases directas
    "nada mas", "nada más", "con eso esta", "con eso está", "eso es todo",
    "solo eso", "eso nomas", "eso nomás", "ya es todo", "es todo",
    "ya no quiero nada", "eso seria todo", "eso sería todo",
    "no quiero nada mas", "no quiero nada más", "eso es lo que quiero",
    "con eso me alcanza", "nada más gracias", "nada mas gracias",
    # Frases adicionales comunes
    "ya es todo gracias", "ya es todo, gracias", "con eso está bien",
    "eso nomás gracias", "con eso nomás", "con eso nomás gracias",
    "hasta ahí", "hasta ahi", "no más", "no mas", "suficiente",
    "ya no quiero mas", "ya no quiero más", "con eso ya",
    "eso sería", "eso seria", "ya terminé", "ya termine",
    "listo gracias", "listo, gracias", "eso es todo gracias",
    "no quiero mas nada", "no quiero más nada",
    # Confirmaciones cortas cuando el carrito no está vacío
    "listo", "ok listo", "ya listo",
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

# Mapa de palabras clave → archivo de imagen del producto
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

# Patrones que indican que el cliente pregunta POR información (no pide el producto)
PREGUNTAS_IMAGEN = [
    "que tiene", "que lleva", "como es", "que ingredientes", "cuales son",
    "que es la", "que es el", "de que es", "como esta hecha", "como esta hecho",
    "me puedes decir", "cuentame", "explicame", "que contiene",
    "que trae", "que le ponen", "como se prepara", "muestrame", "muéstrame",
    "tienes foto", "puedo ver",
    "y la", "y el", "y esa", "y ese",
]


# ─────────────────────────────────────────────
# FUNCIONES AUXILIARES
# ─────────────────────────────────────────────

def detectar_imagen(texto: str) -> str | None:
    """
    Devuelve la ruta de la imagen si el mensaje pregunta por un producto específico.
    Detecta frases informativas directas y seguimientos contextuales ("Y la rusa?").
    """
    import re as _re
    texto_norm = texto.lower().strip()

    es_informativa = any(p in texto_norm for p in PREGUNTAS_IMAGEN)

    if not es_informativa:
        if _re.match(r'^(y|también|tambien)\s+(la|el|esa|ese|las|los)\s+\S', texto_norm):
            es_informativa = True

    if not es_informativa:
        return None

    for clave in sorted(IMAGENES.keys(), key=lambda x: len(x), reverse=True):
        if clave in texto_norm:
            ruta = MEDIA_PATH + IMAGENES[clave]
            if os.path.exists(ruta):
                return ruta
            else:
                print(f"[IMAGEN] Archivo no encontrado: {ruta}")
                return None
    return None

def _restaurar_pedido_tmp(telegram_cliente: str, numero_orden: str) -> dict:
    """
    Garantiza que pedidos_tmp[telegram_cliente] tiene el campo 'tipo' correcto.

    Caso normal: el entry existe en memoria con 'tipo' → no hace nada.
    Caso post-reinicio: recupera el pedido desde la BD y reconstruye el entry.

    IMPORTANTE — fallbacks NULL-safe:
    dict.get("tipo", "bar") devuelve None si el campo existe pero es NULL.
    Usamos `or "bar"` para cubrir ambos casos: campo ausente Y campo NULL.
    """
    if pedidos_tmp.get(telegram_cliente, {}).get("tipo"):
        return pedidos_tmp[telegram_cliente]

    print(f"[RESTAURAR] pedidos_tmp sin 'tipo' para {telegram_cliente}, "
          f"recuperando orden {numero_orden} desde BD...")

    pedido_bd = get_pedido(numero_orden)
    if not pedido_bd:
        # Pedido no encontrado en BD — puede ocurrir si el bot se reinició
        # antes de que se llamara a crear_pedido() (muy temprano en el flujo).
        # No se puede recuperar el tipo automáticamente; se escala al admin.
        print(f"[RESTAURAR] ⚠️ Orden {numero_orden} no encontrada en BD. "
              f"El flujo post-pago puede no ejecutarse correctamente.")
        pedidos_tmp.setdefault(telegram_cliente, {})
        return pedidos_tmp[telegram_cliente]

    # Reconstruir el entry con fallbacks NULL-safe (or en lugar de default en get)
    # Razón: dict.get("campo", "default") retorna None si el campo existe con valor NULL.
    # La forma correcta es dict.get("campo") or "default".
    pedidos_tmp[telegram_cliente] = {
        "numero":      pedido_bd.get("numero_orden") or numero_orden,
        "tipo":        pedido_bd.get("tipo") or "bar",
        "total":       pedido_bd.get("total") or 0,
        "metodo_pago": pedido_bd.get("metodo_pago") or "efectivo",
        "estado":      pedido_bd.get("estado") or "pendiente",
    }

    # Restaurar el estado del cliente para que los mensajes post-callback
    # sean coherentes (no queden en "conversando")
    estado_bd = pedido_bd.get("estado") or ""
    if estado_bd == "pago_confirmado":
        estados[telegram_cliente] = "pedido_completo"
    elif estado_bd in ("pendiente", "esperando_pago"):
        estados[telegram_cliente] = "pago_verificando"

    tipo_restaurado = pedidos_tmp[telegram_cliente]["tipo"]
    print(f"[RESTAURAR] OK — tipo='{tipo_restaurado}' "
          f"estado='{estado_bd}' para {telegram_cliente}")

    return pedidos_tmp[telegram_cliente]

def nueva_sesion(telegram_id: str):
    historiales[telegram_id] = []
    estados[telegram_id]     = "conversando"
    pedidos_tmp[telegram_id] = {}
    iniciar_carrito(telegram_id)


def teclado_confirmar_pago(numero_orden, telegram_id):
    return InlineKeyboardMarkup([[
        InlineKeyboardButton("Confirmado",
                             callback_data=f"pago_ok|{numero_orden}|{telegram_id}"),
        InlineKeyboardButton("Error en pago",
                             callback_data=f"pago_error|{numero_orden}|{telegram_id}")
    ]])


def teclado_confirmar_despacho(numero_orden, telegram_id):
    return InlineKeyboardMarkup([[
        InlineKeyboardButton("Pedido despachado",
                             callback_data=f"despachado|{numero_orden}|{telegram_id}")
    ]])


def teclado_calificacion(categoria: str, numero_orden: str, telegram_id: str):
    estrellas = ["⭐", "⭐⭐", "⭐⭐⭐", "⭐⭐⭐⭐", "⭐⭐⭐⭐⭐"]
    botones   = [
        InlineKeyboardButton(
            estrellas[i],
            callback_data=f"eval_{categoria}|{i+1}|{numero_orden}|{telegram_id}"
        )
        for i in range(5)
    ]
    return InlineKeyboardMarkup([botones])


def teclado_acepto_pedido(numero_orden: str, telegram_id: str) -> InlineKeyboardMarkup:
    """Botón que el cliente presiona para confirmar que el resumen del pedido es correcto."""
    return InlineKeyboardMarkup([[
        InlineKeyboardButton(
            "✅ Confirmar pedido",
            callback_data=f"pedido_aceptado|{numero_orden}|{telegram_id}"
        )
    ]])


def teclado_tipo_servicio():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🍺 En el bar",    callback_data="tipo_servicio|bar")],
        [InlineKeyboardButton("🥡 Para llevar",  callback_data="tipo_servicio|llevar")],
        [InlineKeyboardButton("🛵 A domicilio",  callback_data="tipo_servicio|domicilio")],
    ])


def teclado_metodo_pago_bar():
    """Botones inline para elegir método de pago cuando el servicio es en el bar."""
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("💵 Efectivo",               callback_data="metodo_pago_bar|efectivo")],
        [InlineKeyboardButton("🏦 Transferencia bancaria",  callback_data="metodo_pago_bar|transferencia")],
        [InlineKeyboardButton("📱 De Una! (QR Pichincha)",  callback_data="metodo_pago_bar|deuna")],
    ])


async def enviar_pregunta_evaluacion(context, telegram_id: str,
                                     numero_orden: str, categoria: str):
    preguntas = {
        "producto": "Como calificas nuestros productos en este pedido?",
        "servicio": "Como calificas la atencion que recibiste?",
        "delivery": "Como calificas el servicio de delivery?"
    }
    pregunta = preguntas.get(categoria, "")
    await context.bot.send_message(
        chat_id=int(telegram_id),
        text=pregunta,
        reply_markup=teclado_calificacion(categoria, numero_orden, telegram_id)
    )


# ─────────────────────────────────────────────
# JOBS — recordatorios periódicos
# ─────────────────────────────────────────────

async def recordatorio_comprobante(context: ContextTypes.DEFAULT_TYPE):
    """
    Recordatorio periódico para pagos pendientes.
    Maneja DOS casos según el método de pago:
    - efectivo:     recuerda al cliente ir a la barra y al admin confirmar
    - transferencia/deuna: recuerda al cliente enviar el comprobante
    """
    data         = context.job.data
    telegram_id  = data["telegram_id"]
    numero_orden = data["numero_orden"]
    intento      = data["intento"]

    # Si el admin ya confirmó (estado cambió), el job se cancela solo
    if estados.get(telegram_id) != "pago_verificando":
        return

    metodo = pedidos_tmp.get(telegram_id, {}).get("metodo_pago", "transferencia")

    if intento >= PAGO_MAX_INTENTOS:
        if metodo == "efectivo":
            msg_pendiente = (
                f"Tu pedido {numero_orden} quedo pendiente porque no pudimos "
                f"confirmar tu pago en efectivo.\n\n"
                f"Cuando quieras retomarlo escribe /start. "
                f"O si necesitas ayuda escribe: hablar con el administrador"
            )
        else:
            msg_pendiente = (
                f"Tu pedido {numero_orden} quedo pendiente porque no recibimos "
                f"el comprobante de pago.\n\n"
                f"Cuando quieras retomarlo escribe /start. "
                f"O si necesitas ayuda escribe: hablar con el administrador"
            )
        await context.bot.send_message(chat_id=int(telegram_id), text=msg_pendiente)
        await context.bot.send_message(
            chat_id=ADMIN_CHAT_ID,
            text=(
                f"⚠️ Pedido {numero_orden} cancelado por falta de confirmación de pago.\n"
                f"Método: {metodo} | Cliente ID: {telegram_id}"
            )
        )
        estados[telegram_id] = "conversando"
        return

    # ── Recordatorio al cliente ───────────────────────────────────────────
    if metodo == "efectivo":
        await context.bot.send_message(
            chat_id=int(telegram_id),
            text=(
                f"Hola! Tu pedido {numero_orden} sigue esperando confirmacion de pago. 😊\n\n"
                f"Recuerda acercarte a la barra y pagar al administrador para que "
                f"empecemos a preparar tu pedido."
            )
        )
        # Reenviar botón al admin para que confirme cuando el cliente pague
        resumen = get_resumen_carrito(telegram_id, numero_orden)
        await context.bot.send_message(
            chat_id=ADMIN_CHAT_ID,
            text=(
                f"💵 RECORDATORIO — PAGO EN EFECTIVO PENDIENTE\n"
                f"━━━━━━━━━━━━━━━━━━━━━\n"
                f"🔖 Orden: {numero_orden}\n"
                f"👤 Cliente ID: {telegram_id}\n"
                f"⏳ Intento: {intento} de {PAGO_MAX_INTENTOS}\n\n"
                f"{resumen}\n\n"
                f"Confirma cuando el cliente haya pagado en caja."
            ),
            reply_markup=teclado_confirmar_pago(numero_orden, telegram_id)
        )
    else:
        await context.bot.send_message(
            chat_id=int(telegram_id),
            text=(
                f"Hola! Tu pedido {numero_orden} aun no tiene comprobante de pago. 😊\n\n"
                f"Por favor enviame la foto del comprobante para procesar tu pedido."
            )
        )

    # Programar siguiente recordatorio (auto-referencia correcta)
    context.job_queue.run_once(
        recordatorio_comprobante,
        when=PAGO_RECORDATORIO,
        data={"telegram_id": telegram_id, "numero_orden": numero_orden,
              "intento": intento + 1},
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
        text=f"Recordatorio: orden {numero_orden} esperando confirmacion de despacho.",
        reply_markup=teclado_confirmar_despacho(numero_orden, telegram_id)
    )
    context.job_queue.run_once(
        recordatorio_despacho,
        when=DESPACHO_RECORDATORIO,
        data=data,
        name=f"despacho_{numero_orden}"
    )


async def enviar_orden_admin_despacho(context, telegram_id, numero_orden, tipo):
    """Envía la Orden de Despacho al empleado/admin con botón de confirmación."""
    resumen = get_resumen_carrito(telegram_id, numero_orden)
    await context.bot.send_message(
        chat_id=ADMIN_CHAT_ID,
        text=f"ORDEN PARA DESPACHO\n{resumen}\nTipo: {tipo}",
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
    cliente           = get_or_create_user(telegram_id)
    direccion_guardada = cliente.get("direccion", "")

    if direccion_guardada:
        tiene_ubicacion = bool(cliente.get("ubicacion_lat"))
        if tiene_ubicacion:
            msg = (
                f"Tu ultima direccion de entrega fue:\n\n"
                f"📍 {direccion_guardada}\n\n"
                f"Es la misma direccion? Si dices SI, usaremos tambien tu "
                f"ubicacion guardada y no tendras que compartirla de nuevo.\n\n"
                f"O enviame los nuevos datos:\n"
                f"- Nombre completo\n"
                f"- Cedula (para facturacion)\n"
                f"- Direccion exacta con referencia"
            )
        else:
            msg = (
                f"Tu ultima direccion de entrega fue:\n\n"
                f"📍 {direccion_guardada}\n\n"
                f"Es la misma direccion? Responde SI o enviame los nuevos datos:\n"
                f"- Nombre completo\n"
                f"- Cedula (para facturacion)\n"
                f"- Direccion exacta con referencia"
            )
    else:
        msg = MSG_PEDIR_DATOS_DOMICILIO

    estados[telegram_id] = "esperando_datos_domicilio"
    await context.bot.send_message(chat_id=int(telegram_id), text=msg)


async def _procesar_tipo_servicio(context, telegram_id: str, tipo_elegido: str,
                                   reply_target=None):
    """
    Lógica compartida de procesamiento del tipo de servicio.
    Llamada tanto desde handle_botones (callback inline) como desde
    handle_texto (fallback cuando el cliente escribe en vez de presionar).

    reply_target: objeto mensaje para responder (solo cuando viene de texto).
    """
    pedidos_tmp.setdefault(telegram_id, {})["tipo"] = tipo_elegido
    numero_orden = pedidos_tmp[telegram_id].get("numero") or generar_numero_orden()
    pedidos_tmp[telegram_id]["numero"] = numero_orden
    pedidos_tmp[telegram_id]["total"]  = get_total(telegram_id)

    # Persistir el pedido en BD ahora que conocemos el tipo.
    # Esto permite que _restaurar_pedido_tmp() recupere el tipo correcto
    # si el bot se reinicia antes de que el admin confirme el pago.
    # INSERT OR IGNORE: si ya existe (reintentos), no genera error ni duplicados.
    items_actuales = get_carrito(telegram_id)
    if items_actuales:
        crear_pedido(telegram_id, items_actuales, tipo_elegido, numero_orden)

    print(f"[TIPO] Elegido: {tipo_elegido} — Orden: {numero_orden} — Cliente: {telegram_id}")
    log_accion(telegram_id, "tipo_servicio_elegido",
               {"tipo": tipo_elegido, "numero_orden": numero_orden})

    async def _enviar(text, **kwargs):
        """Envía respuesta usando reply_target si existe, o send_message."""
        if reply_target:
            await reply_target.reply_text(text, **kwargs)
        else:
            await context.bot.send_message(chat_id=int(telegram_id), text=text, **kwargs)

    if tipo_elegido == "bar":
        estados[telegram_id] = "esperando_metodo_pago_bar"
        await _enviar(
            "¿Cómo deseas pagar? 💳",
            reply_markup=teclado_metodo_pago_bar()
        )
    else:
        # Para llevar y domicilio: solo transferencia bancaria.
        # cuando el cliente transfiere desde Guayaquil o Produbanco.
        estados[telegram_id] = "esperando_banco_transferencia"
        await _enviar(get_opciones_pago_texto(tipo_elegido))


# ─────────────────────────────────────────────
# HANDLERS PRINCIPALES
# ─────────────────────────────────────────────

async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user        = update.effective_user
    telegram_id = str(user.id)
    cliente     = get_or_create_user(telegram_id, user.first_name)
    nueva_sesion(telegram_id)
    nombre = cliente.get("nombre", "")
    msg    = (
        f"Hola {nombre}! Bienvenido a RODAVI BAR! Soy tu asistente virtual. "
        f"Puedes pedirme el menu o dime directamente que deseas."
        if nombre else
        "Hola! Bienvenido a RODAVI BAR! Como te llamas para atenderte mejor?"
    )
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

    # ── Panel admin tiene prioridad ───────────────────────────────────────
    if await handle_admin_mensaje(update, context):
        return

    if telegram_id not in historiales:
        nueva_sesion(telegram_id)

    estado_actual = estados.get(telegram_id, "conversando")
    texto_norm    = texto.lower().strip()

    # ── DELIVERY: precio enviado por repartidor ───────────────────────────
    manejado = await handle_precio_delivery(
        update, context, estados, pedidos_tmp,
        enviar_orden_admin_despacho
    )
    if manejado:
        return

    # ── Estado: despedida — único estado que silencia el bot ─────────────
    # Cualquier otro estado SIEMPRE pasa por la IA antes de cualquier acción.
    if estado_actual == "despedida":
        print(f"[FLUJO] Mensaje ignorado en estado despedida: '{texto[:30]}'")
        return

    # ── Saludo = nueva sesión ─────────────────────────────────────────────
    if any(texto_norm == s or texto_norm.startswith(s + " ") for s in FRASES_SALUDO):
        nueva_sesion(telegram_id)
        estado_actual = "conversando"
        cliente = get_or_create_user(telegram_id, user.first_name)
        nombre  = cliente.get("nombre", "")
        msg     = (f"Hola {nombre}! Que gusto verte de nuevo. En que te puedo ayudar?"
                   if nombre else
                   "Hola! Bienvenido a RODAVI BAR! Como te llamas para atenderte mejor?")
        await update.message.reply_text(msg)
        log_mensaje(telegram_id, msg, es_bot=True)
        return

    # ── Solicitud de hablar con admin ─────────────────────────────────────
    if any(f in texto_norm for f in FRASES_ADMIN):
        await update.message.reply_text(
            "Con gusto! El administrador se comunicara contigo en breve.")
        await context.bot.send_message(
            chat_id=ADMIN_CHAT_ID,
            text=f"SOLICITUD DE CONTACTO\nCliente ID: {telegram_id} solicita hablar con el administrador."
        )
        log_mensaje(telegram_id,
                    "Ya notifique al administrador. El se comunicara contigo en breve.",
                    es_bot=True)
        return

    # ─────────────────────────────────────────────────────────────────────
    # ARQUITECTURA IA-FIRST
    # ─────────────────────────────────────────────────────────────────────
    # A partir de aquí TODO mensaje pasa por la IA, sin excepción.
    # El estado actual se inyecta como contexto al prompt para que la IA:
    #   1. Responda lo que el cliente preguntó, reclamó o corrigió
    #   2. Recuerde al cliente el paso técnico pendiente al final
    # Después de la respuesta IA, Python verifica si el mensaje contiene
    # una selección técnica válida y ejecuta la acción correspondiente.
    # NUNCA se usan listas de frases hardcodeadas para detectar intenciones
    # conversacionales — eso es exactamente lo que la IA debe resolver.
    # ─────────────────────────────────────────────────────────────────────

    # Auto-reset si el cliente escribe después de un pedido completado
    if estado_actual == "pedido_completo":
        nueva_sesion(telegram_id)
        estado_actual = "conversando"

    # ── Actualizar carrito (solo en estados conversacionales) ─────────────
    ESTADOS_SIN_CARRITO = {"esperando_comprobante", "pago_verificando",
                           "esperando_ubicacion", "evaluando",
                           "esperando_confirmacion_pedido"}

    if estado_actual not in ESTADOS_SIN_CARRITO:
        # Actualizar carrito con el mensaje actual
        es_solo_sabor = False
        for sabor in SABORES:
            variantes = [sabor, sabor.capitalize(), sabor.upper(),
                         "de " + sabor, "de " + sabor.capitalize()]
            if texto_norm in variantes:
                actualizar_sabor(telegram_id, sabor)
                es_solo_sabor = True
                break

        # Nota: el carrito se actualiza exclusivamente por sincronizar_carrito_desde_ia()
        # después de cada respuesta de la IA (arquitectura IA-first).
        # El bloque de parseo Python fue eliminado para evitar doble escritura.

        # Detectar tipo de servicio mencionado en texto libre
        if any(p in texto_norm for p in ["a domicilio", "domicilio"]):
            pedidos_tmp.setdefault(telegram_id, {})["tipo"] = "domicilio"
        elif any(p in texto_norm for p in ["para llevar", "llevar"]):
            pedidos_tmp.setdefault(telegram_id, {})["tipo"] = "llevar"
        elif any(p in texto_norm for p in ["en el bar", "aqui en el bar"]):
            pedidos_tmp.setdefault(telegram_id, {})["tipo"] = "bar"

    # ── Estado: evaluando ─────────────────────────────────────────────────
    if estado_actual == "evaluando":
        resena       = texto if not any(f in texto_norm for f in FRASES_DESPEDIDA) else ""
        numero_orden = pedidos_tmp.get(telegram_id, {}).get("numero", "")
        if resena and numero_orden:
            agregar_resena(numero_orden, resena)
        cliente = get_or_create_user(telegram_id)
        nombre  = cliente.get("nombre", "")
        if resena:
            msg = (f"Gracias por tu comentario, {nombre}! Nos ayuda mucho a mejorar. "
                   if nombre else "Gracias por tu comentario! Nos ayuda mucho a mejorar. ")
        else:
            msg = f"Fue un placer atenderte{(', ' + nombre) if nombre else ''}! "
        msg += "Cuando quieras hacer otro pedido escribe /start. Hasta pronto! 🍺"
        estados[telegram_id] = "despedida"
        await update.message.reply_text(msg)
        if pedidos_tmp.get(telegram_id, {}).get("inconforme") and numero_orden:
            eval_data = get_evaluacion(numero_orden)
            if eval_data:
                estrellas = lambda n: ("⭐" * n) if n else "Sin calificar"
                resena_txt = eval_data.get("resena") or "Sin comentario"
                texto_eval = (
                    f"⚠️ EVALUACIÓN — CLIENTE INCONFORME\n"
                    f"━━━━━━━━━━━━━━━━━━━━━\n"
                    f"🔖 Orden: {numero_orden}\n"
                    f"👤 Cliente: {nombre or telegram_id}\n\n"
                    f"⭐ Producto:  {estrellas(eval_data.get('puntuacion_producto'))}\n"
                    f"⭐ Atención:  {estrellas(eval_data.get('puntuacion_servicio'))}\n"
                    f"⭐ Delivery:  {estrellas(eval_data.get('puntuacion_delivery'))}\n\n"
                    f"💬 Comentario: {resena_txt}"
                )
                await context.bot.send_message(chat_id=ADMIN_CHAT_ID, text=texto_eval)
            pedidos_tmp[telegram_id].pop("inconforme", None)
        return

    # ── CAMBIO DE MÉTODO DE PAGO (solo si admin aún no confirmó) ─────────
    # El cliente puede pedir cambiar la forma de pago mientras el estado sea
    # "pago_verificando" y el admin no haya presionado "Confirmado" todavía.
    if estado_actual == "pago_verificando":
        FRASES_CAMBIO_PAGO = [
            "transferencia", "pagar con transferencia", "pago con transferencia",
            "de una", "deuna", "qr", "pagar con qr",
            "cambiar forma de pago", "cambiar metodo de pago", "cambiar pago",
            "otra forma de pago", "otro metodo", "cambiar", "pagar diferente",
            "pagar con otra", "quiero cambiar", "puedo pagar con",
            "pago por transferencia", "pago por banco",
        ]
        tipo_pedido = pedidos_tmp.get(telegram_id, {}).get("tipo", "bar")
        quiere_cambiar = any(f in texto_norm for f in FRASES_CAMBIO_PAGO)

        if quiere_cambiar and tipo_pedido == "bar":
            # Cancelar job de recordatorio activo
            for job in context.job_queue.get_jobs_by_name(f"recordatorio_{telegram_id}"):
                job.schedule_removal()
            # Notificar al admin que el cliente canceló ese método
            numero_orden_cambio = pedidos_tmp.get(telegram_id, {}).get("numero", "S/N")
            metodo_anterior     = pedidos_tmp.get(telegram_id, {}).get("metodo_pago", "")
            await context.bot.send_message(
                chat_id=ADMIN_CHAT_ID,
                text=(
                    f"ℹ️ CAMBIO DE MÉTODO DE PAGO\n"
                    f"Orden: {numero_orden_cambio}\n"
                    f"Cliente ID: {telegram_id}\n"
                    f"El cliente solicitó cambiar el método '{metodo_anterior}'. "
                    f"NO confirmar el pago anterior."
                )
            )
            # Resetear al estado de elección de método
            pedidos_tmp[telegram_id]["metodo_pago"] = None
            estados[telegram_id] = "esperando_metodo_pago_bar"
            await update.message.reply_text(
                "¡Sin problema! Elige cómo prefieres pagar 😊",
                reply_markup=teclado_metodo_pago_bar()
            )
            log_accion(telegram_id, "cambio_metodo_pago",
                       {"anterior": metodo_anterior, "orden": numero_orden_cambio})
            return
    # ── FIN CAMBIO DE MÉTODO ──────────────────────────────────────────────

    # ── CONFIRMACIÓN DIRECTA DE DIRECCIÓN GUARDADA — sin llamar a la IA ──────
    # Cuando el cliente dice "Si", "sí", "la misma", etc. para confirmar la
    # dirección guardada, el flujo es 100% técnico. Llamar a la IA aquí solo
    # genera un mensaje confuso. Se intercepta antes de la llamada a Groq.
    if estado_actual == "esperando_datos_domicilio":
        cliente_pre  = get_or_create_user(telegram_id)
        dir_pre      = cliente_pre.get("direccion", "")
        confirma_pre = dir_pre and any(
            texto_norm == f or texto_norm.startswith(f) for f in FRASES_CONFIRMACION
        )
        if confirma_pre:
            lat_pre = cliente_pre.get("ubicacion_lat")
            lon_pre = cliente_pre.get("ubicacion_lon")
            num_pre = pedidos_tmp.get(telegram_id, {}).get("numero", "S/N")
            res_pre = get_resumen_carrito(telegram_id, num_pre)
            estados[telegram_id] = "pedido_completo"
            if lat_pre and lon_pre:
                print(f"[DOMICILIO] Confirmación directa — usando dirección guardada para {telegram_id}")
                await asignar_delivery(
                    context=context, telegram_cliente=telegram_id,
                    numero_orden=num_pre, direccion=dir_pre,
                    lat=float(lat_pre), lon=float(lon_pre),
                    resumen_pedido=res_pre, estados=estados, pedidos_tmp=pedidos_tmp
                )
            else:
                await update.message.reply_text(MSG_PEDIR_UBICACION)
                estados[telegram_id] = "esperando_ubicacion"
            return  # ← sin llamar a la IA
    # ── FIN CONFIRMACIÓN DIRECTA ──────────────────────────────────────────
    numero_orden_actual = pedidos_tmp.get(telegram_id, {}).get("numero", "")
    contexto_carrito    = get_contexto_para_ia(telegram_id, numero_orden_actual)
    cliente             = get_or_create_user(telegram_id, user.first_name)
    respuesta           = chat_with_ai(
        texto,
        historiales[telegram_id],
        dict(cliente),
        contexto_carrito,
        estado=estado_actual          # ← contexto de estado para la IA
    )

    historiales[telegram_id].append({"role": "user",      "content": texto})
    historiales[telegram_id].append({"role": "assistant", "content": respuesta})
    log_mensaje(telegram_id, respuesta, es_bot=True)

    # ── RESUMEN FINAL: IA generó el PASO 5 — reconstruir carrito y mostrar botón ──
    # La IA es la única fuente de verdad. Cuando genera el resumen, reconstruimos
    # el carrito desde él (parsear_resumen_y_construir_carrito) para garantizar
    # que lo que el cliente confirma coincide exactamente con lo que verá en el carrito.
    if "RESUMEN DE TU PEDIDO" in respuesta.upper():
        numero_orden_resumen = pedidos_tmp.get(telegram_id, {}).get("numero") or generar_numero_orden()
        pedidos_tmp.setdefault(telegram_id, {})["numero"] = numero_orden_resumen
        parsear_resumen_y_construir_carrito(telegram_id, respuesta)
        estados[telegram_id] = "esperando_confirmacion_pedido"
        # _send_safe: el resumen llega después de esperar el rate-limit de Groq (hasta 40s),
        # lo que puede cerrar la conexión TCP con Telegram. Se reintenta hasta 3 veces.
        await _send_safe(update.message.reply_text(
            respuesta,
            reply_markup=teclado_acepto_pedido(numero_orden_resumen, telegram_id)
        ))
        return
    # ── FIN RESUMEN FINAL ─────────────────────────────────────────────────

    # ── SINCRONIZAR CARRITO CON LO QUE LA IA CONFIRMÓ ────────────────────
    # La IA es la fuente de verdad. Si confirmó "Listo! Nx [producto] anotado",
    # el carrito debe coincidir exactamente con eso, independientemente de cómo
    # el cliente expresó el pedido (correcciones, alias, cambios, etc).
    # Solo aplicar cuando estamos en estados conversacionales (tomando el pedido).
    if estado_actual not in {"esperando_tipo_servicio", "esperando_metodo_pago_bar",
                             "esperando_banco_transferencia", "esperando_comprobante",
                             "pago_verificando", "esperando_datos_domicilio",
                             "esperando_ubicacion", "evaluando", "pedido_completo",
                             "esperando_confirmacion_pedido"}:
        _confirmaciones = parsear_confirmaciones_ia(respuesta)
        if _confirmaciones:
            sincronizar_carrito_desde_ia(telegram_id, _confirmaciones)
    # ── FIN SINCRONIZACIÓN ────────────────────────────────────────────────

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

    # ─────────────────────────────────────────────────────────────────────
    # POST-IA: acciones técnicas según estado
    # La IA ya respondió. Ahora Python verifica si el mensaje contiene
    # una selección técnica válida para avanzar en el flujo.
    # Si el cliente preguntó o reclamó, la IA lo atendió arriba y estos
    # bloques no disparan nada (no hay selección válida que procesar).
    # ─────────────────────────────────────────────────────────────────────

    # ── POST-IA: esperando tipo de servicio ───────────────────────────────
    if estado_actual == "esperando_tipo_servicio":
        tipo_elegido = None
        if any(p in texto_norm for p in ["en el bar", "aqui", "ahi", "aca", "🍺"]) or texto_norm == "1":
            tipo_elegido = "bar"
        elif any(p in texto_norm for p in ["para llevar", "llevar", "🥡"]) or texto_norm == "2":
            tipo_elegido = "llevar"
        elif any(p in texto_norm for p in ["a domicilio", "domicilio", "🛵"]) or texto_norm == "3":
            tipo_elegido = "domicilio"

        if tipo_elegido:
            await _procesar_tipo_servicio(context, telegram_id, tipo_elegido)
        else:
            # No hubo selección válida → re-mostrar resumen + botones
            if not carrito_vacio(telegram_id):
                resumen = get_resumen_carrito(telegram_id, numero_orden_actual)
                await update.message.reply_text(
                    resumen + "\n\n¿Cómo vas a disfrutar tu pedido?",
                    reply_markup=teclado_tipo_servicio()
                )
        return

    # ── POST-IA: esperando método de pago (bar) ───────────────────────────
    # Fallback: el cliente escribió el método en texto en vez de presionar el botón.
    # El flujo principal pasa por handle_botones (metodo_pago_bar|{metodo}).
    if estado_actual == "esperando_metodo_pago_bar":
        numero_orden = pedidos_tmp[telegram_id].get("numero") or generar_numero_orden()
        pedidos_tmp[telegram_id]["numero"] = numero_orden
        metodo = None
        if any(p in texto_norm for p in ["efectivo"]) or texto_norm == "1":
            metodo = "efectivo"
        elif any(p in texto_norm for p in ["transferencia", "banco"]) or texto_norm == "2":
            metodo = "transferencia"
        elif any(p in texto_norm for p in ["de una", "deuna", "qr"]) or texto_norm == "3":
            metodo = "deuna"

        if metodo == "efectivo":
            pedidos_tmp[telegram_id]["metodo_pago"] = "efectivo"
            total = get_total(telegram_id)
            pedidos_tmp[telegram_id]["total"] = total
            registrar_pago(numero_orden, "efectivo", total)
            resumen = get_resumen_carrito(telegram_id, numero_orden)
            await context.bot.send_message(
                chat_id=ADMIN_CHAT_ID,
                text=(
                    f"💵 PAGO EN EFECTIVO\n"
                    f"━━━━━━━━━━━━━━━━━━━━━\n"
                    f"👤 Cliente ID: {telegram_id}\n\n"
                    f"{resumen}\n\n"
                    f"Confirma cuando el cliente haya pagado en caja."
                ),
                reply_markup=teclado_confirmar_pago(numero_orden, telegram_id)
            )
            await update.message.reply_text(
                "Por favor acércate a la barra y paga al administrador. 😊\n\n"
                "En cuanto confirme tu pago, ¡empezamos a preparar tu pedido!"
            )
            estados[telegram_id] = "pago_verificando"
            context.job_queue.run_once(
                recordatorio_comprobante,
                when=PAGO_ESPERA_INICIAL,
                data={"telegram_id": telegram_id, "numero_orden": numero_orden, "intento": 1},
                name=f"recordatorio_{telegram_id}"
            )
            log_accion(telegram_id, "pedido_efectivo", {"numero_orden": numero_orden})

        elif metodo == "transferencia":
            pedidos_tmp[telegram_id]["metodo_pago"] = "transferencia"
            # Preguntar banco — el sistema envía datos exactos según el banco elegido
            estados[telegram_id] = "esperando_banco_transferencia"
            await update.message.reply_text(get_opciones_pago_texto('bar'))

        elif metodo == "deuna":
            pedidos_tmp[telegram_id]["metodo_pago"] = "deuna"
            estados[telegram_id] = "esperando_comprobante"
            await update.message.reply_text(
                "Perfecto! Escanea el código QR del letrero en el mostrador y "
                "envíame la foto del comprobante cuando hayas pagado. 📱"
            )
            context.job_queue.run_once(
                recordatorio_comprobante,
                when=PAGO_ESPERA_INICIAL,
                data={"telegram_id": telegram_id, "numero_orden": numero_orden, "intento": 1},
                name=f"recordatorio_{telegram_id}"
            )

        elif metodo is None:
            # El cliente preguntó o escribió algo diferente — la IA ya respondió.
            # Re-mostrar los botones para que pueda elegir.
            await update.message.reply_text(
                "¿Cómo deseas pagar? 💳",
                reply_markup=teclado_metodo_pago_bar()
            )
        return

    # ── POST-IA: esperando banco para transferencia ───────────────────────
    if estado_actual == "esperando_banco_transferencia":
        # Detectar el banco que menciona el cliente
        banco = None
        if any(p in texto_norm for p in ["pichincha", "bp", "banco p"]):
            banco = "pichincha"
        elif any(p in texto_norm for p in ["guayaquil", "bg", "b. guayaquil", "bguayaquil"]):
            banco = "guayaquil"
        elif any(p in texto_norm for p in ["produbanco", "produ", "produc"]):
            banco = "produbanco"

        if banco:
            # Banco identificado → enviar datos correctos (con o sin cédula)
            tipo_servicio = pedidos_tmp.get(telegram_id, {}).get("tipo", "bar")
            datos_banco   = get_instrucciones_pago(tipo_servicio, "transferencia", banco)

            estados[telegram_id] = "esperando_comprobante"
            await update.message.reply_text(datos_banco, parse_mode="Markdown")

            # Lanzar recordatorio de comprobante
            numero_orden = pedidos_tmp[telegram_id].get("numero") or generar_numero_orden()
            pedidos_tmp[telegram_id]["numero"] = numero_orden
            context.job_queue.run_once(
                recordatorio_comprobante,
                when=PAGO_ESPERA_INICIAL,
                data={"telegram_id": telegram_id, "numero_orden": numero_orden,
                      "intento": 1},
                name=f"recordatorio_{telegram_id}"
            )
            log_accion(telegram_id, "banco_seleccionado",
                       {"banco": banco, "tipo": tipo_servicio})
        # Si banco es None → el cliente preguntó algo o no especificó el banco.
        # La IA ya respondió arriba (con ESTADO_CONTEXTOS "esperando_banco_transferencia")
        # y le recordó que mencione su banco. No hacer nada más aquí.
        return
    
    # ── POST-IA: esperando comprobante ────────────────────────────────────
    # La IA respondió y recordó al cliente enviar la foto.
    # El job de recordatorio automático sigue activo. No hay acción extra.
    if estado_actual == "esperando_comprobante":
        return

    # ── POST-IA: esperando datos de domicilio ─────────────────────────────
    if estado_actual == "esperando_datos_domicilio":
        cliente_actual     = get_or_create_user(telegram_id)
        direccion_guardada = cliente_actual.get("direccion", "")
        confirma_misma     = direccion_guardada and any(
            texto_norm == f or texto_norm.startswith(f) for f in FRASES_CONFIRMACION
        )
        if confirma_misma:
            lat_guardada = cliente_actual.get("ubicacion_lat")
            lon_guardada = cliente_actual.get("ubicacion_lon")
            if lat_guardada and lon_guardada:
                print(f"[DOMICILIO] Usando direccion+ubicacion guardada para {telegram_id}")
                pedido       = pedidos_tmp.get(telegram_id, {})
                numero_orden = pedido.get("numero", "S/N")
                resumen      = get_resumen_carrito(telegram_id, numero_orden)
                estados[telegram_id] = "pedido_completo"
                await asignar_delivery(
                    context=context, telegram_cliente=telegram_id,
                    numero_orden=numero_orden, direccion=direccion_guardada,
                    lat=float(lat_guardada), lon=float(lon_guardada),
                    resumen_pedido=resumen, estados=estados, pedidos_tmp=pedidos_tmp
                )
            else:
                await update.message.reply_text(MSG_PEDIR_UBICACION)
                estados[telegram_id] = "esperando_ubicacion"
        else:
            # Heurística: si el texto tiene suficiente contenido y no es una pregunta,
            # asumir que son datos de entrega y guardarlos
            es_datos = (len(texto.strip()) >= 15 and
                        not any(p in texto_norm for p in ["?", "como", "cuando", "donde", "que"]))
            if es_datos:
                update_user_field(telegram_id, "direccion", texto.strip())
                update_user_field(telegram_id, "datos_facturacion", texto.strip())
                update_user_field(telegram_id, "ubicacion_lat", None)
                update_user_field(telegram_id, "ubicacion_lon", None)
                print(f"[DOMICILIO] Datos nuevos guardados: {telegram_id}: {texto[:60]}...")
                await update.message.reply_text(MSG_PEDIR_UBICACION)
                estados[telegram_id] = "esperando_ubicacion"
            # Si era una pregunta, la IA ya respondió arriba. No hacer nada más.
        return

    # ── POST-IA: esperando ubicación GPS ─────────────────────────────────
    # La IA respondió y recordó cómo compartir la ubicación.
    # No hay acción técnica hasta recibir mensaje tipo LOCATION.
    if estado_actual == "esperando_ubicacion":
        return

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

    caption = (f"COMPROBANTE DE PAGO\nOrden: {numero_orden}\n"
               f"Total: ${total:.2f}\nMetodo: {metodo}\n"
               f"Tipo: {tipo}\nCliente ID: {telegram_id}\n---\n{resumen}")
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
    """
    Recibe la ubicación GPS del cliente para domicilio.
    ── CAMBIO DELIVERY ──
    Antes: enviaba datos directamente al admin con botón de despacho (incorrecto).
    Ahora: llama a asignar_delivery() para buscar un repartidor disponible.
    """
    user        = update.effective_user
    telegram_id = str(user.id)
    if estados.get(telegram_id) != "esperando_ubicacion":
        await update.message.reply_text(
            "Gracias por tu ubicacion. En que mas te ayudo?")
        return

    location     = update.message.location
    pedido       = pedidos_tmp.get(telegram_id, {})
    numero_orden = pedido.get("numero", "S/N")

    # Guardar coordenadas
    pedidos_tmp[telegram_id]["ubicacion_lat"] = location.latitude
    pedidos_tmp[telegram_id]["ubicacion_lon"] = location.longitude
    update_user_field(telegram_id, "ubicacion_lat", location.latitude)
    update_user_field(telegram_id, "ubicacion_lon", location.longitude)

    await update.message.reply_text(
        "Ubicacion recibida! Coordinando tu delivery. En breve te informamos.")

    cliente  = get_or_create_user(telegram_id)
    direccion = cliente.get("direccion", "No especificada")
    resumen  = get_resumen_carrito(telegram_id, numero_orden)

    estados[telegram_id] = "pedido_completo"

    # ── DELIVERY: buscar y asignar repartidor ─────────────────────────────
    await asignar_delivery(
        context       = context,
        telegram_cliente = telegram_id,
        numero_orden  = numero_orden,
        direccion     = direccion,
        lat           = location.latitude,
        lon           = location.longitude,
        resumen_pedido = resumen,
        estados       = estados,
        pedidos_tmp   = pedidos_tmp
    )
    # ── FIN DELIVERY ──────────────────────────────────────────────────────


async def handle_botones(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    try:
        await query.answer()
    except Exception:
        pass  # Callback expirado al reiniciar el bot — se ignora de forma segura

    # Panel admin
    if query.data.startswith("adm_"):
        await handle_admin_callback(update, context)
        return

    # Reportes
    if query.data.startswith("rpt_"):
        await handle_reportes_callback(update, context)
        return

    # ── Confirmar pedido (cliente presiona "✅ Confirmar pedido") ──────────
    if query.data.startswith("pedido_aceptado|"):
        partes_pa    = query.data.split("|")
        numero_orden_pa  = partes_pa[1]
        telegram_id_pa   = partes_pa[2]
        estados[telegram_id_pa] = "esperando_tipo_servicio"
        try:
            await query.edit_message_reply_markup(reply_markup=None)
            await query.edit_message_text(
                text=(query.message.text or "") + "\n\n✅ Pedido confirmado"
            )
        except Exception as e:
            print(f"[PEDIDO_ACEPTADO] Error editando mensaje: {e}")
        await context.bot.send_message(
            chat_id=int(telegram_id_pa),
            text="Perfecto! ¿Cómo vas a disfrutar tu pedido? 😊",
            reply_markup=teclado_tipo_servicio()
        )
        log_accion(telegram_id_pa, "pedido_confirmado_cliente",
                   {"numero_orden": numero_orden_pa})
        return
    # ── FIN pedido_aceptado ────────────────────────────────────────────────

    # ── Tipo de servicio (cliente presiona botón inline) ──────────────────
    # CORRECCIÓN: antes era ReplyKeyboard (texto), ahora es callback inline.
    # Esto es lo que faltaba para que el flujo domicilio continuara correctamente.
    if query.data.startswith("tipo_servicio|"):
        partes_ts    = query.data.split("|")
        tipo_elegido = partes_ts[1]
        telegram_id_ts = str(query.from_user.id)
        print(f"[CALLBACK tipo_servicio] {tipo_elegido} — cliente: {telegram_id_ts}")
        # Editar el mensaje para confirmar la selección
        try:
            textos = {"bar": "🍺 En el bar", "llevar": "🥡 Para llevar", "domicilio": "🛵 A domicilio"}
            await query.edit_message_reply_markup(reply_markup=None)
            await query.edit_message_text(
                text=(query.message.text or "") + f"\n\n✅ Elegiste: {textos.get(tipo_elegido, tipo_elegido)}"
            )
        except Exception as e:
            print(f"[TIPO] Error editando mensaje: {e}")
        await _procesar_tipo_servicio(context, telegram_id_ts, tipo_elegido)
        return
    # ── FIN tipo_servicio ─────────────────────────────────────────────────

    # ── Método de pago en el bar (cliente presiona botón inline) ─────────
    if query.data.startswith("metodo_pago_bar|"):
        telegram_id_mp = str(query.from_user.id)
        metodo_elegido = query.data.split("|")[1]  # efectivo / transferencia / deuna
        print(f"[CALLBACK metodo_pago_bar] {metodo_elegido} — cliente: {telegram_id_mp}")

        # Confirmar selección editando el mensaje de botones
        textos_metodo = {
            "efectivo":      "💵 Efectivo",
            "transferencia": "🏦 Transferencia bancaria",
            "deuna":         "📱 De Una! (QR Pichincha)",
        }
        try:
            await query.edit_message_reply_markup(reply_markup=None)
            await query.edit_message_text(
                text=(query.message.text or "") + f"\n\n✅ Elegiste: {textos_metodo.get(metodo_elegido, metodo_elegido)}"
            )
        except Exception as e:
            print(f"[METODO_PAGO] Error editando mensaje: {e}")

        pedidos_tmp.setdefault(telegram_id_mp, {})
        numero_orden = pedidos_tmp[telegram_id_mp].get("numero") or generar_numero_orden()
        pedidos_tmp[telegram_id_mp]["numero"] = numero_orden

        if metodo_elegido == "efectivo":
            pedidos_tmp[telegram_id_mp]["metodo_pago"] = "efectivo"
            total = get_total(telegram_id_mp)
            pedidos_tmp[telegram_id_mp]["total"] = total
            registrar_pago(numero_orden, "efectivo", total)
            resumen = get_resumen_carrito(telegram_id_mp, numero_orden)
            await context.bot.send_message(
                chat_id=ADMIN_CHAT_ID,
                text=(
                    f"💵 PAGO EN EFECTIVO\n"
                    f"━━━━━━━━━━━━━━━━━━━━━\n"
                    f"👤 Cliente ID: {telegram_id_mp}\n\n"
                    f"{resumen}\n\n"
                    f"Confirma cuando el cliente haya pagado en caja."
                ),
                reply_markup=teclado_confirmar_pago(numero_orden, telegram_id_mp)
            )
            await context.bot.send_message(
                chat_id=int(telegram_id_mp),
                text=(
                    "Por favor acércate a la barra y paga al administrador. 😊\n\n"
                    "En cuanto confirme tu pago, ¡empezamos a preparar tu pedido!"
                )
            )
            estados[telegram_id_mp] = "pago_verificando"
            context.job_queue.run_once(
                recordatorio_comprobante,
                when=PAGO_ESPERA_INICIAL,
                data={"telegram_id": telegram_id_mp, "numero_orden": numero_orden, "intento": 1},
                name=f"recordatorio_{telegram_id_mp}"
            )
            log_accion(telegram_id_mp, "pedido_efectivo", {"numero_orden": numero_orden})

        elif metodo_elegido == "transferencia":
            pedidos_tmp[telegram_id_mp]["metodo_pago"] = "transferencia"
            estados[telegram_id_mp] = "esperando_banco_transferencia"
            await context.bot.send_message(
                chat_id=int(telegram_id_mp),
                text=(
                    "Perfecto, pagas por transferencia bancaria. 😊\n\n"
                    "¿Desde qué banco vas a transferir?\n"
                    "(Aceptamos: Banco Pichincha, Banco Guayaquil, Produbanco)"
                )
            )

        elif metodo_elegido == "deuna":
            pedidos_tmp[telegram_id_mp]["metodo_pago"] = "deuna"
            estados[telegram_id_mp] = "esperando_comprobante"
            await context.bot.send_message(
                chat_id=int(telegram_id_mp),
                text=(
                    "Perfecto! Escanea el código QR del letrero en el mostrador "
                    "y envíame la foto del comprobante cuando hayas pagado. 📱"
                )
            )
            context.job_queue.run_once(
                recordatorio_comprobante,
                when=PAGO_ESPERA_INICIAL,
                data={"telegram_id": telegram_id_mp, "numero_orden": numero_orden, "intento": 1},
                name=f"recordatorio_{telegram_id_mp}"
            )
            log_accion(telegram_id_mp, "pedido_deuna", {"numero_orden": numero_orden})
        return
    # ── FIN metodo_pago_bar ───────────────────────────────────────────────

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

    # ── DELIVERY: callbacks de repartidor y cliente ────────────────────────
    if accion == "delivery_acepto":
        await handle_callback_delivery_acepto(
            query, context, numero_orden, telegram_cliente,
            estados, pedidos_tmp
        )
        return

    if accion == "delivery_entregado":
        await handle_callback_delivery_entregado(
            query, context, numero_orden, telegram_cliente,
            estados, pedidos_tmp
        )
        return

    if accion == "cliente_recibio":
        await handle_callback_cliente_recibio(
            query, context, numero_orden, telegram_cliente,
            estados, pedidos_tmp,
            enviar_pregunta_evaluacion  # ← inyectada
        )
        return

    if accion == "cliente_inconforme":
        await handle_callback_cliente_inconforme(
            query, context, numero_orden, telegram_cliente,
            estados, pedidos_tmp,
            enviar_pregunta_evaluacion
        )
        return

    if accion == "cliente_no_recibio":
        await handle_callback_cliente_no_recibio(
            query, context, numero_orden, telegram_cliente,
            estados, pedidos_tmp
        )
        return
    # ── FIN DELIVERY CALLBACKS ────────────────────────────────────────────

    # ── SECURITY: verificar permisos ──────────────────────────────────────
    if accion in ["pago_ok", "pago_error"]:
        if not puede_confirmar_pago(quien_presiona):
            await query.answer(msg_acceso_denegado(), show_alert=True)
            log_accion(quien_presiona, "acceso_denegado",
                       {"accion": accion, "numero_orden": numero_orden})
            return

    if accion == "despachado":
        if not puede_despachar(quien_presiona):
            await query.answer(msg_acceso_denegado(), show_alert=True)
            log_accion(quien_presiona, "acceso_denegado",
                       {"accion": "despachado", "numero_orden": numero_orden})
            return

    # ── Evaluaciones ──────────────────────────────────────────────────────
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
                text=query.message.text + f"\n\n{estrellas} Gracias!")
        except Exception:
            pass

        tipo = pedidos_tmp.get(telegram_cliente, {}).get("tipo", "bar")

        if categoria == "producto":
            await enviar_pregunta_evaluacion(
                context, telegram_cliente, numero_orden, "servicio")
        elif categoria == "servicio":
            if tipo == "domicilio":
                await enviar_pregunta_evaluacion(
                    context, telegram_cliente, numero_orden, "delivery")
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

    # ── Confirmar pago ────────────────────────────────────────────────────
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
            _restaurar_pedido_tmp(telegram_cliente, numero_orden)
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
                await enviar_orden_admin_despacho(
                    context, telegram_cliente, numero_orden, tipo)
        else:
            print(f"[PAGO_OK] telegram_cliente es None para orden {numero_orden}")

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
            # ── BUG #6: recuperar desde BD si pedidos_tmp fue borrado al reiniciar
            _restaurar_pedido_tmp(telegram_cliente, numero_orden)
            pedidos_tmp.get(telegram_cliente, {})["estado"] = "despachado"
            tipo         = pedidos_tmp.get(telegram_cliente, {}).get("tipo", "bar")
            cliente_data = get_or_create_user(telegram_cliente, "")
            nombre       = cliente_data.get("nombre", "")

            if tipo == "domicilio":
                # ── DELIVERY: avisar al repartidor que puede recoger ──────
                await notificar_delivery_pedido_listo(
                    context, numero_orden, telegram_cliente
                )
                # El cliente será notificado por el módulo de delivery cuando
                # el repartidor confirme la entrega.
                # ── FIN DELIVERY ──────────────────────────────────────────
            else:
                # Bar o para llevar: notificar al cliente directamente
                limpiar_carrito(telegram_cliente)
                msg_final = "Tu pedido esta listo! Pasa a la barra a retirarlo."
                if nombre:
                    msg_final += f" Gracias {nombre}, fue un placer atenderte!"
                msg_final += " Cuando quieras hacer otro pedido escribe /start."
                await context.bot.send_message(
                    chat_id=int(telegram_cliente), text=msg_final)
                await enviar_pregunta_evaluacion(
                    context, telegram_cliente, numero_orden, "producto")
        else:
            print(f"[ERROR] despachado sin telegram_cliente para orden {numero_orden}")


# ─────────────────────────────────────────────
# HELPER — ENVÍO CON REINTENTO POR TIMEOUT
# ─────────────────────────────────────────────

import asyncio
from telegram.error import TimedOut as TelegramTimedOut, NetworkError

async def _send_safe(coro, intentos: int = 3, espera: float = 3.0):
    """
    Ejecuta una coroutine de envío a Telegram con reintentos automáticos.
    Cubre el caso donde Groq demora (429) y la conexión TCP con Telegram
    se cierra por inactividad, causando ConnectTimeout / TimedOut.

    Uso: en lugar de `await update.message.reply_text(...)`,
         usar `await _send_safe(update.message.reply_text(...))`.

    Se llama en los puntos críticos donde el timeout es más probable:
    envío del RESUMEN FINAL y envío del botón de confirmar pedido.
    Para el resto de mensajes se usa reply_text directamente (más rápido).
    """
    for intento in range(1, intentos + 1):
        try:
            return await coro
        except (TelegramTimedOut, NetworkError) as e:
            if intento == intentos:
                print(f"[SEND_SAFE] Falló tras {intentos} intentos: {e}")
                raise
            print(f"[SEND_SAFE] Timeout en intento {intento}/{intentos}, "
                  f"reintentando en {espera}s...")
            await asyncio.sleep(espera)


# ─────────────────────────────────────────────
# ERROR HANDLER GLOBAL
# ─────────────────────────────────────────────

async def error_handler(update: object, context: ContextTypes.DEFAULT_TYPE):
    """
    Captura excepciones no manejadas para que no corten el polling.
    Los ConnectTimeout/TimedOut que llegan aquí son casos donde
    _send_safe ya agotó sus reintentos, o mensajes no críticos que fallaron.
    """
    err = context.error
    if isinstance(err, (TelegramTimedOut, NetworkError)):
        print(f"[ERROR HANDLER] Timeout de red (no crítico): {err}")
        # No hacer nada — el usuario puede reenviar su mensaje
        return
    # Para otros errores, loguear con detalle
    import traceback
    print(f"[ERROR HANDLER] Error inesperado: {err}")
    traceback.print_exception(type(err), err, err.__traceback__)


# ─────────────────────────────────────────────
# PUNTO DE ENTRADA
# ─────────────────────────────────────────────

def main():
    init_database()
    # Timeouts aumentados para tolerar las demoras del rate limit de Groq (429).
    # El default de python-telegram-bot es 5s — insuficiente cuando Groq
    # tarda 15-40 segundos en responder por límite de tokens/minuto.
    app = (ApplicationBuilder()
           .token(TELEGRAM_TOKEN)
           .connect_timeout(45.0)   # tiempo para establecer conexión TCP
           .read_timeout(45.0)      # tiempo de espera de respuesta del servidor
           .write_timeout(45.0)     # tiempo para enviar la petición completa
           .pool_timeout(45.0)      # tiempo de espera en el pool de conexiones
           .build())
    notif.set_bot(app)
    app.add_error_handler(error_handler)
    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("admin", handle_admin_command))
    app.add_handler(CommandHandler("cancelar", handle_cancelar_command))
    app.add_handler(CommandHandler("reportes", handle_reportes_command))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_texto))
    app.add_handler(MessageHandler(filters.PHOTO, handle_foto))
    app.add_handler(MessageHandler(filters.LOCATION, handle_ubicacion))
    app.add_handler(CallbackQueryHandler(handle_botones))
    print("RODAVI BAR Bot iniciado correctamente...")
    print("Presiona Ctrl+C para detener")
    app.run_polling()


if __name__ == "__main__":
    main()
