# main_bot.py — Punto de entrada RODAVI BAR
#
# RESPONSABILIDAD ÚNICA: inicializar todo y registrar los handlers.
# Toda la lógica vive en los módulos especializados:
#
#   handler_texto.py   → handle_texto   (mensajes de texto del cliente)
#   handler_botones.py → handle_botones (callbacks de botones inline)
#   handler_media.py   → handle_foto    (comprobantes de pago)
#                      → handle_ubicacion (GPS para delivery)
#   flow_manager.py    → estado compartido, teclados, jobs, helpers async
#   ai_prompt.py       → prompts y comportamiento de la IA
#
# Si necesitas modificar el comportamiento del bot:
#   Texto/conversación → handler_texto.py o ai_prompt.py
#   Botones/callbacks  → handler_botones.py
#   Fotos/ubicación    → handler_media.py
#   Estado de sesión   → flow_manager.py
#   Base de datos      → module_database.py

import sys
import logging
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from logger_config import setup_logging
from telegram import Update
from telegram.ext import (ApplicationBuilder, CommandHandler, MessageHandler,
                           CallbackQueryHandler, filters, ContextTypes)
from telegram.error import TimedOut as TelegramTimedOut, NetworkError

from config import TELEGRAM_TOKEN
from modules.module_database import init_database
from modules.module_users import get_or_create_user, log_mensaje
from modules import module_notifications as notif
from modules.module_admin import (handle_admin_command, handle_cancelar_command)
from modules.module_reports import handle_reportes_command

# ── Handlers especializados ───────────────────────────────────────────────────
from handler_texto import handle_texto
from handler_botones import handle_botones
from handler_media import handle_foto, handle_ubicacion, handle_voz

# ── Estado compartido (para cmd_start) ────────────────────────────────────────
from flow_manager import (nueva_sesion, estados, pedidos_tmp,
                          _restaurar_sesion_si_necesario)
from modules.module_marketing import iniciar_scheduler_marketing

logger = logging.getLogger(__name__)


# ─────────────────────────────────────────────
# COMANDO /start
# ─────────────────────────────────────────────

async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user        = update.effective_user
    telegram_id = str(user.id)
    cliente     = get_or_create_user(telegram_id, user.first_name)
    nueva_sesion(telegram_id)
    nombre = cliente.get("nombre", "")
    msg = (
        f"Hola {nombre}! Bienvenido a RODAVI BAR! Soy tu asistente virtual. "
        f"Puedes pedirme el menu o dime directamente que deseas."
        if nombre else
        "Hola! Bienvenido a RODAVI BAR! Como te llamas para atenderte mejor?"
    )
    await update.message.reply_text(msg)
    log_mensaje(telegram_id, msg, es_bot=True)


# ─────────────────────────────────────────────
# ERROR HANDLER GLOBAL
# ─────────────────────────────────────────────

async def error_handler(update: object, context: ContextTypes.DEFAULT_TYPE):
    import traceback
    err = context.error
    if isinstance(err, (TelegramTimedOut, NetworkError)):
        logger.warning(f"[ERROR] Timeout de red (no critico): {err}")
        return
    logger.error(f"[ERROR] Error inesperado: {err}")
    traceback.print_exception(type(err), err, err.__traceback__)


# ─────────────────────────────────────────────
# PUNTO DE ENTRADA
# ─────────────────────────────────────────────


# ─────────────────────────────────────────────
# COMANDO /estado
# ─────────────────────────────────────────────

