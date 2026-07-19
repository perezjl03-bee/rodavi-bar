# module_delivery.py — Gestión de entregas a domicilio RODAVI BAR
#
# FLUJO COMPLETO:
#   1. asignar_delivery()              ← llamado desde handle_ubicacion() en main_bot
#   2. delivery presiona "Acepto"      ← handle_callback_delivery_acepto()
#   3. delivery escribe precio         ← handle_precio_delivery()
#   4. empleado marca "despachado"     ← notificar_delivery_pedido_listo() desde main_bot
#   5. delivery presiona "Entregado"   ← handle_callback_delivery_entregado()
#   6. cliente confirma recepción      ← handle_callback_cliente_recibio()
#   7. flujo de evaluación normal      ← enviar_pregunta_evaluacion() de main_bot
#
# INTEGRACIÓN EN main_bot.py:
#   from modules.module_delivery import (
#       asignar_delivery, handle_precio_delivery,
#       notificar_delivery_pedido_listo,
#       handle_callback_delivery_acepto, handle_callback_delivery_entregado,
#       handle_callback_cliente_recibio, handle_callback_cliente_inconforme,
#       handle_callback_cliente_no_recibio
#   )
#
# ACCESO A BD: exclusivamente a través de module_database.py
# No se realiza ningún acceso directo a SQLite desde este módulo.
#
# ── CORRECCIÓN BUG CRÍTICO (2026-07-09) ─────────────────────────────────────
# SÍNTOMA REPORTADO: el bot se "cuelga" para el cliente justo después del
# mensaje "¡Perfecto! Coordinando tu delivery ahora..." — el cliente nunca
# recibe más respuesta, y en los logs aparece:
#   [ERROR] Timeout de red (no critico): Chat not found
#
# CAUSA RAÍZ: asignar_delivery() (y recordatorio_aceptacion_delivery())
# llamaban a context.bot.send_message(chat_id=int(delivery_id), ...) SIN
# try/except. Si ese repartidor tiene un telegram_id que no corresponde a
# un chat real de Telegram (ej: dato de prueba, delivery que nunca inició
# el bot, delivery que lo bloqueó), Telegram devuelve un error ("Chat not
# found") que se propagaba sin capturar. Esa excepción interrumpía el
# procesamiento del update del CLIENTE (la ubicación GPS que acababa de
# enviar), así que ninguna línea posterior de la función se ejecutaba:
# ni el job de recordatorio, ni ningún aviso adicional. El error terminaba
# en el error_handler global de main_bot.py, que solo lo loggea — el
# cliente se queda sin ninguna respuesta más.
#
# CORRECCIÓN GENERAL: todo envío a un repartidor ahora está envuelto en
# try/except con fallback:
#   - asignar_delivery(): en vez de notificar solo al repartidor de menor
#     carga, RECORRE la lista de repartidores disponibles e intenta
#     notificar a cada uno hasta lograr un envío exitoso. Si ninguno es
#     alcanzable, cae en el mismo flujo de "sin repartidores disponibles"
#     que ya existía (avisa al admin y al cliente, sin dejarlo colgado).
#   - recordatorio_aceptacion_delivery(): mismo patrón de intento con
#     fallback al reenviar a otro repartidor o reintentar con el mismo.
#   - notificar_delivery_pedido_listo(): el aviso de "pedido listo para
#     recoger" al delivery también se envuelve en try/except — si falla,
#     se escala al admin en vez de interrumpir el flujo de despacho.
# ─────────────────────────────────────────────────────────────────────────

import logging
logger = logging.getLogger(__name__)
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from telegram import InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import ContextTypes

from config import ADMIN_CHAT_ID, DESPACHO_RECORDATORIO
from modules.module_database import (
    get_repartidor,
    get_repartidores_disponibles,
    get_entrega,
    crear_o_actualizar_entrega,
    actualizar_estado_entrega,
    cambiar_carga_delivery,
    pre_guardar_ubicacion_entrega,
)
from modules.module_orders import actualizar_estado_pedido
from modules.module_security import log_accion


# ─────────────────────────────────────────────
# CONSTANTES DE TIEMPO
# ─────────────────────────────────────────────

DELIVERY_ESPERA_ACEPTACION = 300   # 5 min: tiempo para que delivery acepte
DELIVERY_MAX_RECORDATORIOS = 3     # intentos antes de escalar al admin
DELIVERY_ESPERA_ENTREGA    = 600   # 10 min: tiempo para confirmar entrega


