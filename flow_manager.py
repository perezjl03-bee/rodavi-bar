# flow_manager.py — Estado compartido, constantes, teclados y helpers async — RODAVI BAR
#
# PROPÓSITO: único lugar donde viven los dicts mutables de sesión en memoria.
# Al importar con "from flow_manager import historiales, estados, pedidos_tmp",
# Python pasa la referencia del dict — las mutaciones (estados[k] = v) se
# propagan a todos los módulos que lo importan. Sin estado duplicado.
#
# IMPORTADO POR: handler_texto.py, handler_botones.py, handler_media.py, main_bot.py

import sys
import os
import json
import asyncio
import logging
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from telegram import InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import ContextTypes
from telegram.error import TimedOut as TelegramTimedOut, NetworkError

from config import (ADMIN_CHAT_ID, PAGO_ESPERA_INICIAL, PAGO_RECORDATORIO,
                    PAGO_MAX_INTENTOS, DESPACHO_RECORDATORIO, MEDIA_PATH)
from modules.module_database import (guardar_sesion, get_sesion, eliminar_sesion,
                                      get_historial_conversacion)
from modules.module_users import get_or_create_user
from modules.module_orders import generar_numero_orden, crear_pedido, get_pedido
from modules.module_payments import get_opciones_pago_texto
from modules.module_cart import (iniciar_carrito, get_carrito, get_total,
                                  get_resumen_carrito, agregar_item as _cart_agregar)
from modules.module_security import log_accion

# Importación lazy para evitar ciclo: module_ai_waiter → flow_manager (si algún día)
def _limpiar_cache_ia():
    """Limpia el caché de compresión de historial al iniciar nueva sesión."""
    try:
        from modules.module_ai_waiter import limpiar_cache_compresion
        limpiar_cache_compresion()
    except Exception:
        pass  # No interrumpir el flujo si falla


def _limpiar_estado_marketing(telegram_id: str) -> None:
    """
    Resetea el estado de marketing (promo y upsell mostrados) al iniciar nueva sesión.

    BUG RAÍZ: _promo_mostrada y _upsell_mostrado son sets/dicts a nivel de módulo en
    module_marketing.py. Sin esta limpieza, el estado de la sesión anterior persiste en
    memoria → la promo y el upsell nunca se muestran a partir de la 2da sesión del mismo
    cliente en la misma ejecución del bot (aunque el cliente haga /start).

    Usa importación lazy (igual patrón que _limpiar_cache_ia) para evitar ciclo de
    importación: module_marketing.py importa 'estados' de flow_manager.py.
    """
    try:
        from modules.module_marketing import registrar_sesion_marketing
        registrar_sesion_marketing(telegram_id)
    except Exception:
        pass  # No interrumpir el flujo si module_marketing no está disponible

logger = logging.getLogger(__name__)


# ─────────────────────────────────────────────
# ESTADO COMPARTIDO EN MEMORIA
# Dicts mutables — las referencias se comparten con todos los handlers.
# ─────────────────────────────────────────────

historiales: dict = {}   # {telegram_id: [{role, content}, ...]}   — contexto para Groq
estados:     dict = {}   # {telegram_id: str}                       — estado del flujo
pedidos_tmp: dict = {}   # {telegram_id: dict}                      — datos del pedido activo


# ─────────────────────────────────────────────
# CONSTANTES
# ─────────────────────────────────────────────

FRASES_ADMIN = [
    "hablar con el administrador", "hablar con admin",
    "comunicarme con el administrador", "quiero hablar con el admin",
    "necesito hablar con el administrador", "contactar al administrador"
]
FRASES_DESPEDIDA = [
    "gracias", "ok", "okey", "hasta luego", "bye", "chao",
    "de acuerdo", "entendido", "listo", "perfecto", "bien",
    "esta bien", "no hay problema", "claro"
]
FRASES_SALUDO = [
    # ── Universales ────────────────────────────────────────────────────────
    "hola", "buenas", "buenos dias", "buenas tardes", "buenas noches",
    "hey", "hi", "saludos", "buen dia", "que tal", "como estan",
    # ── Ecuatorianos coloquiales ───────────────────────────────────────────
    "oe",                          # informal, muy usado en Ecuador
    "alo", "aló",                  # saludo telefónico usado a diario
    "que mas", "qué más",          # equivale a "what's up" en Ecuador
    "que hay", "qué hay",          # ídem
    "como estas", "cómo estás",    # saludo personal directo
    "como te va", "cómo te va",    # casual costeño / serrano
    "como le va", "cómo le va",    # formal serrano
    "buenazo",                     # variante entusiasta de "buenas"
    # ── Inicio explícito de sesión ─────────────────────────────────────────
    "nuevo pedido", "empezar", "reiniciar",
]
FRASES_CONFIRMACION = [
    "si", "sí", "si es", "si la misma", "misma direccion", "misma dirección",
    "correcta", "es correcta", "esa misma", "esa", "mismo lugar"
]
FRASES_CIERRE_PEDIDO = [
    "nada mas", "nada más", "con eso esta", "con eso está", "eso es todo",
    "solo eso", "eso nomas", "eso nomás", "ya es todo", "es todo",
    "ya no quiero nada", "eso seria todo", "eso sería todo",
    "no quiero nada mas", "no quiero nada más", "eso es lo que quiero",
    "con eso me alcanza", "nada más gracias", "nada mas gracias",
    "ya es todo gracias", "ya es todo, gracias", "con eso está bien",
    "eso nomás gracias", "con eso nomás", "con eso nomás gracias",
    "hasta ahí", "hasta ahi", "no más", "no mas", "suficiente",
    "ya no quiero mas", "ya no quiero más", "con eso ya",
    "eso sería", "eso seria", "ya terminé", "ya termine",
    "listo gracias", "listo, gracias", "eso es todo gracias",
    "no quiero mas nada", "no quiero más nada",
    "listo", "ok listo", "ya listo",
]

