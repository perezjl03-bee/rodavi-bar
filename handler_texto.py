# handler_texto.py — Handler de mensajes de texto — RODAVI BAR
#
# IMPORTADO POR: main_bot.py

import re
import sys
import logging
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))

from telegram import Update
from telegram.ext import ContextTypes

from config import ADMIN_CHAT_ID, PAGO_ESPERA_INICIAL
from modules.module_users import get_or_create_user, log_mensaje, update_user_field
from modules.module_ai_waiter import chat_with_ai
from modules.module_payments import (registrar_pago, get_instrucciones_pago,
                                      get_opciones_pago_texto)
from modules.module_orders import generar_numero_orden
from modules.module_cart import (get_carrito, get_total, get_resumen_carrito,
                                  carrito_vacio, actualizar_sabor, SABORES,
                                  agregar_item,
                                  parsear_confirmaciones_ia, sincronizar_carrito_desde_ia,
                                  parsear_resumen_y_construir_carrito,
                                  get_contexto_para_ia)
from modules.module_security import (check_rate_limit, log_accion,
                                      msg_spam_bloqueado)
from modules.module_admin import handle_admin_mensaje
from modules.module_database import agregar_resena, get_evaluacion
from modules.module_delivery import handle_precio_delivery, asignar_delivery
from modules.module_marketing import (
    get_sugerencia_directa,
    cancelar_recuperacion_carrito,
    iniciar_recuperacion_carrito,
    registrar_pedido_completado,
    get_mensaje_promo_dia,
    promo_ya_mostrada,
    marcar_promo_mostrada,
    get_contexto_promo_para_ia,
    get_promo_y_descuento_para_carrito,
    get_promo_nxm_info,
)

from flow_manager import (
    historiales, estados, pedidos_tmp,
    FRASES_ADMIN, FRASES_SALUDO, FRASES_CONFIRMACION, FRASES_DESPEDIDA,
    FRASES_CIERRE_PEDIDO,
    PALABRAS_DESPEDIDA_IA,
    MSG_PEDIR_UBICACION,
    nueva_sesion, _guardar_sesion_bd, _restaurar_sesion_si_necesario,
    detectar_imagen, _send_safe,
    teclado_confirmar_pago, teclado_acepto_pedido, teclado_tipo_servicio,
    teclado_metodo_pago_bar,
    recordatorio_comprobante, enviar_orden_admin_despacho,
    solicitar_datos_domicilio, _procesar_tipo_servicio,
)

logger = logging.getLogger(__name__)

_ESTADOS_SIN_CARRITO = {
    "esperando_comprobante", "pago_verificando",
    "esperando_ubicacion", "evaluando",
    "esperando_confirmacion_pedido"
}

_ESTADOS_SIN_SYNC = {
    "esperando_tipo_servicio", "esperando_metodo_pago_bar",
    "esperando_banco_transferencia", "esperando_comprobante",
    "pago_verificando", "esperando_datos_domicilio",
    "esperando_ubicacion", "evaluando", "pedido_completo",
    "esperando_confirmacion_pedido"
}

_ESTADOS_SIN_PROMO = {
    "esperando_comprobante", "pago_verificando",
    "esperando_ubicacion", "evaluando",
    "pedido_completo", "despedida",
}

_FRASES_CAMBIO_PAGO = [
    "transferencia", "pagar con transferencia", "pago con transferencia",
    "de una", "deuna", "qr", "pagar con qr",
    "cambiar forma de pago", "cambiar metodo de pago", "cambiar pago",
    "otra forma de pago", "otro metodo", "cambiar", "pagar diferente",
    "pagar con otra", "quiero cambiar", "puedo pagar con",
    "pago por transferencia", "pago por banco",
]


# ─────────────────────────────────────────────
# HELPERS DE CALIDAD DE RESPUESTA IA
# ─────────────────────────────────────────────

def _limpiar_despedida_prematura(estado: str, respuesta: str) -> str:
    """
    Trunca frases de despedida que la IA incluye incorrectamente en estados
    donde el flujo de pedido aún no ha terminado (Bug #2 — corregido v2.1).

    En cualquier estado que no sea 'despedida', si detecta una frase de
    PALABRAS_DESPEDIDA_IA, corta el texto justo antes de ella.
    Solo trunca si queda contenido útil antes del corte (idx > 0).
    """
    if estado == "despedida":
        return respuesta

    respuesta_lower = respuesta.lower()
    corte_idx = len(respuesta)

    for frase in PALABRAS_DESPEDIDA_IA:
        idx = respuesta_lower.find(frase)
        if 0 < idx < corte_idx:
            corte_idx = idx

    if corte_idx < len(respuesta):
        truncada = respuesta[:corte_idx].strip()
        if truncada:
            logger.warning(
                f"[SAFETY-DESPEDIDA] Truncada en estado '{estado}'. "
                f"Eliminado: '{respuesta[corte_idx:corte_idx+70].strip()}'"
            )
            return truncada

    return respuesta