# ─────────────────────────────────────────────
# TECLADOS INLINE
# ─────────────────────────────────────────────

def teclado_delivery_acepto(numero_orden: str, telegram_cliente: str) -> InlineKeyboardMarkup:
    """Botón que el delivery presiona para aceptar la entrega asignada."""
    return InlineKeyboardMarkup([[
        InlineKeyboardButton(
            "✅ Acepto la entrega",
            callback_data=f"delivery_acepto|{numero_orden}|{telegram_cliente}"
        )
    ]])


def teclado_delivery_entregado(numero_orden: str, telegram_cliente: str) -> InlineKeyboardMarkup:
    """Botón que el delivery presiona para confirmar que entregó el pedido."""
    return InlineKeyboardMarkup([[
        InlineKeyboardButton(
            "✅ Pedido entregado al cliente",
            callback_data=f"delivery_entregado|{numero_orden}|{telegram_cliente}"
        )
    ]])


def teclado_cliente_recibio(numero_orden: str, telegram_cliente: str) -> InlineKeyboardMarkup:
    """
    3 opciones para que el cliente reporte el estado de su pedido:
    - Conforme: inicia evaluación normal
    - Inconforme: notifica al admin y también evalúa
    - No recibí: alerta urgente al admin
    """
    return InlineKeyboardMarkup([
        [InlineKeyboardButton(
            "✅ Sí, lo recibí conforme",
            callback_data=f"cliente_recibio|{numero_orden}|{telegram_cliente}"
        )],
        [InlineKeyboardButton(
            "⚠️ Lo recibí pero hay un problema",
            callback_data=f"cliente_inconforme|{numero_orden}|{telegram_cliente}"
        )],
        [InlineKeyboardButton(
            "❌ No recibí mi pedido",
            callback_data=f"cliente_no_recibio|{numero_orden}|{telegram_cliente}"
        )],
    ])


# ─────────────────────────────────────────────
# HELPER — notificación segura a un repartidor
# ─────────────────────────────────────────────

async def _notificar_repartidor_seguro(context, delivery_id: str, texto: str,
                                        reply_markup=None) -> bool:
    """
    Intenta enviar un mensaje a un repartidor. Devuelve True si tuvo éxito,
    False si falló (chat inexistente, bot bloqueado, ID inválido, etc.).

    NUNCA propaga la excepción — quien la propague interrumpe el
    procesamiento del update en curso (ver comentario de corrección al
    inicio del archivo). Cualquier envío a un repartidor debe pasar por
    este helper en vez de llamar a context.bot.send_message() directo.
    """
    try:
        await context.bot.send_message(
            chat_id=int(delivery_id),
            text=texto,
            reply_markup=reply_markup
        )
        return True
    except Exception as e:
        logger.warning(
            f"[DELIVERY] No se pudo notificar al repartidor {delivery_id}: {e}"
        )
        return False


async def _escalar_sin_delivery_disponible(context, telegram_cliente: str,
                                            numero_orden: str, direccion: str,
                                            maps_link: str, resumen_pedido: str,
                                            motivo: str) -> None:
    """
    Flujo común cuando no fue posible notificar a NINGÚN repartidor
    (ya sea porque no hay ninguno registrado como disponible, o porque
    todos los intentos de notificación fallaron).
    Avisa al admin para coordinar manualmente y evita dejar al cliente
    sin respuesta.
    """
    logger.warning(f"[DELIVERY] {motivo} — orden {numero_orden}")
    try:
        await context.bot.send_message(
            chat_id=ADMIN_CHAT_ID,
            text=(
                f"⚠️ SIN DELIVERY DISPONIBLE\n"
                f"━━━━━━━━━━━━━━━━━━━━━\n"
                f"🔖 Orden: {numero_orden}\n"
                f"👤 Cliente ID: {telegram_cliente}\n"
                f"📍 Dirección: {direccion}\n"
                f"🗺️ Maps: {maps_link}\n\n"
                f"{resumen_pedido}\n\n"
                f"{motivo}. "
                f"Por favor coordina la entrega manualmente."
            )
        )
    except Exception as e:
        logger.error(f"[DELIVERY] No se pudo notificar al admin (sin delivery): {e}")

    try:
        await context.bot.send_message(
            chat_id=int(telegram_cliente),
            text=(
                "Estamos coordinando tu delivery. "
                "En breve el administrador te confirmará los datos del repartidor. "
                "Gracias por tu paciencia!"
            )
        )
    except Exception as e:
        logger.error(f"[DELIVERY] No se pudo avisar al cliente {telegram_cliente}: {e}")

    log_accion(telegram_cliente, "delivery_sin_repartidor",
               {"numero_orden": numero_orden, "motivo": motivo})


