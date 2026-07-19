# module_ai_waiter.py — Lógica de llamada a la IA — RODAVI BAR
#
# RESPONSABILIDAD ÚNICA: Llamar a la API de IA y devolver la respuesta.
#
# ARQUITECTURA DE PROVEEDORES:
#   ┌─────────────────────────────────────────────────────────────────┐
#   │  CHAT (mesero IA)                                               │
#   │  config.py → AI_PROVIDER='groq'  → api.groq.com (SDK nativo)    │
#   │              AI_PROVIDER=<otro>  → cliente OpenAI-compatible    │
#   │                                     genérico (AI_BASE_URL)      │
#   │                                     Activo: Google Gemini       │
#   │                                                                 │
#   │  VOZ (transcripción Whisper)                                    │
#   │  Siempre Groq — cuota de audio separada, 100 min/día gratis     │
#   └─────────────────────────────────────────────────────────────────┘
#
# PARA CAMBIAR EL COMPORTAMIENTO DE LA IA:
#   → Editar ai_prompt.py, NO este archivo.
#
# PARA CAMBIAR EL MODELO O PROVEEDOR DE CHAT:
#   → Editar config.py (AI_PROVIDER, AI_API_KEY, AI_BASE_URL, AI_MODEL)
#     o las variables de entorno en .env. NO requiere tocar este archivo:
#     el cliente es genérico y compatible con cualquier proveedor que
#     exponga un endpoint /chat/completions estilo OpenAI (DeepSeek,
#     Google Gemini, OpenRouter, etc).

import sys
import re
import hashlib
import logging
import time
import random
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from config import (
    AI_PROVIDER,
    GROQ_API_KEY, GROQ_MODEL,
    AI_API_KEY, AI_BASE_URL, AI_MODEL,
)
from modules.module_menu import (get_menu_texto_para_ia, get_menu_compacto_para_ia,
                                  get_seccion_para_ia, get_menu_grupos_para_ia)
from ai_prompt import build_system_messages

logger = logging.getLogger(__name__)

# ─────────────────────────────────────────────
# NOMBRES DE PROVEEDOR PARA LOGS (solo cosmético)
#
# El cliente HTTP es genérico (librería `openai` apuntando a AI_BASE_URL),
# pero es útil que los logs digan "Gemini" en vez de mostrar una URL cruda.
# Este mapeo es solo informativo — NO afecta el comportamiento del cliente.
# Si se usa un proveedor no listado aquí, el log simplemente dice
# "Proveedor OpenAI-compatible" con la URL completa.
# ─────────────────────────────────────────────
_DOMINIOS_CONOCIDOS = {
    "generativelanguage.googleapis.com": "Google Gemini",
    "api.deepseek.com":                  "DeepSeek",
    "openrouter.ai":                     "OpenRouter",
}


def _detectar_nombre_proveedor(base_url: str) -> str:
    """Devuelve un nombre legible del proveedor a partir del dominio de AI_BASE_URL."""
    if not base_url:
        return "Proveedor OpenAI-compatible (URL no configurada)"
    for dominio, nombre in _DOMINIOS_CONOCIDOS.items():
        if dominio in base_url:
            return nombre
    return f"Proveedor OpenAI-compatible ({base_url})"


# ─────────────────────────────────────────────
# CLIENTE DE IA — CHAT (proveedor configurable)
# ─────────────────────────────────────────────

def _crear_cliente_chat():
    """
    Crea el cliente HTTP para el chat del mesero según AI_PROVIDER.

    AI_PROVIDER == 'groq' → SDK nativo de Groq.
    Cualquier otro valor  → cliente genérico de la librería `openai`
                             apuntando a AI_BASE_URL. Funciona igual con
                             DeepSeek, Google Gemini, OpenRouter, etc. —
                             el código no depende de cuál sea.
    """
    if AI_PROVIDER == 'groq':
        if not GROQ_API_KEY:
            raise RuntimeError(
                "[AI] AI_PROVIDER='groq' pero GROQ_API_KEY no está configurado.\n"
                "  → Añade GROQ_API_KEY=gsk_... a tu archivo .env"
            )
        from groq import Groq
        cliente = Groq(api_key=GROQ_API_KEY)
        _modelo = GROQ_MODEL
        logger.info(f"[AI] Proveedor chat: Groq — modelo: {_modelo}")
    else:
        if not AI_API_KEY:
            raise RuntimeError(
                f"[AI] AI_PROVIDER='{AI_PROVIDER}' pero AI_API_KEY no está configurado.\n"
                "  → Añade AI_API_KEY=... y AI_BASE_URL=... a tu archivo .env\n"
                "  → Ejemplo (Google Gemini, gratis, sin tarjeta):\n"
                "      AI_API_KEY=AIza...\n"
                "      AI_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai/\n"
                "      AI_MODEL=gemini-2.5-flash\n"
                "  → Obtén la clave en https://aistudio.google.com/apikey"
            )
        from openai import OpenAI
        cliente = OpenAI(api_key=AI_API_KEY, base_url=AI_BASE_URL)
        _modelo = AI_MODEL
        nombre_proveedor = _detectar_nombre_proveedor(AI_BASE_URL)
        logger.info(f"[AI] Proveedor chat: {nombre_proveedor} — modelo: {_modelo}")
    return cliente, _modelo


_ai_client, _AI_MODEL = _crear_cliente_chat()

# ─────────────────────────────────────────────
# CLIENTE GROQ — SOLO PARA WHISPER (voz)
#
# La transcripción de voz siempre usa Groq porque:
#   1. Ningún otro proveedor configurado aquí tiene por qué exponer
#      una API de audio equivalente.
#   2. La cuota de audio de Groq es independiente de los tokens de chat.
#      100 min/día gratis no se "gasta" aunque el chat use otro proveedor.
# ─────────────────────────────────────────────
try:
    from groq import Groq as _GroqWhisper
    _groq_whisper = _GroqWhisper(api_key=GROQ_API_KEY) if GROQ_API_KEY else None
    if _groq_whisper:
        logger.info("[AI] Proveedor voz: Groq Whisper")
    else:
        logger.warning("[AI] GROQ_API_KEY no configurado — transcripción de voz desactivada.")
