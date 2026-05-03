# module_ai_waiter.py — Lógica de llamada a Groq API — RODAVI BAR
#
# RESPONSABILIDAD ÚNICA: Llamar a la API de Groq y devolver la respuesta.
#
# ARQUITECTURA:
#   ai_prompt.py  ──importado aquí──>  module_ai_waiter.py  ──llama──>  Groq API
#
# PARA CAMBIAR EL COMPORTAMIENTO DE LA IA:
#   → Editar ai_prompt.py, NO este archivo.
#
# PARA CAMBIAR EL MODELO O PARÁMETROS DE GROQ:
#   → Editar este archivo o config.py.

import sys
import hashlib
import logging
import time
import random
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from groq import Groq
from config import GROQ_API_KEY, GROQ_MODEL
from modules.module_menu import get_menu_texto_para_ia, get_menu_compacto_para_ia, get_seccion_para_ia
from ai_prompt import build_system_messages

client = Groq(api_key=GROQ_API_KEY)
logger = logging.getLogger(__name__)

# ─────────────────────────────────────────────
# CONFIGURACIÓN DE REINTENTOS GROQ
# ─────────────────────────────────────────────

_MAX_INTENTOS  = 4     # intentos totales antes de devolver error al cliente
_ESPERA_BASE   = 1.0   # segundos de espera en el primer reintento
_ESPERA_MAX    = 16.0  # tope de espera
_JITTER        = 0.5   # variación aleatoria para evitar thundering herd

# ─────────────────────────────────────────────
# CACHÉ DEL MENÚ EN MEMORIA (DOBLE NIVEL)
#
# NIVEL 1 — Menú completo (get_menu_texto_para_ia):
#   ~800 tokens. Solo se inyecta cuando el cliente pide ver TODO el menú.
#   Útil para la primera interacción o cuando dice "muéstrame el menú".
#
# NIVEL 2 — Menú compacto (get_menu_compacto_para_ia):
#   ~150 tokens. Se inyecta en TODOS los demás mensajes.
#   Contiene categorías + precios + sabores disponibles en una línea por grupo.
#   Opcionalmente complementado con el DETALLE de la sección relevante.
#
# NIVEL 2B — Detalle de sección (get_seccion_para_ia):
#   ~100-150 tokens adicionales. Se agrega al compacto cuando el cliente
#   pregunta específicamente por una categoría (ej: "¿qué granizados tienen?").
#
# AHORRO DE TOKENS:
#   Antes: 800 tokens en cada mensaje (menú completo siempre)
#   Ahora: 150 tokens base + 150 específico si aplica = ~300 tokens máximo
#   Ahorro promedio: 60-80% en llamadas conversacionales sin menú
#
# INVALIDACIÓN: invalidar_cache_menu() limpia ambos cachés.
# TTL: 5 minutos. Los cambios del admin se reflejan en el próximo ciclo.
# ─────────────────────────────────────────────

_MENU_CACHE_TTL = 300   # segundos

_menu_cache: dict = {
    "texto":    None,   # menú completo para la IA
    "timestamp": 0.0,
}

_menu_compacto_cache: dict = {
    "texto":    None,   # menú compacto para la IA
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
#
# Analiza el mensaje del cliente (y el último mensaje del bot como contexto)
# para determinar qué sección del menú inyectar junto al compacto.
#
# ESTRATEGIA:
#   1. Si el cliente pide el menú completo → inyectar menú completo (800 tokens)
#   2. Si menciona una categoría → compacto + detalle de esa sección (~300 tokens)
#   3. Ninguna categoría detectada → solo compacto (~150 tokens)
#
# La detección también mira el último mensaje del bot para manejar respuestas
# cortas sin contexto propio (ej: cliente dice "grande" después de que el bot
# preguntó por tamaño de granizado → sección = granizados).
# ─────────────────────────────────────────────

# Keywords por sección. Orden: de más específico a más general para evitar
# falsos positivos (ej: "leche" → batidos, no bebidas_calientes).
_KEYWORDS_SECCION: list[tuple[str, list[str]]] = [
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
        "empanada", "empanadas", "hawaiana", "pollo", "carne",
    ]),
    ("tostadas", [
        "tostada", "tostadas", "toast", "jamón", "jamon", "mixta",
    ]),
]