# ─────────────────────────────────────────────
# 1. ASIGNAR DELIVERY — punto de entrada principal
# ─────────────────────────────────────────────

async def asignar_delivery(context,
                            telegram_cliente: str,
                            numero_orden: str,
                            direccion: str,
                            lat: float,
                            lon: float,
                            resumen_pedido: str,
                            estados: dict,
                            pedidos_tmp: dict) -> None:
    """
    Busca el delivery disponible con menos carga y le notifica la orden.

    CORRECCIÓN: ya no asume que el primer repartidor de la lista (menor
    carga) es alcanzable. Recorre TODOS los repartidores disponibles, en
    orden de menor carga, e intenta notificar a cada uno hasta lograr un
    envío exitoso. Si ninguno responde (chat inexistente, bot bloqueado,
    ID de prueba, etc.), escala al admin en vez de dejar al cliente sin
    respuesta.

    Llamado desde handle_ubicacion() en main_bot.py después de recibir
    la ubicación del cliente (el pago ya fue confirmado antes).
    """
    maps_link = (f"https://www.google.com/maps?q={lat:.6f},{lon:.6f}"
                 if lat and lon else "Ubicación no disponible")

    # Guardar ubicación en DB ANTES de que el delivery acepte
    # → así handle_precio_delivery puede leerla con get_entrega()
    pre_guardar_ubicacion_entrega(numero_orden, direccion, lat, lon)

    repartidores = get_repartidores_disponibles()

    if not repartidores:
        await _escalar_sin_delivery_disponible(
            context, telegram_cliente, numero_orden, direccion, maps_link,
            resumen_pedido,
            "No hay repartidores disponibles registrados"
        )
        return

    texto_notif = (
        f"🛵 NUEVA ENTREGA DISPONIBLE\n"
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"🔖 Orden: {numero_orden}\n"
        f"📍 Dirección: {direccion}\n"
        f"🗺️ Maps: {maps_link}\n\n"
        f"{resumen_pedido}\n\n"
        f"Acepta para continuar. Si no respondes en 5 minutos "
        f"se asignará a otro repartidor."
    )

    delivery_id = None
    nombre_del  = None

    for candidato in repartidores:
        candidato_id     = candidato["telegram_id"]
        candidato_nombre = candidato.get("nombre", "Repartidor")
        ok = await _notificar_repartidor_seguro(
            context, candidato_id, texto_notif,
            reply_markup=teclado_delivery_acepto(numero_orden, telegram_cliente)
        )
        if ok:
            delivery_id = candidato_id
            nombre_del  = candidato_nombre
            break

    if not delivery_id:
        await _escalar_sin_delivery_disponible(
            context, telegram_cliente, numero_orden, direccion, maps_link,
            resumen_pedido,
            "Ningún repartidor registrado pudo ser notificado "
            "(verifica que hayan iniciado el bot con /start)"
        )
        return

    logger.info(f"[DELIVERY] Asignando orden {numero_orden} → delivery {delivery_id} ({nombre_del})")

    pedidos_tmp.setdefault(telegram_cliente, {})["delivery_id_pendiente"] = delivery_id

    context.job_queue.run_once(
        recordatorio_aceptacion_delivery,
        when=DELIVERY_ESPERA_ACEPTACION,
        data={
            "numero_orden":     numero_orden,
            "telegram_cliente": telegram_cliente,
            "delivery_id":      delivery_id,
            "intento":          1,
            "direccion":        direccion,
            "lat":              lat,
            "lon":              lon,
            "resumen":          resumen_pedido,
        },
        name=f"delivery_aceptacion_{numero_orden}"
    )

    log_accion(telegram_cliente, "delivery_asignado",
               {"numero_orden": numero_orden, "delivery_id": delivery_id})


# ─────────────────────────────────────────────
# 2. JOB — recordatorio de aceptación
# ─────────────────────────────────────────────