MSG_PEDIR_DATOS_DOMICILIO = (
    "Para coordinar tu delivery necesito los siguientes datos:\n\n"
    "1. Nombre completo\n"
    "2. Cedula (para facturacion)\n"
    "3. Direccion exacta con una referencia cercana\n\n"
    "Enviame todo en un solo mensaje, por favor."
)
MSG_PEDIR_UBICACION = (
    "Perfecto! Ahora comparte tu ubicacion desde Telegram para que el repartidor "
    "llegue exactamente donde estas.\n\n"
    "Presiona el clip 📎 -> Ubicacion -> Enviar mi ubicacion actual"
)

# ── Mensajes del flujo de facturación paso a paso ────────────────────────────
MSG_INICIO_FACTURACION = (
    "🔒 Necesito tus datos para la entrega. Los guardaremos de forma confidencial "
    "y no te los volveremos a pedir.\n\n"
    "*DATOS PARA FACTURACIÓN*\n\n"
    "Por favor escribe tu *Nombre completo:*"
)
MSG_PEDIR_CEDULA = "Gracias 😊 Ahora escribe tu *Cédula de identidad:* (10 dígitos)"
MSG_CEDULA_INVALIDA = (
    "La cédula debe tener exactamente 10 dígitos numéricos.\n"
    "Por favor vuelve a escribirla:"
)
MSG_PEDIR_DIR_FACTURACION = "Escribe tu *Dirección de facturación:* (calle, número, ciudad)"
MSG_PEDIR_TELEFONO = "Escribe tu *Teléfono:*"
MSG_PEDIR_CORREO = "Escribe tu *Correo electrónico:*"
MSG_PEDIR_DIR_ENTREGA = (
    "✅ Datos guardados!\n\n"
    "Ahora dame los datos para la entrega del pedido:\n\n"
    "*Dirección con una referencia:*\n"
    "_(Ejemplo: Av. Principal 456, frente a la farmacia Cruz Azul)_"
)
MSG_NUEVA_DIR_ENTREGA = (
    "Escribe la nueva *Dirección de entrega con una referencia:*\n"
    "_(Ejemplo: Calle 5 de Junio 123, junto al parque central)_"
)

# Estados que vale persistir (pedido activo en curso)
_ESTADOS_PERSISTIBLES = {
    "esperando_confirmacion_pedido",
    "esperando_tipo_servicio",
    "esperando_zona_delivery",          # verificación zona/horario delivery
    "esperando_metodo_pago_bar",
    "esperando_banco_transferencia",
    "esperando_comprobante",
    "pago_verificando",
    "esperando_datos_domicilio",
    "seleccionando_direccion",
    "esperando_ubicacion",
    "pedido_completo",
    "evaluando",
    "delivery_activo",
    "esperando_precio_delivery",  # repartidor que aceptó entrega y espera enviar precio
    # Estados del nuevo flujo de facturación/entrega paso a paso
    "domicilio_fact_nombre",
    "domicilio_fact_cedula",
    "domicilio_fact_dir_fact",
    "domicilio_fact_telefono",
    "domicilio_fact_correo",
    "domicilio_confirmar_fact",
    "domicilio_dir_entrega",
}

# Palabras de despedida que la IA no debería generar antes del resumen
PALABRAS_DESPEDIDA_IA = [
    "fue un placer", "hasta pronto", "hasta la próxima", "hasta la proxima",
    "que tengas un buen", "cuídate", "cuidate", "nos vemos",
    "vuelve pronto", "espero verte pronto", "gracias por visitarnos",
    "ha sido un placer", "gracias por elegir rodavi",
]