except Exception as _e:
    _groq_whisper = None
    logger.warning(f"[AI] No se pudo inicializar Groq Whisper: {_e}")


# ─────────────────────────────────────────────
# TIPOS DE ERROR SEGÚN PROVEEDOR
# ─────────────────────────────────────────────

def _cargar_errores_chat() -> tuple:
    """
    Carga las clases de excepción del proveedor activo.
    Tanto openai como groq usan los mismos nombres de clase.

    REINTENTABLES : errores transitorios (429, conexión caída, timeout, 5xx).
    FATALES       : errores permanentes — reintentar no ayuda:
        401 auth, 400 bad request, 402 sin saldo, 404 modelo no encontrado.
        Detectar el 404 de inmediato evita reintentos innecesarios cuando
        el nombre del modelo está mal escrito o dejó de estar disponible.

    FIX (2026-07-15) — CRASH "catching classes that do not inherit from
    BaseException is not allowed":
        El SDK de Groq no expone NotFoundError como clase separada. La
        versión anterior usaba `NotFoundError = type(None)` (es decir,
        NoneType) como relleno dentro de la tupla _ERRORES_FATALES. El
        problema: NoneType NO es una subclase de Exception. En cuanto
        ocurría CUALQUIER excepción real dentro de _llamar_ai_con_backoff()
        (ej. un 400/404 legítimo al probar un modelo nuevo), Python
        necesitaba evaluar `except _ERRORES_FATALES:` para ver si
        coincidía, y esa evaluación fallaba de inmediato porque la tupla
        contenía un tipo no-excepción — enmascarando el error real del
        proveedor con un TypeError de Python sobre la propia tupla.

        Este bug estaba dormido desde siempre para el proveedor Groq: solo
        se manifiesta cuando ocurre una excepción real dentro del try. Con
        Llama 4 Scout nunca se disparó ninguna excepción en producción, así
        que nunca se topó con la tupla rota. Al migrar a otro modelo
        (openai/gpt-oss-120b) la primera excepción real que ocurrió
        (cualquiera que haya sido) quedó oculta detrás de este crash.

        FIX: NotFoundError ahora es una subclase real de Exception (nunca
        va a coincidir con ningún error real de Groq, pero es válida
        dentro de la tupla para isinstance()). Con este fix, si el error
        original persiste, el log mostrará el mensaje real del proveedor
        en vez de este TypeError.
    """
    try:
        if AI_PROVIDER == 'groq':
            from groq import (RateLimitError, APIStatusError,
                              APIConnectionError, APITimeoutError,
                              AuthenticationError, BadRequestError)
            # Groq no expone NotFoundError por separado — se define aquí
            # como una subclase real de Exception (nunca coincide con
            # ningún error real, pero es válida dentro de la tupla).
            class NotFoundError(Exception):
                pass
        else:
            from openai import (RateLimitError, APIStatusError,
                                APIConnectionError, APITimeoutError,
                                AuthenticationError, BadRequestError,
                                NotFoundError)

        # Solo errores de red/transitorios son reintentables.
        # APIStatusError cubre 4xx/5xx genéricos pero los filtramos
        # explícitamente: NotFoundError (404) va a fatales.
        reintentables = (RateLimitError, APIStatusError, APIConnectionError, APITimeoutError)
        fatales       = (AuthenticationError, BadRequestError, NotFoundError)
        return reintentables, fatales
    except ImportError:
        return (), ()


_ERRORES_REINTENTABLES, _ERRORES_FATALES = _cargar_errores_chat()


# ─────────────────────────────────────────────
# CUOTA DIARIA AGOTADA — NO RECUPERABLE CON REINTENTOS (2026-07-11)
#
# BUG DETECTADO: el escalamiento de max_tokens (ver más abajo) puede
# consumir hasta 4 llamadas reales al proveedor en un solo turno cuando la
# respuesta se corta repetidamente por longitud. En el plan gratuito de
# Gemini (gemini-2.5-flash) el límite diario observado en producción fue
# de solo 20 solicitudes/día ("GenerateRequestsPerDayPerProjectPerModel-
# FreeTier"), muy por debajo de lo documentado originalmente (~1500/día) —
# Google puede variar este cupo por proyecto/cuenta. Al agotarse, CADA
# reintento posterior recibe el mismo 429 RESOURCE_EXHAUSTED de inmediato,
# así que el backoff exponencial normal (pensado para ráfagas de tráfico
# que se liberan en segundos) no tiene ningún efecto — solo demora la
# respuesta al cliente y termina igual en el mensaje genérico de error.
#
# FIX: detectar específicamente el 429 de cuota DIARIA (distinto de un
# límite por minuto/ráfaga, que sí conviene reintentar) y fallar rápido
# con un mensaje claro para el cliente y un log accionable para el admin,
# en vez de agotar los _MAX_INTENTOS sin ninguna posibilidad real de éxito.
# ─────────────────────────────────────────────

class _CuotaDiariaAgotadaError(Exception):
    """Señala que el proveedor de IA agotó su cuota DIARIA (no recuperable en el corto plazo)."""
    pass


def _es_quota_diaria_agotada(error) -> bool:
    """
    Retorna True si el error 429 corresponde a una cuota DIARIA agotada
    (ej: quotaId 'GenerateRequestsPerDayPerProjectPerModel-FreeTier' de
    Gemini), en vez de un límite de ráfaga por minuto que sí se libera
    en segundos y donde reintentar SÍ tiene sentido.
    """
    texto = str(error)
    return "PerDay" in texto or "per day" in texto.lower()


