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
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from groq import Groq
from config import GROQ_API_KEY, GROQ_MODEL
from modules.module_menu import get_menu_texto_para_ia
from ai_prompt import build_system_messages

client = Groq(api_key=GROQ_API_KEY)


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
                           Se usan los últimos 12 para no saturar el contexto
        contexto_cliente : dict con datos del cliente (nombre, preferencias, etc.)
        contexto_carrito : string generado por module_cart.get_contexto_para_ia()
        estado           : estado técnico actual del flujo (clave de ESTADO_CONTEXTOS)
                           Permite a la IA saber qué paso está pendiente y redirigir
                           al cliente naturalmente después de responder su pregunta

    Retorna:
        String con la respuesta de la IA, o mensaje de error amigable si falla Groq.

    ARQUITECTURA IA-FIRST:
        El parámetro 'estado' le indica a la IA qué paso técnico está pendiente.
        Esto permite que la IA responda CUALQUIER mensaje del cliente (preguntas,
        reclamos, correcciones) en CUALQUIER momento del flujo, y siempre pueda
        redirigir al cliente al paso pendiente al final de su respuesta.
        La IA nunca queda muda ni responde con mensajes de sistema genéricos.
    """
    if contexto_cliente is None:
        contexto_cliente = {}

    # El menú se carga desde la BD en cada llamada para reflejar cambios
    # de precio o disponibilidad hechos por el admin sin reiniciar el bot
    menu_texto = get_menu_texto_para_ia()

    # Construir mensajes de sistema desde ai_prompt.py (única fuente de verdad)
    messages = build_system_messages(
        contexto_cliente=contexto_cliente,
        contexto_carrito=contexto_carrito,
        estado=estado,
        menu_texto=menu_texto,
    )

    # Agregar historial (últimos 12 mensajes para mantener contexto sin saturar)
    # 6 mensajes (3 turnos) — suficiente contexto sin saturar el límite de tokens de Groq.
    # El carrito y el estado se inyectan como contexto de sistema, por lo que el historial
    # corto no pierde información del pedido. Aumentar este número provoca errores 413.
    messages.extend(historial[-6:])

    # Mensaje actual del cliente
    messages.append({"role": "user", "content": mensaje_usuario})

    try:
        response = client.chat.completions.create(
            model=GROQ_MODEL,
            messages=messages,
            max_tokens=350,
            temperature=0.7,
        )
        return response.choices[0].message.content

    except Exception as e:
        print(f"[ERROR GROQ] {e}")
        return "Disculpa, tuve un problema técnico. ¿Me repites tu mensaje? 😊"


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
