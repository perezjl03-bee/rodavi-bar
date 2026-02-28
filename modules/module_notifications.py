# module_notifications.py — Notificaciones internas RODAVI BAR
import sys

from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from config import ADMIN_CHAT_ID

# Este módulo usa el bot de Telegram para enviar mensajes
# La variable 'bot_app' se inyecta desde main_bot.py al iniciar
bot_app = None

def set_bot(app):
    """Recibe la instancia del bot desde main_bot.py"""
    global bot_app
    bot_app = app

async def notificar_admin(mensaje: str, reply_markup=None):
    """Envía un mensaje al administrador del negocio"""
    if bot_app is None:
        print(f"[NOTIF ADMIN] {mensaje}")
        return
    await bot_app.bot.send_message(
        chat_id=ADMIN_CHAT_ID,
        text=mensaje,
        parse_mode='Markdown',
        reply_markup=reply_markup
    )

async def notificar_usuario(telegram_id: str, mensaje: str, reply_markup=None):
    """Envía un mensaje a cualquier usuario por su telegram_id"""
    if bot_app is None:
        print(f"[NOTIF USUARIO {telegram_id}] {mensaje}")
        return
    await bot_app.bot.send_message(
        chat_id=int(telegram_id),
        text=mensaje,
        parse_mode='Markdown',
        reply_markup=reply_markup
    )

async def notificar_nuevo_pedido(numero_orden: str, total: float,
                                  telegram_cliente: str, tipo: str):
    """Notifica al admin que llegó un nuevo pedido"""
    tipo_emoji = {'bar': '🪑', 'llevar': '🥡', 'domicilio': '🛵'}
    emoji = tipo_emoji.get(tipo, '📋')
    msg = f"🔔 *NUEVO PEDIDO*\n"
    msg += f"━━━━━━━━━━━━━━━━━━━━━\n"
    msg += f"🔖 Orden: `{numero_orden}`\n"
    msg += f"{emoji} Tipo: {tipo.upper()}\n"
    msg += f"💰 Total: *${total:.2f}*\n"
    msg += f"👤 Cliente ID: `{telegram_cliente}`\n"
    msg += f"━━━━━━━━━━━━━━━━━━━━━"
    await notificar_admin(msg)

async def notificar_comprobante_admin(numero_orden: str, total: float,
                                       metodo: str, telegram_cliente: str):
    """Notifica al admin que llegó un comprobante de pago para verificar"""
    msg = f"💳 *COMPROBANTE DE PAGO RECIBIDO*\n"
    msg += f"━━━━━━━━━━━━━━━━━━━━━\n"
    msg += f"🔖 Orden: `{numero_orden}`\n"
    msg += f"💰 Valor: *${total:.2f}*\n"
    msg += f"🏦 Método: {metodo}\n"
    msg += f"👤 Cliente ID: `{telegram_cliente}`\n"
    msg += f"━━━━━━━━━━━━━━━━━━━━━\n"
    msg += f"Por favor verifica el pago y presiona el botón correspondiente."
    await notificar_admin(msg)

async def notificar_pedido_listo(telegram_cliente: str, numero_orden: str, tipo: str):
    """Notifica al cliente que su pedido está listo"""
    if tipo == 'bar' or tipo == 'llevar':
        msg = f"✅ *¡Tu pedido está listo!*\n"
        msg += f"━━━━━━━━━━━━━━━━━━━━━\n"
        msg += f"🔖 Orden: `{numero_orden}`\n"
        msg += f"Por favor acércate a la barra a retirar tu pedido. 😊"
    else:
        msg = f"✅ *¡Tu pedido está en camino!*\n"
        msg += f"━━━━━━━━━━━━━━━━━━━━━\n"
        msg += f"🔖 Orden: `{numero_orden}`\n"
        msg += f"En breve recibirás los datos de tu delivery. 🛵"
    await notificar_usuario(telegram_cliente, msg)