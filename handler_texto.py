# handler_texto.py — Handler de mensajes de texto — RODAVI BAR
#
# IMPORTADO POR: main_bot.py

import re
import sys
import logging
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))

from telegram import Update, InlineKeyboardMarkup, InlineKeyboardButton, InputMediaPhoto
from telegram.ext import ContextTypes

from config import ADMIN_CHAT_ID, PAGO_ESPERA_INICIAL
from modules.module_users import get_or_create_user, log_mensaje, update_user_field
from modules.module_ai_waiter import chat_with_ai
from modules.module_payments import (registrar_pago, get_instrucciones_pago,
                                      get_opciones_pago_texto)
from modules.module_orders import generar_numero_orden
from modules.module_cart import (get_carrito, get_total, get_resumen_carrito,
                                  carrito_vacio, actualizar_sabor, SABORES,
                                  agregar_item, normalizar,
                                  parsear_confirmaciones_ia, sincronizar_carrito_desde_ia,
                                  parsear_resumen_y_construir_carrito,
                                  get_contexto_para_ia, get_items_pendientes,
                                  parsear_remociones_ia, procesar_remociones_carrito)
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
    get_promo_combo_cantidad_info,
    formatear_total_con_promo,
)

from flow_manager import (
    historiales, estados, pedidos_tmp,
    FRASES_ADMIN, FRASES_SALUDO, FRASES_CONFIRMACION, FRASES_DESPEDIDA,
    FRASES_CIERRE_PEDIDO,
    PALABRAS_DESPEDIDA_IA,
    MSG_PEDIR_UBICACION,
    MSG_PEDIR_CEDULA, MSG_CEDULA_INVALIDA,
    MSG_PEDIR_DIR_FACTURACION, MSG_PEDIR_TELEFONO, MSG_PEDIR_CORREO,
    MSG_PEDIR_DIR_ENTREGA,
    nueva_sesion, _guardar_sesion_bd, _restaurar_sesion_si_necesario,
    detectar_imagen, resolver_ruta_imagen, _send_safe,
    teclado_confirmar_pago, teclado_acepto_pedido, teclado_tipo_servicio,
    teclado_metodo_pago_bar, teclado_confirmar_facturacion,
    recordatorio_comprobante, enviar_orden_admin_despacho,
    solicitar_datos_domicilio, _procesar_tipo_servicio,
    _resumen_facturacion,
)

logger = logging.getLogger(__name__)

_ESTADOS_SIN_CARRITO = {
    "esperando_comprobante", "pago_verificando",
    "esperando_ubicacion", "evaluando",
    "esperando_confirmacion_pedido",
    "esperando_zona_delivery",
}

_ESTADOS_SIN_SYNC = {
    "esperando_tipo_servicio", "esperando_zona_delivery",
    "esperando_metodo_pago_bar",
    "esperando_banco_transferencia", "esperando_comprobante",
    "pago_verificando", "esperando_datos_domicilio",
    "esperando_ubicacion", "evaluando", "pedido_completo",
    "esperando_confirmacion_pedido",
    # Facturación domicilio paso a paso — datos del cliente, no del pedido
    "domicilio_fact_nombre", "domicilio_fact_cedula", "domicilio_fact_dir_fact",
    "domicilio_fact_telefono", "domicilio_fact_correo", "domicilio_confirmar_fact",
    "domicilio_dir_entrega",
}

# Frases que activan la cancelación del pedido activo
FRASES_CANCELAR_PEDIDO = [
    "cancelar pedido", "cancelar mi pedido", "quiero cancelar",
    "no quiero el pedido", "cancela el pedido", "cancela mi pedido",
    "ya no quiero el pedido", "anular pedido", "anular mi pedido",
    "no quiero nada", "me arrepentí", "me arrepenti",
]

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

# Frases que indican que el cliente no puede realizar la transferencia
FRASES_SIN_FONDOS = [
    "no tengo saldo", "no puedo transferir", "sin saldo",
    "no tengo dinero", "no hay fondos", "no tengo fondos",
    "no tengo para transferir", "cuenta sin saldo", "no tengo plata",
    "no me alcanza", "no tengo con que", "no tengo con qué",
    "no tengo efectivo para transferir", "no tengo dinero para transferir",
]

# Frases que indican que el cliente quiere pagar en efectivo / en el bar
# (se usan en estado esperando_banco_transferencia para cambiar el flujo)
_FRASES_CASH_EN_BAR = [
    "pagar en efectivo", "pago en efectivo", "en efectivo",
    "quiero pagar en efectivo", "prefiero efectivo", "prefiero en el bar",
    "en el bar", "al bar", "retirar en el bar", "retirar del bar",
    "paso al bar", "voy al bar", "mejor en el bar",
    "al contado", "pago en caja",
]


# ─────────────────────────────────────────────
# CARRUSEL DE IMÁGENES POR CATEGORÍA
# ─────────────────────────────────────────────
#
# _CARRUSEL_CONFIG: (imagen, caption_Markdown) por cada foto del carrusel.
# Precios actualizados según hoja de costos v2 (2025).
# Carpeta: MEDIA_PATH (media/menu_images/).

_CARRUSEL_CONFIG: dict[str, list[tuple[str, str]]] = {
    # ── 7 Cócteles ──────────────────────────────────────────────────────
    "coctel": [
        ("coctel_margarita.jpg",
         "🍸 *Margarita* $4.00\nTequila + licor de naranja + limón + sal ahumada"),
        ("coctel_mojito.jpg",
         "🌿 *Mojito Cubano* $4.00\nRon blanco + menta + jarabe + agua mineral + limón"),
        ("coctel_daiquiri.jpg",
         "🍋 *Daiquiri* $4.00\nRon blanco + limón + jarabe de goma"),
        ("coctel_laguna_azul.jpg",
         "💙 *Laguna Azul* $4.50\nVodka + licor de naranja azul + limón + agua gasificada"),
        ("coctel_pina_colada.jpg",
         "🥥 *Piña Colada* $4.50\nRon blanco + piña + crema de coco + leche condensada"),
        ("coctel_orgasmo.jpg",
         "🔥 *Orgasmo* $5.00\nVodka + licor de café + crema de whisky + café + leche condensada"),
        ("coctel_saltamontes.jpg",
         "🌱 *Saltamontes* $5.00\nVodka + licor de menta + licor de cacao + crema de leche"),
    ],
    # ── Micheladas — precios actualizados ───────────────────────────────
    "michelada": [
        ("michelada_tradicional.jpg",
         "🍺 *Michelada Tradicional*\nPequeña $3.00  |  Grande $5.00\n"
         "Cerveza + mango + grosella + ciruela + maracuyá"),
        ("michelada_sin_alcohol.jpg",
         "🍺 *Michelada Sin Alcohol* $2.50\nSin cerveza — base power + cola + limón"),
        ("michelada_rusa.jpg",
         "🌟 *Michelada Rusa* $4.00\nBase especial + naranja + vodka"),
        ("michelada_glacial.jpg",
         "🌟 *Michelada Glacial* $4.00\nBase especial + naranja + menta"),
        ("michelada_luna_azul.jpg",
         "🌟 *Michelada Luna Azul* $4.00\nBase especial + maracuyá + curaçao azul"),
        ("michelada_luna_morada.jpg",
         "🌟 *Michelada Luna Morada* $4.00\nBase especial + maracuyá + uva + tequila"),
    ],
    # ── Granizados — precio pequeño actualizado a $1.75 ─────────────────
    "granizado": [
        ("granizado_coco.jpg",      "❄️ *Granizado de Coco*\n10oz $1.75  |  12oz $2.00  |  14oz $2.50"),
        ("granizado_fresa.jpg",     "❄️ *Granizado de Fresa*\n10oz $1.75  |  12oz $2.00  |  14oz $2.50"),
        ("granizado_mango.jpg",     "❄️ *Granizado de Mango*\n10oz $1.75  |  12oz $2.00  |  14oz $2.50"),
        ("granizado_piña.jpg",      "❄️ *Granizado de Piña*\n10oz $1.75  |  12oz $2.00  |  14oz $2.50"),
        ("granizado_maracuya.jpg",  "❄️ *Granizado de Maracuyá*\n10oz $1.75  |  12oz $2.00  |  14oz $2.50"),
        ("granizado_mora.jpg",      "❄️ *Granizado de Mora*\n10oz $1.75  |  12oz $2.00  |  14oz $2.50"),
        ("granizado_guanabana.jpg", "❄️ *Granizado de Guanábana*\n10oz $1.75  |  12oz $2.00  |  14oz $2.50"),
        ("granizado_cafe.jpg",      "❄️ *Granizado de Café*\n10oz $1.75  |  12oz $2.00  |  14oz $2.50"),
        ("granizado_chocolate.jpg", "❄️ *Granizado de Chocolate*\n10oz $1.75  |  12oz $2.00  |  14oz $2.50"),
        ("granizado_tamarindo.jpg", "❄️ *Granizado de Tamarindo*\n10oz $1.75  |  12oz $2.00  |  14oz $2.50"),
    ],
    "jugo": [
        ("Jugo.JPG",
         "🥤 *Jugos Naturales* $1.25 c/u — 14oz\n"
         "Fresa • Mango • Piña • Maracuyá • Mora • Guanábana • Naranjilla"),
    ],
    # ── Batidos — solo con leche (yogurt eliminado) ──────────────────────
    "batido": [
        ("Batido.JPG",
         "🥛 *Batidos con Leche* $1.50 c/u — 14oz\n"
         "Fresa • Mango • Piña • Mora • Guanábana • Mamey • Aguacate • Oreo • Guineo • Melón"),
    ],
    # ── Empanadas — precios actualizados (Carne eliminada) ──────────────
    # Cada empanada tiene su propia foto (antes usaban 1 sola genérica
    # "empanada.jpg" y el carrusel real de 4 fotos nunca se mostraba).
    "empanada": [
        ("empanada_hawaiana.jpg",
         "🥟 *Empanada Hawaiana* $1.00\nEmpanada estilo hawaiano"),
        ("empanada_queso.jpg",
         "🥟 *Empanada de Queso* $0.75\nRellena de queso"),
        ("empanada_verde_guariche.jpg",
         "🥟 *Empanada de Verde de Guariche* $0.75\nEmpanada artesanal de verde rellena de guariche"),
        ("empanada_verde_pollo.jpg",
         "🥟 *Empanada de Verde de Pollo* $0.75\nEmpanada artesanal de verde rellena de pollo"),
    ],
    # ── Tostadas — Mixta actualizada a $1.25 ────────────────────────────
    "tostada": [
        ("Tostada.jpg",
         "🍞 *Tostadas*\nJamón $0.75  |  Queso $0.75  |  Mixta $1.25"),
    ],
    "bebida_caliente": [
        ("Taza_cafe.png",       "☕ *Café Caliente* $0.75"),
        ("Taza_chocolate.jpg",  "☕ *Chocolate Caliente* $0.75"),
        ("taza_te.jpg",         "☕ *Té Caliente* $0.75"),
    ],
}