def _auto_agregar_items_nxm(telegram_id: str, respuesta: str) -> str:
    """
    Para promos NxM (ej: Vie/Sáb — 3 Micheladas Especiales + 1 gratis):

    Si el carrito tiene EXACTAMENTE cant_paga ítems de la categoría promo
    (sin el ítem gratis todavía), esta función:
      1. Auto-agrega cant_gratis ítems al carrito (copia del ítem más barato
         de la categoría ya pedida).
      2. Inserta la línea del ítem gratis en el texto del resumen, antes del
         separador "---" que precede a los totales.

    Después de esta función, _forzar_formato_promo_en_resumen encuentra
    cant_paga + cant_gratis ítems en el carrito y aplica el descuento
    correctamente.

    NO actúa si el carrito ya tiene cant_paga + cant_gratis o más ítems
    (significa que la IA ya los incluyó por su cuenta).
    """
    try:
        promo_nxm = get_promo_nxm_info()
        if not promo_nxm:
            return respuesta

        import json as _json_nxm
        cond        = _json_nxm.loads(promo_nxm.get("condicion") or "{}")
        cat_obj     = cond.get("categoria", "")
        cant_paga   = int(cond.get("cantidad_paga",   3))
        cant_gratis = int(cond.get("cantidad_gratis", 1))

        carrito   = get_carrito(telegram_id)
        items_cat = [i for i in carrito if i.get("categoria") == cat_obj]
        total_cat = sum(i.get("cantidad", 1) for i in items_cat)

        # Solo actuar cuando el carrito tiene EXACTAMENTE cant_paga ítems
        # (cliente cumplió la condición, pero el ítem gratis no fue agregado aún)
        if total_cat != cant_paga:
            return respuesta

        # Usar el ítem más barato de la categoría como modelo del ítem gratis
        item_ref   = min(items_cat, key=lambda x: x["precio"])
        nombre_ref = item_ref["nombre"]
        precio_ref = item_ref["precio"]
        sabor_ref  = item_ref.get("sabor")
        cat_ref    = item_ref["categoria"]

        # ── 1. Agregar al carrito ──────────────────────────────────────
        agregar_item(telegram_id, nombre_ref, precio_ref, cant_gratis,
                     cat_ref, sabor_ref)
        logger.info(
            f"[NXM-AUTO] {telegram_id}: Auto-agregado {cant_gratis}x "
            f"'{nombre_ref}' (promo {cant_paga}+{cant_gratis})"
        )

        # ── 2. Insertar línea en el texto del resumen ──────────────────
        linea_gratis = f"• {cant_gratis}x {nombre_ref}"
        if sabor_ref:
            linea_gratis += f" ({sabor_ref})"
        linea_gratis += f" — ${precio_ref * cant_gratis:.2f}"

        # Insertar antes del último "---" (separador ítems / totales)
        pos = respuesta.rfind("---")
        if pos > 0:
            respuesta = (
                respuesta[:pos].rstrip() + "\n" + linea_gratis + "\n"
                + respuesta[pos:]
            )
        else:
            # Fallback: insertar antes de la línea de Total
            respuesta = respuesta.replace("💰", linea_gratis + "\n💰", 1)

    except Exception as e:
        logger.warning(f"[NXM-AUTO] Error al auto-agregar ítem gratis: {e}")

    return respuesta