async def cmd_estado(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """
    /estado — Muestra el estado actual del pedido activo del cliente.

    Incluye:
    - Número de orden, estado actual y tipo de servicio
    - Total del pedido
    - Datos del repartidor y costo de delivery (si es domicilio)
    - Enlace Google Maps con la POSICIÓN ACTUAL del repartidor si ha compartido
      su ubicación en tiempo real, o con la dirección de entrega como fallback
    - Guía de la próxima acción que debe realizar el cliente
    """
    user        = update.effective_user
    telegram_id = str(user.id)

    _restaurar_sesion_si_necesario(telegram_id)

    estado_actual = estados.get(telegram_id, "conversando")
    pedido        = pedidos_tmp.get(telegram_id, {})
    numero_orden  = pedido.get("numero", "")

    if not numero_orden and estado_actual in ("conversando", "despedida"):
        await update.message.reply_text(
            "No tienes ningún pedido activo en este momento.\n"
            "Para hacer un pedido escribe /start 😊"
        )
        return

    ESTADO_DESC = {
        "conversando":                   "💬 Tomando tu pedido",
        "esperando_confirmacion_pedido": "⏳ Esperando que confirmes tu pedido",
        "esperando_tipo_servicio":       "⏳ Eligiendo tipo de servicio",
        "esperando_metodo_pago_bar":     "⏳ Eligiendo método de pago",
        "esperando_banco_transferencia": "⏳ Indicando banco para transferencia",
        "esperando_comprobante":         "📸 Esperando foto del comprobante",
        "pago_verificando":              "🔍 Verificando pago con el administrador",
        "domicilio_fact_nombre":         "📝 Completando datos de facturación (nombre)",
        "domicilio_fact_cedula":         "📝 Completando datos de facturación (cédula)",
        "domicilio_fact_dir_fact":       "📝 Completando datos de facturación (dirección)",
        "domicilio_fact_telefono":       "📝 Completando datos de facturación (teléfono)",
        "domicilio_fact_correo":         "📝 Completando datos de facturación (correo)",
        "domicilio_confirmar_fact":      "📝 Confirmando datos de facturación",
        "domicilio_dir_entrega":         "📍 Ingresando dirección de entrega",
        "esperando_datos_domicilio":     "📍 Confirmando dirección de entrega",
        "esperando_ubicacion":           "📍 Esperando ubicación GPS",
        "pedido_completo":               "👨‍🍳 Pedido en preparación",
        "evaluando":                     "✅ Pedido completado",
        "despedida":                     "✅ Pedido completado",
    }
    TIPO_TEXTO = {
        "bar":       "🍺 En el bar",
        "llevar":    "🥡 Para llevar",
        "domicilio": "🛵 A domicilio",
    }

    txt  = "📦 *ESTADO DE TU PEDIDO*\n"
    txt += "━━━━━━━━━━━━━━━━━━━━━\n"
    if numero_orden:
        txt += f"🔖 Orden: `{numero_orden}`\n"
    txt += f"📊 {ESTADO_DESC.get(estado_actual, 'En proceso...')}\n"

    tipo = pedido.get("tipo", "")
    if tipo:
        txt += f"🏷️ {TIPO_TEXTO.get(tipo, tipo)}\n"

    total = pedido.get("total", 0)
    if total:
        txt += f"💰 Total: *${float(total):.2f}*\n"

    # ── Info del delivery si el pedido es a domicilio ────────────────────
    if tipo == "domicilio" and numero_orden:
        try:
            from modules.module_database import get_entrega, get_repartidor
            entrega = get_entrega(numero_orden)
            if entrega and entrega.get("telegram_delivery"):
                rep = get_repartidor(entrega["telegram_delivery"])
                if rep:
                    txt += f"\n🛵 *Repartidor:*\n"
                    txt += f"  👤 {rep.get('nombre', 'N/A')}\n"
                    txt += f"  🚗 {rep.get('vehiculo', 'N/A')} · Placa {rep.get('placa', 'S/P')}\n"
                precio_del = entrega.get("precio_delivery") or 0
                if precio_del:
                    txt += f"  💵 Costo delivery: *${float(precio_del):.2f}* (pagar al recibir)\n"

                # ── Enlace de ubicación: live (posición actual) o destino ──────
                del_lat = entrega.get("delivery_lat_actual")
                del_lon = entrega.get("delivery_lon_actual")
                dest_lat = entrega.get("ubicacion_lat")
                dest_lon = entrega.get("ubicacion_lon")

                if del_lat and del_lon:
                    # Posición actual del repartidor (live location)
                    maps_url = (f"https://www.google.com/maps?q="
                                f"{float(del_lat):.6f},{float(del_lon):.6f}")
                    txt += f"\n📍 [Ver ubicación actual del repartidor]({maps_url})\n"
                    ts = entrega.get("delivery_ubicacion_ts", "")
                    if ts:
                        try:
                            from datetime import datetime
                            delta = int((datetime.now() -
                                         datetime.fromisoformat(ts)).total_seconds() / 60)
                            txt += f"  _Actualizado hace {delta} min_\n"
                        except Exception:
                            pass
                elif dest_lat and dest_lon:
                    # Fallback: dirección de entrega del cliente
                    maps_url = (f"https://www.google.com/maps?q="
                                f"{float(dest_lat):.6f},{float(dest_lon):.6f}")
                    txt += f"\n📍 [Ver dirección de entrega]({maps_url})\n"

                # Estado de la entrega
                ESTADO_ENTREGA = {
                    "asignada":  "🔄 Repartidor asignado — esperando que el pedido esté listo",
                    "en_camino": "🛵 ¡Tu pedido está en camino!",
                    "entregado": "✅ Pedido entregado",
                }
                est_ent = entrega.get("estado", "")
                if est_ent in ESTADO_ENTREGA:
                    txt += f"\n{ESTADO_ENTREGA[est_ent]}\n"
        except Exception as e:
            logger.warning(f"[ESTADO] Error obteniendo info delivery para {numero_orden}: {e}")

    # ── Guía de próxima acción ────────────────────────────────────────────
    ACCION_SIGUIENTE = {
        "esperando_confirmacion_pedido": (
            "\n👉 Presiona *✅ Confirmar pedido* para continuar."),
        "esperando_tipo_servicio": (
            "\n👉 Elige cómo disfrutar tu pedido: 🍺 Bar · 🥡 Llevar · 🛵 Domicilio"),
        "esperando_metodo_pago_bar": (
            "\n👉 Elige tu método de pago con los botones."),
        "esperando_comprobante": (
            "\n👉 Envíame la *foto* del comprobante de pago 📸"),
        "pago_verificando": (
            "\n👉 Espera mientras el administrador verifica tu pago."),
        "esperando_ubicacion": (
            "\n👉 Comparte tu ubicación: toca el 📎 → Ubicación → *Enviar ubicación actual*"),
        "domicilio_confirmar_fact": (
            "\n👉 Usa los botones para confirmar o corregir tus datos de facturación."),
    }
    accion = ACCION_SIGUIENTE.get(estado_actual, "")
    if accion:
        txt += accion

    await update.message.reply_text(txt, parse_mode="Markdown")
    log_mensaje(telegram_id, txt, es_bot=True)


# ─────────────────────────────────────────────
# HANDLER DE LIVE LOCATION DEL DELIVERY
# (mensajes editados — actualizaciones automáticas de Telegram)
# ─────────────────────────────────────────────

async def handle_ubicacion_editada(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """
    Recibe las actualizaciones periódicas de live location del repartidor.

    Cuando un usuario comparte su ubicación en tiempo real en Telegram,
    la primera ubicación llega como update.message.location (ya manejado
    por handle_ubicacion en handler_media.py). Las actualizaciones posteriores
    llegan como update.edited_message.location — este handler las procesa.

    Solo almacena si el usuario es ROL_DELIVERY y tiene entrega activa.
    Es silencioso: no responde al delivery para no interrumpir su flujo.
    """
    if not update.edited_message or not update.edited_message.location:
        return

    telegram_id = str(update.edited_message.from_user.id)

    from modules.module_security import get_rol
    from config import ROL_DELIVERY
    if get_rol(telegram_id) != ROL_DELIVERY:
        return

    from modules.module_database import get_connection, actualizar_ubicacion_delivery
    location = update.edited_message.location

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
        return

    actualizar_ubicacion_delivery(
        row["numero_orden"], location.latitude, location.longitude)
    logger.debug(
        f"[LIVE-LOC] Delivery {telegram_id}: "
        f"{location.latitude:.6f},{location.longitude:.6f}"
    )


def main():
    setup_logging()
    init_database()

    app = (ApplicationBuilder()
           .token(TELEGRAM_TOKEN)
           .connect_timeout(45.0)
           .read_timeout(45.0)
           .write_timeout(45.0)
           .pool_timeout(45.0)
           .build())

    notif.set_bot(app)
    app.add_error_handler(error_handler)

    app.add_handler(CommandHandler("start",    cmd_start))
    app.add_handler(CommandHandler("hola",     cmd_start))   # alias amigable de /start
    app.add_handler(CommandHandler("admin",    handle_admin_command))
    app.add_handler(CommandHandler("cancelar", handle_cancelar_command))
    app.add_handler(CommandHandler("reportes", handle_reportes_command))
    app.add_handler(CommandHandler("estado",   cmd_estado))

    # Live location del delivery (mensajes editados por Telegram automáticamente)
    app.add_handler(MessageHandler(
        filters.UpdateType.EDITED_MESSAGE & filters.LOCATION,
        handle_ubicacion_editada
    ))

    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_texto))
    app.add_handler(MessageHandler(filters.PHOTO,    handle_foto))
    app.add_handler(MessageHandler(filters.VOICE,    handle_voz))
    app.add_handler(MessageHandler(filters.LOCATION, handle_ubicacion))
    app.add_handler(CallbackQueryHandler(handle_botones))

    logger.info("RODAVI BAR Bot iniciado correctamente.")
    logger.info("Presiona Ctrl+C para detener.")
    iniciar_scheduler_marketing(app)
    from modules.module_copilot import iniciar_scheduler_copiloto
    iniciar_scheduler_copiloto(app)
    app.run_polling()


if __name__ == "__main__":
    main()