# Palabras clave en el texto del cliente → categoría del carrusel
_PALABRAS_CARRUSEL: list[tuple[list[str], str]] = [
    (["coctel", "cóctel", "cocteles", "cócteles", "cocktail",
      "trago", "tragos", "copa"],                              "coctel"),
    (["michelada", "micheladas", "rusa", "glacial", "luna azul",
      "luna morada", "sin alcohol", "tradicional"],            "michelada"),
    (["granizado", "granizados"],                              "granizado"),
    (["jugo natural", "jugos naturales", "jugo", "jugos"],     "jugo"),
    (["batido", "batidos", "con leche"],                       "batido"),
    (["empanada", "empanadas"],                                "empanada"),
    (["tostada", "tostadas"],                                  "tostada"),
    (["café", "cafe", "chocolate caliente", "té", "te caliente",
      "bebida caliente", "caliente"],                          "bebida_caliente"),
]


def _detectar_categoria_carrusel(texto: str, respuesta_ia: str) -> str | None:
    """
    Retorna la clave de categoría para enviar el carrusel, o None.
    Se activa SOLO si la IA respondió con un menú (≥2 precios en la respuesta)
    y el texto del cliente menciona esa categoría.

    FIX (2026-07-05): antes esto se disparaba en CUALQUIER mensaje que
    mencionara la categoría, incluso a mitad de un pedido. Ejemplo real:
    cliente escribe "Dame 2 granizados de mango" → la IA responde
    preguntando el tamaño con 3 precios ("Pequeño $1.50 | Mediano $2.00 |
    Grande $2.50") → como el texto del cliente contiene "granizados" y la
    respuesta tiene ≥2 precios, el carrusel se reenviaba de nuevo aunque
    el cliente ya estaba ordenando, no pidiendo ver el menú.

    Ahora se excluye cualquier mensaje que contenga un número (cantidad),
    ya que un pedido real casi siempre especifica cantidad ("2 granizados",
    "3 empanadas"), mientras que pedir ver el menú de una categoría
    normalmente no lleva números ("menú granizados", "quiero ver los
    granizados").
    """
    if len(re.findall(r'\$\d+[\.,]\d+', respuesta_ia)) < 2:
        return None
    texto_norm = texto.lower().strip()
    if re.search(r'\d', texto_norm):
        return None
    for keywords, categoria in _PALABRAS_CARRUSEL:
        if any(k in texto_norm for k in keywords):
            return categoria
    return None


async def _enviar_carrusel(update, context, categoria: str) -> None:
    """
    Envía un carrusel deslizable de fotos para la categoría indicada.
    Una imagen → reply_photo con caption.
    Varias imágenes → send_media_group (deslizable, máx 10 por grupo).

    Usa resolver_ruta_imagen() (flow_manager.py) para tolerar archivos
    subidos con extensión distinta a la configurada aquí (ej: .jpeg en vez
    de .jpg) — antes esto hacía que la imagen simplemente no se enviara.
    """
    config = _CARRUSEL_CONFIG.get(categoria, [])
    if not config:
        logger.debug(f"[CARRUSEL] Sin config para: {categoria}")
        return

    medias: list[InputMediaPhoto] = []
    for img_file, caption in config:
        ruta = resolver_ruta_imagen(img_file)
        if ruta:
            with open(ruta, 'rb') as fh:
                medias.append(InputMediaPhoto(
                    media=fh.read(),
                    caption=caption,
                    parse_mode='Markdown'
                ))
        else:
            logger.warning(f"[CARRUSEL] Imagen no encontrada (ni variantes de extensión): {img_file}")

    if not medias:
        logger.warning(f"[CARRUSEL] Sin imágenes válidas para: {categoria}")
        return

    if len(medias) == 1:
        ruta = resolver_ruta_imagen(config[0][0])
        with open(ruta, 'rb') as fh:
            await update.message.reply_photo(
                photo=fh, caption=config[0][1], parse_mode='Markdown'
            )
    else:
        for i in range(0, len(medias), 10):
            await context.bot.send_media_group(
                chat_id=update.effective_chat.id,
                media=medias[i:i + 10]
            )

    logger.info(f"[CARRUSEL] Enviado: {categoria} ({len(medias)} foto(s))")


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


def _insertar_bloque_total(respuesta: str, bloque: str) -> str:
    """
    Inserta el bloque de total ya calculado (fuente de verdad: el carrito
    real) en la posición correcta dentro del texto del resumen.

    Usado por _forzar_formato_promo_en_resumen() DESPUÉS de eliminar
    cualquier línea de "Total" que la IA haya escrito (ver comentario ahí).

    Orden de preferencia para el punto de inserción:
      1. Justo después del último separador "---" — es donde el template
         de ai_prompt.py espera la línea de total (header / --- / items /
         --- / total). Solo se usa si el texto tiene AL MENOS 2
         separadores "---" (si solo tiene 1, ese "---" es el que sigue al
         encabezado "RESUMEN DE TU PEDIDO", no el de antes del total).
      2. Justo antes de "¿Todo correcto?" — variante sin separador final
         bien formado.
      3. Al final del texto — último recurso.
    """
    if respuesta.count("---") >= 2:
        pos = respuesta.rfind("---") + 3
        return respuesta[:pos].rstrip() + "\n" + bloque + "\n" + respuesta[pos:].lstrip("\n")
    if "¿Todo correcto?" in respuesta:
        return respuesta.replace("¿Todo correcto?", f"{bloque}\n\n¿Todo correcto?", 1)
    return respuesta.rstrip() + "\n" + bloque