async def recordatorio_aceptacion_delivery(context: ContextTypes.DEFAULT_TYPE) -> None:
    """
    Si el delivery no aceptó en el tiempo asignado:
    - Busca otro delivery disponible y le notifica
    - Si no hay más, reenvía recordatorio al mismo
    - Si ya superó DELIVERY_MAX_RECORDATORIOS, escala al admin

    CORRECCIÓN: todos los envíos a repartidores pasan por
    _notificar_repartidor_seguro() — si un candidato no es alcanzable,
    se prueba con el siguiente en vez de dejar el job fallar en silencio.
    """
    data             = context.job.data
    numero_orden     = data["numero_orden"]
    telegram_cliente = data["telegram_cliente"]
    delivery_id      = data["delivery_id"]
    intento          = data["intento"]
    direccion        = data["direccion"]
    lat              = data["lat"]
    lon              = data["lon"]
    resumen          = data["resumen"]
    maps_link        = (f"https://www.google.com/maps?q={lat:.6f},{lon:.6f}"
                        if lat and lon else "No disponible")

    # Si ya fue registrada en DB → delivery aceptó, no hacer nada
    entrega = get_entrega(numero_orden)
    if entrega and entrega.get("telegram_delivery"):
        return

    logger.info(f"[DELIVERY] Sin respuesta de {delivery_id} — intento {intento}/{DELIVERY_MAX_RECORDATORIOS}")

    if intento >= DELIVERY_MAX_RECORDATORIOS:
        try:
            await context.bot.send_message(
                chat_id=ADMIN_CHAT_ID,
                text=(
                    f"⚠️ NINGÚN DELIVERY RESPONDIÓ\n"
                    f"━━━━━━━━━━━━━━━━━━━━━\n"
                    f"🔖 Orden: {numero_orden}\n"
                    f"📍 Dirección: {direccion}\n"
                    f"🗺️ Maps: {maps_link}\n\n"
                    f"{resumen}\n\n"
                    f"Por favor coordina la entrega manualmente y "
                    f"notifica al cliente (ID: {telegram_cliente})."
                )
            )
        except Exception as e:
            logger.error(f"[DELIVERY] No se pudo notificar al admin (max recordatorios): {e}")
        try:
            await context.bot.send_message(
                chat_id=int(telegram_cliente),
                text=(
                    "Estamos teniendo dificultades para asignar tu delivery. "
                    "El administrador te contactará en breve para coordinar. "
                    "Disculpa la demora!"
                )
            )
        except Exception as e:
            logger.error(f"[DELIVERY] No se pudo avisar al cliente {telegram_cliente}: {e}")
        return

    repartidores = get_repartidores_disponibles()
    siguientes   = [r for r in repartidores if r["telegram_id"] != delivery_id]

    texto_notif = (
        f"🛵 NUEVA ENTREGA DISPONIBLE\n"
        f"━━━━━━━━━━━━━━━━━━━━━\n"
        f"🔖 Orden: {numero_orden}\n"
        f"📍 Dirección: {direccion}\n"
        f"🗺️ Maps: {maps_link}\n\n"
        f"{resumen}\n\n"
        f"Acepta para continuar."
    )

    nuevo_delivery_id = None
    for candidato in siguientes:
        ok = await _notificar_repartidor_seguro(
            context, candidato["telegram_id"], texto_notif,
            reply_markup=teclado_delivery_acepto(numero_orden, telegram_cliente)
        )
        if ok:
            nuevo_delivery_id = candidato["telegram_id"]
            break

    if not nuevo_delivery_id:
        # Nadie más disponible (o ninguno alcanzable) — reintentar con el mismo
        texto_recordatorio = (
            f"⏰ Tienes una entrega pendiente de aceptar.\n"
            f"🔖 Orden: {numero_orden}\n"
            f"📍 Dirección: {direccion}"
        )
        ok_mismo = await _notificar_repartidor_seguro(
            context, delivery_id, texto_recordatorio,
            reply_markup=teclado_delivery_acepto(numero_orden, telegram_cliente)
        )
        if not ok_mismo:
            logger.warning(
                f"[DELIVERY] Repartidor {delivery_id} sigue sin ser alcanzable "
                f"en el reintento {intento} de la orden {numero_orden}."
            )
        nuevo_delivery_id = delivery_id

    context.job_queue.run_once(
        recordatorio_aceptacion_delivery,
        when=DELIVERY_ESPERA_ACEPTACION,
        data={**data, "delivery_id": nuevo_delivery_id, "intento": intento + 1},
        name=f"delivery_aceptacion_{numero_orden}"
    )


# ─────────────────────────────────────────────
# 3. CALLBACK — delivery acepta la entrega
# ─────────────────────────────────────────────

