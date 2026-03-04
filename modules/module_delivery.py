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
#       handle_callback_cliente_recibio
#   )

import sys
import sqlite3
import os
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from telegram import InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import ContextTypes

from config import ADMIN_CHAT_ID, DB_PATH, DESPACHO_RECORDATORIO
from modules.module_security import log_accion

# ─────────────────────────────────────────────
# CONSTANTES DE TIEMPO
# ─────────────────────────────────────────────

DELIVERY_ESPERA_ACEPTACION  = 300   # 5 min: tiempo para que delivery acepte
DELIVERY_MAX_RECORDATORIOS  = 3     # intentos antes de escalar al admin
DELIVERY_ESPERA_ENTREGA     = 600   # 10 min: tiempo para confirmar entrega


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
# ACCESO A BASE DE DATOS (funciones internas)
# ─────────────────────────────────────────────

def _get_connection():
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def _get_repartidores_disponibles() -> list[dict]:
    """Repartidores activos ordenados por carga (menos entregas activas primero)."""
    conn = _get_connection()
    c = conn.cursor()
    c.execute(
        "SELECT * FROM repartidores WHERE disponible = 1 "
        "ORDER BY entregas_activas ASC"
    )
    rows = [dict(r) for r in c.fetchall()]
    conn.close()
    return rows


def _get_repartidor(telegram_id: str) -> dict | None:
    """Datos de un repartidor por su telegram_id."""
    conn = _get_connection()
    c = conn.cursor()
    c.execute("SELECT * FROM repartidores WHERE telegram_id = ?", (str(telegram_id),))
    row = c.fetchone()
    conn.close()
    return dict(row) if row else None


def _get_entrega(numero_orden: str) -> dict | None:
    """Datos de una entrega por número de orden."""
    conn = _get_connection()
    c = conn.cursor()
    c.execute("SELECT * FROM entregas WHERE numero_orden = ?", (numero_orden,))
    row = c.fetchone()
    conn.close()
    return dict(row) if row else None


def _crear_o_actualizar_entrega(numero_orden: str, telegram_delivery: str,
                                 precio: float, direccion: str,
                                 lat: float = None, lon: float = None) -> bool:
    """Crea o actualiza el registro de entrega con delivery asignado y precio."""
    conn = _get_connection()
    try:
        # Intentar actualizar si ya existe (puede haber sido pre-creada sin delivery)
        c = conn.cursor()
        c.execute("SELECT id FROM entregas WHERE numero_orden = ?", (numero_orden,))
        existe = c.fetchone()
        if existe:
            conn.execute(
                """UPDATE entregas SET telegram_delivery = ?, precio_delivery = ?,
                   direccion_cliente = ?, ubicacion_lat = ?, ubicacion_lon = ?,
                   estado = 'asignada'
                   WHERE numero_orden = ?""",
                (str(telegram_delivery), precio, direccion, lat, lon, numero_orden)
            )
        else:
            conn.execute(
                """INSERT INTO entregas
                   (numero_orden, telegram_delivery, precio_delivery,
                    direccion_cliente, ubicacion_lat, ubicacion_lon, estado)
                   VALUES (?, ?, ?, ?, ?, ?, 'asignada')""",
                (numero_orden, str(telegram_delivery), precio, direccion, lat, lon)
            )
        conn.commit()
        return True
    except Exception as e:
        print(f"[DELIVERY] Error en DB al crear entrega: {e}")
        return False
    finally:
        conn.close()


def _actualizar_estado_entrega(numero_orden: str, estado: str) -> None:
    """Actualiza el estado de una entrega (asignada / en_camino / entregado)."""
    conn = _get_connection()
    if estado == "entregado":
        conn.execute(
            "UPDATE entregas SET estado = ?, fecha_entrega = CURRENT_TIMESTAMP "
            "WHERE numero_orden = ?",
            (estado, numero_orden)
        )
    else:
        conn.execute(
            "UPDATE entregas SET estado = ? WHERE numero_orden = ?",
            (estado, numero_orden)
        )
    conn.commit()
    conn.close()


def _cambiar_carga_delivery(telegram_id: str, delta: int) -> None:
    """Suma o resta del contador de entregas activas del repartidor."""
    conn = _get_connection()
    conn.execute(
        "UPDATE repartidores SET "
        "entregas_activas = MAX(0, entregas_activas + ?) "
        "WHERE telegram_id = ?",
        (delta, str(telegram_id))
    )
    conn.commit()
    conn.close()