def _forzar_formato_promo_en_resumen(telegram_id: str, respuesta: str) -> str:
    """
    Garantiza el formato correcto del bloque de total en el RESUMEN FINAL
    (v2.5 — limpieza robusta de la línea de Total, con o sin descuento).

    NUEVO v2.4 (mantenido):
        Antes de calcular el descuento, llama a _auto_agregar_items_nxm().
        Si el carrito tiene exactamente cant_paga ítems de la categoría NxM
        (sin el ítem gratis), lo agrega automáticamente al carrito y al texto.

    CORRECCIÓN v2.5 (2026-07-09) — línea de Total rota o huérfana:
        BUG EN PRODUCCIÓN: con el proveedor Gemini, la IA a veces genera la
        línea de total SIN el emoji 💰 y/o SIN el monto ("Total: $" vacío,
        en vez de "💰 Total: $4.00 | ⏱ Tiempo: ~10 min"). El código anterior
        solo sabía reemplazar la línea si encontraba el patrón exacto
        "💰...$...", así que en ese caso la línea rota "Total: $" quedaba
        huérfana en el mensaje final, seguida de las líneas de descuento
        agregadas por el fallback — resultado visible: "Total: $" sin
        número, luego "Total del Pedido: $4.00" duplicado.

        FIX GENERAL: ahora se detecta y elimina CUALQUIER variante de línea
        de total que la IA haya escrito (con o sin 💰, con o sin "del
        Pedido", con o sin monto) usando un patrón único, vía
        _insertar_bloque_total(). El total SIEMPRE se recalcula desde
        get_total(telegram_id) — nunca se confía en el número que escribió
        la IA — y se inserta en la posición correcta del texto.

    SIEMPRE recalcula desde get_total() — nunca confía en lo que la IA
    calculó, tanto si hay descuento activo como si no.

    También corrige el bug NxM: elimina líneas "• 1x Producto — $0.00
    (gratis por promo)" que la IA a veces genera. El ítem gratis se
    refleja solo en la línea de descuento.
    """
    respuesta = _auto_agregar_items_nxm(telegram_id, respuesta)

    carrito_actual = get_carrito(telegram_id)
    try:
        _, descuento_promo, _ = get_promo_y_descuento_para_carrito(carrito_actual)
    except Exception as e:
        logger.warning(f"[PROMO-FORMAT] Error calculando descuento: {e}")
        descuento_promo = 0.0

    # ── Limpiar residuos de promo/descuento que la IA haya podido escribir ──
    # (correctos o no — siempre se recalculan desde el carrito real)
    respuesta = re.sub(r'\n?💡[^\n]*', '', respuesta)
    respuesta = re.sub(r'\n?💸[^\n]*', '', respuesta)
    respuesta = re.sub(r'\n?✅\s*Total con descuento[^\n]*', '', respuesta)
    # Bug NxM: líneas de ítem "gratis" a $0.00 — el ítem gratis ya vive en
    # el carrito al precio de catálogo; el descuento se ve en el total.
    respuesta = re.sub(r'\n[•\-\*]\s*\d+[xX][^\n]*\$0\.00[^\n]*', '', respuesta)

    # ── Extraer y eliminar la línea de "Total" que haya escrito la IA ──────
    # Tolerante a: "💰 Total: $4.00 | ⏱ Tiempo: ~10 min", "Total: $4.00",
    # "Total del Pedido: $4.00", o la variante rota "Total: $" (sin monto).
    patron_total = re.compile(
        r'\n?(?:💰\s*)?Total(?:\s+del\s+[Pp]edido)?\s*:\s*\$\s*[\d.,]*\s*(\|[^\n]*)?',
        re.IGNORECASE
    )
    m_total = patron_total.search(respuesta)
    resto_tiempo = (m_total.group(1) or '').strip() if m_total else ''
    respuesta = patron_total.sub('', respuesta)

    total_real = get_total(telegram_id)

    # ── Sin descuento activo — solo mostrar el total real, sin líneas extra ──
    if descuento_promo <= 0:
        linea_total = f"💰 Total: ${total_real:.2f}"
        if resto_tiempo:
            linea_total += f" {resto_tiempo}"
        respuesta = _insertar_bloque_total(respuesta, linea_total)
        return respuesta.strip()

    # ── Con descuento activo — bloque de 3 líneas ──────────────────────────
    total_con_descuento = max(round(total_real - descuento_promo, 2), 0.0)
    nuevas_lineas = (
        f"💰 Total del Pedido: ${total_real:.2f}"
        + (f" {resto_tiempo}" if resto_tiempo else "") + "\n"
        f"💸 Descuento Promo del día: -${descuento_promo:.2f}\n"
        f"✅ Total con descuento: ${total_con_descuento:.2f}"
    )
    respuesta = _insertar_bloque_total(respuesta, nuevas_lineas)

    logger.info(
        f"[PROMO-FORMAT] {telegram_id}: "
        f"${total_real:.2f} - ${descuento_promo:.2f} = ${total_con_descuento:.2f}"
    )

    return respuesta


# ─────────────────────────────────────────────
# RED DE SEGURIDAD — COMBO MAL DISTRIBUIDO ENTRE SABORES (2026-08-05)
#
# BUG REAL EN PRODUCCIÓN: al pedir varios combos de una promo tipo
# "N unidades por $X repartidas entre sabores" (ej. Miércoles: 3
# Granizados Pequeños por $4.50), la IA a veces confirma CADA sabor con
# la CANTIDAD TOTAL DEL COMBO en vez de 1 unidad por sabor mencionado.
# Caso real: cliente pidió 3 combos (9 granizados en 8 sabores distintos,
# uno repetido) y la IA confirmó "3x" para CADA uno de los 8 sabores —
# 24 unidades en el carrito en vez de 9, casi triplicando el cobro real
# ($36.00 en vez de ~$13.50). El motor de descuentos calculó bien SOBRE
# ese carrito ya inflado — el error nace en la confirmación, no en el
# cálculo del descuento.
#
# Es la misma familia de error que el "safety net: sabores compuestos"
# ya cubre en module_cart.py (una línea con varios sabores en paréntesis
# y cantidad mal repartida) — pero aquí el patrón es distinto: son VARIAS
# líneas de confirmación SEPARADAS, cada una con la cantidad completa del
# combo. No existe una forma confiable de adivinar la distribución
# correcta solo desde el carrito (por eso NO se autocorrige) — se detecta
# la firma del error y se bloquea el RESUMEN pidiendo al cliente que
# confirme la cantidad exacta de cada sabor, el mismo principio que ya
# usa get_items_pendientes() para sabor/tamaño faltante.
#
# Corrección 100% en código — sin agregar reglas nuevas a ai_prompt.py,
# para no alargar el system prompt ni sumar tokens/latencia por turno.
# ─────────────────────────────────────────────

def _detectar_sabores_mal_distribuidos(telegram_id: str) -> list:
    """
    Detecta la firma del bug de "combo mal distribuido": 2+ variantes de
    sabor de la MISMA categoría/producto bajo una promo tipo
    combo_cantidad activa, TODAS con cantidad == cantidad_min del combo.

    Es prácticamente imposible que un cliente real pida así por
    coincidencia — implicaría pedir el combo COMPLETO repetido para cada
    sabor por separado ("3 combos de puro Mora, 3 combos de puro Mango...").
    Es, en cambio, exactamente lo que se ve cuando la IA confunde "el
    combo trae 3 unidades" con "cada sabor pedido lleva 3 unidades".

    Retorna la lista de ítems del carrito involucrados (vacía si no hay
    señal de error). No modifica el carrito — solo informa.
    """
    try:
        promo = get_promo_combo_cantidad_info()
    except Exception as e:
        logger.warning(f"[COMBO-GUARD] Error obteniendo promo activa: {e}")
        return []
    if not promo:
        return []

    import json as _json_combo
    try:
        cond = _json_combo.loads(promo.get("condicion") or "{}")
    except Exception:
        return []

    cat_obj      = cond.get("categoria", "")
    cantidad_min = int(cond.get("cantidad_min", 0))
    prod_filtro  = cond.get("productos")
    if not cat_obj or cantidad_min <= 1:
        return []

    items_cat = [i for i in get_carrito(telegram_id) if i.get("categoria") == cat_obj]
    if prod_filtro:
        items_cat = [
            i for i in items_cat
            if any(f in normalizar(i.get("nombre", "")) for f in prod_filtro)
        ]

    # Solo variantes CON sabor definido — los ítems sin sabor ya los
    # atrapa get_items_pendientes(), no hay que duplicar esa alerta aquí.
    items_con_sabor = [i for i in items_cat if i.get("sabor")]

    if len(items_con_sabor) < 2:
        return []

    if all(i.get("cantidad") == cantidad_min for i in items_con_sabor):
        logger.warning(
            f"[COMBO-GUARD] Posible combo mal distribuido para "
            f"{telegram_id}: {len(items_con_sabor)} sabores, todos con "
            f"cantidad={cantidad_min} (cantidad_min del combo)."
        )
        return items_con_sabor

    return []


def _bloqueo_antes_de_resumen(telegram_id: str) -> str | None:
    """
    Verifica que el carrito esté listo para mostrar el RESUMEN FINAL.
    Devuelve el mensaje a enviar al cliente si hay que bloquear el
    resumen y pedir una corrección, o None si el carrito está en orden.

    Combina dos validaciones, ambas releídas del carrito REAL — ninguna
    depende de que la IA haya seguido las reglas del prompt al pie de la
    letra:
      1. Ítems con sabor/tamaño pendiente (get_items_pendientes).
      2. Combo mal distribuido entre sabores (ver arriba).

    Usada tanto en el bloque de RESUMEN FINAL como en el SAFETY NET de
    handle_texto(), para no duplicar la lógica de bloqueo en dos lugares.
    """
    pendientes = get_items_pendientes(telegram_id)
    if pendientes:
        lineas = []
        for p in pendientes:
            falta = []
            if p["tamano_pendiente"]:
                falta.append("tamaño")
            if p["sabor_pendiente"]:
                falta.append("sabor")
            lineas.append(f"• {p['nombre']}: falta {' y '.join(falta)}")
        return (
            "Antes de armar tu resumen final necesito completar esto:\n\n"
            + "\n".join(lineas) +
            "\n\n¿Me confirmas para continuar? 😊"
        )

    sospechosos = _detectar_sabores_mal_distribuidos(telegram_id)
    if sospechosos:
        lineas = [
            f"• {s['cantidad']}x {s['nombre']} ({s['sabor']})"
            for s in sospechosos
        ]
        return (
            "Antes de confirmar quiero verificar bien las cantidades de tu "
            "promo, para no cobrarte de más 🙏\n\n"
            "Tengo anotado esto:\n" + "\n".join(lineas) +
            "\n\n¿Es correcto, o algún sabor debería tener menos unidades? "
            "Dime la cantidad exacta que quieres de cada sabor y lo corrijo. 😊"
        )

    return None