async def handle_callback_delivery_acepto(query, context,
                                           numero_orden: str,
                                           telegram_cliente: str,
                                           estados: dict,
                                           pedidos_tmp: dict) -> None:
    """
    Llamado desde handle_botones() cuando delivery presiona "Acepto la entrega".
    Cancela el job de recordatorio y pide al delivery el precio que va a cobrar.
    """
    delivery_id = str(query.from_user.id)

    repartidor = get_repartidor(delivery_id)
    if not repartidor:
        await query.answer(
            "No estás registrado como repartidor. Contacta al administrador.",
            show_alert=True
        )
        return

    for job in context.job_queue.get_jobs_by_name(f"delivery_aceptacion_{numero_orden}"):
        job.schedule_removal()

    estados[delivery_id] = "esperando_precio_delivery"
    pedidos_tmp.setdefault(delivery_id, {}).update({
        "numero_orden":     numero_orden,
        "telegram_cliente": telegram_cliente,
    })

    try:
        await query.edit_message_text(
            text=query.message.text + "\n\n✅ Aceptaste esta entrega."
        )
    except Exception:
        pass

    await context.bot.send_message(
        chat_id=int(delivery_id),
        text=(
            f"Perfecto! Aceptaste la orden {numero_orden}.\n\n"
            f"¿Cuánto vas a cobrar por esta entrega?\n"
            f"Escribe solo el valor en dólares. Ejemplo: 1.50"
        )
    )

    log_accion(delivery_id, "delivery_acepto_entrega", {"numero_orden": numero_orden})


# ─────────────────────────────────────────────
# 4. MENSAJE — delivery envía el precio
# ─────────────────────────────────────────────

async def handle_precio_delivery(update, context,
                                  estados: dict,
                                  pedidos_tmp: dict,
                                  enviar_orden_despacho_fn) -> bool:
    """
    Procesa el precio enviado por el delivery al escribir en el chat.
    Retorna True si el mensaje fue manejado (para que main_bot haga return).

    Parámetro enviar_orden_despacho_fn: referencia a enviar_orden_admin_despacho()
    definida en main_bot.py. Se inyecta para evitar dependencia circular.
    """
    delivery_id = str(update.effective_user.id)

    if estados.get(delivery_id) != "esperando_precio_delivery":
        return False

    texto = update.message.text.strip().replace("$", "").replace(",", ".")

    try:
        precio = float(texto)
        if precio < 0 or precio > 50:
            raise ValueError("Valor fuera de rango")
    except ValueError:
        await update.message.reply_text(
            "Por favor escribe solo el valor numérico. "
            "Ejemplo: 1.50 o 2.00"
        )
        return True

    numero_orden     = pedidos_tmp.get(delivery_id, {}).get("numero_orden", "S/N")
    telegram_cliente = pedidos_tmp.get(delivery_id, {}).get("telegram_cliente", "")

    repartidor = get_repartidor(delivery_id)
    nombre_del = repartidor.get("nombre", "Repartidor") if repartidor else "Repartidor"
    vehiculo   = repartidor.get("vehiculo", "vehículo")  if repartidor else "vehículo"
    placa      = repartidor.get("placa", "S/P")           if repartidor else "S/P"

    # Obtener datos de dirección guardados al recibir la ubicación del cliente
    entrega_previa = get_entrega(numero_orden)
    direccion = entrega_previa.get("direccion_cliente", "") if entrega_previa else ""
    lat       = entrega_previa.get("ubicacion_lat")          if entrega_previa else None
    lon       = entrega_previa.get("ubicacion_lon")          if entrega_previa else None

    # Registrar entrega en DB con delivery confirmado y precio
    crear_o_actualizar_entrega(numero_orden, delivery_id, precio, direccion, lat, lon)
    cambiar_carga_delivery(delivery_id, +1)

    estados[delivery_id] = "delivery_activo"

    await update.message.reply_text(
        f"✅ Registrado! Cobrarás ${precio:.2f} por esta entrega.\n\n"
        f"Cuando el pedido esté listo te avisaremos para que vayas a recogerlo. "
        f"Por favor mantén el bot activo!"
    )

    if telegram_cliente:
        await context.bot.send_message(
            chat_id=int(telegram_cliente),
            text=(
                f"🛵 TU DELIVERY ESTÁ ASIGNADO!\n"
                f"━━━━━━━━━━━━━━━━━━━━━\n"
                f"👤 Nombre: {nombre_del}\n"
                f"🚗 Vehículo: {vehiculo}\n"
                f"🔢 Placa: {placa}\n"
                f"💰 Costo del delivery: ${precio:.2f}\n"
                f"   (pagas al repartidor cuando recibas el pedido)\n\n"
                f"Estamos preparando tu pedido. "
                f"Te avisaremos cuando esté en camino!"
            )
        )

    await enviar_orden_despacho_fn(context, telegram_cliente, numero_orden, "domicilio")

    log_accion(delivery_id, "delivery_precio_registrado",
               {"numero_orden": numero_orden, "precio": precio,
                "telegram_cliente": telegram_cliente})

    return True