# Mapa de palabras clave → imagen del producto
IMAGENES = {
    "michelada tradicional": "michelada_tradicional.jpg",
    "tradicional grande":    "michelada_tradicional.jpg",
    "tradicional pequeña":   "michelada_tradicional.jpg",
    "michelada rusa":        "michelada_rusa.jpg",
    "rusa":                  "michelada_rusa.jpg",
    "michelada glacial":     "michelada_glacial.jpg",
    "glacial":               "michelada_glacial.jpg",
    "luna azul":             "michelada_luna_azul.jpg",
    "michelada luna azul":   "michelada_luna_azul.jpg",
    "luna morada":           "michelada_luna_morada.jpg",
    "michelada luna morada": "michelada_luna_morada.jpg",
    "sin alcohol":           "michelada_sin_alcohol.jpg",
    "michelada sin alcohol": "michelada_sin_alcohol.jpg",
    "granizado coco":        "granizado_coco.jpg",
    "granizado fresa":       "granizado_fresa.jpg",
    "granizado mango":       "granizado_mango.jpg",
    "granizado piña":        "granizado_piña.jpg",
    "granizado pina":        "granizado_piña.jpg",
    "granizado maracuya":    "granizado_maracuya.jpg",
    "granizado maracuyá":    "granizado_maracuya.jpg",
    "granizado mora":        "granizado_mora.jpg",
    "granizado guanabana":   "granizado_guanabana.jpg",
    "granizado guanábana":   "granizado_guanabana.jpg",
    "granizado cafe":        "granizado_cafe.jpg",
    "granizado café":        "granizado_cafe.jpg",
    "granizado chocolate":   "granizado_chocolate.jpg",
    "granizado tamarindo":   "granizado_tamarindo.jpg",
    "granizado":             "granizado_mango.jpg",
    "jugo":                  "Jugo.JPG",
    "jugo natural":          "Jugo.JPG",
    "batido":                "Batido.JPG",
    "batido con leche":      "Batido.JPG",
    "batido con yogurt":     "Batido.JPG",
    "cafe caliente":         "Taza_cafe.png",
    "cafe":                  "Taza_cafe.png",
    "chocolate caliente":    "Taza_chocolate.jpg",
    "chocolate":             "Taza_chocolate.jpg",
    "te caliente":           "taza_te.jpg",
    "te":                    "taza_te.jpg",
    "empanada hawaiana":              "empanada_hawaiana.jpg",
    "empanada de queso":              "empanada_queso.jpg",
    "empanada queso":                 "empanada_queso.jpg",
    "empanada de verde de guariche":  "empanada_verde_guariche.jpg",
    "empanada verde de guariche":     "empanada_verde_guariche.jpg",
    "verde de guariche":              "empanada_verde_guariche.jpg",
    "guariche":                       "empanada_verde_guariche.jpg",
    "empanada de verde de pollo":     "empanada_verde_pollo.jpg",
    "empanada verde de pollo":        "empanada_verde_pollo.jpg",
    "verde de pollo":                 "empanada_verde_pollo.jpg",
    "empanada":                       "empanada_hawaiana.jpg",
    "tostada":               "Tostada.jpg",
}
PREGUNTAS_IMAGEN = [
    "que tiene", "que lleva", "como es", "que ingredientes", "cuales son",
    "que es la", "que es el", "de que es", "como esta hecha", "como esta hecho",
    "me puedes decir", "cuentame", "explicame", "que contiene",
    "que trae", "que le ponen", "como se prepara", "muestrame", "muéstrame",
    "tienes foto", "puedo ver", "y la", "y el", "y esa", "y ese",
]


# ─────────────────────────────────────────────
# UTILIDADES
# ─────────────────────────────────────────────

def resolver_ruta_imagen(nombre_archivo: str) -> str | None:
    """
    Devuelve la ruta completa del archivo en MEDIA_PATH, tolerando variaciones
    de extensión (.jpg/.jpeg/.png, mayúsculas/minúsculas).

    CORRECCIÓN GENERAL (2026-07-05): el nombre configurado en el código
    (ej. 'coctel_margarita.jpg') puede no coincidir exactamente con la
    extensión real del archivo subido por el administrador a
    media/menu_images/ (ej. subió '.jpeg' en vez de '.jpg'). Antes esto
    hacía que la imagen simplemente no se enviara — sin aviso claro más
    allá de un log de advertencia. Ahora se prueban las variantes de
    extensión más comunes antes de darlo por no encontrado.

    Usado por detectar_imagen() (fotos de producto) y por
    _enviar_carrusel() en handler_texto.py (carrusel por categoría).
    """
    ruta_exacta = MEDIA_PATH + nombre_archivo
    if os.path.exists(ruta_exacta):
        return ruta_exacta
    base, _ext = os.path.splitext(nombre_archivo)
    for ext in (".jpg", ".jpeg", ".png", ".JPG", ".JPEG", ".PNG", ".Jpeg", ".Jpg"):
        candidato = MEDIA_PATH + base + ext
        if os.path.exists(candidato):
            return candidato
    return None