# ─────────────────────────────────────────────
# SALDO INSUFICIENTE (402) — NO RECUPERABLE CON REINTENTOS (2026-07-12)
#
# BUG DETECTADO: al cambiar de proveedor (Gemini → DeepSeek), un 402
# "Insufficient Balance" llega envuelto en APIStatusError — la misma clase
# genérica que cubre errores 5xx transitorios del servidor. El código lo
# trataba como reintentable: gastaba los 4 intentos con backoff exponencial
# (~8s totales) antes de rendirse. Un saldo insuficiente no se resuelve
# solo en 8 segundos — reintentar es tan inútil como con la cuota diaria
# de Gemini (ver más arriba). Aplica a CUALQUIER proveedor OpenAI-
# compatible que devuelva 402 por falta de saldo/crédito, no solo DeepSeek.
# ─────────────────────────────────────────────

class _SinSaldoError(Exception):
    """Señala que la cuenta del proveedor de IA no tiene saldo/crédito disponible."""
    pass


def _es_sin_saldo(error) -> bool:
    """
    Retorna True si el error corresponde a saldo/crédito insuficiente en
    la cuenta del proveedor (HTTP 402 Payment Required, o el mensaje
    'Insufficient Balance' que usa DeepSeek). Se revisa tanto el código de
    estado HTTP como el texto del error, porque distintos proveedores
    exponen el 402 de formas distintas según el SDK.
    """
    status = getattr(error, "status_code", None)
    if status == 402:
        return True
    texto = str(error).lower()
    return "insufficient balance" in texto or "'code': 402" in texto


# ─────────────────────────────────────────────
# "THINKING MODE" — desactivar en proveedores que lo activan por defecto
# (2026-07-13, experimental)
#
# HIPÓTESIS (no confirmada — no hay forma de probarla en esta sesión):
# GLM-4.7-Flash (Z.AI) truncaba casi TODAS las respuestas por longitud,
# incluso agotando los 4 intentos con max_tokens=1600. La documentación
# oficial de Z.AI muestra su ejemplo de API con 'thinking': {'type':
# 'enabled'} en el cuerpo de la solicitud — si ese modo de razonamiento
# está activado por defecto, el "pensamiento" invisible del modelo puede
# estar consumiendo buena parte del presupuesto de max_tokens antes de
# escribir la respuesta visible, explicando los cortes constantes.
#
# FIX EXPERIMENTAL: se envía 'thinking': {'type': 'disabled'} vía
# extra_body SOLO cuando AI_PROVIDER indica explícitamente un proveedor
# que use este campo (para no arriesgar romper Groq/Gemini/DeepSeek, que
# no lo conocen y podrían rechazar un campo desconocido con 400 Bad
# Request). Si José prueba esto con Z.AI y sigue fallando igual, o si da
# error 400 por campo no reconocido, avisar para revertir — es un intento
# razonado a partir de la documentación pública, no algo verificado en
# producción.
# ─────────────────────────────────────────────

_PROVEEDORES_CON_THINKING_OPCIONAL = {"zai", "z.ai", "glm"}


def _extra_body_llamada() -> dict | None:
    """
    Retorna el extra_body a enviar en la llamada de chat, o None si el
    proveedor configurado no necesita ningún parámetro especial.
    """
    if AI_PROVIDER.lower() in _PROVEEDORES_CON_THINKING_OPCIONAL:
        return {"thinking": {"type": "disabled"}}
    return None


# ─────────────────────────────────────────────
# CONFIGURACIÓN DE REINTENTOS
# ─────────────────────────────────────────────

_MAX_INTENTOS  = 4     # intentos totales antes de devolver error al cliente
_ESPERA_BASE   = 1.0   # segundos de espera en el primer reintento
_ESPERA_MAX    = 16.0  # tope de espera
_JITTER        = 0.5   # variación aleatoria para evitar thundering herd

# Escalamiento de max_tokens ante respuestas cortadas por longitud
# (finish_reason='length'). Ver comentario detallado en
# _llamar_ai_con_backoff() — fix 2026-07-11 (v2).
_MAX_TOKENS_INICIAL    = 700    # antes fijo en 512 — insuficiente para
                                 # respuestas de cambio de pedido/combo
_MAX_TOKENS_INCREMENTO = 300    # cuánto sube max_tokens en cada reintento
                                 # por corte de longitud
_MAX_TOKENS_TOPE       = 1600   # tope máximo de tokens por respuesta

# ─────────────────────────────────────────────
# PRESUPUESTO DE TOKENS MÁS ALTO PARA MODELOS "RAZONADORES" (2026-07-16)
#
# CAUSA: openai/gpt-oss-120b y openai/gpt-oss-20b generan tokens de
# razonamiento internos (reasoning) ANTES de la respuesta visible, y esos
# tokens consumen el mismo presupuesto de max_tokens que la respuesta
# final (confirmado en la documentación oficial de Groq — reasoning_effort
# medium es el valor por defecto de estos modelos). Con el presupuesto
# pensado para Llama 4 Scout (que no razona), gpt-oss-120b se quedaba sin
# espacio en la mayoría de los turnos — visto en producción: cortes por
# longitud (finish_reason='length') en casi todos los turnos de una
# conversación real, forzando reintentos que además demoran la respuesta
# al cliente.
#
# FIX: si el modelo configurado es de la familia gpt-oss, se usa un
# presupuesto inicial y un tope más altos desde el primer intento —
# reduce la frecuencia de cortes y, con eso, la lentitud percibida.
# ─────────────────────────────────────────────

def _es_modelo_razonador(modelo: str) -> bool:
    """Retorna True si el modelo genera tokens de razonamiento internos
    que compiten por el presupuesto de max_tokens (familia gpt-oss)."""
    return "gpt-oss" in (modelo or "").lower()


if _es_modelo_razonador(_AI_MODEL):
    _MAX_TOKENS_INICIAL    = 1300
    _MAX_TOKENS_INCREMENTO = 500
    _MAX_TOKENS_TOPE       = 2500
    logger.info(
        f"[AI] Modelo razonador detectado ({_AI_MODEL}) — presupuesto de "
        f"tokens elevado: inicial={_MAX_TOKENS_INICIAL}, "
        f"tope={_MAX_TOKENS_TOPE}."
    )