def _forzar_formato_promo_en_resumen(telegram_id: str, respuesta: str) -> str:
    """
    Garantiza el formato correcto de 3 líneas para el descuento de promo
    en el RESUMEN FINAL (v2.4 — con auto-completado NxM).

    NUEVO v2.4:
        Antes de calcular el descuento, llama a _auto_agregar_items_nxm().
        Si el carrito tiene exactamente cant_paga ítems de la categoría NxM
        (sin el ítem gratis), lo agrega automáticamente al carrito y al texto.
        Esto garantiza que la promo NxM se active aunque la IA haya generado
        el resumen sin el ítem gratis (caso "nada más" con 3 micheladas).

    FORMATO OBLIGATORIO cuando hay promo activa:
        💰 Total del Pedido: $16.50 | ⏱ Tiempo: ~15 min
        💸 Descuento Promo del día: -$3.50
        ✅ Total con descuento: $13.00

    CAMBIO CRÍTICO v2.3 (mantenido):
        SIEMPRE recalcula desde get_total() — nunca confía en lo que la IA calculó.

    TAMBIÉN corrige el bug NxM:
        Elimina líneas "• 1x Producto — $0.00 (gratis por promo)" que la IA
        a veces genera. El ítem gratis se refleja solo en la línea de descuento.

    Si NO hay descuento activo: limpia líneas de promo espurias y devuelve.
    """
    # ── NUEVO v2.4: auto-completar ítems gratis NxM antes de calcular ──
    respuesta = _auto_agregar_items_nxm(telegram_id, respuesta)

    carrito_actual = get_carrito(telegram_id)
    try:
        _, descuento_promo, _ = get_promo_y_descuento_para_carrito(carrito_actual)
    except Exception as e:
        logger.warning(f"[PROMO-FORMAT] Error calculando descuento: {e}")
        descuento_promo = 0.0

    # ── Sin descuento: limpiar residuos de promo que la IA haya añadido ──
    if descuento_promo <= 0:
        respuesta = re.sub(r'\n?💡[^\n]*', '', respuesta)
        respuesta = re.sub(r'\n?💸[^\n]*', '', respuesta)
        respuesta = re.sub(r'\n?✅\s*Total con descuento[^\n]*', '', respuesta)
        return respuesta.strip()

    # ── CON DESCUENTO: recalcular SIEMPRE desde el carrito real ──────────
    # NUNCA confiar en lo que la IA calculó (puede ser $0, doble descuento, etc.)

    # Paso 1: limpiar TODAS las líneas de promo existentes (correctas o no)
    respuesta = re.sub(r'\n?💸[^\n]*', '', respuesta)
    respuesta = re.sub(r'\n?✅\s*Total con descuento[^\n]*', '', respuesta)
    respuesta = re.sub(r'\n?💡[^\n]*', '', respuesta)

    # Paso 2: eliminar líneas de ítem con $0.00 (bug NxM — IA lista ítem gratis a $0)
    # Ejemplo: "• 1x Michelada Rusa — $0.00 (gratis por promo)"
    # El carrito ya tiene ese ítem al precio de catálogo, el descuento se muestra en totales.
    respuesta = re.sub(r'\n[•\-\*]\s*\d+[xX][^\n]*\$0\.00[^\n]*', '', respuesta)

    # Paso 3: total real desde el carrito (fuente de verdad, no el texto de la IA)
    total_real = get_total(telegram_id)
    total_con_descuento = max(round(total_real - descuento_promo, 2), 0.0)

    # Paso 4: localizar línea 💰 y reemplazarla con las 3 líneas correctas
    patron = re.compile(r'(💰[^\n$]*\$)([\d.]+)([^\n]*)', re.IGNORECASE)
    m = patron.search(respuesta)

    if m:
        resto_linea = m.group(3)    # " | ⏱ Tiempo: ~15 min"
        nuevas_lineas = (
            f"💰 Total del Pedido: ${total_real:.2f}{resto_linea}\n"
            f"💸 Descuento Promo del día: -${descuento_promo:.2f}\n"
            f"✅ Total con descuento: ${total_con_descuento:.2f}"
        )
        respuesta = patron.sub(nuevas_lineas, respuesta, count=1)
        logger.info(
            f"[PROMO-FORMAT] {telegram_id}: "
            f"${total_real:.2f} - ${descuento_promo:.2f} = ${total_con_descuento:.2f}"
        )
    else:
        # Fallback: no hay línea 💰 en el texto → agregar antes de "¿Todo correcto?"
        lineas = (
            f"\n💰 Total del Pedido: ${total_real:.2f}\n"
            f"💸 Descuento Promo del día: -${descuento_promo:.2f}\n"
            f"✅ Total con descuento: ${total_con_descuento:.2f}"
        )
        if "¿Todo correcto?" in respuesta:
            respuesta = respuesta.replace("¿Todo correcto?",
                                          f"{lineas}\n¿Todo correcto?", 1)
        else:
            respuesta = respuesta.rstrip() + lineas
        logger.warning(
            f"[PROMO-FORMAT] Línea 💰 no hallada para {telegram_id}. "
            f"Añadidas líneas de descuento al final."
        )

    return respuesta


# ─────────────────────────────────────────────
# HANDLER PRINCIPAL
# ─────────────────────────────────────────────