def detectar_imagen(texto: str) -> str | None:
    """Devuelve ruta de imagen si el mensaje pregunta por un producto específico."""
    import re as _re
    texto_norm = texto.lower().strip()
    es_informativa = any(p in texto_norm for p in PREGUNTAS_IMAGEN)
    if not es_informativa:
        if _re.match(r'^(y|también|tambien)\s+(la|el|esa|ese|las|los)\s+\S', texto_norm):
            es_informativa = True
    if not es_informativa:
        return None
    for clave in sorted(IMAGENES.keys(), key=lambda x: len(x), reverse=True):
        if clave in texto_norm:
            ruta = resolver_ruta_imagen(IMAGENES[clave])
            if ruta:
                return ruta
            logger.warning(f"[IMAGEN] Archivo no encontrado (ni variantes de extensión): {IMAGENES[clave]}")
            return None
    return None


# Imagen representativa por categoría de menú — usada cuando el cliente
# pide ver toda una sección (ej: "menu micheladas", "ver los granizados").
# La llave es el keyword que se busca en el texto del cliente (normalizado).
_IMAGENES_CATEGORIA: dict[str, str] = {
    "michelada":   "michelada_tradicional.jpg",
    "granizado":   "granizado_mango.jpg",
    "jugo":        "Jugo.JPG",
    "batido":      "Batido.JPG",
    "empanada":    "empanada.jpg",
    "tostada":     "Tostada.jpg",
    "cafe":        "Taza_cafe.png",
    "chocolate":   "Taza_chocolate.jpg",
    "te caliente": "taza_te.jpg",
}

# Frases que indican solicitud de menú de categoría (no pregunta sobre un producto específico)
_FRASES_MENU_CATEGORIA = [
    "menu", "menú", "carta", "ver las", "ver los", "ver el menu", "ver el menú",
    "que tienen de", "qué tienen de", "cuales son", "cuáles son",
    "tienen micheladas", "tienen granizados", "tienen jugos", "tienen batidos",
    "tienen empanadas", "tienen tostadas", "cuánto cuesta", "cuanto cuesta",
    "que bebidas", "qué bebidas", "que comidas", "qué comidas",
]


def detectar_imagen_categoria(texto: str, respuesta_ia: str = "") -> str | None:
    """
    Devuelve la ruta de la imagen representativa de una categoría cuando el
    cliente pide ver el menú de esa sección completa.

    A diferencia de detectar_imagen() — que requiere que el cliente haga una
    pregunta informativa sobre un producto específico — esta función activa
    cuando el cliente pide el listado de una categoría:
        "menú de micheladas", "ver los granizados", "que jugos tienen", etc.

    Para evitar enviar imágenes en cualquier mensaje que contenga un nombre
    de categoría, la función SOLO activa si:
        1. La respuesta de la IA parece un listado de menú (tiene ≥ 2 precios).
        2. El texto del cliente contiene una frase de solicitud de menú O el
           texto contiene solo el nombre de la categoría (ej: "micheladas").

    Retorna None si no aplica o si el archivo de imagen no existe.
    """
    import re as _re_cat
    texto_norm = texto.lower().strip()
    resp_norm  = respuesta_ia.lower()

    # La respuesta debe parecer un menú (al menos 2 precios en formato $X.XX)
    if len(_re_cat.findall(r'\$\d+[\.,]\d+', resp_norm)) < 2:
        return None

    # ── Detectar solicitud de categoría en el texto del cliente ───────────
    es_solicitud_menu = any(f in texto_norm for f in _FRASES_MENU_CATEGORIA)

    # Si el texto no tiene frases de solicitud, verificar que sea solo la
    # categoría (ej: "micheladas" a secas)
    if not es_solicitud_menu:
        # Permitir solo si el texto es muy corto y coincide con una categoría
        if len(texto_norm.split()) > 3:
            return None

    # ── Buscar qué categoría pidió el cliente ─────────────────────────────
    for keyword, imagen in _IMAGENES_CATEGORIA.items():
        if keyword in texto_norm:
            ruta = MEDIA_PATH + imagen
            if os.path.exists(ruta):
                logger.debug(f"[IMAGEN-CAT] Enviando imagen de categoría '{keyword}': {imagen}")
                return ruta
            logger.warning(f"[IMAGEN-CAT] Archivo no encontrado: {ruta}")
            return None

    return None


async def _send_safe(coro, intentos: int = 3, espera: float = 3.0):
    """Ejecuta una coroutine de envío con reintentos ante timeout de Telegram."""
    for intento in range(1, intentos + 1):
        try:
            return await coro
        except (TelegramTimedOut, NetworkError) as e:
            if intento == intentos:
                logger.error(f"[SEND_SAFE] Falló tras {intentos} intentos: {e}")
                raise
            logger.warning(f"[SEND_SAFE] Timeout intento {intento}/{intentos}, reintentando en {espera}s...")
            await asyncio.sleep(espera)


