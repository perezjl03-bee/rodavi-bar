import sys

code = """import sys
import logging

sys.path.insert(0, 'C:\\\\rodavi_bar_bot')

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (ApplicationBuilder, CommandHandler, MessageHandler,
                           CallbackQueryHandler, filters, ContextTypes)
from config import (TELEGRAM_TOKEN, ADMIN_CHAT_ID, PAGO_ESPERA_INICIAL,
                    PAGO_RECORDATORIO, PAGO_MAX_INTENTOS, DESPACHO_RECORDATORIO)
from modules.module_database import init_database
from modules.module_users import get_or_create_user, log_mensaje
from modules.module_ai_waiter import chat_with_ai
from modules.module_payments import registrar_pago, confirmar_pago, rechazar_pago
from modules import module_notifications as notif

logging.basicConfig(level=logging.INFO)
historiales = {}
estados = {}
pedidos_tmp = {}
"""

with open('C:/rodavi_bar_bot/main_bot.py', 'w', encoding='utf-8', newline='\\n') as f:
    f.write(code)

data = open('C:/rodavi_bar_bot/main_bot.py','rb').read()
print('Null bytes:', b'\\x00' in data)
print('BOM:', data[:3] == b'\\xef\\xbb\\xbf')
print('OK' if b'\\x00' not in data else 'ERROR')