def _pre_guardar_ubicacion_entrega(numero_orden: str, direccion: str,
                                    lat: float, lon: float) -> None:
    """
    Guarda dirección y coordenadas en la tabla entregas en el momento de
    asignar el delivery — ANTES de que el repartidor acepte y dé su precio.
    Así están disponibles cuando handle_precio_delivery() llame a _get_entrega().
    Si el registro ya existe (reasignación), solo actualiza ubicación.
    """
    conn = _get_connection()
    try:
        c = conn.cursor()
        c.execute("SELECT id FROM entregas WHERE numero_orden = ?", (numero_orden,))
        existe = c.fetchone()
        if existe:
            conn.execute(
                "UPDATE entregas SET direccion_cliente = ?, "
                "ubicacion_lat = ?, ubicacion_lon = ? WHERE numero_orden = ?",
                (direccion, lat, lon, numero_orden)
            )
        else:
            conn.execute(
                "INSERT INTO entregas (numero_orden, direccion_cliente, "
                "ubicacion_lat, ubicacion_lon, estado) VALUES (?, ?, ?, ?, 'pendiente')",
                (numero_orden, direccion, lat, lon)
            )
        conn.commit()
        print(f"[DELIVERY] Ubicación pre-guardada para orden {numero_orden}: "
              f"lat={lat:.6f}, lon={lon:.6f}")
    except Exception as e:
        print(f"[DELIVERY] Error pre-guardando ubicación: {e}")
    finally:
        conn.close()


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
    Si no hay delivery disponible, escala al admin.

    Llamado desde handle_ubicacion() en main_bot.py después de recibir
    la ubicación del cliente (el pago ya fue confirmado antes).
    """
    maps_link = (f"https://www.google.com/maps?q={lat:.6f},{lon:.6f}"
                 if lat and lon else "Ubicación no disponible")

    # Guardar ubicación en DB ANTES de que el delivery acepte
    # → así handle_precio_delivery puede leerla con _get_entrega()
    _pre_guardar_ubicacion_entrega(numero_orden, direccion, lat, lon)

    repartidores = _get_repartidores_disponibles()

    if not repartidores:
        # Sin delivery — notificar al admin para gestión manual
        print(f"[DELIVERY] Sin repartidores disponibles para orden {numero_orden}")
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
                f"No hay repartidores disponibles registrados. "
                f"Por favor coordina la entrega manualmente."
            )
        )
        await context.bot.send_message(
            chat_id=int(telegram_cliente),
            text=(
                "Estamos coordinando tu delivery. "
                "En breve el administrador te confirmará los datos del repartidor. "
                "Gracias por tu paciencia!"
            )
        )
        log_accion(telegram_cliente, "delivery_sin_repartidor",
                   {"numero_orden": numero_orden})
        return

    delivery = repartidores[0]  # El de menor carga
    delivery_id = delivery["telegram_id"]
    nombre_del  = delivery.get("nombre", "Repartidor")

    print(f"[DELIVERY] Asignando orden {numero_orden} → delivery {delivery_id} ({nombre_del})")

    # Guardar delivery_id en pedidos_tmp para referencia si acepta
    pedidos_tmp.setdefault(telegram_cliente, {})["delivery_id_pendiente"] = delivery_id

    # Notificar al delivery
    await context.bot.send_message(
        chat_id=int(delivery_id),
        text=(
            f"🛵 NUEVA ENTREGA DISPONIBLE\n"
            f"━━━━━━━━━━━━━━━━━━━━━\n"
            f"🔖 Orden: {numero_orden}\n"
            f"📍 Dirección: {direccion}\n"
            f"🗺️ Maps: {maps_link}\n\n"
            f"{resumen_pedido}\n\n"
            f"Acepta para continuar. Si no respondes en 5 minutos "
            f"se asignará a otro repartidor."
        ),
        reply_markup=teclado_delivery_acepto(numero_orden, telegram_cliente)
    )

    # Job de recordatorio si el delivery no acepta a tiempo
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
            "resumen":          resumen_pedido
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
    entrega = _get_entrega(numero_orden)
    if entrega and entrega.get("telegram_delivery"):
        return

    print(f"[DELIVERY] Sin respuesta de {delivery_id} — intento {intento}/{DELIVERY_MAX_RECORDATORIOS}")

    if intento >= DELIVERY_MAX_RECORDATORIOS:
        # Escalar al admin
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
        await context.bot.send_message(
            chat_id=int(telegram_cliente),
            text=(
                "Estamos teniendo dificultades para asignar tu delivery. "
                "El administrador te contactará en breve para coordinar. "
                "Disculpa la demora!"
            )
        )
        return

    # Buscar otro delivery (diferente al que no respondió)
    repartidores = _get_repartidores_disponibles()
    siguientes   = [r for r in repartidores if r["telegram_id"] != delivery_id]

    if siguientes:
        nuevo        = siguientes[0]
        nuevo_id     = nuevo["telegram_id"]
        delivery_id  = nuevo_id
        await context.bot.send_message(
            chat_id=int(nuevo_id),
            text=(
                f"🛵 NUEVA ENTREGA DISPONIBLE\n"
                f"━━━━━━━━━━━━━━━━━━━━━\n"
                f"🔖 Orden: {numero_orden}\n"
                f"📍 Dirección: {direccion}\n"
                f"🗺️ Maps: {maps_link}\n\n"
                f"{resumen}\n\n"
                f"Acepta para continuar."
            ),
            reply_markup=teclado_delivery_acepto(numero_orden, telegram_cliente)
        )
    else:
        # Solo queda el mismo — reenviar recordatorio
        await context.bot.send_message(
            chat_id=int(delivery_id),
            text=(
                f"⏰ Tienes una entrega pendiente de aceptar.\n"
                f"🔖 Orden: {numero_orden}\n"
                f"📍 Dirección: {direccion}"
            ),
            reply_markup=teclado_delivery_acepto(numero_orden, telegram_cliente)
        )

    # Programar siguiente recordatorio
    context.job_queue.run_once(
        recordatorio_aceptacion_delivery,
        when=DELIVERY_ESPERA_ACEPTACION,
        data={**data, "delivery_id": delivery_id, "intento": intento + 1},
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

    # Verificar que sea un delivery registrado
    repartidor = _get_repartidor(delivery_id)
    if not repartidor:
        await query.answer(
            "No estás registrado como repartidor. Contacta al administrador.",
            show_alert=True
        )
        return

    # Cancelar recordatorios
    for job in context.job_queue.get_jobs_by_name(f"delivery_aceptacion_{numero_orden}"):
        job.schedule_removal()

    # Registrar estado del delivery
    estados[delivery_id] = "esperando_precio_delivery"
    pedidos_tmp.setdefault(delivery_id, {}).update({
        "numero_orden":     numero_orden,
        "telegram_cliente": telegram_cliente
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

    Parámetro enviar_orden_despacho_fn: referencia a la función
    enviar_orden_admin_despacho() definida en main_bot.py.
    Se inyecta para no crear dependencia circular.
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

    repartidor = _get_repartidor(delivery_id)
    nombre_del = repartidor.get("nombre", "Repartidor") if repartidor else "Repartidor"
    vehiculo   = repartidor.get("vehiculo", "vehículo")  if repartidor else "vehículo"
    placa      = repartidor.get("placa", "S/P")           if repartidor else "S/P"

    # Obtener datos de dirección (puede haber sido guardada al recibir ubicación)
    entrega_previa = _get_entrega(numero_orden)
    direccion = entrega_previa.get("direccion_cliente", "") if entrega_previa else ""
    lat       = entrega_previa.get("ubicacion_lat")          if entrega_previa else None
    lon       = entrega_previa.get("ubicacion_lon")          if entrega_previa else None

    # Registrar entrega en DB con precio y delivery confirmado
    _crear_o_actualizar_entrega(numero_orden, delivery_id, precio, direccion, lat, lon)
    _cambiar_carga_delivery(delivery_id, +1)

    # Actualizar estado del delivery
    estados[delivery_id] = "delivery_activo"

    # Confirmar al delivery
    await update.message.reply_text(
        f"✅ Registrado! Cobrarás ${precio:.2f} por esta entrega.\n\n"
        f"Cuando el pedido esté listo te avisaremos para que vayas a recogerlo. "
        f"Por favor mantén el bot activo!"
    )

    # Notificar al cliente con datos del repartidor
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

    # Enviar Orden de Despacho al empleado para preparar el pedido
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
    """
    entrega = _get_entrega(numero_orden)
    if not entrega:
        print(f"[DELIVERY] No se encontró registro de entrega para orden {numero_orden}")
        # Notificar al admin por si acaso
        await context.bot.send_message(
            chat_id=ADMIN_CHAT_ID,
            text=(
                f"⚠️ Pedido {numero_orden} despachado pero sin delivery registrado en DB. "
                f"Verificar manualmente."
            )
        )
        return

    delivery_id = entrega.get("telegram_delivery")
    if not delivery_id:
        print(f"[DELIVERY] No hay delivery asignado para orden {numero_orden}")
        await context.bot.send_message(
            chat_id=ADMIN_CHAT_ID,
            text=(
                f"⚠️ Pedido {numero_orden} listo pero sin delivery asignado. "
                f"Coordinar entrega manualmente. "
                f"Cliente ID: {telegram_cliente}"
            )
        )
        return

    _actualizar_estado_entrega(numero_orden, "en_camino")

    # Construir link de Maps con la ubicación guardada del cliente
    lat_e  = entrega.get("ubicacion_lat")
    lon_e  = entrega.get("ubicacion_lon")
    dir_e  = entrega.get("direccion_cliente", "No especificada")
    if lat_e and lon_e:
        maps_listo = f"https://www.google.com/maps?q={float(lat_e):.6f},{float(lon_e):.6f}"
        ubicacion_txt = f"📍 Dirección: {dir_e}\n🗺️ Maps: {maps_listo}"
    else:
        ubicacion_txt = f"📍 Dirección: {dir_e}"

    await context.bot.send_message(
        chat_id=int(delivery_id),
        text=(
            f"🟢 PEDIDO LISTO PARA RECOGER!\n"
            f"━━━━━━━━━━━━━━━━━━━━━\n"
            f"🔖 Orden: {numero_orden}\n\n"
            f"{ubicacion_txt}\n\n"
            f"Ve al bar a recoger el pedido y llévalo a esta dirección. "
            f"Cuando lo hayas entregado al cliente presiona el botón de abajo."
        ),
        reply_markup=teclado_delivery_entregado(numero_orden, telegram_cliente)
    )

    # Job de seguimiento — insistir si delivery no confirma entrega
    context.job_queue.run_once(
        recordatorio_entrega_delivery,
        when=DELIVERY_ESPERA_ENTREGA,
        data={
            "numero_orden":     numero_orden,
            "telegram_cliente": telegram_cliente,
            "delivery_id":      delivery_id,
            "intento":          1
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

    # Verificar si ya fue confirmada
    entrega = _get_entrega(numero_orden)
    if entrega and entrega.get("estado") == "entregado":
        return

    if intento >= 3:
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
        return

    await context.bot.send_message(
        chat_id=int(delivery_id),
        text=(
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

    # Cancelar job de seguimiento
    for job in context.job_queue.get_jobs_by_name(f"delivery_entrega_{numero_orden}"):
        job.schedule_removal()

    _actualizar_estado_entrega(numero_orden, "entregado")
    _cambiar_carga_delivery(delivery_id, -1)  # liberar carga

    try:
        await query.edit_message_text(
            text=query.message.text + "\n\n✅ Entrega confirmada. Gracias!"
        )
    except Exception:
        pass

    log_accion(delivery_id, "delivery_entrega_confirmada",
               {"numero_orden": numero_orden, "telegram_cliente": telegram_cliente})

    # Pedir al cliente que confirme recepción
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
    su pedido. Inicia el flujo de evaluación: producto → servicio → delivery.
    """
    try:
        await query.edit_message_text(
            text=query.message.text + "\n\n✅ Confirmado! Gracias!"
        )
    except Exception:
        pass

    log_accion(telegram_cliente, "cliente_confirmo_recepcion",
               {"numero_orden": numero_orden})

    # Iniciar evaluación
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

    log_accion(telegram_cliente, "cliente_recibio_inconforme",
               {"numero_orden": numero_orden})

    # Alertar al admin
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

    # Aviso al cliente y continuar con evaluación
    await context.bot.send_message(
        chat_id=int(telegram_cliente),
        text=(
            "Lamentamos que no hayas tenido la mejor experiencia. "
            "Tu opinión es muy importante para nosotros. "
            "Por favor cuéntanos cómo estuvo:"
        )
    )
    estados[telegram_cliente] = "evaluando"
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
    Genera alerta urgente al admin para que gestione el caso.
    No pide evaluación — el caso requiere resolución manual primero.
    """
    try:
        await query.edit_message_text(
            text=query.message.text + "\n\n❌ Registrado. El administrador te contactará."
        )
    except Exception:
        pass

    log_accion(telegram_cliente, "cliente_no_recibio_pedido",
               {"numero_orden": numero_orden})

    # Alerta urgente al admin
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

    # Mensaje al cliente
    await context.bot.send_message(
        chat_id=int(telegram_cliente),
        text=(
            "Entendemos tu situación y pedimos disculpas. "
            "El administrador revisará el caso y se comunicará contigo a la brevedad. "
            "Si necesitas ayuda urgente escribe: hablar con el administrador"
        )
    )
    estados[telegram_cliente] = "conversando"