# ─────────────────────────────────────────────
# HELPERS DEL FLUJO PRINCIPAL
# ─────────────────────────────────────────────

async def _handle_cancelacion_pedido(update, context,
                                      telegram_id: str, estado_actual: str) -> None:
    """
    Cancela el pedido activo del cliente si el estado lo permite.

    Estados cancelables sin intervención del admin:
        conversando, esperando_confirmacion_pedido, esperando_tipo_servicio,
        esperando_metodo_pago_bar, esperando_banco_transferencia, esperando_comprobante.

    Estados que requieren al admin:
        pago_verificando → el comprobante ya fue enviado para verificación.

    Estados donde ya no es posible:
        pedido_completo, evaluando, despedida → pedido en preparación o entregado.
    """
    from modules.module_orders import actualizar_estado_pedido
    numero_orden = pedidos_tmp.get(telegram_id, {}).get("numero", "")

    ESTADOS_CANCELABLES = {
        "conversando", "esperando_confirmacion_pedido",
        "esperando_tipo_servicio", "esperando_metodo_pago_bar",
        "esperando_banco_transferencia", "esperando_comprobante",
        "domicilio_fact_nombre", "domicilio_fact_cedula", "domicilio_fact_dir_fact",
        "domicilio_fact_telefono", "domicilio_fact_correo", "domicilio_confirmar_fact",
        "domicilio_dir_entrega", "esperando_datos_domicilio", "esperando_ubicacion",
    }

    if estado_actual in ESTADOS_CANCELABLES:
        if numero_orden:
            actualizar_estado_pedido(numero_orden, "cancelado")
            log_accion(telegram_id, "pedido_cancelado_por_cliente",
                       {"numero_orden": numero_orden, "estado_al_cancelar": estado_actual})
        nueva_sesion(telegram_id)
        orden_txt = f" (Orden `{numero_orden}`)" if numero_orden else ""
        await update.message.reply_text(
            f"Tu pedido fue cancelado{orden_txt} ❌\n\n"
            "Cuando quieras hacer un nuevo pedido escribe /start 😊",
            parse_mode="Markdown"
        )

    elif estado_actual == "pago_verificando":
        await update.message.reply_text(
            "Tu comprobante ya fue enviado al administrador para verificación. 🔍\n\n"
            "Para cancelar el pedido en este punto, escribe:\n"
            "*hablar con el administrador*",
            parse_mode="Markdown"
        )

    elif estado_actual in ("pedido_completo", "evaluando", "despedida"):
        await update.message.reply_text(
            "Tu pedido ya está siendo preparado o fue entregado. 👨‍🍳\n\n"
            "Si tienes algún problema, escribe:\n"
            "*hablar con el administrador*",
            parse_mode="Markdown"
        )

    else:
        await update.message.reply_text(
            "No tienes ningún pedido activo para cancelar.\n"
            "¿Deseas hacer un pedido? Escribe /start 😊"
        )


async def _handle_estado_domicilio_facturacion(update, context,
                                                telegram_id: str,
                                                estado_actual: str,
                                                texto: str) -> None:
    """
    Maneja el flujo de recolección de datos de facturación para domicilio, paso a paso.

    Estados cubiertos (en orden):
        domicilio_fact_nombre   → nombre completo del cliente
        domicilio_fact_cedula   → cédula ecuatoriana (validada con algoritmo oficial)
        domicilio_fact_dir_fact → dirección de facturación (calle, número, ciudad)
        domicilio_fact_telefono → teléfono de contacto
        domicilio_fact_correo   → correo electrónico
        domicilio_confirmar_fact→ muestra resumen y espera botón (fact_ok/fact_editar)
        domicilio_dir_entrega   → dirección de entrega del pedido (puede diferir de facturación)

    Los datos se acumulan en pedidos_tmp[telegram_id]['_fact_tmp'] hasta que
    el cliente confirma con el botón "✅ Confirmar datos" (fact_ok en handler_botones.py),
    momento en que se guardan en la BD (usuarios.datos_facturacion como JSON).
    """
    from modules.module_security import validar_cedula_ecuatoriana

    # ── Nombre completo ───────────────────────────────────────────────────
    if estado_actual == "domicilio_fact_nombre":
        if len(texto.strip()) < 3:
            await update.message.reply_text(
                "Por favor escribe tu nombre completo (mínimo 3 caracteres) 😊"
            )
            return
        pedidos_tmp.setdefault(telegram_id, {}).setdefault("_fact_tmp", {})
        pedidos_tmp[telegram_id]["_fact_tmp"]["nombre"] = texto.strip()
        update_user_field(telegram_id, "nombre", texto.strip())
        estados[telegram_id] = "domicilio_fact_cedula"
        await update.message.reply_text(MSG_PEDIR_CEDULA, parse_mode="Markdown")
        _guardar_sesion_bd(telegram_id)
        return

    # ── Cédula (validada con algoritmo módulo 10) ─────────────────────────
    if estado_actual == "domicilio_fact_cedula":
        cedula = texto.strip().replace(" ", "").replace("-", "")
        if not validar_cedula_ecuatoriana(cedula):
            await update.message.reply_text(MSG_CEDULA_INVALIDA, parse_mode="Markdown")
            return
        pedidos_tmp.setdefault(telegram_id, {}).setdefault("_fact_tmp", {})
        pedidos_tmp[telegram_id]["_fact_tmp"]["cedula"] = cedula
        update_user_field(telegram_id, "cedula", cedula)
        estados[telegram_id] = "domicilio_fact_dir_fact"
        await update.message.reply_text(MSG_PEDIR_DIR_FACTURACION, parse_mode="Markdown")
        _guardar_sesion_bd(telegram_id)
        return

    # ── Dirección de facturación ──────────────────────────────────────────
    if estado_actual == "domicilio_fact_dir_fact":
        if len(texto.strip()) < 5:
            await update.message.reply_text(
                "Por favor escribe la dirección completa (calle, número, ciudad)."
            )
            return
        pedidos_tmp.setdefault(telegram_id, {}).setdefault("_fact_tmp", {})
        pedidos_tmp[telegram_id]["_fact_tmp"]["dir_facturacion"] = texto.strip()
        estados[telegram_id] = "domicilio_fact_telefono"
        await update.message.reply_text(MSG_PEDIR_TELEFONO, parse_mode="Markdown")
        _guardar_sesion_bd(telegram_id)
        return

    # ── Teléfono ──────────────────────────────────────────────────────────
    if estado_actual == "domicilio_fact_telefono":
        telefono_limpio = texto.strip().replace(" ", "").replace("-", "")
        if not telefono_limpio.isdigit() or len(telefono_limpio) < 7:
            await update.message.reply_text(
                "Por favor escribe un número de teléfono válido (solo dígitos, mínimo 7) 📞"
            )
            return
        pedidos_tmp.setdefault(telegram_id, {}).setdefault("_fact_tmp", {})
        pedidos_tmp[telegram_id]["_fact_tmp"]["telefono"] = texto.strip()
        estados[telegram_id] = "domicilio_fact_correo"
        await update.message.reply_text(MSG_PEDIR_CORREO, parse_mode="Markdown")
        _guardar_sesion_bd(telegram_id)
        return

    # ── Correo electrónico ────────────────────────────────────────────────
    if estado_actual == "domicilio_fact_correo":
        correo = texto.strip().lower()
        partes = correo.split("@")
        if len(partes) != 2 or "." not in partes[1] or len(partes[0]) < 1:
            await update.message.reply_text(
                "Por favor escribe un correo electrónico válido.\n"
                "Ejemplo: _nombre@correo.com_",
                parse_mode="Markdown"
            )
            return
        pedidos_tmp.setdefault(telegram_id, {}).setdefault("_fact_tmp", {})
        pedidos_tmp[telegram_id]["_fact_tmp"]["correo"] = correo
        estados[telegram_id] = "domicilio_confirmar_fact"
        fact_tmp = pedidos_tmp[telegram_id]["_fact_tmp"]
        await update.message.reply_text(
            _resumen_facturacion(fact_tmp),
            parse_mode="Markdown",
            reply_markup=teclado_confirmar_facturacion()
        )
        _guardar_sesion_bd(telegram_id)
        return

    # ── Esperando confirmación por botón (fact_ok / fact_editar) ─────────
    if estado_actual == "domicilio_confirmar_fact":
        # El cliente escribió en lugar de presionar el botón
        await update.message.reply_text(
            "Por favor usa los botones de arriba para confirmar o corregir tus datos 😊"
        )
        return

    # ── Dirección de entrega (puede diferir de la de facturación) ─────────
    if estado_actual == "domicilio_dir_entrega":
        if len(texto.strip()) < 10:
            await update.message.reply_text(
                "Por favor escribe la dirección completa con una referencia cercana.\n"
                "_Ejemplo: Av. Principal 456, frente a la farmacia Cruz Azul_",
                parse_mode="Markdown"
            )
            return
        # Guardar dirección de entrega y limpiar GPS (nueva dirección)
        update_user_field(telegram_id, "direccion",     texto.strip())
        update_user_field(telegram_id, "ubicacion_lat", None)
        update_user_field(telegram_id, "ubicacion_lon", None)
        logger.info(f"[DOM] Dirección de entrega guardada para {telegram_id}: {texto.strip()[:60]}")
        estados[telegram_id] = "esperando_ubicacion"
        await update.message.reply_text(MSG_PEDIR_UBICACION, parse_mode="Markdown")
        _guardar_sesion_bd(telegram_id)
        return


