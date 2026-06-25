# handler_media.py — Handlers de foto (comprobante), ubicación GPS y voz — RODAVI BAR
#
# CAMBIOS v2 (multi-admin):
#   handle_foto() ahora usa notif.notificar_foto_admin() en lugar de
#   context.bot.send_photo(chat_id=ADMIN_CHAT_ID, ...).
#   Esto envía el comprobante al admin principal (con botones de confirmación)
#   y una copia sin botones a todos los admins secundarios automáticamente.
#
# CAMBIOS v2.1 (comprobante anticipado + reenvío):
#   handle_foto() ahora maneja 4 casos:
#     1. esperando_comprobante         → flujo normal (procesa el comprobante)
#     2. esperando_banco_transferencia → comprobante enviado ANTES de indicar el
#        banco. Guarda el file_id y pide el banco. Cuando el cliente lo indica en
#        handler_texto.py PRE-IA, se llama a _procesar_comprobante_con_file_id.
#     3. pago_verificando              → cliente re-envía comprobante (reemplazo).
#        Acepta la nueva foto y re-notifica al admin.
#     4. Cualquier otro estado         → ignora con mensaje genérico.
#
# IMPORTADO POR: main_bot.py

import sys
import logging
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))

from telegram import Update
from telegram.ext import ContextTypes

from config import ROL_DELIVERY
from modules.module_users import get_or_create_user, update_user_field
from modules.module_payments import registrar_pago
from modules.module_orders import generar_numero_orden
from modules.module_security import get_rol
from modules.module_cart import get_total, get_resumen_carrito, get_carrito
from modules.module_delivery import asignar_delivery
from modules.module_marketing import get_promo_y_descuento_para_carrito
from modules.module_ai_waiter import transcribir_voz
from modules import module_notifications as notif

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


# ─────────────────────────────────────────────
# HELPER REUTILIZABLE — NÚCLEO DEL PROCESAMIENTO
# ─────────────────────────────────────────────

async def _procesar_comprobante_con_file_id(
    telegram_id: str,
    file_id: str,
    context: ContextTypes.DEFAULT_TYPE,
) -> None:
    """
    Núcleo del procesamiento de comprobante de pago.

    Calcula el total (con descuento de promo si aplica), registra el pago en BD,
    notifica al admin con la foto + botones de confirmación, cancela jobs de
    recordatorio pendientes y mueve el estado a pago_verificando.

    NO envía mensaje de aviso al cliente — el caller es responsable de ese paso.

    Puede llamarse desde:
      - handle_foto()            → flujo normal (esperando_comprobante)
      - handler_texto.py PRE-IA  → comprobante anticipado (cliente envió foto antes
                                   de indicar el banco y ahora acaba de decirlo)
    """
    pedido       = pedidos_tmp.get(telegram_id, {})
    numero_orden = pedido.get("numero") or generar_numero_orden()
    pedidos_tmp.setdefault(telegram_id, {})["numero"] = numero_orden

    total   = pedido.get("total", get_total(telegram_id))
    metodo  = pedido.get("metodo_pago", "transferencia")
    tipo    = pedido.get("tipo", "bar")
    carrito = get_carrito(telegram_id)
    resumen = get_resumen_carrito(telegram_id, numero_orden)

    pedidos_tmp[telegram_id]["comprobante_file_id"] = file_id

    caption, total_real = _caption_con_promo(
        numero_orden, total, metodo, tipo, telegram_id, resumen, carrito
    )
    registrar_pago(numero_orden, metodo, total_real)

    await notif.notificar_foto_admin(
        photo        = file_id,
        caption      = caption,
        reply_markup = teclado_confirmar_pago(numero_orden, telegram_id)
    )

    estados[telegram_id] = "pago_verificando"

    # Cancelar job de recordatorio de comprobante si estaba activo
    for job in context.job_queue.get_jobs_by_name(f"recordatorio_{telegram_id}"):
        job.schedule_removal()

    _guardar_sesion_bd(telegram_id)


# ─────────────────────────────────────────────
# HANDLERS PÚBLICOS
# ─────────────────────────────────────────────