# ─────────────────────────────────────────────
# GESTIÓN DE SESIÓN
# ─────────────────────────────────────────────

def nueva_sesion(telegram_id: str):
    """Reinicia el estado en memoria y elimina la sesión persistida en BD."""
    historiales[telegram_id] = []
    estados[telegram_id]     = "conversando"
    pedidos_tmp[telegram_id] = {}
    iniciar_carrito(telegram_id)
    eliminar_sesion(telegram_id)
    _limpiar_cache_ia()             # liberar caché de compresión de historial
    _limpiar_estado_marketing(telegram_id)  # resetear promo y upsell de sesión anterior


def _guardar_sesion_bd(telegram_id: str) -> None:
    """Persiste el estado actual en BD si el estado es significativo."""
    estado_actual = estados.get(telegram_id, "conversando")
    pedido_actual = pedidos_tmp.get(telegram_id, {})
    if estado_actual not in _ESTADOS_PERSISTIBLES and not pedido_actual.get("numero"):
        return
    try:
        pedido_json = json.dumps(pedido_actual, default=str)
    except Exception:
        pedido_json = "{}"
    guardar_sesion(telegram_id, estado_actual, pedido_json)


def _restaurar_sesion_si_necesario(telegram_id: str) -> None:
    """Restaura estado desde BD si el bot se reinició y no hay datos en memoria."""
    if telegram_id in estados:
        return
    sesion = get_sesion(telegram_id)
    if not sesion:
        return
    estados[telegram_id] = sesion["estado"]
    try:
        pedidos_tmp[telegram_id] = json.loads(sesion["pedido_tmp"])
    except Exception:
        pedidos_tmp[telegram_id] = {}
    historiales[telegram_id] = get_historial_conversacion(telegram_id, limite=6)
    numero_orden = pedidos_tmp[telegram_id].get("numero")
    if numero_orden:
        pedido_bd = get_pedido(numero_orden)
        if pedido_bd and pedido_bd.get("items"):
            try:
                items = json.loads(pedido_bd["items"])
                iniciar_carrito(telegram_id)
                for item in items:
                    _cart_agregar(
                        telegram_id,
                        item.get("nombre", ""),
                        float(item.get("precio", 0)),
                        int(item.get("cantidad", 1)),
                        item.get("categoria", ""),
                        item.get("sabor")
                    )
            except Exception as e:
                logger.error(f"[SESION] Error restaurando carrito de {telegram_id}: {e}")
    logger.info(f"[SESION] Restaurada → {telegram_id}: estado='{sesion['estado']}' "
                f"orden='{pedidos_tmp[telegram_id].get('numero', 'ninguna')}'")


def _restaurar_pedido_tmp(telegram_cliente: str, numero_orden: str) -> dict:
    """Garantiza que pedidos_tmp tiene el campo 'tipo' correcto (recupera desde BD si falta)."""
    if pedidos_tmp.get(telegram_cliente, {}).get("tipo"):
        return pedidos_tmp[telegram_cliente]
    logger.info(f"[RESTAURAR] pedidos_tmp sin 'tipo' para {telegram_cliente}, "
                f"recuperando orden {numero_orden} desde BD...")
    pedido_bd = get_pedido(numero_orden)
    if not pedido_bd:
        logger.warning(f"[RESTAURAR] Orden {numero_orden} no encontrada en BD.")
        pedidos_tmp.setdefault(telegram_cliente, {})
        return pedidos_tmp[telegram_cliente]
    pedidos_tmp[telegram_cliente] = {
        "numero":      pedido_bd.get("numero_orden") or numero_orden,
        "tipo":        pedido_bd.get("tipo") or "bar",
        "total":       pedido_bd.get("total") or 0,
        "metodo_pago": pedido_bd.get("metodo_pago") or "efectivo",
        "estado":      pedido_bd.get("estado") or "pendiente",
    }
    estado_bd = pedido_bd.get("estado") or ""
    if estado_bd == "pago_confirmado":
        estados[telegram_cliente] = "pedido_completo"
    elif estado_bd in ("pendiente", "esperando_pago"):
        estados[telegram_cliente] = "pago_verificando"
    tipo_restaurado = pedidos_tmp[telegram_cliente]["tipo"]
    logger.info(f"[RESTAURAR] OK — tipo='{tipo_restaurado}' estado='{estado_bd}' para {telegram_cliente}")
    return pedidos_tmp[telegram_cliente]


# ─────────────────────────────────────────────
# TECLADOS INLINE
# ─────────────────────────────────────────────

