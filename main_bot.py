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
from handler_media import handle_foto, handle_ubicacion

# ── Estado compartido (para cmd_start) ────────────────────────────────────────
from flow_manager import nueva_sesion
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
    app.add_handler(CommandHandler("admin",    handle_admin_command))
    app.add_handler(CommandHandler("cancelar", handle_cancelar_command))
    app.add_handler(CommandHandler("reportes", handle_reportes_command))

    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_texto))
    app.add_handler(MessageHandler(filters.PHOTO,    handle_foto))
    app.add_handler(MessageHandler(filters.LOCATION, handle_ubicacion))
    app.add_handler(CallbackQueryHandler(handle_botones))

    logger.info("RODAVI BAR Bot iniciado correctamente.")
    logger.info("Presiona Ctrl+C para detener.")
    iniciar_scheduler_marketing(app)
    app.run_polling()


if __name__ == "__main__":
    main()
