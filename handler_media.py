# handler_media.py — Handlers de foto (comprobante) y ubicación GPS — RODAVI BAR
#
# IMPORTADO POR: main_bot.py

import sys
import logging
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))

from telegram import Update
from telegram.ext import ContextTypes

from config import ADMIN_CHAT_ID
from modules.module_users import get_or_create_user, update_user_field
from modules.module_payments import registrar_pago
from modules.module_cart import get_total, get_resumen_carrito, limpiar_carrito
from modules.module_delivery import asignar_delivery

from flow_manager import (
    historiales, estados, pedidos_tmp,
    _restaurar_sesion_si_necesario, _guardar_sesion_bd,
    teclado_confirmar_pago,
)

logger = logging.getLogger(__name__)


async def handle_foto(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Recibe foto del comprobante de pago y la reenvía al admin para verificación."""
    user        = update.effective_user
    telegram_id = str(user.id)

    _restaurar_sesion_si_necesario(telegram_id)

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

    _guardar_sesion_bd(telegram_id)


async def handle_ubicacion(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Recibe ubicación GPS del cliente para asignar delivery."""
    user        = update.effective_user
    telegram_id = str(user.id)

    _restaurar_sesion_si_necesario(telegram_id)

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
    resumen   = get_resumen_carrito(telegram_id, numero_orden)

    estados[telegram_id] = "pedido_completo"
    _guardar_sesion_bd(telegram_id)

    await asignar_delivery(
        context          = context,
        telegram_cliente = telegram_id,
        numero_orden     = numero_orden,
        direccion        = direccion,
        lat              = location.latitude,
        lon              = location.longitude,
        resumen_pedido   = resumen,
        estados          = estados,
        pedidos_tmp      = pedidos_tmp
    )