async def handle_texto(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user        = update.effective_user
    telegram_id = str(user.id)
    texto       = update.message.text or ""
    log_mensaje(telegram_id, texto, es_bot=False)

    permitido, segundos = check_rate_limit(telegram_id)
    if not permitido:
        await update.message.reply_text(msg_spam_bloqueado(segundos))
        return

    if await handle_admin_mensaje(update, context):
        return

    _restaurar_sesion_si_necesario(telegram_id)

    if telegram_id not in historiales:
        nueva_sesion(telegram_id)

    estado_actual = estados.get(telegram_id, "conversando")
    texto_norm    = texto.lower().strip()
    cancelar_recuperacion_carrito(telegram_id, context)

    manejado = await handle_precio_delivery(
        update, context, estados, pedidos_tmp,
        enviar_orden_admin_despacho
    )
    if manejado:
        return

    if estado_actual == "despedida":
        logger.debug(f"[FLUJO] Ignorado en despedida: '{texto[:30]}'")
        return

    if any(texto_norm == s or texto_norm.startswith(s + " ") for s in FRASES_SALUDO):
        nueva_sesion(telegram_id)
        estado_actual = "conversando"
        cliente = get_or_create_user(telegram_id, user.first_name)
        nombre  = cliente.get("nombre", "")
        msg     = (f"Hola {nombre}! Que gusto verte de nuevo. En que te puedo ayudar?"
                   if nombre else
                   "Hola! Bienvenido a RODAVI BAR! Como te llamas para atenderte mejor?")
        await update.message.reply_text(msg)
        log_mensaje(telegram_id, msg, es_bot=True)
        return

    if any(f in texto_norm for f in FRASES_ADMIN):
        await update.message.reply_text(
            "Con gusto! El administrador se comunicara contigo en breve.")
        await context.bot.send_message(
            chat_id=ADMIN_CHAT_ID,
            text=f"SOLICITUD DE CONTACTO\nCliente ID: {telegram_id} solicita hablar con el administrador."
        )
        log_mensaje(telegram_id,
                    "Ya notifique al administrador. El se comunicara contigo en breve.",
                    es_bot=True)
        return

    if estado_actual == "pedido_completo":
        nueva_sesion(telegram_id)
        estado_actual = "conversando"

    if estado_actual not in _ESTADOS_SIN_CARRITO:
        for sabor in SABORES:
            variantes = [sabor, sabor.capitalize(), sabor.upper(),
                         "de " + sabor, "de " + sabor.capitalize()]
            if texto_norm in variantes:
                actualizar_sabor(telegram_id, sabor)
                break
        if any(p in texto_norm for p in ["a domicilio", "domicilio"]):
            pedidos_tmp.setdefault(telegram_id, {})["tipo"] = "domicilio"
        elif any(p in texto_norm for p in ["para llevar", "llevar"]):
            pedidos_tmp.setdefault(telegram_id, {})["tipo"] = "llevar"
        elif any(p in texto_norm for p in ["en el bar", "aqui en el bar"]):
            pedidos_tmp.setdefault(telegram_id, {})["tipo"] = "bar"

    # ── Estado: evaluando ─────────────────────────────────────────────────
    if estado_actual == "evaluando":
        resena       = texto if not any(f in texto_norm for f in FRASES_DESPEDIDA) else ""
        numero_orden = pedidos_tmp.get(telegram_id, {}).get("numero", "")
        if resena and numero_orden:
            agregar_resena(numero_orden, resena)
        cliente = get_or_create_user(telegram_id)
        nombre  = cliente.get("nombre", "")
        msg = (f"Gracias por tu comentario, {nombre}! Nos ayuda mucho a mejorar. "
               if nombre and resena else
               (f"Gracias por tu comentario! Nos ayuda mucho a mejorar. "
                if resena else
                f"Fue un placer atenderte{(', ' + nombre) if nombre else ''}! "))
        msg += (
            "Cuando quieras hacer otro pedido escribe /start. Hasta pronto! 🍺\n\n"
            "📱 Compártenos:\n"
            "Instagram @rodavi_bar\n"
            "Facebook RODAVI BAR Tosagua\n"
            "TikTok @rodavibar ⭐"
        )
        estados[telegram_id] = "despedida"
        numero_orden_pts = pedidos_tmp.get(telegram_id, {}).get("numero", "")
        total_pts        = pedidos_tmp.get(telegram_id, {}).get("total", 0)
        if numero_orden_pts and total_pts > 0:
            await registrar_pedido_completado(
                context, telegram_id, numero_orden_pts, total_pts
            )
        await update.message.reply_text(msg)
        if pedidos_tmp.get(telegram_id, {}).get("inconforme") and numero_orden:
            eval_data = get_evaluacion(numero_orden)
            if eval_data:
                estrellas  = lambda n: ("⭐" * n) if n else "Sin calificar"
                resena_txt = eval_data.get("resena") or "Sin comentario"
                await context.bot.send_message(
                    chat_id=ADMIN_CHAT_ID,
                    text=(f"⚠️ EVALUACIÓN — CLIENTE INCONFORME\n"
                          f"━━━━━━━━━━━━━━━━━━━━━\n"
                          f"🔖 Orden: {numero_orden}\n"
                          f"👤 Cliente: {nombre or telegram_id}\n\n"
                          f"⭐ Producto:  {estrellas(eval_data.get('puntuacion_producto'))}\n"
                          f"⭐ Atención:  {estrellas(eval_data.get('puntuacion_servicio'))}\n"
                          f"⭐ Delivery:  {estrellas(eval_data.get('puntuacion_delivery'))}\n\n"
                          f"💬 Comentario: {resena_txt}")
                )
            pedidos_tmp[telegram_id].pop("inconforme", None)
        _guardar_sesion_bd(telegram_id)
        return

    # ── Cambio de método de pago ──────────────────────────────────────────
    if estado_actual == "pago_verificando":
        tipo_pedido    = pedidos_tmp.get(telegram_id, {}).get("tipo", "bar")
        quiere_cambiar = any(f in texto_norm for f in _FRASES_CAMBIO_PAGO)
        if quiere_cambiar and tipo_pedido == "bar":
            for job in context.job_queue.get_jobs_by_name(f"recordatorio_{telegram_id}"):
                job.schedule_removal()
            numero_orden_cambio = pedidos_tmp.get(telegram_id, {}).get("numero", "S/N")
            metodo_anterior     = pedidos_tmp.get(telegram_id, {}).get("metodo_pago", "")
            await context.bot.send_message(
                chat_id=ADMIN_CHAT_ID,
                text=(f"ℹ️ CAMBIO DE MÉTODO DE PAGO\n"
                      f"Orden: {numero_orden_cambio}\n"
                      f"Cliente ID: {telegram_id}\n"
                      f"El cliente solicitó cambiar el método '{metodo_anterior}'. "
                      f"NO confirmar el pago anterior.")
            )
            pedidos_tmp[telegram_id]["metodo_pago"] = None
            estados[telegram_id] = "esperando_metodo_pago_bar"
            await update.message.reply_text(
                "¡Sin problema! Elige cómo prefieres pagar 😊",
                reply_markup=teclado_metodo_pago_bar()
            )
            log_accion(telegram_id, "cambio_metodo_pago",
                       {"anterior": metodo_anterior, "orden": numero_orden_cambio})
            return

    # ── Confirmación directa de dirección guardada ────────────────────────
    if estado_actual == "esperando_datos_domicilio":
        cliente_pre  = get_or_create_user(telegram_id)
        dir_pre      = cliente_pre.get("direccion", "")
        confirma_pre = dir_pre and any(
            texto_norm == f or texto_norm.startswith(f) for f in FRASES_CONFIRMACION
        )
        if confirma_pre:
            lat_pre = cliente_pre.get("ubicacion_lat")
            lon_pre = cliente_pre.get("ubicacion_lon")
            num_pre = pedidos_tmp.get(telegram_id, {}).get("numero", "S/N")
            res_pre = get_resumen_carrito(telegram_id, num_pre)
            estados[telegram_id] = "pedido_completo"
            if lat_pre and lon_pre:
                await asignar_delivery(
                    context=context, telegram_cliente=telegram_id,
                    numero_orden=num_pre, direccion=dir_pre,
                    lat=float(lat_pre), lon=float(lon_pre),
                    resumen_pedido=res_pre, estados=estados, pedidos_tmp=pedidos_tmp
                )
            else:
                await update.message.reply_text(MSG_PEDIR_UBICACION)
                estados[telegram_id] = "esperando_ubicacion"
            return

    # ── Intercept: tipo_servicio + frase de cierre ────────────────────────
    if estado_actual == "esperando_tipo_servicio":
        texto_norm_clean = texto_norm.strip(",.!? ")
        if any(
            texto_norm_clean == f or texto_norm_clean.startswith(f + " ")
            for f in FRASES_CIERRE_PEDIDO
        ):
            msg_tipo = "¡Perfecto! ¿Cómo vas a disfrutar tu pedido? 😊"
            await update.message.reply_text(msg_tipo, reply_markup=teclado_tipo_servicio())
            log_mensaje(telegram_id, msg_tipo, es_bot=True)
            return

    # ─────────────────────────────────────────────────────────────────────
    # LLAMADA A LA IA
    # ─────────────────────────────────────────────────────────────────────
    numero_orden_actual = pedidos_tmp.get(telegram_id, {}).get("numero", "")
    contexto_carrito    = get_contexto_para_ia(telegram_id, numero_orden_actual)

    ctx_promo = get_contexto_promo_para_ia()
    if ctx_promo and estado_actual not in _ESTADOS_SIN_PROMO:
        contexto_carrito += f"\n\n{ctx_promo}"

    cliente   = get_or_create_user(telegram_id, user.first_name)
    respuesta = chat_with_ai(
        texto,
        historiales[telegram_id],
        dict(cliente),
        contexto_carrito,
        estado=estado_actual
    )

    # Truncar despedidas prematuras antes de procesar
    respuesta = _limpiar_despedida_prematura(estado_actual, respuesta)

    historiales[telegram_id].append({"role": "user",      "content": texto})
    historiales[telegram_id].append({"role": "assistant", "content": respuesta})
    log_mensaje(telegram_id, respuesta, es_bot=True)

    # ── RESUMEN FINAL ─────────────────────────────────────────────────────
    if "RESUMEN DE TU PEDIDO" in respuesta.upper():
        numero_orden_resumen = (pedidos_tmp.get(telegram_id, {}).get("numero")
                                or generar_numero_orden())
        pedidos_tmp.setdefault(telegram_id, {})["numero"] = numero_orden_resumen
        parsear_resumen_y_construir_carrito(telegram_id, respuesta)

        # Aplicar formato correcto de 3 líneas con descuento calculado
        respuesta = _forzar_formato_promo_en_resumen(telegram_id, respuesta)

        estados[telegram_id] = "esperando_confirmacion_pedido"
        await _send_safe(update.message.reply_text(
            respuesta,
            reply_markup=teclado_acepto_pedido(numero_orden_resumen, telegram_id)
        ))
        _guardar_sesion_bd(telegram_id)
        return

    # ── SAFETY NET: IA generó despedida sin resumen ───────────────────────
    _ESTADOS_CONVERSACIONALES = {
        "conversando", "esperando_tipo_servicio", "esperando_confirmacion_pedido"
    }
    _es_despedida_sin_resumen = (
        estado_actual in _ESTADOS_CONVERSACIONALES
        and "RESUMEN DE TU PEDIDO" not in respuesta.upper()
        and any(f in respuesta.lower() for f in PALABRAS_DESPEDIDA_IA)
    )
    if _es_despedida_sin_resumen:
        numero_orden_sn = (pedidos_tmp.get(telegram_id, {}).get("numero")
                           or generar_numero_orden())
        pedidos_tmp.setdefault(telegram_id, {})["numero"] = numero_orden_sn
        if not carrito_vacio(telegram_id):
            logger.warning(f"[SAFETY NET] Despedida sin resumen — forzando. {telegram_id}")
            resumen_forzado = get_resumen_carrito(telegram_id, numero_orden_sn)
            resumen_forzado = _forzar_formato_promo_en_resumen(telegram_id, resumen_forzado)
            estados[telegram_id] = "esperando_confirmacion_pedido"
            await update.message.reply_text(
                "Aquí está el resumen de tu pedido 😊\n\n" + resumen_forzado,
                reply_markup=teclado_acepto_pedido(numero_orden_sn, telegram_id)
            )
            _guardar_sesion_bd(telegram_id)
            return
        else:
            logger.warning(f"[SAFETY NET] Carrito vacío — re-generando resumen. {telegram_id}")
            contexto_fresco   = get_contexto_para_ia(telegram_id, numero_orden_sn)
            respuesta_resumen = chat_with_ai(
                "El cliente terminó de pedir. Genera el RESUMEN DE TU PEDIDO "
                "completo en el formato exacto del PASO 5 con todos los ítems "
                "que confirmaste en esta conversación.",
                historiales[telegram_id],
                dict(cliente),
                contexto_fresco,
                estado="esperando_confirmacion_pedido"
            )
            if "RESUMEN DE TU PEDIDO" in respuesta_resumen.upper():
                parsear_resumen_y_construir_carrito(telegram_id, respuesta_resumen)
                respuesta_resumen = _forzar_formato_promo_en_resumen(
                    telegram_id, respuesta_resumen)
                estados[telegram_id] = "esperando_confirmacion_pedido"
                await _send_safe(update.message.reply_text(
                    respuesta_resumen,
                    reply_markup=teclado_acepto_pedido(numero_orden_sn, telegram_id)
                ))
                _guardar_sesion_bd(telegram_id)
                return
            await update.message.reply_text(
                "Disculpa, tuve un problema al procesar tu pedido. "
                "¿Puedes contarme de nuevo qué deseas pedir? 😊"
            )
            nueva_sesion(telegram_id)
            return

    # ── Sincronizar carrito ───────────────────────────────────────────────
    _hay_confirmacion = False   # True si la IA confirmó ítems en este turno
    if estado_actual not in _ESTADOS_SIN_SYNC:
        _confirmaciones = parsear_confirmaciones_ia(respuesta)
        if _confirmaciones:
            _hay_confirmacion = True
            sincronizar_carrito_desde_ia(telegram_id, _confirmaciones)
            if not carrito_vacio(telegram_id):
                iniciar_recuperacion_carrito(telegram_id, context)
                try:
                    sugerencia = get_sugerencia_directa(telegram_id)
                except Exception as _ups_err:
                    logger.warning(f"[UPSELL] Error: {_ups_err}")
                    sugerencia = ""
            else:
                sugerencia = ""
        else:
            sugerencia = ""
    else:
        sugerencia = ""

    await update.message.reply_text(respuesta)

    if sugerencia:
        await update.message.reply_text(sugerencia, parse_mode="Markdown")
        historiales[telegram_id].append({"role": "assistant", "content": sugerencia})
        log_mensaje(telegram_id, sugerencia, es_bot=True)

    # ── Promo del día ─────────────────────────────────────────────────────
    # Se muestra UNA SOLA VEZ por sesión, en el primer evento que aplique:
    #   a) Después de que la IA muestra el menú (respuesta contiene precios/categorías)
    #   b) Después de la primera confirmación de ítem (cliente está pidiendo)
    # Antes solo se disparaba en (a), por eso el cliente tenía que preguntar "¿Hay promo?".
    _es_menu = any(p in respuesta for p in ["$", "GRANIZADOS", "MICHELADAS", "JUGOS",
                                             "BATIDOS", "EMPANADAS", "TOSTADAS", "BEBIDAS"])
    if (not promo_ya_mostrada(telegram_id)
            and estado_actual not in _ESTADOS_SIN_PROMO
            and not sugerencia          # el upsell ya incluyó la promo si corresponde
            and (_es_menu or _hay_confirmacion)):
        try:
            promo_para_mostrar = get_mensaje_promo_dia()
        except Exception:
            promo_para_mostrar = ""
        if promo_para_mostrar:
            msg_promo = f"🎉 *Promo de hoy:* {promo_para_mostrar}"
            await update.message.reply_text(msg_promo, parse_mode="Markdown")
            historiales[telegram_id].append({"role": "assistant", "content": msg_promo})
            log_mensaje(telegram_id, msg_promo, es_bot=True)
            marcar_promo_mostrada(telegram_id)

    # Imagen de producto
    ruta_imagen = detectar_imagen(texto)
    if ruta_imagen:
        try:
            with open(ruta_imagen, "rb") as img:
                await update.message.reply_photo(photo=img)
            logger.info(f"[IMAGEN] Enviada: {ruta_imagen}")
        except Exception as e:
            logger.error(f"[IMAGEN] Error al enviar: {e}")

    # ═════════════════════════════════════════════════════════════════════
    # POST-IA
    # ═════════════════════════════════════════════════════════════════════

    if estado_actual == "esperando_tipo_servicio":
        tipo_elegido = None
        if any(p in texto_norm for p in ["en el bar", "aqui", "ahi", "aca", "🍺"]) or texto_norm == "1":
            tipo_elegido = "bar"
        elif any(p in texto_norm for p in ["para llevar", "llevar", "🥡"]) or texto_norm == "2":
            tipo_elegido = "llevar"
        elif any(p in texto_norm for p in ["a domicilio", "domicilio", "🛵"]) or texto_norm == "3":
            tipo_elegido = "domicilio"
        if tipo_elegido:
            await _procesar_tipo_servicio(context, telegram_id, tipo_elegido)
        else:
            if not carrito_vacio(telegram_id):
                resumen = get_resumen_carrito(telegram_id, numero_orden_actual)
                await update.message.reply_text(
                    resumen + "\n\n¿Cómo vas a disfrutar tu pedido?",
                    reply_markup=teclado_tipo_servicio()
                )
        return

    if estado_actual == "esperando_metodo_pago_bar":
        numero_orden = pedidos_tmp[telegram_id].get("numero") or generar_numero_orden()
        pedidos_tmp[telegram_id]["numero"] = numero_orden
        metodo = None
        if any(p in texto_norm for p in ["efectivo"]) or texto_norm == "1":
            metodo = "efectivo"
        elif any(p in texto_norm for p in ["transferencia", "banco"]) or texto_norm == "2":
            metodo = "transferencia"
        elif any(p in texto_norm for p in ["de una", "deuna", "qr"]) or texto_norm == "3":
            metodo = "deuna"

        if metodo == "efectivo":
            pedidos_tmp[telegram_id]["metodo_pago"] = "efectivo"
            total = get_total(telegram_id)
            pedidos_tmp[telegram_id]["total"] = total
            registrar_pago(numero_orden, "efectivo", total)
            resumen = get_resumen_carrito(telegram_id, numero_orden)
            await context.bot.send_message(
                chat_id=ADMIN_CHAT_ID,
                text=(f"💵 PAGO EN EFECTIVO\n━━━━━━━━━━━━━━━━━━━━━\n"
                      f"👤 Cliente ID: {telegram_id}\n\n{resumen}\n\n"
                      f"Confirma cuando el cliente haya pagado en caja."),
                reply_markup=teclado_confirmar_pago(numero_orden, telegram_id)
            )
            await update.message.reply_text(
                "Por favor acércate a la barra y paga al administrador. 😊\n\n"
                "En cuanto confirme tu pago, ¡empezamos a preparar tu pedido!"
            )
            estados[telegram_id] = "pago_verificando"
            context.job_queue.run_once(
                recordatorio_comprobante, when=PAGO_ESPERA_INICIAL,
                data={"telegram_id": telegram_id, "numero_orden": numero_orden, "intento": 1},
                name=f"recordatorio_{telegram_id}"
            )
            log_accion(telegram_id, "pedido_efectivo", {"numero_orden": numero_orden})
        elif metodo == "transferencia":
            pedidos_tmp[telegram_id]["metodo_pago"] = "transferencia"
            estados[telegram_id] = "esperando_banco_transferencia"
            await update.message.reply_text(get_opciones_pago_texto('bar'))
        elif metodo == "deuna":
            pedidos_tmp[telegram_id]["metodo_pago"] = "deuna"
            estados[telegram_id] = "esperando_comprobante"
            await update.message.reply_text(
                "Perfecto! Escanea el código QR del letrero en el mostrador y "
                "envíame la foto del comprobante cuando hayas pagado. 📱"
            )
            context.job_queue.run_once(
                recordatorio_comprobante, when=PAGO_ESPERA_INICIAL,
                data={"telegram_id": telegram_id, "numero_orden": numero_orden, "intento": 1},
                name=f"recordatorio_{telegram_id}"
            )
        else:
            await update.message.reply_text(
                "¿Cómo deseas pagar? 💳", reply_markup=teclado_metodo_pago_bar())
        _guardar_sesion_bd(telegram_id)
        return

    if estado_actual == "esperando_banco_transferencia":
        banco = None
        if any(p in texto_norm for p in ["pichincha", "bp", "banco p"]):
            banco = "pichincha"
        elif any(p in texto_norm for p in ["guayaquil", "bg", "b. guayaquil", "bguayaquil"]):
            banco = "guayaquil"
        elif any(p in texto_norm for p in ["produbanco", "produ", "produc"]):
            banco = "produbanco"
        if banco:
            tipo_servicio = pedidos_tmp.get(telegram_id, {}).get("tipo", "bar")
            datos_banco   = get_instrucciones_pago(tipo_servicio, "transferencia", banco)
            estados[telegram_id] = "esperando_comprobante"
            await update.message.reply_text(datos_banco, parse_mode="Markdown")
            numero_orden = pedidos_tmp[telegram_id].get("numero") or generar_numero_orden()
            pedidos_tmp[telegram_id]["numero"] = numero_orden
            context.job_queue.run_once(
                recordatorio_comprobante, when=PAGO_ESPERA_INICIAL,
                data={"telegram_id": telegram_id, "numero_orden": numero_orden, "intento": 1},
                name=f"recordatorio_{telegram_id}"
            )
            log_accion(telegram_id, "banco_seleccionado",
                       {"banco": banco, "tipo": tipo_servicio})
        _guardar_sesion_bd(telegram_id)
        return

    if estado_actual == "esperando_comprobante":
        _guardar_sesion_bd(telegram_id)
        return

    if estado_actual == "esperando_datos_domicilio":
        cliente_actual     = get_or_create_user(telegram_id)
        direccion_guardada = cliente_actual.get("direccion", "")
        confirma_misma     = direccion_guardada and any(
            texto_norm == f or texto_norm.startswith(f) for f in FRASES_CONFIRMACION
        )
        if confirma_misma:
            lat_guardada = cliente_actual.get("ubicacion_lat")
            lon_guardada = cliente_actual.get("ubicacion_lon")
            if lat_guardada and lon_guardada:
                pedido       = pedidos_tmp.get(telegram_id, {})
                numero_orden = pedido.get("numero", "S/N")
                resumen      = get_resumen_carrito(telegram_id, numero_orden)
                estados[telegram_id] = "pedido_completo"
                await asignar_delivery(
                    context=context, telegram_cliente=telegram_id,
                    numero_orden=numero_orden, direccion=direccion_guardada,
                    lat=float(lat_guardada), lon=float(lon_guardada),
                    resumen_pedido=resumen, estados=estados, pedidos_tmp=pedidos_tmp
                )
            else:
                await update.message.reply_text(MSG_PEDIR_UBICACION)
                estados[telegram_id] = "esperando_ubicacion"
        else:
            es_datos = (len(texto.strip()) >= 15 and
                        not any(p in texto_norm for p in ["?", "como", "cuando", "donde", "que"]))
            if es_datos:
                update_user_field(telegram_id, "direccion", texto.strip())
                update_user_field(telegram_id, "datos_facturacion", texto.strip())
                update_user_field(telegram_id, "ubicacion_lat", None)
                update_user_field(telegram_id, "ubicacion_lon", None)
                logger.info(f"[DOMICILIO] Datos nuevos guardados para {telegram_id}")
                await update.message.reply_text(MSG_PEDIR_UBICACION)
                estados[telegram_id] = "esperando_ubicacion"
        _guardar_sesion_bd(telegram_id)
        return

    if estado_actual == "esperando_ubicacion":
        _guardar_sesion_bd(telegram_id)
        return
