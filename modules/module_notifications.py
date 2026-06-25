# module_notifications.py — Notificaciones internas RODAVI BAR
#
# MULTI-ADMIN (v2):
#   Los admins secundarios se gestionan 100% desde la BD — no requiere
#   cambios en .env.  Para agregar un segundo admin:
#       /admin → Usuarios → Ingresar usuario → Rol: Admin Negocio
#
#   Admin PRINCIPAL (ADMIN_CHAT_ID en .env):
#       - Recibe TODAS las notificaciones.
#       - Recibe los botones de acción (confirmar pago, despacho, etc.).
#       - Es el único que puede PRESIONAR esos botones para evitar
#         confirmaciones duplicadas al cliente.
#
#   Admins SECUNDARIOS (rol admin_negocio en BD, ≠ ADMIN_CHAT_ID):
#       - Reciben copia de TODAS las notificaciones.
#       - Reciben fotos de comprobantes (SIN botones).
#       - Pueden usar el panel /admin con permisos completos.
#       - NO reciben botones de acción para evitar race conditions.

import sys
import logging
import sqlite3
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from config import ADMIN_CHAT_ID, DB_PATH

logger = logging.getLogger(__name__)

# La variable 'bot_app' se inyecta desde main_bot.py al iniciar
bot_app = None


def set_bot(app):
    """Recibe la instancia del bot desde main_bot.py"""
    global bot_app
    bot_app = app


# ─────────────────────────────────────────────
# HELPERS INTERNOS
# ─────────────────────────────────────────────

def _get_secondary_admin_ids() -> list[int]:
    """
    Devuelve los Telegram IDs de todos los usuarios activos con
    rol 'admin_negocio' que NO sean el admin principal (ADMIN_CHAT_ID).

    Falla de forma silenciosa si la BD no está disponible.
    La lista se recalcula en cada llamada (no se cachea) para que
    los cambios de rol desde /admin surtan efecto de inmediato.
    """
    ids: list[int] = []
    try:
        conn = sqlite3.connect(DB_PATH)
        conn.row_factory = sqlite3.Row
        c = conn.cursor()
        c.execute(
            "SELECT telegram_id FROM usuarios "
            "WHERE rol = 'admin_negocio' AND activo = 1 AND telegram_id != ?",
            (str(ADMIN_CHAT_ID),)
        )
        for row in c.fetchall():
            try:
                ids.append(int(row["telegram_id"]))
            except (ValueError, TypeError):
                pass
        conn.close()
    except Exception as e:
        logger.warning(f"[NOTIF] Error obteniendo admins secundarios: {e}")
    return ids


# ─────────────────────────────────────────────
# API PÚBLICA — TEXTO
# ─────────────────────────────────────────────

