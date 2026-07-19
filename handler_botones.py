# handler_botones.py — Handler de callbacks de botones inline — RODAVI BAR
#
# IMPORTADO POR: main_bot.py

import re
import sys
import logging
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))

from telegram import Update, InlineKeyboardMarkup, InlineKeyboardButton
from telegram.ext import ContextTypes

from config import ADMIN_CHAT_ID, PAGO_ESPERA_INICIAL
# FIX: get_or_create_user y update_user_field al nivel del módulo para evitar
# UnboundLocalError cuando el bloque fact_ok no se ejecuta antes que despachado.
# Antes estaban importados SOLO dentro del bloque if query.data == "fact_ok",
# lo que hace que Python los trate como variables locales de toda la función,
# causando UnboundLocalError en cualquier otro bloque que los use.
from modules.module_users import get_or_create_user, update_user_field
from modules.module_payments import (registrar_pago, confirmar_pago,
                                      rechazar_pago)
from modules.module_orders import generar_numero_orden, actualizar_estado_pedido
from modules.module_cart import (get_carrito, get_total, get_resumen_carrito,
                                  limpiar_carrito)
from modules.module_security import (puede_confirmar_pago, puede_despachar,
                                      log_accion, msg_acceso_denegado)
from modules.module_admin import handle_admin_callback
from modules.module_reports import handle_reportes_callback
from modules.module_database import guardar_puntuacion_parcial
from modules.module_marketing import formatear_total_con_promo
from modules.module_delivery import (
    handle_callback_delivery_acepto, handle_callback_delivery_entregado,
    handle_callback_cliente_recibio, handle_callback_cliente_inconforme,
    handle_callback_cliente_no_recibio, notificar_delivery_pedido_listo
)

from flow_manager import (
    historiales, estados, pedidos_tmp,
    _restaurar_pedido_tmp, _guardar_sesion_bd,
    teclado_confirmar_pago, teclado_tipo_servicio, teclado_zonas_delivery,
    teclado_confirmar_facturacion,
    recordatorio_comprobante, enviar_orden_admin_despacho,
    solicitar_datos_domicilio, _procesar_tipo_servicio,
    enviar_pregunta_evaluacion,
    _resumen_facturacion, _tiene_facturacion_completa,
    MSG_PEDIR_DIR_ENTREGA, MSG_INICIO_FACTURACION,
)

logger = logging.getLogger(__name__)