# ─────────────────────────────────────────────
# CACHÉ DEL MENÚ EN MEMORIA (DOBLE NIVEL)
#
# NIVEL 1 — Menú completo (get_menu_texto_para_ia):
#   ~800 tokens. Solo se inyecta cuando el cliente pide ver TODO el menú.
#
# NIVEL 2 — Menú compacto (get_menu_compacto_para_ia):
#   ~150 tokens. Se inyecta en TODOS los demás mensajes.
#
# NIVEL 2B — Detalle de sección (get_seccion_para_ia):
#   ~100-150 tokens adicionales. Se agrega al compacto cuando el cliente
#   pregunta específicamente por una categoría.
#
# AHORRO DE TOKENS:
#   Antes: 800 tokens en cada mensaje (menú completo siempre)
#   Ahora: 150 tokens base + 150 específico si aplica = ~300 tokens máximo
#   Ahorro promedio: 60-80% en llamadas conversacionales sin menú
#
# INVALIDACIÓN: invalidar_cache_menu() limpia ambos cachés.
# TTL: 5 minutos.
# ─────────────────────────────────────────────

_MENU_CACHE_TTL = 300   # segundos

_menu_cache: dict = {
    "texto":    None,
    "timestamp": 0.0,
}

_menu_compacto_cache: dict = {
    "texto":    None,
    "timestamp": 0.0,
}


def _get_menu_cacheado() -> str:
    """Menú completo desde caché. Solo para cuando el cliente pide ver todo."""
    ahora = time.monotonic()
    if _menu_cache["texto"] is None or (ahora - _menu_cache["timestamp"]) > _MENU_CACHE_TTL:
        _menu_cache["texto"]     = get_menu_texto_para_ia()
        _menu_cache["timestamp"] = ahora
        logger.debug("[MENU_CACHE] Caché completo actualizado desde BD.")
    return _menu_cache["texto"]


def _get_menu_compacto_cacheado() -> str:
    """Menú compacto desde caché. Se usa en la mayoría de los mensajes."""
    ahora = time.monotonic()
    if (_menu_compacto_cache["texto"] is None or
            (ahora - _menu_compacto_cache["timestamp"]) > _MENU_CACHE_TTL):
        _menu_compacto_cache["texto"]     = get_menu_compacto_para_ia()
        _menu_compacto_cache["timestamp"] = ahora
        logger.debug("[MENU_CACHE] Caché compacto actualizado desde BD.")
    return _menu_compacto_cache["texto"]


def invalidar_cache_menu() -> None:
    """
    Fuerza la recarga de ambos cachés en la próxima llamada.
    Llamar desde module_admin.py cuando el admin cambia cualquier dato del menú.
    """
    _menu_cache["timestamp"]          = 0.0
    _menu_compacto_cache["timestamp"] = 0.0
    logger.info("[MENU_CACHE] Ambos cachés invalidados manualmente.")


# ─────────────────────────────────────────────
# DETECCIÓN INTELIGENTE DE SECCIÓN DEL MENÚ
# ─────────────────────────────────────────────

_KEYWORDS_SECCION: list[tuple[str, list[str]]] = [
    ("cocteles", [
        "coctel", "cóctel", "cocteles", "cócteles", "cocktail",
        "trago", "tragos", "copa", "copas",
    ]),
    ("micheladas_especiales", [
        "rusa", "glacial", "luna azul", "luna morada", "especiale", "especial",
        "vodka", "tequila", "curacao", "menta", "con alcohol",
    ]),
    ("micheladas_clasicas", [
        "michelada", "micheladas", "sin alcohol", "tradicional", "cerveza",
    ]),
    ("granizados", [
        "granizado", "granizados", "granisado", "granisados",
        "raspado", "frappe", "frappé",
    ]),
    ("jugos", [
        "jugo", "jugos", "jugo natural", "zumo", "natural",
    ]),
    ("batidos", [
        "batido", "batidos", "shake", "smoothie",
        "con leche", "con yogurt", "yogurt",
    ]),
    ("bebidas_calientes", [
        "café", "cafe", "chocolate caliente", "té", "te caliente",
        "taza", "caliente",
    ]),
    ("empanadas", [
        "empanada", "empanadas", "hawaiana", "guariche", "verde",
    ]),
    ("tostadas", [
        "tostada", "tostadas", "toast", "jamón", "jamon", "mixta",
    ]),
]

_FRASES_MENU_COMPLETO = [
    "ver todo",
    "muestrame todo", "muéstrame todo",
    "menú completo", "menu completo",
    "todo el menú", "todo el menu",
    "todo lo que tienen", "todo lo que hay",
]

# FIX (2026-07-05): antes "menu" a secas no coincidía con ninguna frase de
# _FRASES_MENU_COMPLETO ni con ninguna keyword de sección, así que cliente
# pidiendo simplemente "Menu" recibía el menú COMPACTO (que igual lista
# cada sabor por categoría) y el modelo terminaba reformateándolo como el
# detalle completo de siempre. Ahora "menu"/"menú"/"carta" activan
# explícitamente el resumen de grupos (ver get_menu_grupos_para_ia).
_FRASES_MENU_GENERICO = _FRASES_MENU_COMPLETO + ["menu", "menú", "carta"]

# Si el mensaje combina "menú" con estas palabras, NO es una solicitud de
# menú genérico — son los combos especiales que ya maneja el prompt
# ("menú comida" → empanadas+tostadas, "menú bebidas" → frías, "menú
# caliente" → bebidas calientes). Esos casos deben seguir usando el menú
# compacto completo para que la IA arme la combinación correcta.
_EXCEPCIONES_MENU_GENERICO = [
    "comida", "bebida", "caliente", "fria", "fría", "frias", "frías",
]