def teclado_confirmar_pago(numero_orden, telegram_id):
    return InlineKeyboardMarkup([[
        InlineKeyboardButton("Confirmado",
                             callback_data=f"pago_ok|{numero_orden}|{telegram_id}"),
        InlineKeyboardButton("Error en pago",
                             callback_data=f"pago_error|{numero_orden}|{telegram_id}")
    ]])


def teclado_confirmar_despacho(numero_orden, telegram_id):
    return InlineKeyboardMarkup([[
        InlineKeyboardButton("Pedido despachado",
                             callback_data=f"despachado|{numero_orden}|{telegram_id}")
    ]])


def teclado_calificacion(categoria: str, numero_orden: str, telegram_id: str):
    estrellas = ["⭐", "⭐⭐", "⭐⭐⭐", "⭐⭐⭐⭐", "⭐⭐⭐⭐⭐"]
    botones   = [
        InlineKeyboardButton(
            estrellas[i],
            callback_data=f"eval_{categoria}|{i+1}|{numero_orden}|{telegram_id}"
        )
        for i in range(5)
    ]
    return InlineKeyboardMarkup([botones])


def teclado_acepto_pedido(numero_orden: str, telegram_id: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([[
        InlineKeyboardButton(
            "✅ Confirmar pedido",
            callback_data=f"pedido_aceptado|{numero_orden}|{telegram_id}"
        )
    ]])


def teclado_tipo_servicio():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🍺 En el bar",    callback_data="tipo_servicio|bar")],
        [InlineKeyboardButton("🥡 Para llevar",  callback_data="tipo_servicio|llevar")],
        [InlineKeyboardButton("🛵 A domicilio",  callback_data="tipo_servicio|domicilio")],
    ])


def teclado_zonas_delivery() -> InlineKeyboardMarkup:
    """
    Botones de parroquia para verificar cobertura y horario del delivery.

    Horarios por zona:
        Tosagua (Centro)                 → 14:00 – 22:00
        La Estancilla / Bachillero / Otros → 14:00 – 19:00
    """
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🏘️ La Estancilla", callback_data="zona_delivery|la_estancilla")],
        [InlineKeyboardButton("🏘️ Bachillero",    callback_data="zona_delivery|bachillero")],
        [InlineKeyboardButton("🏙️ Tosagua",       callback_data="zona_delivery|tosagua")],
        [InlineKeyboardButton("📍 Otros",          callback_data="zona_delivery|otros")],
    ])


def teclado_metodo_pago_bar():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("💵 Efectivo",               callback_data="metodo_pago_bar|efectivo")],
        [InlineKeyboardButton("🏦 Transferencia bancaria",  callback_data="metodo_pago_bar|transferencia")],
        [InlineKeyboardButton("📱 De Una! (QR Pichincha)",  callback_data="metodo_pago_bar|deuna")],
    ])


def teclado_confirmar_facturacion():
    """Teclado para confirmar o editar los datos de facturación."""
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("✅ Confirmar datos", callback_data="fact_ok")],
        [InlineKeyboardButton("✏️ Corregir datos",  callback_data="fact_editar")],
    ])


# ─────────────────────────────────────────────
# HELPERS ASYNC — EVALUACIONES
# ─────────────────────────────────────────────

async def enviar_pregunta_evaluacion(context, telegram_id: str,
                                     numero_orden: str, categoria: str):
    preguntas = {
        "producto": "Como calificas nuestros productos en este pedido?",
        "servicio": "Como calificas la atencion que recibiste?",
        "delivery": "Como calificas el servicio de delivery?"
    }
    pregunta = preguntas.get(categoria, "")
    await context.bot.send_message(
        chat_id=int(telegram_id),
        text=pregunta,
        reply_markup=teclado_calificacion(categoria, numero_orden, telegram_id)
    )


# ─────────────────────────────────────────────
# JOBS — RECORDATORIOS PERIÓDICOS
# ─────────────────────────────────────────────