async def notificar_admin(mensaje: str, reply_markup=None):
    """
    Envía un mensaje al admin principal Y a todos los admins secundarios.

    Admin principal (ADMIN_CHAT_ID): siempre recibe el mensaje completo
    con el reply_markup si lo hay (botones de confirmación de pago,
    despacho, etc.).

    Admins secundarios: reciben copia informativa SIN reply_markup para
    evitar que múltiples admins presionen el mismo botón y generen
    notificaciones duplicadas al cliente.
    """
    if bot_app is None:
        print(f"[NOTIF ADMIN] {mensaje}")
        return

    # Admin principal — con botones de acción si aplica
    try:
        await bot_app.bot.send_message(
            chat_id=ADMIN_CHAT_ID,
            text=mensaje,
            parse_mode='Markdown',
            reply_markup=reply_markup
        )
    except Exception as e:
        logger.error(
            f"[NOTIF] Error enviando al admin principal {ADMIN_CHAT_ID}: {e}"
        )

    # Admins secundarios — copia sin botones para evitar conflictos
    for sec_id in _get_secondary_admin_ids():
        try:
            await bot_app.bot.send_message(
                chat_id=sec_id,
                text=mensaje,
                parse_mode='Markdown'
            )
        except Exception as e:
            logger.warning(
                f"[NOTIF] Error enviando al admin secundario {sec_id}: {e}"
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


# ─────────────────────────────────────────────
# API PÚBLICA — FOTOS (COMPROBANTES)
# ─────────────────────────────────────────────

async def notificar_foto_admin(photo, caption: str, reply_markup=None):
    """
    Envía una foto al admin principal (con botones) y una copia a los
    admins secundarios (sin botones).

    Uso principal: reenviar comprobantes de pago para verificación.

    Args:
        photo        : file_id de Telegram (str) o bytes de la imagen.
        caption      : texto que acompaña la foto (se trunca a 1024 chars).
        reply_markup : teclado inline con botones — solo para admin principal.
    """
    if bot_app is None:
        print(f"[NOTIF FOTO ADMIN] {caption[:60]}...")
        return

    caption_truncado = caption[:1024]

    # Admin principal — con botones de confirmación
    try:
        await bot_app.bot.send_photo(
            chat_id=ADMIN_CHAT_ID,
            photo=photo,
            caption=caption_truncado,
            reply_markup=reply_markup
        )
    except Exception as e:
        logger.error(f"[NOTIF] Error enviando foto al admin principal: {e}")

    # Admins secundarios — copia sin botones
    for sec_id in _get_secondary_admin_ids():
        try:
            await bot_app.bot.send_photo(
                chat_id=sec_id,
                photo=photo,
                caption=caption_truncado
            )
        except Exception as e:
            logger.warning(
                f"[NOTIF] Error enviando foto al admin secundario {sec_id}: {e}"
            )


# ─────────────────────────────────────────────
# NOTIFICACIONES DE NEGOCIO
# ─────────────────────────────────────────────

async def notificar_nuevo_pedido(numero_orden: str, total: float,
                                  telegram_cliente: str, tipo: str):
    """Notifica a TODOS los admins que llegó un nuevo pedido"""
    tipo_emoji = {'bar': '🪑', 'llevar': '🥡', 'domicilio': '🛵'}
    emoji = tipo_emoji.get(tipo, '📋')
    msg  = "🔔 *NUEVO PEDIDO*\n"
    msg += "━━━━━━━━━━━━━━━━━━━━━\n"
    msg += f"🔖 Orden: `{numero_orden}`\n"
    msg += f"{emoji} Tipo: {tipo.upper()}\n"
    msg += f"💰 Total: *${total:.2f}*\n"
    msg += f"👤 Cliente ID: `{telegram_cliente}`\n"
    msg += "━━━━━━━━━━━━━━━━━━━━━"
    await notificar_admin(msg)


async def notificar_comprobante_admin(numero_orden: str, total: float,
                                       metodo: str, telegram_cliente: str):
    """
    Notifica a TODOS los admins que llegó un comprobante de pago.

    Nota: el texto de aviso va a todos. La foto del comprobante con botones
    se envía por separado desde handler_media.py usando notificar_foto_admin().
    """
    msg  = "💳 *COMPROBANTE DE PAGO RECIBIDO*\n"
    msg += "━━━━━━━━━━━━━━━━━━━━━\n"
    msg += f"🔖 Orden: `{numero_orden}`\n"
    msg += f"💰 Valor: *${total:.2f}*\n"
    msg += f"🏦 Método: {metodo}\n"
    msg += f"👤 Cliente ID: `{telegram_cliente}`\n"
    msg += "━━━━━━━━━━━━━━━━━━━━━\n"
    msg += "Por favor verifica el pago y presiona el botón correspondiente."
    await notificar_admin(msg)


async def notificar_pedido_listo(telegram_cliente: str, numero_orden: str,
                                  tipo: str):
    """Notifica al CLIENTE que su pedido está listo (no va al admin)"""
    if tipo in ('bar', 'llevar'):
        msg  = "✅ *¡Tu pedido está listo!*\n"
        msg += "━━━━━━━━━━━━━━━━━━━━━\n"
        msg += f"🔖 Orden: `{numero_orden}`\n"
        msg += "Por favor acércate a la barra a retirar tu pedido. 😊"
    else:
        msg  = "✅ *¡Tu pedido está en camino!*\n"
        msg += "━━━━━━━━━━━━━━━━━━━━━\n"
        msg += f"🔖 Orden: `{numero_orden}`\n"
        msg += "En breve recibirás los datos de tu delivery. 🛵"
    await notificar_usuario(telegram_cliente, msg)