def _detectar_seccion_relevante(mensaje: str, historial: list) -> str | None:
    """
    Detecta qué sección del menú es relevante para el mensaje actual.

    Retorna:
        "grupos"     → cliente pide el menú de forma genérica (resumen por grupos)
        "granizados" → cliente pregunta por granizados (o cualquier otra sección)
        None         → no hay categoría clara → usar solo menú compacto
    """
    msg_norm = mensaje.lower().strip()

    # 1. Categoría específica primero — "menú granizados" debe mostrar el
    #    detalle de granizados, no el resumen genérico de grupos, aunque
    #    el mensaje también contenga la palabra "menú".
    for seccion, keywords in _KEYWORDS_SECCION:
        if any(k in msg_norm for k in keywords):
            return seccion

    # 2. Menú genérico o "menú completo" → resumen de grupos (con emojis
    #    y rango de precios). Se excluyen los combos comida/bebidas/caliente,
    #    que ya se resuelven con el menú compacto completo (ver arriba).
    if (any(f in msg_norm for f in _FRASES_MENU_GENERICO)
            and not any(e in msg_norm for e in _EXCEPCIONES_MENU_GENERICO)):
        return "grupos"

    if historial:
        ultimo_bot = next(
            (m["content"].lower() for m in reversed(historial)
             if m["role"] == "assistant"),
            ""
        )
        for seccion, keywords in _KEYWORDS_SECCION:
            if any(k in ultimo_bot for k in keywords):
                return seccion

    return None


def _construir_menu_inteligente(mensaje: str, historial: list) -> str:
    """
    Construye el contexto de menú correcto para este turno.

    Niveles de inyección:
    ┌─────────────────────────────┬──────────────┬───────────────────────────┐
    │ Situación                   │ Tokens aprox │ Qué se inyecta            │
    ├─────────────────────────────┼──────────────┼───────────────────────────┤
    │ Pide menú genérico/completo │ ~100         │ Resumen de grupos         │
    │ Pregunta por una categoría  │ ~300         │ Compacto + sección        │
    │ Conversación general / pago │ ~150         │ Solo compacto             │
    └─────────────────────────────┴──────────────┴───────────────────────────┘
    """
    seccion = _detectar_seccion_relevante(mensaje, historial)

    if seccion == "grupos":
        logger.debug("[MENU_SMART] → Resumen de grupos (menú genérico, ~100 tokens)")
        return get_menu_grupos_para_ia()

    compacto = _get_menu_compacto_cacheado()

    if seccion:
        detalle = get_seccion_para_ia(seccion)
        if detalle:
            logger.debug(f"[MENU_SMART] → Compacto + sección '{seccion}' (~300 tokens)")
            return (
                f"{compacto}\n\n"
                f"DETALLE COMPLETO — {seccion.upper().replace('_', ' ')}:\n{detalle}"
            )

    logger.debug("[MENU_SMART] → Solo compacto (~150 tokens)")
    return compacto


# ─────────────────────────────────────────────
# COMPRESIÓN DE HISTORIAL
# ─────────────────────────────────────────────

_VENTANA_RECIENTE = 6   # turnos recientes que siempre se envían completos (3 turnos = 6 msgs)
_UMBRAL_COMPRESION = 8  # comprimir solo cuando el historial supera este límite

_cache_compresion: dict[str, str] = {}


def _hash_historial(msgs: list) -> str:
    """Hash MD5 de los mensajes para usar como clave de caché."""
    contenido = "".join(f"{m['role']}:{m['content']}" for m in msgs)
    return hashlib.md5(contenido.encode()).hexdigest()


def _comprimir_historial(msgs_antiguos: list) -> str | None:
    """
    Comprime mensajes históricos en un resumen de 1-2 oraciones.

    Solo se llama cuando hay mensajes fuera de la ventana reciente.
    El resultado se cachea para no pagar el costo en cada turno.
    Si la llamada falla, retorna None → el caller usa historial[-6:] como fallback.
    """
    if not msgs_antiguos:
        return None

    clave = _hash_historial(msgs_antiguos)
    if clave in _cache_compresion:
        return _cache_compresion[clave]

    texto = "\n".join(
        f"{'Cliente' if m['role'] == 'user' else 'Bot'}: {m['content']}"
        for m in msgs_antiguos
    )

    prompt = (
        "Eres el asistente de RODAVI BAR. Resume en máximo 2 oraciones cortas "
        "la parte inicial de esta conversación, enfocándote ÚNICAMENTE en:\n"
        "1. Qué productos pidió o mostró interés (con cantidades y sabores si los hay)\n"
        "2. Preferencias o restricciones mencionadas\n"
        "No menciones saludos ni preguntas sin resultado concreto.\n\n"
        f"Conversación:\n{texto}\n\n"
        "Resumen (máximo 2 oraciones):"
    )

    try:
        response = _ai_client.chat.completions.create(
            model=_AI_MODEL,
            messages=[{"role": "user", "content": prompt}],
            max_tokens=80,
            temperature=0.2,
        )
        resumen = response.choices[0].message.content.strip()
        _cache_compresion[clave] = resumen
        logger.debug(f"[HISTORIAL] Comprimido {len(msgs_antiguos)} msgs → '{resumen[:60]}...'")
        return resumen
    except Exception as e:
        logger.warning(f"[HISTORIAL] Error al comprimir historial: {e}. Usando fallback.")
        return None


def limpiar_cache_compresion(telegram_id: str = None) -> None:
    """
    Limpia el caché de compresión de historial.
    Llamar desde nueva_sesion() en flow_manager.py.
    """
    _cache_compresion.clear()


def _preparar_historial(historial: list) -> tuple[list, str | None]:
    """
    Prepara el historial para enviar a la IA.

    - Historial corto (≤ 8 msgs): enviar completo.
    - Historial largo (> 8 msgs): comprimir los mensajes antiguos en un
      resumen de 1-2 oraciones e incluirlo como system message.
      Los últimos 6 mensajes siempre se envían completos.
    """
    if len(historial) <= _UMBRAL_COMPRESION:
        return historial, None

    recientes = historial[-_VENTANA_RECIENTE:]
    antiguos  = historial[:-_VENTANA_RECIENTE]
    resumen   = _comprimir_historial(antiguos)
    return recientes, resumen