async def recordatorio_comprobante(context: ContextTypes.DEFAULT_TYPE):
    """Recordatorio periódico para pagos pendientes (efectivo o transferencia)."""
    data         = context.job.data
    telegram_id  = data["telegram_id"]
    numero_orden = data["numero_orden"]
    intento      = data["intento"]

    if estados.get(telegram_id) != "pago_verificando":
        return

    metodo = pedidos_tmp.get(telegram_id, {}).get("metodo_pago", "transferencia")

    if intento >= PAGO_MAX_INTENTOS:
        msg_pendiente = (
            f"Tu pedido {numero_orden} quedo pendiente porque no pudimos "
            f"confirmar tu pago en efectivo.\n\n"
            f"Cuando quieras retomarlo escribe /start. "
            f"O si necesitas ayuda escribe: hablar con el administrador"
        ) if metodo == "efectivo" else (
            f"Tu pedido {numero_orden} quedo pendiente porque no recibimos "
            f"el comprobante de pago.\n\n"
            f"Cuando quieras retomarlo escribe /start. "
            f"O si necesitas ayuda escribe: hablar con el administrador"
        )
        await context.bot.send_message(chat_id=int(telegram_id), text=msg_pendiente)
        await context.bot.send_message(
            chat_id=ADMIN_CHAT_ID,
            text=(f"⚠️ Pedido {numero_orden} cancelado por falta de confirmación de pago.\n"
                  f"Método: {metodo} | Cliente ID: {telegram_id}")
        )
        estados[telegram_id] = "conversando"
        return

    if metodo == "efectivo":
        await context.bot.send_message(
            chat_id=int(telegram_id),
            text=(f"Hola! Tu pedido {numero_orden} sigue esperando confirmacion de pago. 😊\n\n"
                  f"Recuerda acercarte a la barra y pagar al administrador para que "
                  f"empecemos a preparar tu pedido.")
        )
        resumen = get_resumen_carrito(telegram_id, numero_orden)
        await context.bot.send_message(
            chat_id=ADMIN_CHAT_ID,
            text=(f"💵 RECORDATORIO — PAGO EN EFECTIVO PENDIENTE\n"
                  f"━━━━━━━━━━━━━━━━━━━━━\n"
                  f"🔖 Orden: {numero_orden}\n"
                  f"👤 Cliente ID: {telegram_id}\n"
                  f"⏳ Intento: {intento} de {PAGO_MAX_INTENTOS}\n\n"
                  f"{resumen}\n\n"
                  f"Confirma cuando el cliente haya pagado en caja."),
            reply_markup=teclado_confirmar_pago(numero_orden, telegram_id)
        )
    else:
        await context.bot.send_message(
            chat_id=int(telegram_id),
            text=(f"Hola! Tu pedido {numero_orden} aun no tiene comprobante de pago. 😊\n\n"
                  f"Por favor enviame la foto del comprobante para procesar tu pedido.")
        )

    context.job_queue.run_once(
        recordatorio_comprobante,
        when=PAGO_RECORDATORIO,
        data={"telegram_id": telegram_id, "numero_orden": numero_orden,
              "intento": intento + 1},
        name=f"recordatorio_{telegram_id}"
    )


async def recordatorio_despacho(context: ContextTypes.DEFAULT_TYPE):
    data         = context.job.data
    numero_orden = data["numero_orden"]
    telegram_id  = data["telegram_id"]
    if pedidos_tmp.get(telegram_id, {}).get("estado") == "despachado":
        return
    await context.bot.send_message(
        chat_id=ADMIN_CHAT_ID,
        text=f"Recordatorio: orden {numero_orden} esperando confirmacion de despacho.",
        reply_markup=teclado_confirmar_despacho(numero_orden, telegram_id)
    )
    context.job_queue.run_once(
        recordatorio_despacho,
        when=DESPACHO_RECORDATORIO,
        data=data,
        name=f"despacho_{numero_orden}"
    )


# ─────────────────────────────────────────────
# HELPERS ASYNC — FLUJO DE PEDIDO
# ─────────────────────────────────────────────

async def enviar_orden_admin_despacho(context, telegram_id, numero_orden, tipo):
    """Envía la Orden de Despacho al admin/empleado con botón de confirmación.
    Si el cliente tiene una promo activa en su pedido, se incluye en la notificación."""
    resumen = get_resumen_carrito(telegram_id, numero_orden)
    # Incluir descuento de promo si aplica
    promo_info = pedidos_tmp.get(telegram_id, {}).get("promo_activa")
    promo_txt  = ""
    if promo_info:
        promo_txt = (f"\n🎉 Promo aplicada: {promo_info['nombre']}\n"
                     f"   Descuento al cliente: -${promo_info['descuento']:.2f}")
    await context.bot.send_message(
        chat_id=ADMIN_CHAT_ID,
        text=f"ORDEN PARA DESPACHO\n{resumen}{promo_txt}\nTipo: {tipo}",
        reply_markup=teclado_confirmar_despacho(numero_orden, telegram_id)
    )
    context.job_queue.run_once(
        recordatorio_despacho,
        when=DESPACHO_RECORDATORIO,
        data={"telegram_id": telegram_id, "numero_orden": numero_orden},
        name=f"despacho_{numero_orden}"
    )


def _tiene_facturacion_completa(cliente: dict) -> bool:
    """
    Verifica si el cliente ya tiene los 5 datos de facturación completos.
    Los datos se guardan en el campo datos_facturacion (JSON) de la tabla usuarios.
    """
    import json as _json
    raw = cliente.get("datos_facturacion") or "{}"
    try:
        datos = _json.loads(raw) if isinstance(raw, str) else (raw or {})
    except Exception:
        datos = {}
    campos = ["nombre", "cedula", "dir_facturacion", "telefono", "correo"]
    return all(str(datos.get(c, "")).strip() for c in campos)