# Frases que indican explícitamente que el cliente quiere ver el menú completo.
_FRASES_MENU_COMPLETO = [
    # Solo se inyecta el menú COMPLETO cuando el cliente pide explícitamente ver TODO.
    # Para "menu" o "carta" simples se usa el menú compacto (la IA muestra
    # el resumen de grupos y el cliente puede pedir detalle de cada uno).
    # Esto evita que la IA trunque el menú por límite de tokens en la respuesta.
    "ver todo",
    "muestrame todo", "muéstrame todo",
    "menú completo", "menu completo",
    "todo el menú", "todo el menu",
    "todo lo que tienen", "todo lo que hay",
]


def _detectar_seccion_relevante(mensaje: str, historial: list) -> str | None:
    """
    Detecta qué sección del menú es relevante para el mensaje actual.

    Retorna:
        "completo"   → cliente pide ver todo el menú
        "granizados" → cliente pregunta por granizados (o cualquier otra sección)
        None         → no hay categoría clara → usar solo menú compacto
    """
    msg_norm = mensaje.lower().strip()

    # ── Menú completo explícito ───────────────────────────────────────────
    if any(f in msg_norm for f in _FRASES_MENU_COMPLETO):
        return "completo"

    # ── Búsqueda en mensaje actual ────────────────────────────────────────
    for seccion, keywords in _KEYWORDS_SECCION:
        if any(k in msg_norm for k in keywords):
            return seccion

    # ── Búsqueda en último mensaje del bot (contexto conversacional) ───────
    # Cubre respuestas cortas del cliente como "grande", "de mora", "sí",
    # donde el contexto viene del mensaje anterior del bot.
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
    │ Pide menú completo          │ ~800         │ Menú completo IA          │
    │ Pregunta por una categoría  │ ~300         │ Compacto + sección        │
    │ Conversación general / pago │ ~150         │ Solo compacto             │
    └─────────────────────────────┴──────────────┴───────────────────────────┘

    Invariante: la IA SIEMPRE conoce al menos precios y categorías.
    Para cualquier pregunta de detalle tiene la sección completa disponible.
    """
    seccion = _detectar_seccion_relevante(mensaje, historial)

    if seccion == "completo":
        logger.debug("[MENU_SMART] → Menú completo (~800 tokens)")
        return _get_menu_cacheado()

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

# Mensajes recientes que siempre se envían completos (3 turnos = 6 mensajes)
_VENTANA_RECIENTE = 6

# Solo comprimir cuando el historial supera este umbral.
_UMBRAL_COMPRESION = 8

# Cache: {hash_del_historial_antiguo: resumen_comprimido}
_cache_compresion: dict[str, str] = {}


def _hash_historial(msgs: list) -> str:
    """Hash MD5 de los mensajes para usar como clave de caché."""
    contenido = "".join(f"{m['role']}:{m['content']}" for m in msgs)
    return hashlib.md5(contenido.encode()).hexdigest()


def _comprimir_historial(msgs_antiguos: list) -> str | None:
    """
    Comprime mensajes históricos en un resumen de 1-2 oraciones usando Groq.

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
        response = client.chat.completions.create(
            model=GROQ_MODEL,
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
    Prepara el historial para enviar a Groq.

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
    # Analiza el mensaje y el historial para inyectar solo lo relevante:
    #   - Pide menú completo → ~800 tokens (menú completo)
    #   - Pregunta por categoría → ~300 tokens (compacto + sección)
    #   - Conversación general → ~150 tokens (solo compacto)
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

    try:
        return _llamar_groq_con_backoff(messages)
    except Exception as e:
        logger.error(f"[GROQ] Error definitivo tras {_MAX_INTENTOS} intentos: {e}")
        return "Disculpa, tuve un problema técnico. ¿Me repites tu mensaje? 😊"


def _llamar_groq_con_backoff(messages: list) -> str:
    """
    Llama a la API de Groq con reintentos y backoff exponencial.

    ERRORES REINTENTABLES: RateLimitError (429), APIStatusError 5xx,
        APIConnectionError, APITimeoutError.
    ERRORES FATALES (sin reintento): AuthenticationError (401), BadRequestError (400).

    BACKOFF:
        intento 1 → esperar 1s ± jitter
        intento 2 → esperar 2s ± jitter
        intento 3 → esperar 4s ± jitter
        intento 4 → esperar 8s ± jitter (tope: 16s)
        Para 429 con Retry-After: usar ese valor (max 30s).
    """
    try:
        from groq import (RateLimitError, APIStatusError,
                          APIConnectionError, APITimeoutError,
                          AuthenticationError, BadRequestError)
        ERRORES_REINTENTABLES = (RateLimitError, APIStatusError,
                                 APIConnectionError, APITimeoutError)
        ERRORES_FATALES       = (AuthenticationError, BadRequestError)
    except ImportError:
        ERRORES_REINTENTABLES = ()
        ERRORES_FATALES       = ()

    ultimo_error = None

    for intento in range(1, _MAX_INTENTOS + 1):
        try:
            response = client.chat.completions.create(
                model=GROQ_MODEL,
                messages=messages,
                max_tokens=512,   # 512 permite mostrar secciones de menú completas y resúmenes extensos
                temperature=0.7,
            )
            if intento > 1:
                logger.info(f"[GROQ] Éxito en intento {intento}/{_MAX_INTENTOS}")
            return response.choices[0].message.content

        except ERRORES_FATALES as e:
            logger.error(f"[GROQ] Error fatal: {type(e).__name__}: {e}")
            raise

        except ERRORES_REINTENTABLES as e:
            ultimo_error = e
            es_429       = 'RateLimitError' in type(e).__name__

            if intento == _MAX_INTENTOS:
                logger.error(f"[GROQ] Agotados {_MAX_INTENTOS} intentos. "
                             f"Último error: {type(e).__name__}: {e}")
                raise

            retry_after = _extraer_retry_after(e) if es_429 else None
            if retry_after:
                espera = min(float(retry_after), 30.0)
                logger.warning(f"[GROQ] 429 — Retry-After: {espera}s "
                               f"(intento {intento}/{_MAX_INTENTOS})")
            else:
                espera = min(_ESPERA_BASE * (2 ** (intento - 1)), _ESPERA_MAX)
                espera += random.uniform(-_JITTER, _JITTER)
                espera = max(espera, 0.1)
                nivel  = logging.WARNING if es_429 else logging.INFO
                logger.log(nivel,
                           f"[GROQ] {type(e).__name__} — backoff {espera:.1f}s "
                           f"(intento {intento}/{_MAX_INTENTOS})")

            time.sleep(espera)

        except Exception as e:
            logger.error(f"[GROQ] Error inesperado: {type(e).__name__}: {e}")
            raise

    raise ultimo_error


def _extraer_retry_after(error) -> float | None:
    """
    Extrae el valor del header Retry-After de un RateLimitError de Groq.
    Retorna None si no está disponible → el caller usa backoff exponencial.
    """
    try:
        headers = error.response.headers
        valor   = headers.get("retry-after") or headers.get("Retry-After")
        return float(valor) if valor else None
    except Exception:
        return None


# ─────────────────────────────────────────────
# MODO CONSOLA — prueba rápida sin Telegram
# ─────────────────────────────────────────────
if __name__ == "__main__":
    print("=== PRUEBA IA MESERO RODAVI BAR ===")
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
        historial_test.append({"role": "user", "content": msg})
        historial_test.append({"role": "assistant", "content": respuesta})
        print(f"Bot: {respuesta}\n")