# ─────────────────────────────────────────────
# CONSOLIDACIÓN DE MENSAJES SYSTEM — CRÍTICO PARA COMPATIBILIDAD
#
# BUG DETECTADO EN PRODUCCIÓN (julio 2026, proveedor Gemini):
#   build_system_messages() en ai_prompt.py genera VARIOS mensajes
#   separados con role='system' (prompt principal, contexto cliente,
#   contexto carrito, contexto estado). Groq y DeepSeek procesan múltiples
#   mensajes system consecutivos sin problema, pero el endpoint compatible
#   de Google Gemini NO los maneja igual: en pruebas reales, el modelo
#   llegó a repetir texto crudo de un mensaje system directamente en su
#   respuesta visible al cliente (ej. "CARRITO: vacío...") e ignoró el
#   menú real inyectado, inventando un menú genérico de su conocimiento
#   general en vez de usar el de RODAVI BAR.
#
# FIX: combinar TODOS los mensajes system en uno solo antes de enviarlos.
#   Es una corrección general — un único mensaje system es el formato más
#   compatible entre proveedores y no afecta negativamente a Groq/DeepSeek.
# ─────────────────────────────────────────────

def _consolidar_system_messages(messages: list) -> list:
    """
    Combina todos los dicts con role='system' de la lista en uno solo,
    colocado al inicio, preservando el orden del resto de mensajes
    (historial + turno del usuario).
    """
    partes_system = [m["content"] for m in messages if m.get("role") == "system"]
    resto         = [m for m in messages if m.get("role") != "system"]
    if not partes_system:
        return resto
    system_unico = {"role": "system", "content": "\n\n".join(partes_system)}
    return [system_unico] + resto


# ─────────────────────────────────────────────
# FUNCIÓN PRINCIPAL DE CHAT
# ─────────────────────────────────────────────

def chat_with_ai(
    mensaje_usuario: str,
    historial: list,
    contexto_cliente: dict = None,
    contexto_carrito: str = "",
    estado: str = ""
) -> str:
    """
    Genera la respuesta de la IA para el mensaje del cliente.

    Parámetros:
        mensaje_usuario  : texto que escribió el cliente
        historial        : lista de mensajes anteriores [{role, content}, ...]
        contexto_cliente : dict con datos del cliente (nombre, preferencias, etc.)
        contexto_carrito : string generado por module_cart.get_contexto_para_ia()
        estado           : estado técnico actual del flujo (clave de ESTADO_CONTEXTOS)
    """
    if contexto_cliente is None:
        contexto_cliente = {}

    # ── Menú con inyección inteligente ────────────────────────────────────
    menu_texto = _construir_menu_inteligente(mensaje_usuario, historial)

    # System messages desde ai_prompt.py
    messages = build_system_messages(
        contexto_cliente=contexto_cliente,
        contexto_carrito=contexto_carrito,
        estado=estado,
        menu_texto=menu_texto,
    )

    # Gestión del historial con compresión inteligente
    historial_reciente, resumen_antiguo = _preparar_historial(historial)

    if resumen_antiguo:
        messages.append({
            "role":    "system",
            "content": f"Contexto anterior con este cliente: {resumen_antiguo}"
        })

    messages.extend(historial_reciente)
    messages.append({"role": "user", "content": mensaje_usuario})

    # Consolidar todos los mensajes system en uno solo antes de enviar.
    # Ver comentario en _consolidar_system_messages() — necesario para que
    # Gemini (y cualquier proveedor con manejo estricto de roles) reciba el
    # menú y el contexto como instrucciones invisibles, no como diálogo.
    messages = _consolidar_system_messages(messages)

    try:
        return _llamar_ai_con_backoff(messages)
    except _CuotaDiariaAgotadaError:
        # Ya se registró el detalle técnico en _llamar_ai_con_backoff().
        # Mensaje honesto pero no técnico para el cliente — distinto del
        # genérico "problema técnico" para que José pueda diferenciar en
        # los reportes de conversación si el cliente reporta esta frase.
        return (
            "Estamos con muchísima demanda en este momento y no puedo "
            "generar respuestas por ahora 🙏 Por favor intenta de nuevo "
            "en unos minutos, o escribe *hablar con el administrador* "
            "si es urgente."
        )
    except _SinSaldoError:
        # Ya se registró el detalle técnico en _llamar_ai_con_backoff().
        # Este error no depende del volumen de tráfico ni se resuelve
        # esperando — requiere que José recargue saldo en el proveedor.
        # Mensaje distinto a propósito, para diferenciarlo en logs.
        return (
            "Estamos presentando un inconveniente técnico temporal 🙏 "
            "Por favor escribe *hablar con el administrador* para que te "
            "atienda directamente mientras lo resolvemos."
        )
    except Exception as e:
        logger.error(f"[AI] Error definitivo tras {_MAX_INTENTOS} intentos: {e}")
        return "Disculpa, tuve un problema técnico. ¿Me repites tu mensaje? 😊"


# ─────────────────────────────────────────────
# BACKOFF Y REINTENTOS
# ─────────────────────────────────────────────