# ─────────────────────────────────────────────
# HANDLER PRINCIPAL
# ─────────────────────────────────────────────

async def handle_texto(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user        = update.effective_user
    telegram_id = str(user.id)
    # Soporte para mensajes de voz: handle_voz inyecta el texto transcrito
    # en context.user_data['_voz_transcripcion'] antes de llamar aquí.
    _voz_transcripcion = context.user_data.pop('_voz_transcripcion', None)
    texto = _voz_transcripcion or (update.message.text or "")
    if not texto:
        return

    # ── FIX: Relay voz → panel admin ─────────────────────────────────────────
    # RAÍZ DEL BUG: handle_voz() inyecta '_voz_transcripcion'; handle_admin_mensaje()
    # lee '_voz_para_admin'. Son claves distintas → la transcripción se perdía y el
    # admin no podía usar voz en ningún estado del panel (Copiloto, precios, etc.).
    # SOLUCIÓN: si el mensaje vino de voz Y hay un flujo admin activo, copiar la
    # transcripción a '_voz_para_admin' ANTES de llamar a handle_admin_mensaje().
    # Para clientes normales (sin admin_estado) este bloque no se ejecuta.
    if _voz_transcripcion and context.user_data.get("admin_estado"):
        context.user_data['_voz_para_admin'] = _voz_transcripcion

    log_mensaje(telegram_id, texto, es_bot=False)

    # Guardar/actualizar el @username en la BD en cada mensaje.
    # Los usuarios pueden cambiar su @handle, por lo que se actualiza siempre.
    # Si el usuario no tiene @username configurado, user.username es None → no se sobreescribe.
    if user.username:
        update_user_field(telegram_id, "username", user.username)

    permitido, segundos = check_rate_limit(telegram_id)
    if not permitido:
        await update.message.reply_text(msg_spam_bloqueado(segundos))
        return

    if await handle_admin_mensaje(update, context):
        return

    _restaurar_sesion_si_necesario(telegram_id)

    # ── FIX Bug #delivery-price ───────────────────────────────────────────────
    # RAÍZ: handle_precio_delivery estaba DESPUÉS de nueva_sesion(). Cuando el
    # delivery acepta una entrega (callback → no genera historial) y luego escribe
    # el precio como texto, historiales[delivery_id] está vacío → nueva_sesion()
    # reseteaba estados[delivery_id] a "conversando" → handle_precio_delivery
    # veía el estado incorrecto → retornaba False → la IA saludaba al delivery
    # como si fuera un cliente nuevo ("¡Hola, José Luis Pérez! Bienvenido...").
    #
    # SOLUCIÓN: mover handle_precio_delivery ANTES del bloque nueva_sesion para
    # que el estado "esperando_precio_delivery" sea evaluado antes de cualquier
    # reset. Para clientes normales (estado ≠ "esperando_precio_delivery") el
    # costo es un único dict lookup, totalmente negligible.
    manejado = await handle_precio_delivery(
        update, context, estados, pedidos_tmp,
        enviar_orden_admin_despacho
    )
    if manejado:
        return

    if telegram_id not in historiales:
        nueva_sesion(telegram_id)

    estado_actual = estados.get(telegram_id, "conversando")
    texto_norm    = texto.lower().strip()
    cancelar_recuperacion_carrito(telegram_id, context)

    # ── Cancelación de pedido (detectada antes de cualquier otra lógica) ─
    if any(f in texto_norm for f in FRASES_CANCELAR_PEDIDO):
        await _handle_cancelacion_pedido(update, context, telegram_id, estado_actual)
        return

    # ── Flujo domicilio paso a paso (no pasa por IA) ─────────────────────
    _ESTADOS_FACT_DOM = {
        "domicilio_fact_nombre", "domicilio_fact_cedula", "domicilio_fact_dir_fact",
        "domicilio_fact_telefono", "domicilio_fact_correo", "domicilio_confirmar_fact",
        "domicilio_dir_entrega",
    }
    if estado_actual in _ESTADOS_FACT_DOM:
        await _handle_estado_domicilio_facturacion(
            update, context, telegram_id, estado_actual, texto)
        return

    if estado_actual == "despedida":
        logger.debug(f"[FLUJO] Ignorado en despedida: '{texto[:30]}'")
        return

    if any(texto_norm == s or texto_norm.startswith(s + " ") for s in FRASES_SALUDO):
        # ── Guardia: estados críticos donde NO se debe resetear la sesión ────
        # Si el cliente escribe "hola" / "buenas" / etc. mientras tiene un pago
        # pendiente o su pedido en preparación, resetear la sesión borraría el
        # estado sin que el admin lo sepa. En estos casos el bot devuelve un
        # recordatorio de la acción pendiente en vez de iniciar sesión nueva.
        _AVISOS_CRITICOS = {
            "esperando_comprobante": (
                "Estoy esperando la foto de tu comprobante de pago "
                "para procesar tu pedido 📸"
            ),
            "pago_verificando": (
                "Tu pago está siendo verificado por el administrador. "
                "Te avisamos en breve 🙏"
            ),
            "pedido_completo": (
                "Tu pedido está siendo preparado. "
                "Te avisamos cuando esté listo 👨‍🍳"
            ),
            "esperando_ubicacion": (
                "Necesito tu ubicación GPS para coordinar el delivery. "
                "Toca el clip 📎 → Ubicación → Enviar mi ubicación actual"
            ),
        }
        if estado_actual in _AVISOS_CRITICOS:
            _cli = get_or_create_user(telegram_id)
            _nom = _cli.get("nombre", "")
            _saludo_pre = f"Hola {_nom}! 😊 " if _nom else "Hola! 😊 "
            _aviso = _saludo_pre + _AVISOS_CRITICOS[estado_actual]
            await update.message.reply_text(_aviso)
            log_mensaje(telegram_id, _aviso, es_bot=True)
            return

        nueva_sesion(telegram_id)
        estado_actual = "conversando"
        cliente = get_or_create_user(telegram_id, user.first_name)
        nombre  = cliente.get("nombre", "")
        msg     = (f"Hola {nombre}! Que gusto verte de nuevo. En que te puedo ayudar? 😊"
                   if nombre else
                   "Hola! Bienvenido a RODAVI BAR! Como te llamas para atenderte mejor? 😊")
        await update.message.reply_text(msg)
        log_mensaje(telegram_id, msg, es_bot=True)
        return

    if any(f in texto_norm for f in FRASES_ADMIN):
        _cliente_admin = get_or_create_user(telegram_id)
        _nombre_admin  = _cliente_admin.get("nombre") or "Sin nombre"
        _username_admin = _cliente_admin.get("username")  # puede ser None
        _resumen_admin = ""
        if not carrito_vacio(telegram_id):
            _resumen_admin = f"\n\n📋 Pedido en curso:\n{get_resumen_carrito(telegram_id)}"
        _msg_cliente = "Con gusto! El administrador se comunicará contigo enseguida. 😊"
        await update.message.reply_text(_msg_cliente)

        # ── Línea de contacto: @username directo si existe, ID como fallback ──
        if _username_admin:
            _contacto_linea = f"📱 @{_username_admin} _(abrí el chat directo en Telegram)_"
        else:
            _contacto_linea = f"🆔 ID: `{telegram_id}` _(sin @username — usá el botón de abajo)_"

        _msg_admin = (
            f"📞 *SOLICITUD DE CONTACTO*\n"
            f"━━━━━━━━━━━━━━━━━━━━━\n"
            f"👤 Cliente: *{_nombre_admin}*\n"
            f"{_contacto_linea}"
            f"{_resumen_admin}"
        )

        # Mostrar botón "Responderle por el bot" solo si el cliente no tiene @username.
        # Si tiene @username, el admin puede contactarlo directamente sin consumir tokens.
        if _username_admin:
            _kb_contacto = None
        else:
            _kb_contacto = InlineKeyboardMarkup([[
                InlineKeyboardButton(
                    "💬 Responderle por el bot",
                    callback_data=f"adm_msg|{telegram_id}"
                )
            ]])

        await context.bot.send_message(
            chat_id=ADMIN_CHAT_ID,
            text=_msg_admin,
            parse_mode="Markdown",
            reply_markup=_kb_contacto
        )
        log_mensaje(telegram_id, _msg_cliente, es_bot=True)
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
                # FIX Bug #client-hang: antes el bot llamaba asignar_delivery
                # directamente sin enviar ningún mensaje al cliente → el cliente
                # quedaba "colgado" sin respuesta aunque el delivery sí recibía
                # su notificación. Agregar confirmación antes de coordinar.
                await update.message.reply_text(
                    "¡Perfecto! Coordinando tu delivery ahora. "
                    "En breve te informamos. 😊"
                )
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

    # ── Intercept PRE-IA: tipo de servicio detectado en texto libre ──────────
    # FIX: antes el tipo se procesaba DESPUÉS de llamar a la IA, lo que causaba
    # que la IA generara respuestas redundantes (datos bancarios, opciones de pago,
    # "¿cómo quieres disfrutar tu pedido?" dentro del resumen, etc.).
    # Ahora si el texto menciona el tipo, lo procesamos DIRECTAMENTE sin IA.
    if estado_actual == "esperando_tipo_servicio":
        _tipo_pre = None
        if texto_norm in ("1",) or any(p in texto_norm for p in ["en el bar", "al bar", "🍺"]):
            _tipo_pre = "bar"
        elif texto_norm in ("2",) or any(p in texto_norm for p in ["para llevar", "llevar", "🥡"]):
            _tipo_pre = "llevar"
        elif texto_norm in ("3",) or any(p in texto_norm for p in ["a domicilio", "domicilio", "🛵"]):
            _tipo_pre = "domicilio"
        if _tipo_pre:
            await _procesar_tipo_servicio(context, telegram_id, _tipo_pre)
            return

    # ── Intercept PRE-IA: banco transferencia — sin fondos o quiere efectivo ──
    # FIX: cuando el cliente dice "no tengo saldo" o "quiero pagar en efectivo",
    # la IA ignoraba el problema y seguía pidiendo el banco. Este intercept maneja
    # todos los casos ANTES de llamar a la IA para evitar respuestas incorrectas
    # y el estado de garbage ("¡Listo! Nx pedido anotado").
    if estado_actual == "esperando_banco_transferencia":
        _tipo_banco_actual = pedidos_tmp.get(telegram_id, {}).get("tipo", "bar")

        # Caso 0: frase afirmativa / de cierre SIN mención de banco
        # ────────────────────────────────────────────────────────────────────
        # Bug B: cuando el cliente responde "ok", "gracias" o "listo" a la
        # pregunta del banco, la IA era llamada y generaba una despedida
        # ("Fue un placer atenderte...") porque interpretaba la frase como
        # señal de que la conversación terminó.
        # FIX: interceptamos estas frases AQUÍ y preguntamos el banco
        # directamente sin llamar a la IA en ningún momento.
        # ────────────────────────────────────────────────────────────────────
        _FRASES_AFM_BANCO = {
            "ok", "okey", "okay", "de acuerdo", "entendido", "perfecto",
            "gracias", "listo", "ya", "bien", "claro", "dale",
            "si", "sí", "oks", "esta bien", "está bien",
        }
        _texto_limpio = texto_norm.strip(".,!? ")
        if _texto_limpio in _FRASES_AFM_BANCO:
            _msg_banco_rep = (
                "¿Desde qué banco vas a transferir? 😊\n"
                "_(Pichincha, Guayaquil o Produbanco)_"
            )
            await update.message.reply_text(_msg_banco_rep, parse_mode="Markdown")
            from modules.module_users import log_mensaje as _lm
            _lm(telegram_id, _msg_banco_rep, es_bot=True)
            _guardar_sesion_bd(telegram_id)
            return

        # Caso 1: no puede transferir → ofrecer alternativa
        if any(f in texto_norm for f in FRASES_SIN_FONDOS):
            if _tipo_banco_actual == "bar":
                _msg_sf = (
                    "¡Sin problema! 😊 En el bar puedes pagar en efectivo o con De Una!.\n\n"
                    "¿Cuál prefieres?"
                )
                estados[telegram_id] = "esperando_metodo_pago_bar"
                await update.message.reply_text(_msg_sf, reply_markup=teclado_metodo_pago_bar())
            else:
                # Para llevar o domicilio: solo transferencia, pero puede cambiar a bar
                _msg_sf = (
                    "Entiendo 😊\n\n"
                    "Para pedidos para llevar y a domicilio el pago es únicamente "
                    "por transferencia bancaria.\n\n"
                    "Si lo prefieres, puedes pasar a retirar tu pedido *en el bar* "
                    "donde también puedes pagar en efectivo o con De Una!. "
                    "¿Quieres cambiar a retiro en el bar? 🍺"
                )
                await update.message.reply_text(_msg_sf, parse_mode="Markdown")
            log_mensaje(telegram_id, _msg_sf, es_bot=True)
            _guardar_sesion_bd(telegram_id)
            return

        # Caso 2: quiere pagar en efectivo o retiro en bar → cambiar tipo y ofrecer opciones
        # Guardamos que "transferencia" no está en el texto para evitar falsos positivos
        # (ej: "no quiero transferencia, prefiero en el bar" contiene "transferencia" pero quiere bar)
        if (any(f in texto_norm for f in _FRASES_CASH_EN_BAR)
                and "pichincha" not in texto_norm
                and "guayaquil" not in texto_norm
                and "produbanco" not in texto_norm):
            pedidos_tmp.setdefault(telegram_id, {})["tipo"] = "bar"
            estados[telegram_id] = "esperando_metodo_pago_bar"
            _msg_bar = "¡Perfecto! Cambiado a retiro en el bar. 😊\n\n¿Cómo prefieres pagar?"
            await update.message.reply_text(_msg_bar, reply_markup=teclado_metodo_pago_bar())
            log_mensaje(telegram_id, _msg_bar, es_bot=True)
            _guardar_sesion_bd(telegram_id)
            return

        # Caso 3: banco detectado directamente → enviar instrucciones SIN llamar a la IA.
        # FIX: antes el banco se detectaba POST-IA, lo que causaba que la IA generara un
        # mensaje de respuesta Y luego el sistema enviaba los datos bancarios → doble mensaje.
        # Ahora interceptamos pre-IA: si el cliente menciona el banco, saltamos la IA
        # completamente y enviamos los datos directamente.
        _banco_pre = None
        if any(p in texto_norm for p in ["pichincha", "banco p", "bp"]):
            _banco_pre = "pichincha"
        elif any(p in texto_norm for p in ["guayaquil", "bg", "bguayaquil", "b. guayaquil"]):
            _banco_pre = "guayaquil"
        elif any(p in texto_norm for p in ["produbanco", "produ", "produc"]):
            _banco_pre = "produbanco"

        if _banco_pre:
            _tipo_pre_bco = pedidos_tmp.get(telegram_id, {}).get("tipo", "bar")
            _datos_bco    = get_instrucciones_pago(_tipo_pre_bco, "transferencia", _banco_pre)

            # Registrar método de pago
            pedidos_tmp.setdefault(telegram_id, {})["metodo_pago"] = "transferencia"

            # ── Comprobante anticipado (Bug A) ────────────────────────────────
            # Si el cliente envió la foto antes de indicar el banco (estado
            # esperando_banco_transferencia + handle_foto), el file_id quedó
            # guardado en pedidos_tmp['comprobante_anticipado'].
            # En ese caso procesamos el comprobante directamente sin esperar
            # otra foto, evitando que el bot quede "colgado" en esperando_comprobante.
            _comprobante_anticipado = pedidos_tmp.get(telegram_id, {}).pop(
                "comprobante_anticipado", None
            )

            await update.message.reply_text(_datos_bco, parse_mode="Markdown")

            if _comprobante_anticipado:
                # Tenemos el comprobante — procesarlo sin abrir nuevo estado de espera
                await update.message.reply_text(
                    "Ya tenía tu comprobante guardado. "
                    "Lo envié al administrador para verificación. "
                    "¡En breve te confirmamos el pago! 😊"
                )
                _num_pre_bco = pedidos_tmp[telegram_id].get("numero") or generar_numero_orden()
                pedidos_tmp[telegram_id]["numero"] = _num_pre_bco
                # Importación lazy para evitar ciclo handler_media ↔ handler_texto
                from handler_media import _procesar_comprobante_con_file_id
                await _procesar_comprobante_con_file_id(
                    telegram_id, _comprobante_anticipado, context
                )
                logger.info(
                    f"[BANCO] Comprobante anticipado procesado — "
                    f"banco={_banco_pre} orden={_num_pre_bco}"
                )
            else:
                # Flujo normal: esperar foto del comprobante
                estados[telegram_id] = "esperando_comprobante"
                await update.message.reply_text(
                    "En cuanto confirme tu pago, ¡empezamos a preparar tu pedido! 😊"
                )
                _num_pre_bco = pedidos_tmp[telegram_id].get("numero") or generar_numero_orden()
                pedidos_tmp[telegram_id]["numero"] = _num_pre_bco
                context.job_queue.run_once(
                    recordatorio_comprobante, when=PAGO_ESPERA_INICIAL,
                    data={"telegram_id": telegram_id, "numero_orden": _num_pre_bco, "intento": 1},
                    name=f"recordatorio_{telegram_id}"
                )

            log_accion(telegram_id, "banco_seleccionado",
                       {"banco": _banco_pre, "tipo": _tipo_pre_bco})
            log_mensaje(telegram_id, _datos_bco, es_bot=True)
            _guardar_sesion_bd(telegram_id)
            return
        # Banco no detectado → continúa normalmente a la IA para responder la consulta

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
    # Guardia de estado: el resumen solo es válido durante la toma del pedido.
    # En estados de pago/servicio, el modelo nunca debe regenerar el resumen.
    # Sin esta guardia, un modelo que escribe "RESUMEN DE TU PEDIDO" en
    # esperando_banco_transferencia resetea todo el flujo al inicio.
    _ESTADOS_RESUMEN_VALIDO = {"conversando", "esperando_confirmacion_pedido"}
    if "RESUMEN DE TU PEDIDO" in respuesta.upper() and estado_actual in _ESTADOS_RESUMEN_VALIDO:
        numero_orden_resumen = (pedidos_tmp.get(telegram_id, {}).get("numero")
                                or generar_numero_orden())
        pedidos_tmp.setdefault(telegram_id, {})["numero"] = numero_orden_resumen

        # ── Procesar remociones/reemplazos ANTES de todo lo demás ──────────
        # Si el cliente pidió un cambio ("cambia mi pedido a la promo") y la
        # IA generó "Quité..." + "Listo!..." + el RESUMEN en el MISMO turno,
        # este bloque nunca llega al paso normal de sincronización más abajo
        # (ese código hace return antes). parsear_resumen_y_construir_carrito()
        # reconstruye el carrito desde el texto del resumen y normalmente ya
        # queda correcto solo con eso, PERO si el parseo del resumen falla
        # (parseo_ok=False), el fallback usa get_resumen_carrito() sobre el
        # carrito ACTUAL — que seguiría con el ítem viejo si no se procesa
        # la remoción aquí también. Llamada idempotente: si no hay "Quité"
        # en el texto, no hace nada.
        procesar_remociones_carrito(telegram_id, parsear_remociones_ia(respuesta))

        # ── FIX: limpiar texto de despedida que la IA incluye ANTES del resumen ──
        # Ejemplo: "¡Hasta luego José Luis!\n\nRESUMEN DE TU PEDIDO..."
        # "hasta luego" no estaba en PALABRAS_DESPEDIDA_IA, así que no se truncaba.
        # Solución: si hay texto de farewell ANTES del inicio del resumen, lo eliminamos.
        _FAREWELLS_PRE = [
            "hasta luego", "hasta pronto", "fue un placer", "adiós", "adios",
            "hasta la próxima", "hasta la proxima", "nos vemos",
        ]
        _pos_resumen_txt = respuesta.upper().find("RESUMEN DE TU PEDIDO")
        if _pos_resumen_txt > 0:
            _pre_texto = respuesta[:_pos_resumen_txt].lower()
            if any(fw in _pre_texto for fw in _FAREWELLS_PRE):
                respuesta = "📋 " + respuesta[_pos_resumen_txt:]
                logger.info(f"[RESUMEN] Eliminado farewell anterior al resumen para {telegram_id}")

        # ── FIX: truncar cualquier texto extra que la IA agrega DESPUÉS del resumen ──
        # La IA a veces agrega "¿Quieres en el bar?", opciones de pago u otras
        # preguntas después del 👇. El resumen debe terminar exactamente en 👇.
        _idx_boton = respuesta.find("👇")
        if _idx_boton > 0:
            _respuesta_truncada = respuesta[:_idx_boton + 1].strip()
            if "RESUMEN DE TU PEDIDO" in _respuesta_truncada.upper():
                respuesta = _respuesta_truncada
                logger.debug(f"[RESUMEN] Truncado después de 👇 para {telegram_id}")
        else:
            # Fallback: eliminar frases que no deben aparecer tras el resumen
            for _patron_extra in [
                "¿Quieres aquí en el bar", "¿Quieres en el bar",
                "¿Cómo vas a disfrutar", "¿Deseas realizar el pago",
                "¿Desde qué banco", "¿Desea realizar",
                "¿En el bar, para llevar",
            ]:
                _idx_extra = respuesta.find(_patron_extra)
                if _idx_extra > 0 and "RESUMEN" in respuesta[:_idx_extra].upper():
                    respuesta = respuesta[:_idx_extra].strip()
                    logger.info(f"[RESUMEN] Truncado patron extra: '{_patron_extra[:30]}'")
                    break

        # ── FIX (2026-07-16): NO reconstruir el carrito desde el texto del
        # RESUMEN si ya existe un carrito válido acumulado turno a turno.
        #
        # BUG REAL EN PRODUCCIÓN: cliente pidió "2 jugos" (1x Fresa + 1x
        # Piña, confirmados correctamente UNO A UNO durante la conversación
        # — el carrito incremental ya tenía las cantidades correctas antes
        # de llegar a este punto). Al decir "Nada más", la IA (gpt-oss-120b)
        # generó el RESUMEN DE TU PEDIDO con las cantidades DUPLICADAS
        # ("2x Jugo Natural (Fresa)", "2x Jugo Natural (Piña)" en vez de 1x
        # cada uno) — un error de aritmética del modelo, agravado porque
        # esa respuesta tuvo que reintentarse por corte de longitud
        # (finish_reason='length').
        #
        # parsear_resumen_y_construir_carrito() BORRA el carrito completo
        # y lo reconstruye confiando ciegamente en las cantidades del texto
        # de la IA — así que el error del modelo terminó duplicando los
        # ítems en el carrito REAL, no solo en el texto mostrado. El fix
        # anterior (2026-07-13) solo protegía los MONTOS por línea del
        # texto mostrado al cliente, pero esta reconstrucción ocurre ANTES
        # y sigue basando las CANTIDADES en lo que escribió la IA.
        #
        # FIX GENERAL: si el carrito acumulado turno a turno (fuente de
        # verdad incremental — ver sincronizar_carrito_desde_ia(), llamada
        # en cada turno normal más abajo) YA tiene ítems, NO se reconstruye
        # desde el texto del RESUMEN — se usa tal cual. Solo se recurre a
        # parsear_resumen_y_construir_carrito() como último recurso cuando
        # el carrito está vacío (ej. tras un reinicio del bot o alguna
        # falla real en la sincronización turno a turno).
        if not carrito_vacio(telegram_id):
            parseo_ok = True
            logger.debug(
                f"[RESUMEN] Carrito ya acumulado turno a turno para "
                f"{telegram_id} — se omite la reconstrucción desde el "
                f"texto de la IA (evita duplicar cantidades)."
            )
        else:
            parseo_ok = parsear_resumen_y_construir_carrito(telegram_id, respuesta)

        # ── RED DE SEGURIDAD: bloquear el resumen si hay ítems pendientes ──
        # ai_prompt.py instruye a la IA a NO generar el resumen con ⚠️
        # pendientes (sabor/tamaño de granizado, jugo o batido), pero el
        # modelo puede ignorarlo — visto en producción 2026-07-14 con Groq
        # Scout: un batido quedó sin sabor y aun así se generó el resumen,
        # dejando el pedido ambiguo hasta caja/cocina. Esta verificación NO
        # depende de que la IA obedezca la regla del prompt: relee el
        # carrito real (ya reconstruido por parsear_resumen_y_construir_
        # carrito() arriba) y, si algo falta, descarta el resumen de la IA
        # por completo y pide el dato directamente, sin avanzar el estado.
        _msg_bloqueo = _bloqueo_antes_de_resumen(telegram_id)
        if _msg_bloqueo:
            logger.warning(
                f"[RESUMEN-GUARD] Resumen bloqueado para {telegram_id}: "
                f"{_msg_bloqueo[:100]}..."
            )
            await update.message.reply_text(_msg_bloqueo)
            log_mensaje(telegram_id, _msg_bloqueo, es_bot=True)
            _guardar_sesion_bd(telegram_id)
            return

        # ── FIX (2026-07-09, ampliado 2026-07-13): confiar SOLO en el carrito
        # real para los montos mostrados — nunca en el texto de la IA ──────────
        #
        # BUG ORIGINAL (2026-07-09): la IA a veces genera un resumen que solo
        # lista 1 de varios ítems confirmados, o sin el "— $X.XX" reconocible,
        # y parsear_resumen_y_construir_carrito() no encuentra nada parseable
        # (devuelve False). El fix original solo reconstruía el resumen desde
        # el carrito real en ESE caso (parseo_ok=False).
        #
        # BUG NUEVO (2026-07-13, visto con GLM-4.7-Flash): el parseo puede
        # tener ÉXITO (encuentra cantidad + nombre correctos por línea) pero el
        # MONTO que la IA escribió en esa misma línea puede estar mal —
        # ejemplo real: "2x Empanada de Verde de Guariche — $3.00" cuando el
        # precio real es $0.75 c/u = $1.50. parsear_resumen_y_construir_carrito()
        # IGNORA ese monto al reconstruir el carrito (usa el precio real del
        # catálogo), así que el TOTAL final salía bien ($9.50) — pero como el
        # bloque de ítems nunca se regeneraba cuando parseo_ok=True, la línea
        # con el monto INVENTADO por la IA se le mostraba igual al cliente,
        # generando una discrepancia visible entre la línea y el total.
        #
        # FIX GENERAL: si el carrito quedó con ítems (sin importar si el
        # parseo tuvo éxito o no), el bloque de ítems SIEMPRE se regenera desde
        # get_resumen_carrito() — que calcula cada subtotal desde el precio
        # real del catálogo — en vez de confiar en cualquier número que haya
        # escrito la IA. Esto es independiente del proveedor de IA: cualquier
        # modelo puede fallar una multiplicación simple algún día.
        if not carrito_vacio(telegram_id):
            respuesta = (
                get_resumen_carrito(telegram_id, numero_orden_resumen)
                + "\n\n¿Todo correcto? Confirma tu pedido con el botón de abajo. 👇"
            )
            if not parseo_ok:
                logger.warning(
                    f"[RESUMEN] Texto de IA sin ítems parseables — reconstruyendo "
                    f"desde el carrito real para {telegram_id}."
                )
            else:
                logger.debug(
                    f"[RESUMEN] Bloque de ítems regenerado desde el carrito real "
                    f"para {telegram_id} (montos de la IA descartados por seguridad)."
                )
        elif not parseo_ok:
            logger.warning(
                f"[RESUMEN] Texto de IA sin ítems parseables y carrito vacío "
                f"para {telegram_id} — se muestra el texto de la IA tal cual."
            )

        # Aplicar formato correcto de totales (con o sin descuento) —
        # siempre recalculado desde el carrito real, nunca desde el texto
        # de la IA.
        respuesta = _forzar_formato_promo_en_resumen(telegram_id, respuesta)

        estados[telegram_id] = "esperando_confirmacion_pedido"
        await _send_safe(update.message.reply_text(
            respuesta,
            reply_markup=teclado_acepto_pedido(numero_orden_resumen, telegram_id)
        ))
        _guardar_sesion_bd(telegram_id)
        return

    # ── SAFETY NET: IA generó despedida sin resumen ───────────────────────
    # esperando_tipo_servicio se elimina: en ese estado los botones ya están
    # visibles en el chat. Si la IA genera una despedida errónea, la safety net
    # NO debe intentar regenerar el resumen (causaba el loop de "3 veces la misma pregunta").
    _ESTADOS_CONVERSACIONALES = {
        "conversando", "esperando_confirmacion_pedido"
    }
    # FIX: "hasta luego" no estaba en PALABRAS_DESPEDIDA_IA así que el safety net
    # no lo detectaba. Ampliamos la detección aquí localmente sin modificar la constante
    # (que tiene otro uso en _limpiar_despedida_prematura).
    _FAREWELLS_SAFETY = list(PALABRAS_DESPEDIDA_IA) + [
        "hasta luego", "adiós", "adios", "hasta la vista",
    ]
    _es_despedida_sin_resumen = (
        estado_actual in _ESTADOS_CONVERSACIONALES
        and "RESUMEN DE TU PEDIDO" not in respuesta.upper()
        and any(f in respuesta.lower() for f in _FAREWELLS_SAFETY)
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
                parseo_ok_sn = parsear_resumen_y_construir_carrito(telegram_id, respuesta_resumen)

                # Misma red de seguridad que el RESUMEN FINAL normal — ver
                # comentario detallado ahí. Si el resumen regenerado sigue
                # teniendo ítems pendientes, no lo mostramos; pedimos el
                # dato directamente en vez de dejar avanzar un pedido
                # ambiguo.
                _msg_bloqueo_sn = _bloqueo_antes_de_resumen(telegram_id)
                if _msg_bloqueo_sn:
                    logger.warning(
                        f"[RESUMEN-GUARD][SAFETY NET] Resumen bloqueado para "
                        f"{telegram_id}: {_msg_bloqueo_sn[:100]}..."
                    )
                    await update.message.reply_text(_msg_bloqueo_sn)
                    log_mensaje(telegram_id, _msg_bloqueo_sn, es_bot=True)
                    _guardar_sesion_bd(telegram_id)
                    return

                # Mismo criterio que en el RESUMEN FINAL normal: si el
                # carrito quedó con ítems, el bloque de ítems SIEMPRE se
                # regenera desde get_resumen_carrito() — nunca se confía en
                # los montos por línea que haya escrito la IA, tenga o no
                # éxito el parseo. Ver comentario detallado más arriba.
                if not carrito_vacio(telegram_id):
                    respuesta_resumen = (
                        get_resumen_carrito(telegram_id, numero_orden_sn)
                        + "\n\n¿Todo correcto? Confirma tu pedido con el botón de abajo. 👇"
                    )
                    if not parseo_ok_sn:
                        logger.warning(
                            f"[SAFETY NET] Resumen regenerado sin ítems parseables — "
                            f"reconstruyendo desde el carrito real para {telegram_id}."
                        )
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
        # Procesar remociones/reemplazos ANTES de agregar — ver ai_prompt.py
        # "REGLA DE CAMBIO / REEMPLAZO DE ÍTEMS". Sin este paso, un cambio
        # como "cambia mi pedido a la promo" deja tanto el ítem viejo como
        # el nuevo en el carrito (bug real: 2x Grande + 2x Pequeña juntas).
        _remociones = parsear_remociones_ia(respuesta)
        if _remociones:
            procesar_remociones_carrito(telegram_id, _remociones)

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
    # FIX: búsqueda case-insensitive para capturar tanto el nuevo listado de categorías
    # ("Granizados", "Empanadas"…) como el menú completo con precios ("$", "EMPANADAS"…).
    _resp_upper = respuesta.upper()
    _es_menu = any(p in _resp_upper for p in ["$", "GRANIZADOS", "MICHELADAS", "JUGOS",
                                               "BATIDOS", "EMPANADAS", "TOSTADAS", "BEBIDAS",
                                               "CATEGOR"])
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

    # ── Imagen de producto o de categoría ────────────────────────────────
    # 1. Si el cliente preguntó por un producto específico → imagen del producto.
    # 2. Si la IA mostró un listado de menú de categoría → imagen representativa.
    # Solo se envía UNA imagen por turno para no saturar el chat.
    ruta_imagen = detectar_imagen(texto)
    if ruta_imagen:
        try:
            with open(ruta_imagen, "rb") as img:
                await update.message.reply_photo(photo=img)
            logger.info(f"[IMAGEN] Enviada: {ruta_imagen}")
        except Exception as e:
            logger.error(f"[IMAGEN] Error al enviar imagen: {e}")
    elif estado_actual not in _ESTADOS_SIN_SYNC and estado_actual != "despedida":
        # Carrusel de fotos cuando la IA muestra el menú de una categoría
        categoria_carrusel = _detectar_categoria_carrusel(texto, respuesta)
        if categoria_carrusel:
            try:
                await _enviar_carrusel(update, context, categoria_carrusel)
            except Exception as e:
                logger.error(f"[CARRUSEL] Error enviando '{categoria_carrusel}': {e}")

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
            # ── FIX (2026-07-16): aplicar el descuento de promo también en
            # el mensaje de pago en efectivo — antes solo transferencia/QR
            # (handler_media.py) lo calculaba. Ver formatear_total_con_
            # promo() en module_marketing.py para el detalle del bug.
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
            await update.message.reply_text(
                "En cuanto confirme tu pago, ¡empezamos a preparar tu pedido! 😊"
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
            await update.message.reply_text(
                "En cuanto confirme tu pago, ¡empezamos a preparar tu pedido! 😊"
            )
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
                # FIX Bug #client-hang (POST-IA): ídem que el fix PRE-IA —
                # avisar al cliente antes de llamar asignar_delivery.
                await update.message.reply_text(
                    "¡Perfecto! Coordinando tu delivery. En breve te informamos. 😊"
                )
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