async def _handle_zona_delivery(query, context,
                                telegram_id: str, zona: str) -> None:
    """
    Verifica si hay servicio de delivery en la zona y hora actual.

    Horarios de cobertura:
        tosagua                           → 14:00 – 22:00
        la_estancilla / bachillero / otros → 14:00 – 19:00

    Si hay servicio → continúa al flujo de pago (esperando_banco_transferencia).
    Si no hay servicio → informa al cliente con el horario correcto y ofrece
    las alternativas de "En el bar" o "Para llevar".
    """
    from datetime import datetime
    from modules.module_payments import get_opciones_pago_texto

    NOMBRES_ZONA = {
        "la_estancilla": "La Estancilla",
        "bachillero":    "Bachillero",
        "tosagua":       "Tosagua",
        "otros":         "tu sector",
    }
    nombre_zona = NOMBRES_ZONA.get(zona, zona)

    ahora   = datetime.now()
    minutos = ahora.hour * 60 + ahora.minute
    inicio  = 14 * 60   # 14:00 en todos los casos

    if zona == "tosagua":
        fin         = 22 * 60   # 22:00
        horario_txt = "2:00 PM – 10:00 PM"
    else:
        fin         = 19 * 60   # 19:00
        horario_txt = "2:00 PM – 7:00 PM"

    # Guardar zona elegida para posible uso posterior
    pedidos_tmp.setdefault(telegram_id, {})["zona_delivery"] = zona

    # Confirmar la selección en el mensaje de la pregunta
    try:
        label = nombre_zona if zona != "otros" else "Otros"
        await query.edit_message_text(
            text=(query.message.text or "").split("\n\n_")[0]
                 + f"\n\n📍 Zona elegida: *{label}*",
            parse_mode="Markdown"
        )
    except Exception:
        pass

    if inicio <= minutos < fin:
        # ── Dentro del horario → continuar al flujo de pago ─────────────
        estados[telegram_id] = "esperando_banco_transferencia"
        await context.bot.send_message(
            chat_id=int(telegram_id),
            text=get_opciones_pago_texto("domicilio")
        )
        log_accion(telegram_id, "zona_delivery_ok",
                   {"zona": zona, "hora": ahora.strftime("%H:%M")})
    else:
        # ── Fuera del horario → informar y ofrecer alternativas ──────────
        await context.bot.send_message(
            chat_id=int(telegram_id),
            text=(
                f"😔 Lo sentimos, nuestros repartidores no están disponibles "
                f"a esta hora en *{nombre_zona}*.\n\n"
                f"⏰ El horario de delivery para este sector es:\n"
                f"*{horario_txt}*\n\n"
                f"¡Te esperamos en ese horario! 😊\n\n"
                f"Si lo prefieres, puedes pasar a retirar tu pedido en el bar "
                f"o pedirlo para llevar."
            ),
            parse_mode="Markdown",
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("🍺 En el bar",
                                      callback_data="tipo_servicio|bar")],
                [InlineKeyboardButton("🥡 Para llevar",
                                      callback_data="tipo_servicio|llevar")],
            ])
        )
        estados[telegram_id] = "esperando_tipo_servicio"
        log_accion(telegram_id, "zona_delivery_fuera_horario",
                   {"zona": zona, "hora": ahora.strftime("%H:%M"),
                    "horario": horario_txt})

    _guardar_sesion_bd(telegram_id)