def _llamar_ai_con_backoff(messages: list) -> str:
    """
    Llama a la API de IA con reintentos y backoff exponencial.

    ERRORES REINTENTABLES: RateLimitError (429), APIStatusError 5xx,
        APIConnectionError, APITimeoutError.
    ERRORES FATALES (sin reintento): AuthenticationError (401), BadRequestError (400).

    BACKOFF:
        intento 1 → esperar 1s ± jitter
        intento 2 → esperar 2s ± jitter
        intento 3 → esperar 4s ± jitter
        intento 4 → esperar 8s ± jitter (tope: 16s)
        Para 429 con Retry-After: usar ese valor (max 30s).

    VALIDACIÓN DE RESPUESTA COMPLETA (2026-07-11):
        Un HTTP 200 exitoso NO garantiza que el contenido esté completo.
        Se detectó en producción (proveedor Gemini) un caso real donde la
        respuesta llegó cortada a media palabra ("¡Listo! 1x Michel" en
        vez de "...Michelada Tradicional Pequeña anotado.") sin lanzar
        NINGUNA excepción — el cliente HTTP consideró la llamada exitosa,
        pero el proveedor cortó la generación antes de completarla (motivo
        típico: finish_reason distinto de 'stop' — límite de longitud,
        filtro de seguridad, u otra causa propia del proveedor).

        Antes: cualquier contenido no vacío se devolvía como válido, sin
        verificar finish_reason, mostrando texto roto al cliente.

        Ahora: se lee choice.finish_reason. Si es distinto de 'stop' (o
        None, que algunos proveedores usan igual para respuestas completas)
        se trata como una respuesta a reintentar. Si se agotan los
        intentos, se devuelve un mensaje de error amigable en vez de
        contenido incompleto. Lo mismo aplica si el contenido queda vacío
        tras strip().

    ESCALAMIENTO DE max_tokens ANTE finish_reason='length' (2026-07-11, v2):
        BUG DETECTADO EN PRODUCCIÓN: el fix anterior reintentaba la llamada
        tras una respuesta truncada por longitud, pero SIEMPRE con el mismo
        max_tokens (512). Reintentar con exactamente los mismos parámetros
        no soluciona un corte por longitud — el modelo vuelve a generar una
        respuesta de tamaño similar y se corta en el mismo punto otra vez,
        agotando los 4 intentos con idéntico resultado ("Disculpa, tuve un
        problema generando la respuesta completa..."). Se confirmó en un
        caso real: pedir un cambio de pedido con promo (varias líneas de
        confirmación + recálculo de combo) generó respuestas que excedían
        512 tokens en los 4 intentos consecutivos, siempre con
        finish_reason='length'.

        FIX GENERAL: cuando finish_reason == 'length', el max_tokens de la
        SIGUIENTE llamada se incrementa (_MAX_TOKENS_INCREMENTO), hasta un
        tope (_MAX_TOKENS_TOPE). El valor inicial también sube de 512 a
        _MAX_TOKENS_INICIAL para reducir la frecuencia del problema desde
        el primer intento. Cubre cualquier respuesta legítimamente larga
        (cambios de pedido complejos, resúmenes con varios ítems,
        explicaciones de promos) — no es un parche para el caso puntual
        reportado, sino para toda la clase de error.
    """
    ultimo_error      = None
    max_tokens_actual = _MAX_TOKENS_INICIAL
    extra_body        = _extra_body_llamada()

    for intento in range(1, _MAX_INTENTOS + 1):
        try:
            kwargs_llamada = dict(
                model=_AI_MODEL,
                messages=messages,
                max_tokens=max_tokens_actual,
                temperature=0.7,
            )
            if extra_body:
                kwargs_llamada["extra_body"] = extra_body
            response = _ai_client.chat.completions.create(**kwargs_llamada)

            choice        = response.choices[0]
            contenido     = choice.message.content or ""
            finish_reason = getattr(choice, "finish_reason", None)

            # ── Respuesta cortada por el proveedor (sin excepción) ─────────
            if finish_reason not in (None, "stop"):
                if finish_reason == "length":
                    tokens_antes      = max_tokens_actual
                    max_tokens_actual = min(
                        max_tokens_actual + _MAX_TOKENS_INCREMENTO,
                        _MAX_TOKENS_TOPE
                    )
                    logger.warning(
                        f"[AI] Respuesta cortada por longitud (max_tokens={tokens_antes}) — "
                        f"subiendo a {max_tokens_actual} para el próximo intento."
                    )

                if intento == _MAX_INTENTOS:
                    logger.error(
                        f"[AI] Respuesta incompleta tras {_MAX_INTENTOS} intentos "
                        f"(finish_reason={finish_reason}, max_tokens_final={max_tokens_actual}): "
                        f"'{contenido[:80]}...'"
                    )
                    return (
                        "Disculpa, tuve un problema generando la respuesta completa. "
                        "¿Me repites tu mensaje? 😊"
                    )

                # Si el corte fue por longitud, subir max_tokens YA es la
                # corrección — no hace falta el backoff largo de errores de
                # red. Para otros finish_reason (ej. algún filtro del
                # proveedor) se mantiene el backoff exponencial normal.
                if finish_reason == "length":
                    espera = 0.3
                else:
                    espera = min(_ESPERA_BASE * (2 ** (intento - 1)), _ESPERA_MAX)
                    espera += random.uniform(-_JITTER, _JITTER)
                    espera = max(espera, 0.1)

                logger.warning(
                    f"[AI] Respuesta incompleta (finish_reason={finish_reason}) — "
                    f"reintentando en {espera:.1f}s (intento {intento}/{_MAX_INTENTOS})"
                )
                time.sleep(espera)
                continue

            # ── Contenido vacío pese a finish_reason='stop' (caso raro) ────
            if not contenido.strip():
                if intento == _MAX_INTENTOS:
                    logger.error("[AI] Respuesta vacía tras agotar reintentos.")
                    return "Disculpa, no pude generar una respuesta. ¿Me repites tu mensaje? 😊"
                logger.warning(
                    f"[AI] Respuesta vacía — reintentando (intento {intento}/{_MAX_INTENTOS})"
                )
                continue

            if intento > 1:
                logger.info(
                    f"[AI] Éxito en intento {intento}/{_MAX_INTENTOS} "
                    f"(max_tokens={max_tokens_actual})"
                )
            return contenido

        except _ERRORES_FATALES as e:
            logger.error(f"[AI] Error fatal: {type(e).__name__}: {e}")
            raise

        except _ERRORES_REINTENTABLES as e:
            ultimo_error = e
            es_429       = 'RateLimitError' in type(e).__name__

            # ── Saldo insuficiente (402) — fallar rápido, no reintentar ────
            # Ver comentario en _es_sin_saldo(). No depende de es_429: el
            # proveedor puede envolver un 402 en APIStatusError genérico
            # (visto en producción con DeepSeek), no en RateLimitError.
            if _es_sin_saldo(e):
                logger.error(
                    "[AI] SALDO INSUFICIENTE EN LA CUENTA DEL PROVEEDOR — no "
                    "se reintenta. Verifica el saldo/crédito en el panel del "
                    "proveedor configurado (AI_PROVIDER en .env). "
                    f"Detalle: {e}"
                )
                raise _SinSaldoError(str(e)) from e

            # ── Cuota DIARIA agotada — fallar rápido, no reintentar ────────
            # Ver comentario en _es_quota_diaria_agotada(). Reintentar aquí
            # solo desperdicia tiempo de respuesta al cliente: el 429
            # volverá a ocurrir de inmediato en cada intento restante.
            if es_429 and _es_quota_diaria_agotada(e):
                logger.error(
                    "[AI] CUOTA DIARIA DEL PROVEEDOR AGOTADA — no se reintenta. "
                    "Verifica el plan/facturación en "
                    "https://ai.google.dev/gemini-api/docs/rate-limits o "
                    "considera cambiar AI_MODEL/AI_PROVIDER en .env. "
                    f"Detalle: {e}"
                )
                raise _CuotaDiariaAgotadaError(str(e)) from e

            if intento == _MAX_INTENTOS:
                logger.error(
                    f"[AI] Agotados {_MAX_INTENTOS} intentos. "
                    f"Último error: {type(e).__name__}: {e}"
                )
                raise

            retry_after = _extraer_retry_after(e) if es_429 else None
            if retry_after:
                espera = min(float(retry_after), 30.0)
                logger.warning(
                    f"[AI] 429 — Retry-After: {espera}s "
                    f"(intento {intento}/{_MAX_INTENTOS})"
                )
            else:
                espera = min(_ESPERA_BASE * (2 ** (intento - 1)), _ESPERA_MAX)
                espera += random.uniform(-_JITTER, _JITTER)
                espera = max(espera, 0.1)
                nivel  = logging.WARNING if es_429 else logging.INFO
                logger.log(
                    nivel,
                    f"[AI] {type(e).__name__} — backoff {espera:.1f}s "
                    f"(intento {intento}/{_MAX_INTENTOS})"
                )

            time.sleep(espera)

        except Exception as e:
            logger.error(f"[AI] Error inesperado: {type(e).__name__}: {e}")
            raise

    raise ultimo_error