# ─────────────────────────────────────────────
# 5. AVISO AL DELIVERY — pedido listo para recoger
# ─────────────────────────────────────────────

async def notificar_delivery_pedido_listo(context,
                                           numero_orden: str,
                                           telegram_cliente: str) -> None:
    """
    Llamado desde handle_botones() cuando el empleado marca "despachado"
    y el tipo de servicio es domicilio.

    Avisa al delivery que puede ir al bar a recoger el pedido y lanza
    un job de seguimiento para confirmar la entrega.

    CORRECCIÓN: los envíos al delivery ahora están envueltos en try/except
    — si el repartidor asignado ya no es alcanzable (bloqueó el bot, chat
    inválido, etc.), se escala al admin en vez de interrumpir el callback
    de "despachado" que dispara esta función.
    """
    entrega = get_entrega(numero_orden)
    if not entrega:
        logger.error(f"[DELIVERY] No se encontró registro de entrega para orden {numero_orden}")
        try:
            await context.bot.send_message(
                chat_id=ADMIN_CHAT_ID,
                text=(
                    f"⚠️ Pedido {numero_orden} despachado pero sin delivery registrado en DB. "
                    f"Verificar manualmente."
                )
            )
        except Exception as e:
            logger.error(f"[DELIVERY] No se pudo notificar al admin: {e}")
        return

    delivery_id = entrega.get("telegram_delivery")
    if not delivery_id:
        logger.warning(f"[DELIVERY] No hay delivery asignado para orden {numero_orden}")
        try:
            await context.bot.send_message(
                chat_id=ADMIN_CHAT_ID,
                text=(
                    f"⚠️ Pedido {numero_orden} listo pero sin delivery asignado. "
                    f"Coordinar entrega manualmente. "
                    f"Cliente ID: {telegram_cliente}"
                )
            )
        except Exception as e:
            logger.error(f"[DELIVERY] No se pudo notificar al admin: {e}")
        return

    actualizar_estado_entrega(numero_orden, "en_camino")

    lat_e = entrega.get("ubicacion_lat")
    lon_e = entrega.get("ubicacion_lon")
    dir_e = entrega.get("direccion_cliente", "No especificada")
    if lat_e and lon_e:
        maps_listo    = f"https://www.google.com/maps?q={float(lat_e):.6f},{float(lon_e):.6f}"
        ubicacion_txt = f"📍 Dirección: {dir_e}\n🗺️ Maps: {maps_listo}"
    else:
        ubicacion_txt = f"📍 Dirección: {dir_e}"

    ok = await _notificar_repartidor_seguro(
        context, delivery_id,
        (
            f"🟢 PEDIDO LISTO PARA RECOGER!\n"
            f"━━━━━━━━━━━━━━━━━━━━━\n"
            f"🔖 Orden: {numero_orden}\n\n"
            f"{ubicacion_txt}\n\n"
            f"Ve al bar a recoger el pedido y llévalo a esta dirección. "
            f"Cuando lo hayas entregado al cliente presiona el botón de abajo."
        ),
        reply_markup=teclado_delivery_entregado(numero_orden, telegram_cliente)
    )

    if not ok:
        try:
            await context.bot.send_message(
                chat_id=ADMIN_CHAT_ID,
                text=(
                    f"⚠️ No se pudo notificar al delivery (ID: {delivery_id}) que el "
                    f"pedido {numero_orden} está listo. Verifica que haya iniciado el "
                    f"bot con /start, o coordina la entrega manualmente.\n"
                    f"Cliente ID: {telegram_cliente}"
                )
            )
        except Exception as e:
            logger.error(f"[DELIVERY] No se pudo notificar al admin (delivery inalcanzable): {e}")
        # No se agenda seguimiento de entrega si el delivery no fue notificado —
        # el admin debe coordinar manualmente.
        return

    # Pedir ubicación en tiempo real AHORA — el delivery está a punto de moverse.
    # Esto permite al cliente seguir al repartidor con /estado mientras espera su pedido.
    await _notificar_repartidor_seguro(
        context, delivery_id,
        (
            "📍 *Antes de salir:* comparte tu ubicación en tiempo real para "
            "que el cliente pueda seguirte en el mapa mientras llevas el pedido.\n\n"
            "📎 → *Ubicación* → *Compartir ubicación en tiempo real*\n"
            "_(Elige 1 hora — se actualiza automáticamente mientras te mueves)_"
        )
    )

    context.job_queue.run_once(
        recordatorio_entrega_delivery,
        when=DELIVERY_ESPERA_ENTREGA,
        data={
            "numero_orden":     numero_orden,
            "telegram_cliente": telegram_cliente,
            "delivery_id":      delivery_id,
            "intento":          1,
        },
        name=f"delivery_entrega_{numero_orden}"
    )

    log_accion(delivery_id, "delivery_notificado_pedido_listo",
               {"numero_orden": numero_orden})