async def handle_foto(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """
    Recibe foto del comprobante de pago y la reenvía al admin para verificación.

    CASOS MANEJADOS:
      1. esperando_comprobante         → flujo normal
      2. esperando_banco_transferencia → comprobante enviado ANTES de indicar el banco.
         Guarda el file_id en pedidos_tmp['comprobante_anticipado'] y pregunta el banco.
         El procesamiento ocurre en handler_texto.py cuando el banco es detectado.
      3. pago_verificando              → cliente re-envía comprobante (reemplazo).
         Acepta la nueva foto y re-notifica al admin con prefijo [ACTUALIZADO].
      4. Cualquier otro estado         → ignora con mensaje genérico.
    """
    user        = update.effective_user
    telegram_id = str(user.id)

    _restaurar_sesion_si_necesario(telegram_id)

    estado_actual = estados.get(telegram_id)

    # ── CASO 2: comprobante enviado antes de que el bot pida el banco ──────
    # Situación típica: cliente selecciona "para llevar" → bot pregunta banco
    # → cliente, sin leer la pregunta, va directo a transferir y envía la foto.
    if estado_actual == "esperando_banco_transferencia":
        file_id = update.message.photo[-1].file_id
        pedidos_tmp.setdefault(telegram_id, {})["comprobante_anticipado"] = file_id
        await update.message.reply_text(
            "¡Recibí tu comprobante 📸!\n\n"
            "Solo me falta saber desde qué banco hiciste la transferencia:\n"
            "*(Pichincha, Guayaquil o Produbanco)*",
            parse_mode="Markdown"
        )
        logger.info(f"[MEDIA] Comprobante anticipado guardado para {telegram_id}")
        _guardar_sesion_bd(telegram_id)
        return

    # ── CASO 3: cliente re-envía comprobante mientras se verifica el pago ──
    # Puede ocurrir si envió el comprobante equivocado y quiere reemplazarlo.
    if estado_actual == "pago_verificando":
        file_id      = update.message.photo[-1].file_id
        pedido       = pedidos_tmp.get(telegram_id, {})
        numero_orden = pedido.get("numero", "S/N")
        total        = pedido.get("total", get_total(telegram_id))
        metodo       = pedido.get("metodo_pago", "transferencia")
        tipo         = pedido.get("tipo", "bar")
        carrito      = get_carrito(telegram_id)
        resumen      = get_resumen_carrito(telegram_id, numero_orden)

        pedidos_tmp.setdefault(telegram_id, {})["comprobante_file_id"] = file_id

        caption, total_real = _caption_con_promo(
            numero_orden, total, metodo, tipo, telegram_id, resumen, carrito
        )
        await update.message.reply_text(
            "¡Recibí tu comprobante actualizado! "
            "Lo reenvié al administrador para revisión. 😊"
        )
        await notif.notificar_foto_admin(
            photo        = file_id,
            caption      = "[COMPROBANTE ACTUALIZADO] " + caption,
            reply_markup = teclado_confirmar_pago(numero_orden, telegram_id)
        )
        logger.info(f"[MEDIA] Comprobante actualizado recibido — orden {numero_orden}")
        return

    # ── CASO 4: estado no esperado ─────────────────────────────────────────
    if estado_actual != "esperando_comprobante":
        await update.message.reply_text(
            "Gracias por la imagen. En que mas te puedo ayudar?"
        )
        return

    # ── CASO 1: flujo normal ───────────────────────────────────────────────
    file_id = update.message.photo[-1].file_id

    await update.message.reply_text(
        "Recibi tu comprobante, verificando con el administrador. "
        "En breve te confirmo."
    )

    # Toda la lógica (caption, registro, notificación admin, cambio de estado)
    # está centralizada en el helper reutilizable.
    await _procesar_comprobante_con_file_id(telegram_id, file_id, context)


async def _handle_ubicacion_delivery(update: Update, context: ContextTypes.DEFAULT_TYPE,
                                     telegram_id: str) -> None:
    """
    Recibe y almacena la ubicación del repartidor durante una entrega activa.
    Se llama cuando un delivery comparte su ubicación estática o inicial de live location.
    Las actualizaciones de live location posteriores llegan como mensajes editados
    y se procesan en handle_ubicacion_editada() registrado en main_bot.py.
    """
    location = update.message.location
    if not location:
        return

    from modules.module_database import get_connection, actualizar_ubicacion_delivery

    conn = get_connection()
    c    = conn.cursor()
    c.execute(
        """SELECT numero_orden FROM entregas
           WHERE telegram_delivery = ?
             AND estado NOT IN ('entregado', 'cancelado')
           ORDER BY fecha_asignacion DESC LIMIT 1""",
        (telegram_id,)
    )
    row = c.fetchone()
    conn.close()

    if not row:
        logger.debug(f"[MEDIA] Delivery {telegram_id} compartió ubicación "
                     f"pero no tiene entrega activa registrada.")
        return

    numero_orden = row["numero_orden"]
    ok = actualizar_ubicacion_delivery(numero_orden, location.latitude, location.longitude)

    if ok:
        logger.info(
            f"[MEDIA] Ubicación delivery almacenada — "
            f"orden={numero_orden} lat={location.latitude:.6f} lon={location.longitude:.6f}"
        )
        await update.message.reply_text(
            "📍 Ubicación registrada. El cliente podrá verte en tiempo real. ✅"
        )


async def handle_ubicacion(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Recibe ubicación GPS: del cliente para asignar delivery, o del delivery para tracking."""
    user        = update.effective_user
    telegram_id = str(user.id)

    _restaurar_sesion_si_necesario(telegram_id)

    # ── Si es un repartidor → almacenar su posición (no continuar con flujo cliente) ──
    if get_rol(telegram_id) == ROL_DELIVERY:
        await _handle_ubicacion_delivery(update, context, telegram_id)
        return

    if estados.get(telegram_id) != "esperando_ubicacion":
        await update.message.reply_text(
            "Gracias por tu ubicacion. En que mas te ayudo?"
        )
        return

    location     = update.message.location
    pedido       = pedidos_tmp.get(telegram_id, {})
    numero_orden = pedido.get("numero", "S/N")

    pedidos_tmp[telegram_id]["ubicacion_lat"] = location.latitude
    pedidos_tmp[telegram_id]["ubicacion_lon"] = location.longitude
    update_user_field(telegram_id, "ubicacion_lat", location.latitude)
    update_user_field(telegram_id, "ubicacion_lon", location.longitude)

    await update.message.reply_text(
        "Ubicacion recibida! Coordinando tu delivery. En breve te informamos."
    )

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


async def handle_voz(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """
    Recibe un mensaje de voz de Telegram, lo transcribe con Groq Whisper
    y lo procesa exactamente igual que un mensaje de texto.

    FLUJO:
        1. Feedback inmediato: "🎙️ Escuchando..."
        2. Descarga el archivo .ogg desde Telegram
        3. Transcribe con Groq whisper-large-v3 en español
        4. Muestra la transcripción al cliente (confirmación de lo que se entendió)
        5. Inyecta el texto en context.user_data y llama a handle_texto

    INTEGRACIÓN CON handle_texto:
        La función inyecta el texto en context.user_data['_voz_transcripcion'].
        handle_texto lo lee con context.user_data.pop() en su primera línea,
        lo que garantiza que el flujo de pedido es idéntico al de texto escrito.

    ERRORES:
        - Transcripción vacía o fallida: avisa al cliente que intente de nuevo.
        - Error de descarga: avisa y registra en logs.
    """
    user        = update.effective_user
    telegram_id = str(user.id)

    # Feedback inmediato — el usuario sabe que el bot recibió su voz
    msg_escuchando = await update.message.reply_text("🎙️ Escuchando...")

    try:
        # ── 1. Descargar audio desde Telegram ────────────────────────────
        voice_file  = await context.bot.get_file(update.message.voice.file_id)
        audio_bytes = bytes(await voice_file.download_as_bytearray())

        duracion_seg = update.message.voice.duration or 0
        logger.info(
            f"[VOZ] Recibido de {telegram_id}: "
            f"{len(audio_bytes)/1024:.1f} KB, {duracion_seg}s"
        )

        # ── 2. Transcribir con Groq Whisper ───────────────────────────────
        texto_transcrito = transcribir_voz(audio_bytes, formato="ogg")

        # Eliminar el mensaje "🎙️ Escuchando..." — ya no es necesario
        try:
            await msg_escuchando.delete()
        except Exception:
            pass  # Si falla el borrado no es crítico

        # ── 3. Validar transcripción ──────────────────────────────────────
        if not texto_transcrito:
            await update.message.reply_text(
                "No pude entender tu mensaje de voz 😅\n"
                "¿Puedes escribirlo o intentarlo de nuevo con un poco más de volumen?"
            )
            logger.warning(
                f"[VOZ] Transcripción vacía para {telegram_id} ({duracion_seg}s)"
            )
            return

        # ── 4. Mostrar al cliente lo que se entendió ──────────────────────
        await update.message.reply_text(
            f"🎙️ _\"{texto_transcrito}\"_",
            parse_mode="Markdown"
        )

        # ── 5. Procesar como texto normal ─────────────────────────────────
        context.user_data['_voz_transcripcion'] = texto_transcrito

        from handler_texto import handle_texto
        await handle_texto(update, context)

    except Exception as e:
        logger.error(
            f"[VOZ] Error inesperado procesando voz de {telegram_id}: {e}"
        )
        try:
            await msg_escuchando.delete()
        except Exception:
            pass
        await update.message.reply_text(
            "Tuve un problema procesando tu mensaje de voz 😅\n"
            "Por favor escríbeme lo que necesitas y te atiendo de inmediato."
        )