def _extraer_retry_after(error) -> float | None:
    """
    Extrae el valor de espera sugerido por el proveedor ante un 429.

    Compatible con dos formatos:
      1. Header HTTP 'Retry-After' — usado por Groq y OpenAI.
      2. Campo 'retryDelay': '44s' embebido en el cuerpo JSON del error —
         formato de Gemini, que NO lo expone como header HTTP. Sin este
         fallback, _extraer_retry_after() siempre devolvía None para
         Gemini y el caller caía al backoff exponencial genérico (tope
         16s) en vez de respetar el tiempo real que el proveedor pide.

    Retorna None si no está disponible en ningún formato → el caller usa
    backoff exponencial.
    """
    try:
        headers = error.response.headers
        valor   = headers.get("retry-after") or headers.get("Retry-After")
        if valor:
            return float(valor)
    except Exception:
        pass

    try:
        m = re.search(r"retryDelay['\"]?\s*:\s*['\"]?(\d+(?:\.\d+)?)s", str(error))
        if m:
            return float(m.group(1))
    except Exception:
        pass

    return None


# ─────────────────────────────────────────────
# TRANSCRIPCIÓN DE VOZ — Groq Whisper
#
# Ningún otro proveedor configurado en este archivo expone una API de
# audio equivalente, así que la voz SIEMPRE pasa por Groq.
# La clave GROQ_API_KEY es necesaria si se usan mensajes de voz.
# La cuota de Whisper (minutos de audio) es SEPARADA de los tokens de chat,
# por lo que no interfiere aunque el chat use otro proveedor.
# ─────────────────────────────────────────────

_WHISPER_MODEL     = "whisper-large-v3"
_WHISPER_MAX_BYTES = 25 * 1024 * 1024   # 25 MB — límite de Groq


def transcribir_voz(audio_bytes: bytes, formato: str = "ogg") -> str:
    """
    Transcribe audio a texto usando Groq Whisper.

    Parámetros:
        audio_bytes : contenido binario del archivo de audio (de Telegram)
        formato     : extensión del archivo sin punto (default: 'ogg')

    Retorna:
        Texto transcrito, o cadena vacía si falla o el cliente de voz no está disponible.
    """
    if not _groq_whisper:
        logger.warning("[WHISPER] Cliente no disponible (GROQ_API_KEY no configurado).")
        return ""

    if not audio_bytes:
        logger.warning("[WHISPER] Audio vacío recibido.")
        return ""

    if len(audio_bytes) > _WHISPER_MAX_BYTES:
        logger.warning(
            f"[WHISPER] Audio demasiado grande: {len(audio_bytes) / 1024:.0f} KB "
            f"(máx {_WHISPER_MAX_BYTES / 1024 / 1024:.0f} MB)"
        )
        return ""

    try:
        respuesta = _groq_whisper.audio.transcriptions.create(
            file=(f"audio.{formato}", audio_bytes),
            model=_WHISPER_MODEL,
            language="es",
            response_format="text",
        )
        texto = str(respuesta or "").strip()
        logger.info(
            f"[WHISPER] Transcripción exitosa: "
            f"'{texto[:80]}{'...' if len(texto) > 80 else ''}'"
        )
        return texto

    except Exception as e:
        nivel = logger.warning if "RateLimit" in type(e).__name__ else logger.error
        nivel(f"[WHISPER] Error al transcribir: {type(e).__name__}: {e}")
        return ""


# ─────────────────────────────────────────────
# MODO CONSOLA — prueba rápida sin Telegram
# ─────────────────────────────────────────────
if __name__ == "__main__":
    print(f"=== PRUEBA IA MESERO RODAVI BAR (proveedor: {AI_PROVIDER}) ===")
    print("Escribe 'salir' para terminar.\n")
    historial_test = []
    while True:
        msg = input("Tú: ").strip()
        if msg.lower() == "salir":
            break
        if not msg:
            continue
        respuesta = chat_with_ai(
            mensaje_usuario=msg,
            historial=historial_test,
            contexto_cliente={"nombre": "Cliente Test"},
        )
        historial_test.append({"role": "user",      "content": msg})
        historial_test.append({"role": "assistant", "content": respuesta})
        print(f"Bot: {respuesta}\n")