async def handle_botones(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    try:
        await query.answer()
    except Exception:
        pass  # Callback expirado al reiniciar el bot — se ignora de forma segura

    # ── Panel admin ───────────────────────────────────────────────────────
    if query.data.startswith("adm_"):
        await handle_admin_callback(update, context)
        return

    # ── Marketing (callbacks mkt_) — generados por module_marketing.py ───
    if query.data.startswith("mkt_"):
        await handle_admin_callback(update, context)
        return

    # ── Copiloto (callbacks cop_) — generados por module_copilot.py ──────
    if query.data.startswith("cop_"):
        await handle_admin_callback(update, context)
        return

    # ── Reportes ──────────────────────────────────────────────────────────
    if query.data.startswith("rpt_"):
        await handle_reportes_callback(update, context)
        return

    # ── Zona de delivery (verificación de cobertura y horario) ───────────
    if query.data.startswith("zona_delivery|"):
        zona        = query.data.split("|")[1]
        telegram_id = str(query.from_user.id)
        await _handle_zona_delivery(query, context, telegram_id, zona)
        return

    # ── FACTURACIÓN: confirmar o editar datos paso a paso ─────────────────
    if query.data == "fact_ok":
        import json as _json_fact
        telegram_id = str(query.from_user.id)
        fact_tmp = pedidos_tmp.get(telegram_id, {}).get("_fact_tmp", {})

        if not fact_tmp:
            await query.answer("No hay datos pendientes.", show_alert=True)
            return

        # Guardar los 5 campos en la BD
        # nombre → usuarios.nombre
        update_user_field(telegram_id, "nombre", fact_tmp.get("nombre", ""))
        # cedula → usuarios.cedula
        update_user_field(telegram_id, "cedula", fact_tmp.get("cedula", ""))
        # Los 5 datos completos → datos_facturacion JSON (para reportes/facturas)
        update_user_field(
            telegram_id, "datos_facturacion",
            _json_fact.dumps(fact_tmp, ensure_ascii=False)
        )

        pedidos_tmp[telegram_id].pop("_fact_tmp", None)

        try:
            await query.edit_message_text(
                text=(query.message.text or "") + "\n\n✅ ¡Datos confirmados y guardados!",
                parse_mode="Markdown"
            )
        except Exception:
            pass

        # Continuar al paso de dirección de entrega
        estados[telegram_id] = "domicilio_dir_entrega"
        await context.bot.send_message(
            chat_id=int(telegram_id),
            text=MSG_PEDIR_DIR_ENTREGA,
            parse_mode="Markdown"
        )
        _guardar_sesion_bd(telegram_id)
        return

    if query.data == "fact_editar":
        telegram_id = str(query.from_user.id)
        # Reiniciar desde el primer campo manteniendo los datos ya ingresados
        pedidos_tmp.setdefault(telegram_id, {})["_fact_tmp"] = {}
        estados[telegram_id] = "domicilio_fact_nombre"
        try:
            await query.edit_message_text(
                text="Vamos a corregir los datos 😊",
                parse_mode="Markdown"
            )
        except Exception:
            pass
        await context.bot.send_message(
            chat_id=int(telegram_id),
            text=MSG_INICIO_FACTURACION,
            parse_mode="Markdown"
        )
        _guardar_sesion_bd(telegram_id)
        return

    # ── Confirmar pedido (cliente presiona "✅ Confirmar pedido") ──────────
    if query.data.startswith("pedido_aceptado|"):
        partes          = query.data.split("|")
        numero_orden    = partes[1]
        telegram_id     = partes[2]
        estados[telegram_id] = "esperando_tipo_servicio"
        try:
            await query.edit_message_reply_markup(reply_markup=None)
            await query.edit_message_text(
                text=(query.message.text or "") + "\n\n✅ Pedido confirmado"
            )
        except Exception as e:
            logger.warning(f"[PEDIDO_ACEPTADO] Error editando mensaje: {e}")
        await context.bot.send_message(
            chat_id=int(telegram_id),
            text="Perfecto! ¿Cómo vas a disfrutar tu pedido? 😊",
            reply_markup=teclado_tipo_servicio()
        )
        log_accion(telegram_id, "pedido_confirmado_cliente",
                   {"numero_orden": numero_orden})
        return

    # ── Tipo de servicio (botón inline) ───────────────────────────────────
    if query.data.startswith("tipo_servicio|"):
        tipo_elegido   = query.data.split("|")[1]
        telegram_id    = str(query.from_user.id)
        logger.info(f"[CALLBACK tipo_servicio] {tipo_elegido} — cliente: {telegram_id}")
        textos = {"bar": "🍺 En el bar", "llevar": "🥡 Para llevar", "domicilio": "🛵 A domicilio"}
        try:
            await query.edit_message_reply_markup(reply_markup=None)
            await query.edit_message_text(
                text=(query.message.text or "") + f"\n\n✅ Elegiste: {textos.get(tipo_elegido, tipo_elegido)}"
            )
        except Exception as e:
            logger.warning(f"[TIPO] Error editando mensaje: {e}")
        await _procesar_tipo_servicio(context, telegram_id, tipo_elegido)
        return

    # ── Método de pago en el bar (botón inline) ───────────────────────────
    if query.data.startswith("metodo_pago_bar|"):
        telegram_id    = str(query.from_user.id)
        metodo_elegido = query.data.split("|")[1]
        logger.info(f"[CALLBACK metodo_pago_bar] {metodo_elegido} — cliente: {telegram_id}")

        textos_metodo = {
            "efectivo":      "💵 Efectivo",
            "transferencia": "🏦 Transferencia bancaria",
            "deuna":         "📱 De Una! (QR Pichincha)",
        }
        try:
            await query.edit_message_reply_markup(reply_markup=None)
            await query.edit_message_text(
                text=(query.message.text or "") + f"\n\n✅ Elegiste: {textos_metodo.get(metodo_elegido, metodo_elegido)}"
            )
        except Exception as e:
            logger.warning(f"[METODO_PAGO] Error editando mensaje: {e}")

        pedidos_tmp.setdefault(telegram_id, {})
        numero_orden = pedidos_tmp[telegram_id].get("numero") or generar_numero_orden()
        pedidos_tmp[telegram_id]["numero"] = numero_orden

        if metodo_elegido == "efectivo":
            pedidos_tmp[telegram_id]["metodo_pago"] = "efectivo"
            # ── FIX (2026-07-16): aplicar el descuento de promo también en
            # el mensaje de pago en efectivo enviado al admin — antes solo
            # transferencia/QR (handler_media.py) lo calculaba. Mismo bug
            # que en handler_texto.py, ver formatear_total_con_promo() en
            # module_marketing.py para el detalle completo.
            carrito_actual = get_carrito(telegram_id)
            total_bruto = get_total(telegram_id)
            bloque_total, total_real = formatear_total_con_promo(carrito_actual, total_bruto)
            pedidos_tmp[telegram_id]["total"] = total_real
            registrar_pago(numero_orden, "efectivo", total_real)
            resumen = get_resumen_carrito(telegram_id, numero_orden)
            resumen = re.sub(r'Total: \$[\d.,]+', bloque_total, resumen, count=1)
            await context.bot.send_message(
                chat_id=ADMIN_CHAT_ID,
                text=(f"💵 PAGO EN EFECTIVO\n━━━━━━━━━━━━━━━━━━━━━\n"
                      f"👤 Cliente ID: {telegram_id}\n\n{resumen}\n\n"
                      f"Confirma cuando el cliente haya pagado en caja."),
                reply_markup=teclado_confirmar_pago(numero_orden, telegram_id)
            )
            await context.bot.send_message(
                chat_id=int(telegram_id),
                text=("Por favor acércate a la barra y paga al administrador. 😊\n\n"
                      "En cuanto confirme tu pago, ¡empezamos a preparar tu pedido!")
            )
            estados[telegram_id] = "pago_verificando"
            context.job_queue.run_once(
                recordatorio_comprobante, when=PAGO_ESPERA_INICIAL,
                data={"telegram_id": telegram_id, "numero_orden": numero_orden, "intento": 1},
                name=f"recordatorio_{telegram_id}"
            )
            log_accion(telegram_id, "pedido_efectivo", {"numero_orden": numero_orden})

        elif metodo_elegido == "transferencia":
            pedidos_tmp[telegram_id]["metodo_pago"] = "transferencia"
            estados[telegram_id] = "esperando_banco_transferencia"
            await context.bot.send_message(
                chat_id=int(telegram_id),
                text=("Perfecto, pagas por transferencia bancaria. 😊\n\n"
                      "¿Desde qué banco vas a transferir?\n"
                      "(Aceptamos: Banco Pichincha, Banco Guayaquil, Produbanco)")
            )
        elif metodo_elegido == "deuna":
            pedidos_tmp[telegram_id]["metodo_pago"] = "deuna"
            estados[telegram_id] = "esperando_comprobante"
            await context.bot.send_message(
                chat_id=int(telegram_id),
                text=("Perfecto! Escanea el código QR del letrero en el mostrador "
                      "y envíame la foto del comprobante cuando hayas pagado. 📱")
            )
            await context.bot.send_message(
                chat_id=int(telegram_id),
                text="En cuanto confirme tu pago, ¡empezamos a preparar tu pedido! 😊"
            )
            context.job_queue.run_once(
                recordatorio_comprobante, when=PAGO_ESPERA_INICIAL,
                data={"telegram_id": telegram_id, "numero_orden": numero_orden, "intento": 1},
                name=f"recordatorio_{telegram_id}"
            )
            log_accion(telegram_id, "pedido_deuna", {"numero_orden": numero_orden})

        _guardar_sesion_bd(telegram_id)
        return

    # ── Parseo estándar de callbacks restantes ────────────────────────────
    partes           = query.data.split("|")
    accion           = partes[0]
    numero_orden     = partes[1]
    telegram_cliente = partes[2] if len(partes) > 2 else None
    quien_presiona   = str(query.from_user.id)

    if not telegram_cliente:
        for tid, p in pedidos_tmp.items():
            if p.get("numero") == numero_orden:
                telegram_cliente = tid
                break

    # ── DELIVERY: callbacks de repartidor y cliente ───────────────────────
    if accion == "delivery_acepto":
        delivery_id_acepto = str(query.from_user.id)
        await handle_callback_delivery_acepto(
            query, context, numero_orden, telegram_cliente, estados, pedidos_tmp)
        # FIX: persistir el estado del delivery en BD inmediatamente después
        # de que acepta. Si el bot se reinicia antes de que el delivery envíe
        # el precio, _restaurar_sesion_si_necesario() recuperará
        # "esperando_precio_delivery" y el flujo continuará correctamente.
        _guardar_sesion_bd(delivery_id_acepto)
        return
    if accion == "delivery_entregado":
        await handle_callback_delivery_entregado(
            query, context, numero_orden, telegram_cliente, estados, pedidos_tmp)
        return
    if accion == "cliente_recibio":
        await handle_callback_cliente_recibio(
            query, context, numero_orden, telegram_cliente,
            estados, pedidos_tmp, enviar_pregunta_evaluacion)
        return
    if accion == "cliente_inconforme":
        await handle_callback_cliente_inconforme(
            query, context, numero_orden, telegram_cliente,
            estados, pedidos_tmp, enviar_pregunta_evaluacion)
        return
    if accion == "cliente_no_recibio":
        await handle_callback_cliente_no_recibio(
            query, context, numero_orden, telegram_cliente, estados, pedidos_tmp)
        return

    # ── SECURITY: verificar permisos ──────────────────────────────────────
    if accion in ["pago_ok", "pago_error"]:
        if not puede_confirmar_pago(quien_presiona):
            await query.answer(msg_acceso_denegado(), show_alert=True)
            log_accion(quien_presiona, "acceso_denegado",
                       {"accion": accion, "numero_orden": numero_orden})
            return
    if accion == "despachado":
        if not puede_despachar(quien_presiona):
            await query.answer(msg_acceso_denegado(), show_alert=True)
            log_accion(quien_presiona, "acceso_denegado",
                       {"accion": "despachado", "numero_orden": numero_orden})
            return

    # ── Evaluaciones ──────────────────────────────────────────────────────
    if accion.startswith("eval_"):
        categoria        = accion.replace("eval_", "")
        puntuacion       = int(partes[1])
        numero_orden     = partes[2]
        telegram_cliente = partes[3]

        guardar_puntuacion_parcial(numero_orden, telegram_cliente, categoria, puntuacion)
        pedidos_tmp.setdefault(telegram_cliente, {})["numero"] = numero_orden

        estrellas = "⭐" * puntuacion
        try:
            await query.edit_message_text(
                text=query.message.text + f"\n\n{estrellas} Gracias!")
        except Exception:
            pass

        tipo = pedidos_tmp.get(telegram_cliente, {}).get("tipo", "bar")
        if categoria == "producto":
            await enviar_pregunta_evaluacion(context, telegram_cliente, numero_orden, "servicio")
        elif categoria == "servicio":
            if tipo == "domicilio":
                await enviar_pregunta_evaluacion(context, telegram_cliente, numero_orden, "delivery")
            else:
                estados[telegram_cliente] = "evaluando"
                await context.bot.send_message(
                    chat_id=int(telegram_cliente),
                    text="Tienes alguna sugerencia o comentario para nosotros? "
                         "(Escribe lo que quieras o di 'no' si no tienes)")
        elif categoria == "delivery":
            estados[telegram_cliente] = "evaluando"
            await context.bot.send_message(
                chat_id=int(telegram_cliente),
                text="Tienes alguna sugerencia o comentario para nosotros? "
                     "(Escribe lo que quieras o di 'no' si no tienes)")
        return

    # ── Confirmar pago ────────────────────────────────────────────────────
    if accion == "pago_ok":
        confirmar_pago(numero_orden, str(query.from_user.id))
        log_accion(quien_presiona, "pago_confirmado", {"numero_orden": numero_orden})
        try:
            await query.edit_message_caption(
                caption=(query.message.caption or "") + "\n\nPAGO CONFIRMADO")
        except Exception:
            try:
                await query.edit_message_text(
                    text=(query.message.text or "") + "\n\nPAGO CONFIRMADO")
            except Exception:
                pass
        if telegram_cliente:
            _restaurar_pedido_tmp(telegram_cliente, numero_orden)
            tipo = pedidos_tmp.get(telegram_cliente, {}).get("tipo", "bar")
            if tipo == "domicilio":
                await context.bot.send_message(
                    chat_id=int(telegram_cliente),
                    text="Pago confirmado! Ahora necesito coordinar tu entrega.")
                await solicitar_datos_domicilio(context, telegram_cliente)
            else:
                estados[telegram_cliente] = "pedido_completo"
                await context.bot.send_message(
                    chat_id=int(telegram_cliente),
                    text="Pago confirmado! Estamos preparando tu pedido. Te avisamos cuando este listo.")
                await enviar_orden_admin_despacho(context, telegram_cliente, numero_orden, tipo)
            _guardar_sesion_bd(telegram_cliente)
        else:
            logger.error(f"[PAGO_OK] telegram_cliente es None para orden {numero_orden}")

    elif accion == "pago_error":
        rechazar_pago(numero_orden)
        log_accion(quien_presiona, "pago_error", {"numero_orden": numero_orden})
        try:
            await query.edit_message_caption(
                caption=(query.message.caption or "") + "\n\nERROR EN PAGO")
        except Exception:
            try:
                await query.edit_message_text(
                    text=(query.message.text or "") + "\n\nERROR EN PAGO")
            except Exception:
                pass
        if telegram_cliente:
            estados[telegram_cliente] = "esperando_comprobante"
            await context.bot.send_message(
                chat_id=int(telegram_cliente),
                text="Hubo un problema con tu pago. Por favor verifica con el administrador. "
                     "Si necesitas ayuda escribe: hablar con el administrador"
            )
            _guardar_sesion_bd(telegram_cliente)

    elif accion == "despachado":
        log_accion(quien_presiona, "pedido_despachado", {"numero_orden": numero_orden})
        try:
            await query.edit_message_text(
                text=(query.message.text or "") + "\n\nDESPACHADO")
        except Exception:
            pass
        for job in context.job_queue.get_jobs_by_name(f"despacho_{numero_orden}"):
            job.schedule_removal()

        if telegram_cliente:
            _restaurar_pedido_tmp(telegram_cliente, numero_orden)
            pedidos_tmp.get(telegram_cliente, {})["estado"] = "despachado"
            tipo         = pedidos_tmp.get(telegram_cliente, {}).get("tipo", "bar")
            cliente_data = get_or_create_user(telegram_cliente, "")
            nombre       = cliente_data.get("nombre", "")

            # ── Persistir estado en BD ────────────────────────────────────────
            # Bar/llevar: el cliente retira en el local = entregado de inmediato.
            # Domicilio: pasa a 'despachado'; cambia a 'entregado' cuando el
            # cliente confirma recepción en handle_callback_cliente_recibio().
            if tipo == "domicilio":
                actualizar_estado_pedido(numero_orden, "despachado")
                await notificar_delivery_pedido_listo(context, numero_orden, telegram_cliente)
            else:
                actualizar_estado_pedido(numero_orden, "entregado")
                limpiar_carrito(telegram_cliente)
                msg_final = "Tu pedido esta listo! Pasa a la barra a retirarlo."
                if nombre:
                    msg_final += f" Gracias {nombre}, fue un placer atenderte!"
                msg_final += " Cuando quieras hacer otro pedido escribe /start."
                await context.bot.send_message(
                    chat_id=int(telegram_cliente), text=msg_final)
                await enviar_pregunta_evaluacion(
                    context, telegram_cliente, numero_orden, "producto")
            _guardar_sesion_bd(telegram_cliente)
        else:
            logger.error(f"[DESPACHADO] sin telegram_cliente para orden {numero_orden}")