def _resumen_facturacion(datos: dict) -> str:
    """Genera el texto de resumen de los datos de facturación para mostrar al cliente."""
    return (
        "📋 *DATOS DE FACTURACIÓN*\n"
        "━━━━━━━━━━━━━━━━━━━━━\n"
        f"👤 Nombre:    {datos.get('nombre', '')}\n"
        f"🪪 Cédula:    {datos.get('cedula', '')}\n"
        f"📍 Dirección: {datos.get('dir_facturacion', '')}\n"
        f"📞 Teléfono:  {datos.get('telefono', '')}\n"
        f"✉️ Correo:    {datos.get('correo', '')}\n"
        "━━━━━━━━━━━━━━━━━━━━━\n"
        "¿Los datos son correctos?"
    )


async def solicitar_datos_domicilio(context, telegram_id: str):
    """
    Punto de entrada del flujo de datos para domicilio.

    Lógica:
    - Si el cliente NO tiene facturación completa → iniciar recolección paso a paso.
    - Si SÍ tiene facturación → preguntar dirección de entrega (¿misma o nueva?).
    """
    cliente = get_or_create_user(telegram_id)

    if not _tiene_facturacion_completa(cliente):
        # Primera vez o datos incompletos → recolección paso a paso
        estados[telegram_id] = "domicilio_fact_nombre"
        pedidos_tmp.setdefault(telegram_id, {})["_fact_tmp"] = {}
        await context.bot.send_message(
            chat_id=int(telegram_id),
            text=MSG_INICIO_FACTURACION,
            parse_mode="Markdown"
        )
    else:
        # Ya tiene facturación → preguntar dirección de entrega
        direccion_guardada = cliente.get("direccion", "")
        if direccion_guardada:
            tiene_ubicacion = bool(cliente.get("ubicacion_lat"))
            if tiene_ubicacion:
                msg = (
                    f"Tu última dirección de entrega fue:\n\n"
                    f"📍 {direccion_guardada}\n\n"
                    f"¿Envío a la misma dirección?\n"
                    f"Responde *SÍ* para confirmar, o escríbeme la nueva dirección."
                )
            else:
                msg = (
                    f"Tu última dirección de entrega fue:\n\n"
                    f"📍 {direccion_guardada}\n\n"
                    f"¿Envío a la misma dirección? Responde *SÍ* o escríbeme la nueva."
                )
            estados[telegram_id] = "esperando_datos_domicilio"
        else:
            # Tiene facturación pero nunca tuvo dirección de entrega
            estados[telegram_id] = "domicilio_dir_entrega"
            msg = MSG_PEDIR_DIR_ENTREGA
        await context.bot.send_message(
            chat_id=int(telegram_id),
            text=msg,
            parse_mode="Markdown"
        )


async def _procesar_tipo_servicio(context, telegram_id: str, tipo_elegido: str,
                                   reply_target=None):
    """
    Lógica compartida del tipo de servicio — llamada desde handler_texto y handler_botones.
    reply_target: objeto mensaje para responder (solo cuando viene de texto libre).
    """
    pedidos_tmp.setdefault(telegram_id, {})["tipo"] = tipo_elegido
    numero_orden = pedidos_tmp[telegram_id].get("numero") or generar_numero_orden()
    pedidos_tmp[telegram_id]["numero"] = numero_orden
    pedidos_tmp[telegram_id]["total"]  = get_total(telegram_id)

    items_actuales = get_carrito(telegram_id)
    if items_actuales:
        crear_pedido(telegram_id, items_actuales, tipo_elegido, numero_orden)

    logger.info(f"[TIPO] Elegido: {tipo_elegido} — Orden: {numero_orden} — Cliente: {telegram_id}")
    log_accion(telegram_id, "tipo_servicio_elegido",
               {"tipo": tipo_elegido, "numero_orden": numero_orden})

    async def _enviar(text, **kwargs):
        if reply_target:
            await reply_target.reply_text(text, **kwargs)
        else:
            await context.bot.send_message(chat_id=int(telegram_id), text=text, **kwargs)

    if tipo_elegido == "bar":
        estados[telegram_id] = "esperando_metodo_pago_bar"
        await _enviar("¿Cómo deseas pagar? 💳", reply_markup=teclado_metodo_pago_bar())
    elif tipo_elegido == "domicilio":
        estados[telegram_id] = "esperando_zona_delivery"
        await _enviar(
            "🛵 ¿En qué parroquia está tu domicilio?\n\n"
            "_Esto nos permite confirmar que hay servicio disponible en tu zona ahora mismo_ 😊",
            reply_markup=teclado_zonas_delivery()
        )
    else:
        estados[telegram_id] = "esperando_banco_transferencia"
        await _enviar(get_opciones_pago_texto(tipo_elegido))
