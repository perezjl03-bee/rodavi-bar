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
from modules.module_cart import get_total, get_resumen_carrito, limpiar_carrito, get_carrito
from modules.module_delivery import asignar_delivery
from modules.module_marketing import get_promo_y_descuento_para_carrito

from flow_manager import (
    historiales, estados, pedidos_tmp,
    _restaurar_sesion_si_necesario, _guardar_sesion_bd,
    teclado_confirmar_pago,
)

logger = logging.getLogger(__name__)


def _caption_con_promo(numero_orden: str, total: float, metodo: str,
                        tipo: str, telegram_id: str, resumen: str,
                        carrito: list) -> tuple:
    """
    Construye el caption del comprobante para el admin incluyendo
    el descuento de promo si aplica.

    FIX Bug #2 — Doble información en el caption:
        get_resumen_carrito() añade su propia línea "Total: $X.XX" al final.
        Antes se incluía el resumen completo en el caption, lo que generaba:
            - lineas_total con el total/descuento (correcto)
            - resumen con su propio total (duplicado)
        Ahora los ítems se construyen directamente desde `carrito` (sin las
        líneas de total ni tiempo), eliminando el duplicado.
        El parámetro `resumen` se mantiene en la firma por compatibilidad
        pero ya no se usa en el caption.
    """
    try:
        _, descuento, nombre_promo = get_promo_y_descuento_para_carrito(carrito)
    except Exception as e:
        logger.warning(f"[MEDIA] Error calculando promo para caption admin: {e}")
        descuento = 0.0

    if descuento > 0:
        total_con_descuento = round(total - descuento, 2)
        lineas_total = (
            f"Total bruto: ${total:.2f}\n"
            f"Descuento promo: -${descuento:.2f}\n"
            f"TOTAL A COBRAR: ${total_con_descuento:.2f}"
        )
        total_real = total_con_descuento
    else:
        lineas_total = f"Total: ${total:.2f}"
        total_real   = total

    # Construir sección de ítems desde el carrito — SIN líneas de total ni tiempo
    # para evitar duplicar la información ya mostrada en lineas_total.
    items_lineas = []
    for item in carrito:
        subtotal = item["precio"] * item["cantidad"]
        linea = f"• {item['cantidad']}x {item['nombre']}"
        if item.get("sabor"):
            linea += f" ({item['sabor']})"
        linea += f" — ${subtotal:.2f}"
        items_lineas.append(linea)
    items_section = "\n".join(items_lineas) if items_lineas else "(sin ítems)"

    caption = (
        f"COMPROBANTE DE PAGO\n"
        f"Orden: {numero_orden}\n"
        f"{lineas_total}\n"
        f"Metodo: {metodo}\n"
        f"Tipo: {tipo}\n"
        f"Cliente ID: {telegram_id}\n"
        f"---\n{items_section}"
    )
    return caption, total_real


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
    carrito      = get_carrito(telegram_id)
    resumen      = get_resumen_carrito(telegram_id, numero_orden)
    file_id      = update.message.photo[-1].file_id

    pedidos_tmp[telegram_id]["comprobante_file_id"] = file_id

    # Calcular total real (con descuento si hay promo) para registrar el pago correcto
    caption, total_real = _caption_con_promo(
        numero_orden, total, metodo, tipo, telegram_id, resumen, carrito
    )
    registrar_pago(numero_orden, metodo, total_real)

    await update.message.reply_text(
        "Recibi tu comprobante, verificando con el administrador. En breve te confirmo.")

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
    carrito   = get_carrito(telegram_id)
    resumen   = get_resumen_carrito(telegram_id, numero_orden)

    # Si hay promo activa, incluirla en el resumen que recibe el delivery
    try:
        _, descuento, _ = get_promo_y_descuento_para_carrito(carrito)
    except Exception:
        descuento = 0.0

    if descuento > 0:
        total_bruto = pedido.get("total", get_total(telegram_id))
        total_con_descuento = round(total_bruto - descuento, 2)
        resumen += (
            f"\n💸 Descuento promo: -${descuento:.2f}"
            f"\n✅ TOTAL A COBRAR: ${total_con_descuento:.2f}"
        )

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