# ─────────────────────────────────────────────
# 6. JOB — recordatorio de confirmación de entrega
# ─────────────────────────────────────────────

async def recordatorio_entrega_delivery(context: ContextTypes.DEFAULT_TYPE) -> None:
    """
    Recuerda al delivery que confirme la entrega.
    Después de 3 intentos escala al admin.
    """
    data             = context.job.data
    numero_orden     = data["numero_orden"]
    telegram_cliente = data["telegram_cliente"]
    delivery_id      = data["delivery_id"]
    intento          = data["intento"]

    entrega = get_entrega(numero_orden)
    if entrega and entrega.get("estado") == "entregado":
        return

    if intento >= 3:
        try:
            await context.bot.send_message(
                chat_id=ADMIN_CHAT_ID,
                text=(
                    f"⚠️ DELIVERY NO CONFIRMÓ ENTREGA\n"
                    f"━━━━━━━━━━━━━━━━━━━━━\n"
                    f"🔖 Orden: {numero_orden}\n"
                    f"🛵 Delivery ID: {delivery_id}\n"
                    f"👤 Cliente ID: {telegram_cliente}\n\n"
                    f"Por favor verifica el estado de esta entrega."
                )
            )
        except Exception as e:
            logger.error(f"[DELIVERY] No se pudo notificar al admin (entrega sin confirmar): {e}")
        return

    await _notificar_repartidor_seguro(
        context, delivery_id,
        (
            f"⏰ Recuerda confirmar la entrega de la orden {numero_orden} "
            f"cuando se la hayas entregado al cliente."
        ),
        reply_markup=teclado_delivery_entregado(numero_orden, telegram_cliente)
    )

    context.job_queue.run_once(
        recordatorio_entrega_delivery,
        when=DELIVERY_ESPERA_ENTREGA,
        data={**data, "intento": intento + 1},
        name=f"delivery_entrega_{numero_orden}"
    )


# ─────────────────────────────────────────────
# 7. CALLBACK — delivery confirma que entregó
# ─────────────────────────────────────────────

async def handle_callback_delivery_entregado(query, context,
                                              numero_orden: str,
                                              telegram_cliente: str,
                                              estados: dict,
                                              pedidos_tmp: dict) -> None:
    """
    Llamado desde handle_botones() cuando delivery presiona "Pedido entregado".
    Libera la carga del delivery y notifica al cliente para confirmar recepción.
    """
    delivery_id = str(query.from_user.id)

    for job in context.job_queue.get_jobs_by_name(f"delivery_entrega_{numero_orden}"):
        job.schedule_removal()

    actualizar_estado_entrega(numero_orden, "entregado")
    cambiar_carga_delivery(delivery_id, -1)

    try:
        await query.edit_message_text(
            text=query.message.text + "\n\n✅ Entrega confirmada. Gracias!"
        )
    except Exception:
        pass

    log_accion(delivery_id, "delivery_entrega_confirmada",
               {"numero_orden": numero_orden, "telegram_cliente": telegram_cliente})

    if telegram_cliente:
        await context.bot.send_message(
            chat_id=int(telegram_cliente),
            text=(
                f"📦 TU PEDIDO FUE ENTREGADO!\n"
                f"━━━━━━━━━━━━━━━━━━━━━\n"
                f"🔖 Orden: {numero_orden}\n\n"
                f"¿Recibiste tu pedido conforme?"
            ),
            reply_markup=teclado_cliente_recibio(numero_orden, telegram_cliente)
        )


# ─────────────────────────────────────────────
# 8. CALLBACK — cliente confirma recepción
# ─────────────────────────────────────────────

async def handle_callback_cliente_recibio(query, context,
                                           numero_orden: str,
                                           telegram_cliente: str,
                                           estados: dict,
                                           pedidos_tmp: dict,
                                           enviar_pregunta_evaluacion_fn) -> None:
    """
    Llamado desde handle_botones() cuando el cliente confirma haber recibido
    su pedido conforme. Marca el pedido como 'entregado' en la BD e inicia
    el flujo de evaluación.
    """
    try:
        await query.edit_message_text(
            text=query.message.text + "\n\n✅ Confirmado! Gracias!"
        )
    except Exception:
        pass

    # Persistir estado final en la tabla pedidos
    actualizar_estado_pedido(numero_orden, "entregado")

    log_accion(telegram_cliente, "cliente_confirmo_recepcion",
               {"numero_orden": numero_orden})

    estados[telegram_cliente] = "evaluando"
    await enviar_pregunta_evaluacion_fn(
        context, telegram_cliente, numero_orden, "producto"
    )


# ─────────────────────────────────────────────
# 9. CALLBACK — cliente recibió inconforme
# ─────────────────────────────────────────────

async def handle_callback_cliente_inconforme(query, context,
                                              numero_orden: str,
                                              telegram_cliente: str,
                                              estados: dict,
                                              pedidos_tmp: dict,
                                              enviar_pregunta_evaluacion_fn) -> None:
    """
    Cliente presionó "Lo recibí pero hay un problema".
    Notifica al admin y continúa con el flujo de evaluación para
    que el cliente pueda detallar su problema en la reseña.
    """
    try:
        await query.edit_message_text(
            text=query.message.text + "\n\n⚠️ Registrado. Lamentamos el inconveniente."
        )
    except Exception:
        pass

    # El pedido llegó (aunque con problema) → estado entregado en la BD
    actualizar_estado_pedido(numero_orden, "entregado")

    log_accion(telegram_cliente, "cliente_recibio_inconforme",
               {"numero_orden": numero_orden})

    await context.bot.send_message(
        chat_id=ADMIN_CHAT_ID,
        text=(
            f"⚠️ CLIENTE INCONFORME CON SU PEDIDO\n"
            f"━━━━━━━━━━━━━━━━━━━━━\n"
            f"🔖 Orden: {numero_orden}\n"
            f"👤 Cliente ID: {telegram_cliente}\n\n"
            f"El cliente reportó un problema con su pedido. "
            f"Revisa la evaluación cuando la complete."
        )
    )

    await context.bot.send_message(
        chat_id=int(telegram_cliente),
        text=(
            "Lamentamos que no hayas tenido la mejor experiencia. "
            "Tu opinión es muy importante para nosotros. "
            "Por favor cuéntanos cómo estuvo:"
        )
    )
    estados[telegram_cliente] = "evaluando"
    pedidos_tmp.setdefault(telegram_cliente, {})["inconforme"] = True
    await enviar_pregunta_evaluacion_fn(
        context, telegram_cliente, numero_orden, "producto"
    )


# ─────────────────────────────────────────────
# 10. CALLBACK — cliente dice que no recibió
# ─────────────────────────────────────────────

async def handle_callback_cliente_no_recibio(query, context,
                                              numero_orden: str,
                                              telegram_cliente: str,
                                              estados: dict,
                                              pedidos_tmp: dict) -> None:
    """
    Cliente presionó "No recibí mi pedido".
    Genera alerta urgente al admin. No inicia evaluación — requiere
    resolución manual primero.
    """
    try:
        await query.edit_message_text(
            text=query.message.text + "\n\n❌ Registrado. El administrador te contactará."
        )
    except Exception:
        pass

    log_accion(telegram_cliente, "cliente_no_recibio_pedido",
               {"numero_orden": numero_orden})

    await context.bot.send_message(
        chat_id=ADMIN_CHAT_ID,
        text=(
            f"🚨 ALERTA: CLIENTE NO RECIBIÓ SU PEDIDO\n"
            f"━━━━━━━━━━━━━━━━━━━━━\n"
            f"🔖 Orden: {numero_orden}\n"
            f"👤 Cliente ID: {telegram_cliente}\n\n"
            f"El cliente reporta que NO recibió su pedido. "
            f"Por favor contáctalo y verifica con el delivery."
        )
    )

    await context.bot.send_message(
        chat_id=int(telegram_cliente),
        text=(
            "Entendemos tu situación y pedimos disculpas. "
            "El administrador revisará el caso y se comunicará contigo a la brevedad. "
            "Si necesitas ayuda urgente escribe: hablar con el administrador"
        )
    )
    estados[telegram_cliente] = "conversando"
