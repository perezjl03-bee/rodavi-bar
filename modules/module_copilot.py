# module_copilot.py — Copiloto IA para el Administrador — RODAVI BAR
#
# Asistente conversacional en lenguaje natural para el dueño/admin.
# Responde preguntas del negocio en tiempo real y ejecuta acciones
# sobre la BD con confirmación para cambios críticos.
#
# SCOPE v1:
#   Consulta  → ventas, pedidos activos, evaluaciones, top productos, delivery
#   Acción    → cambiar precios, activar/desactivar productos/sabores/promos, broadcast
#
# ── INTEGRACIÓN EN module_admin.py ────────────────────────────────────────
#
#   1. Al inicio del archivo (imports):
#      from modules.module_copilot import (
#          pant_copiloto, procesar_mensaje_copiloto, handle_copilot_callback
#      )
#
#   2. En _kbd_main() — agregar fila copiloto:
#      [_btn("🤖 Copiloto IA", f"{PFX}nav|copiloto")],
#
#   3. En _limpiar_tmp() — agregar "_cop_pending" a la lista:
#      "_cop_pending",
#
#   4. En handle_admin_callback(), nav "main" — limpiar estado copiloto:
#      if d == "main":
#          context.user_data.pop("admin_estado", None)
#          context.user_data.pop("_cop_pending", None)
#          await _resp(query, _txt_main(), _kbd_main(tid))
#
#   5. En handle_admin_callback(), ANTES del bloque "if accion == 'nav'":
#      if query.data.startswith("cop_"):
#          await handle_copilot_callback(update, context, tid)
#          return
#
#   6. En handle_admin_callback(), sección nav — agregar caso copiloto:
#      elif d == "copiloto": await pant_copiloto(query, tid, context)
#
#   7. En handle_admin_mensaje(), DESPUÉS del bloque /cancelar:
#      if estado == "copiloto_activo":
#          await procesar_mensaje_copiloto(tid, texto, update, context)
#          return True
#
# ── INTEGRACIÓN EN main_bot.py ────────────────────────────────────────────
#
#   from modules.module_copilot import iniciar_scheduler_copiloto
#   iniciar_scheduler_copiloto(app)   # antes de app.run_polling()

import json
import logging
import sys
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from groq import Groq
from telegram import InlineKeyboardButton, InlineKeyboardMarkup

from config import GROQ_API_KEY, GROQ_MODEL, ADMIN_CHAT_ID
from modules.module_database import (
    get_connection,
    get_productos_config,
    actualizar_campo_producto,
    activar_desactivar_producto,
    toggle_sabor,
    get_repartidores_disponibles,
)
from modules.module_security import log_accion

logger = logging.getLogger(__name__)


# ═══════════════════════════════════════════════════════════════════
# SECCIÓN 1 — CONSTANTES Y ESTADO EN MEMORIA
# ═══════════════════════════════════════════════════════════════════

_client = Groq(api_key=GROQ_API_KEY)

# Historial de conversación por admin — solo en RAM, por sesión activa
_historial_copilot: dict = {}   # {telegram_id: [{role, content}, ...]}
_MAX_HISTORIAL = 20             # máximo mensajes (10 turnos)

# Tools que requieren confirmación del admin antes de ejecutarse
TOOLS_CRITICAS = {
    "cambiar_precio",
    "toggle_producto",
    "toggle_sabor",
    "toggle_promo",
    "enviar_broadcast_clientes",
}

# Frases de confirmación / cancelación para acciones pendientes
_CONFIRMAR = {
    "sí", "si", "ok", "dale", "confirma", "confirmar", "confirmo",
    "ya", "hazlo", "correcto", "listo", "afirmativo", "si dale",
    "sí confirmo", "si confirmo", "adelante", "si hazlo", "sí hazlo",
}
_CANCELAR = {
    "no", "cancelar", "cancela", "no gracias", "no hagas",
    "para", "no lo hagas", "olvida", "olvídalo", "olvidalo", "nope", "mejor no",
}


# ═══════════════════════════════════════════════════════════════════
# SECCIÓN 2 — SYSTEM PROMPT (se reconstruye en cada llamada)
# ═══════════════════════════════════════════════════════════════════

def _get_catalogo() -> str:
    """Catálogo completo con código, precio y estado activo/inactivo."""
    try:
        productos = get_productos_config(solo_activos=False)
        lineas = ["CATÁLOGO DE PRODUCTOS (código | nombre | precio | estado):"]
        for p in productos:
            estado = "✅ activo" if p.get("activo") else "❌ inactivo"
            lineas.append(f"  {p['codigo']} | {p['nombre']} | ${p['precio']:.2f} | {estado}")
        return "\n".join(lineas)
    except Exception as e:
        logger.warning(f"[COPILOTO] Error cargando catálogo: {e}")
        return "Catálogo no disponible."


def _get_promos_resumen() -> str:
    """Lista de promos con ID y estado para que el modelo pueda referenciarlas."""
    try:
        from modules.module_marketing import get_todas_las_promos
        promos = get_todas_las_promos()
        if not promos:
            return "Sin promociones configuradas."
        lineas = ["PROMOCIONES (id | nombre | estado):"]
        for p in promos:
            estado = "✅ activa" if p.get("activo") else "❌ inactiva"
            lineas.append(f"  {p['id']} | {p['nombre']} | {estado}")
        return "\n".join(lineas)
    except Exception as e:
        logger.warning(f"[COPILOTO] Error cargando promos: {e}")
        return "Promociones no disponibles."


def _build_system_prompt() -> str:
    """System prompt completo con catálogo y promos actuales desde BD."""
    ahora    = datetime.now().strftime("%A %d/%m/%Y — %H:%M")
    catalogo = _get_catalogo()
    promos   = _get_promos_resumen()

    return f"""Eres el copiloto de negocios de RODAVI BAR (Tosagua, Ecuador).
Hablas con el dueño/administrador del negocio. Fecha y hora actual: {ahora}

ESTILO: Directo. Datos exactos. Sin formalismos. Sin "Entendido, procedo a...".
Da cifras cuando te preguntan cifras. Señala problemas sin rodeos. Emojis con moderación.

{catalogo}

{promos}

SABORES POR CATEGORÍA (para toggle_sabor — nombres exactos):
  granizado: Coco, Fresa, Mango, Piña, Maracuyá, Mora, Guanábana, Café, Chocolate, Tamarindo
  jugo:      Fresa, Mango, Piña, Maracuyá, Mora, Guanábana, Naranjilla
  batido:    Fresa, Mango, Piña, Mora, Guanábana, Mamey, Aguacate, Oreo, Guineo, Melón

PROTOCOLO PARA ACCIONES CRÍTICAS (cambiar_precio / toggle_* / enviar_broadcast_clientes):
  1. Llama la tool correspondiente.
  2. La tool responde "CONFIRMACIÓN_REQUERIDA: [descripción exacta del cambio]".
  3. Informa al admin qué va a cambiar con valores exactos (antes → después).
  4. Espera que confirme o cancele — los botones aparecen automáticamente.
  NUNCA uses la frase "CONFIRMACIÓN_REQUERIDA" en tu respuesta al admin."""


# ═══════════════════════════════════════════════════════════════════
# SECCIÓN 3 — DEFINICIÓN DE TOOLS (formato Groq/OpenAI)
# ═══════════════════════════════════════════════════════════════════

TOOLS_DEFINICION = [
    # ── CONSULTAS (ejecución directa, sin confirmación) ────────────
    {
        "type": "function",
        "function": {
            "name": "get_kpis_negocio",
            "description": (
                "Ventas totales, pedidos, ticket promedio y desglose por canal. "
                "Úsala para: '¿cuánto vendimos?', 'ventas de hoy/semana/mes', "
                "'resultados', 'ingresos', 'cuántos pedidos'."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "periodo": {
                        "type": "string",
                        "enum": ["hoy", "semana", "mes"],
                        "description": "Período de tiempo a consultar"
                    }
                },
                "required": ["periodo"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "get_pedidos_activos",
            "description": (
                "Pedidos en curso ahora mismo: en preparación, esperando pago, "
                "en delivery. Úsala para: 'qué pedidos hay', 'pedidos activos', "
                "'qué está pendiente'."
            ),
            "parameters": {"type": "object", "properties": {}}
        }
    },
    {
        "type": "function",
        "function": {
            "name": "get_evaluaciones_recientes",
            "description": (
                "Últimas evaluaciones de clientes con promedios e incidencias. "
                "Úsala para: 'evaluaciones', 'satisfacción', 'quejas', "
                "'calificaciones', 'cómo nos está yendo'."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "horas": {
                        "type": "integer",
                        "description": "Últimas N horas (default: 24)"
                    }
                }
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "get_top_productos",
            "description": (
                "Ranking de productos más vendidos con unidades e ingresos. "
                "Úsala para: 'top productos', 'qué se vende más', "
                "'productos populares', 'ranking'."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "periodo": {
                        "type": "string",
                        "enum": ["hoy", "semana", "mes"]
                    }
                },
                "required": ["periodo"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "get_estado_delivery",
            "description": (
                "Estado del equipo de delivery: repartidores disponibles y "
                "entregas activas. Úsala para: 'delivery', 'repartidores', "
                "'entregas en curso'."
            ),
            "parameters": {"type": "object", "properties": {}}
        }
    },
    # ── ACCIONES CRÍTICAS (requieren confirmación del admin) ───────
    {
        "type": "function",
        "function": {
            "name": "cambiar_precio",
            "description": (
                "Cambia el precio de un producto. SIEMPRE incluye precio_actual "
                "para mostrar el antes/después en la confirmación."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "codigo": {
                        "type": "string",
                        "description": "Código exacto del producto según el catálogo"
                    },
                    "nombre_producto": {
                        "type": "string",
                        "description": "Nombre legible del producto"
                    },
                    "precio_actual": {
                        "type": "number",
                        "description": "Precio actual (del catálogo)"
                    },
                    "precio_nuevo": {
                        "type": "number",
                        "description": "Nuevo precio en dólares"
                    }
                },
                "required": ["codigo", "nombre_producto", "precio_actual", "precio_nuevo"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "toggle_producto",
            "description": "Activa o desactiva un producto del menú.",
            "parameters": {
                "type": "object",
                "properties": {
                    "codigo":          {"type": "string"},
                    "nombre_producto": {"type": "string"},
                    "activo":          {"type": "boolean", "description": "true=activar, false=desactivar"}
                },
                "required": ["codigo", "nombre_producto", "activo"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "toggle_sabor",
            "description": "Activa o desactiva un sabor de granizado, jugo o batido.",
            "parameters": {
                "type": "object",
                "properties": {
                    "categoria": {"type": "string", "enum": ["granizado", "jugo", "batido"]},
                    "sabor":     {"type": "string", "description": "Nombre exacto del sabor (capitalizado)"},
                    "activo":    {"type": "boolean"}
                },
                "required": ["categoria", "sabor", "activo"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "toggle_promo",
            "description": "Activa o desactiva una promoción usando su ID de la lista de promos.",
            "parameters": {
                "type": "object",
                "properties": {
                    "promo_id":    {"type": "integer", "description": "ID exacto de la promo"},
                    "nombre_promo": {"type": "string"},
                    "activo":      {"type": "boolean"}
                },
                "required": ["promo_id", "nombre_promo", "activo"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "enviar_broadcast_clientes",
            "description": "Envía un mensaje masivo a un segmento de clientes.",
            "parameters": {
                "type": "object",
                "properties": {
                    "mensaje": {
                        "type": "string",
                        "description": "Texto completo del mensaje a enviar (puede usar *negrita*)"
                    },
                    "segmento": {
                        "type": "string",
                        "enum": ["todos", "frecuentes", "nuevos", "inactivos", "vip"],
                        "description": "Segmento de clientes destinatarios"
                    }
                },
                "required": ["mensaje", "segmento"]
            }
        }
    },
]


# ═══════════════════════════════════════════════════════════════════
# SECCIÓN 4 — IMPLEMENTACIÓN DE TOOLS DE CONSULTA (sync)
# ═══════════════════════════════════════════════════════════════════

def _tool_get_kpis_negocio(periodo: str) -> str:
    try:
        from modules.module_reports import (
            get_kpis_ventas, get_kpis_clientes,
            _rango_hoy, _rango_semana, _rango_mes,
        )
        if periodo == "hoy":
            desde, hasta = _rango_hoy()
        elif periodo == "semana":
            desde, hasta = _rango_semana()
        else:
            desde, hasta = _rango_mes()

        v = get_kpis_ventas(desde, hasta)
        c = get_kpis_clientes(desde, hasta)

        tasa_conv = (
            round(v["completados"] / v["total_pedidos"] * 100, 1)
            if v["total_pedidos"] else 0
        )
        por_canal = {
            k: {"pedidos": info["pedidos"], "ventas": round(info["ventas"], 2)}
            for k, info in v.get("por_tipo", {}).items()
        }

        result: dict = {
            "periodo":           periodo,
            "pedidos_total":     v["total_pedidos"],
            "pedidos_completados": v["completados"],
            "pedidos_pendientes": v["pendientes"],
            "pedidos_cancelados": v["cancelados"],
            "tasa_conversion_pct": tasa_conv,
            "ventas_totales":    round(v["ventas_totales"], 2),
            "ticket_promedio":   round(v["ticket_promedio"], 2),
            "clientes_activos":  c["total_activos"],
            "clientes_nuevos":   c["nuevos"],
            "clientes_recurrentes": c["recurrentes"],
            "tasa_retencion_pct": c["tasa_retencion"],
            "por_canal":         por_canal,
        }
        if v.get("dia_pico"):
            result["dia_pico"] = v["dia_pico"]

        return json.dumps(result, ensure_ascii=False)
    except Exception as e:
        return f"Error obteniendo KPIs: {e}"


def _tool_get_pedidos_activos() -> str:
    try:
        conn = get_connection()
        c = conn.cursor()
        c.execute("""
            SELECT p.numero_orden, p.telegram_cliente, p.total,
                   p.tipo, p.estado, p.fecha_creacion,
                   u.nombre AS nombre_cliente
            FROM pedidos p
            LEFT JOIN usuarios u ON p.telegram_cliente = u.telegram_id
            WHERE p.estado NOT IN ('entregado', 'cancelado', 'completado')
            ORDER BY p.fecha_creacion DESC
            LIMIT 15
        """)
        pedidos = [dict(r) for r in c.fetchall()]
        conn.close()

        if not pedidos:
            return "No hay pedidos activos en este momento."

        result = []
        for p in pedidos:
            mins_str = "?"
            try:
                created  = datetime.fromisoformat(p["fecha_creacion"])
                mins_str = f"{int((datetime.now() - created).total_seconds() / 60)} min"
            except Exception:
                pass
            result.append({
                "orden":   p["numero_orden"],
                "cliente": p.get("nombre_cliente") or p["telegram_cliente"],
                "total":   round(float(p["total"] or 0), 2),
                "tipo":    p["tipo"],
                "estado":  p["estado"],
                "hace":    mins_str,
            })
        return json.dumps(result, ensure_ascii=False)
    except Exception as e:
        return f"Error obteniendo pedidos activos: {e}"


def _tool_get_evaluaciones_recientes(horas: int = 24) -> str:
    try:
        conn = get_connection()
        c = conn.cursor()
        desde = (datetime.now() - timedelta(hours=horas)).isoformat()
        c.execute("""
            SELECT e.numero_orden,
                   e.puntuacion_producto, e.puntuacion_servicio, e.puntuacion_delivery,
                   e.resena, e.timestamp,
                   u.nombre AS cliente
            FROM evaluaciones e
            LEFT JOIN usuarios u ON e.telegram_cliente = u.telegram_id
            WHERE e.timestamp >= ?
            ORDER BY e.timestamp DESC
            LIMIT 20
        """, (desde,))
        evals = [dict(r) for r in c.fetchall()]
        conn.close()

        if not evals:
            return f"Sin evaluaciones en las últimas {horas}h."

        bajas = [
            e for e in evals
            if any(
                e.get(k) and int(e[k]) <= 2
                for k in ["puntuacion_producto", "puntuacion_servicio", "puntuacion_delivery"]
                if e.get(k) is not None
            )
        ]

        promedios: dict = {}
        for campo in ["puntuacion_producto", "puntuacion_servicio", "puntuacion_delivery"]:
            vals = [int(e[campo]) for e in evals if e.get(campo) is not None]
            promedios[campo] = round(sum(vals) / len(vals), 1) if vals else None

        return json.dumps({
            "periodo_horas":       horas,
            "total_evaluaciones":  len(evals),
            "evaluaciones_bajas":  len(bajas),
            "promedios":           promedios,
            "detalle": [
                {
                    "cliente":  e.get("cliente") or "anónimo",
                    "producto": e["puntuacion_producto"],
                    "servicio": e["puntuacion_servicio"],
                    "delivery": e["puntuacion_delivery"],
                    "resena":   (e["resena"] or "")[:120],
                    "hora":     (e["timestamp"] or "")[:16],
                }
                for e in evals[:10]
            ],
        }, ensure_ascii=False)
    except Exception as e:
        return f"Error obteniendo evaluaciones: {e}"


def _tool_get_top_productos(periodo: str) -> str:
    try:
        from modules.module_reports import (
            get_top_productos, _rango_hoy, _rango_semana, _rango_mes,
        )
        if periodo == "hoy":
            desde, hasta = _rango_hoy()
        elif periodo == "semana":
            desde, hasta = _rango_semana()
        else:
            desde, hasta = _rango_mes()

        top = get_top_productos(desde, hasta, n=8)
        if not top:
            return f"Sin ventas registradas en el período '{periodo}'."

        return json.dumps({
            "periodo": periodo,
            "top": [
                {
                    "posicion": i + 1,
                    "producto": p["nombre"],
                    "unidades": p["cantidad"],
                    "ingresos": round(p["ingresos"], 2),
                }
                for i, p in enumerate(top)
            ],
        }, ensure_ascii=False)
    except Exception as e:
        return f"Error obteniendo top productos: {e}"


def _tool_get_estado_delivery() -> str:
    try:
        repartidores = get_repartidores_disponibles()
        conn = get_connection()
        c = conn.cursor()
        c.execute("""
            SELECT COUNT(*) AS activas FROM entregas
            WHERE estado NOT IN ('entregado', 'cancelado')
        """)
        activas = c.fetchone()["activas"]
        conn.close()

        return json.dumps({
            "repartidores_disponibles": len(repartidores),
            "entregas_activas":         activas,
            "repartidores": [
                {
                    "nombre":           r.get("nombre") or r["telegram_id"],
                    "vehiculo":         r.get("vehiculo") or "?",
                    "entregas_activas": r.get("entregas_activas") or 0,
                }
                for r in repartidores
            ],
        }, ensure_ascii=False)
    except Exception as e:
        return f"Error obteniendo estado delivery: {e}"


def _ejecutar_tool_consulta(tool_name: str, args: dict) -> str:
    """Dispatcher de tools de consulta (sin side effects). Retorna string."""
    try:
        if tool_name == "get_kpis_negocio":
            return _tool_get_kpis_negocio(args.get("periodo", "hoy"))
        if tool_name == "get_pedidos_activos":
            return _tool_get_pedidos_activos()
        if tool_name == "get_evaluaciones_recientes":
            return _tool_get_evaluaciones_recientes(int(args.get("horas", 24)))
        if tool_name == "get_top_productos":
            return _tool_get_top_productos(args.get("periodo", "semana"))
        if tool_name == "get_estado_delivery":
            return _tool_get_estado_delivery()
        return f"Tool de consulta '{tool_name}' no implementada."
    except Exception as e:
        logger.error(f"[COPILOTO] Error en tool '{tool_name}': {e}")
        return f"Error ejecutando {tool_name}: {e}"


# ═══════════════════════════════════════════════════════════════════
# SECCIÓN 5 — EJECUCIÓN DE ACCIONES CRÍTICAS (async)
# ═══════════════════════════════════════════════════════════════════

async def _ejecutar_accion_critica(
    pending: dict,
    context,
    telegram_id: str
) -> str:
    """Ejecuta la acción crítica confirmada por el admin. Retorna descripción del resultado."""
    tool = pending["tool"]
    args = pending["args"]

    try:
        # ── Cambiar precio ──────────────────────────────────────────────
        if tool == "cambiar_precio":
            exito = actualizar_campo_producto(
                args["codigo"], "precio", float(args["precio_nuevo"]), telegram_id
            )
            if exito:
                _invalidar_menu()
                log_accion(telegram_id, "copiloto_cambio_precio", {
                    "codigo":     args["codigo"],
                    "precio_ant": args["precio_actual"],
                    "precio_nvo": args["precio_nuevo"],
                })
                return (
                    f"Precio actualizado: *{args['nombre_producto']}* "
                    f"${float(args['precio_actual']):.2f} → ${float(args['precio_nuevo']):.2f}"
                )
            return f"No se pudo actualizar el precio de {args['nombre_producto']}."

        # ── Toggle producto ─────────────────────────────────────────────
        if tool == "toggle_producto":
            activar_desactivar_producto(args["codigo"], bool(args["activo"]), telegram_id)
            _invalidar_menu()
            estado = "activado ✅" if args["activo"] else "desactivado ❌"
            log_accion(telegram_id, "copiloto_toggle_producto", {
                "codigo": args["codigo"],
                "activo": args["activo"],
            })
            return f"*{args['nombre_producto']}* {estado} del menú."

        # ── Toggle sabor ────────────────────────────────────────────────
        if tool == "toggle_sabor":
            ok = toggle_sabor(
                args["categoria"], args["sabor"], bool(args["activo"]), telegram_id
            )
            if ok:
                _invalidar_menu()
                estado = "activado ✅" if args["activo"] else "desactivado ❌"
                log_accion(telegram_id, "copiloto_toggle_sabor", {
                    "categoria": args["categoria"],
                    "sabor":     args["sabor"],
                    "activo":    args["activo"],
                })
                return f"Sabor *{args['sabor']}* ({args['categoria']}) {estado}."
            return (
                f"No se encontró el sabor '{args['sabor']}' en {args['categoria']}. "
                f"Verificá el nombre exacto."
            )

        # ── Toggle promo ────────────────────────────────────────────────
        if tool == "toggle_promo":
            from modules.module_marketing import toggle_promo as _toggle_promo_fn
            ok = _toggle_promo_fn(int(args["promo_id"]), bool(args["activo"]), telegram_id)
            if ok:
                estado = "activada ✅" if args["activo"] else "desactivada ❌"
                log_accion(telegram_id, "copiloto_toggle_promo", {
                    "promo_id": args["promo_id"],
                    "activo":   args["activo"],
                })
                return f"Promo *{args['nombre_promo']}* {estado}."
            return f"No se pudo cambiar la promo ID {args['promo_id']}."

        # ── Broadcast ───────────────────────────────────────────────────
        if tool == "enviar_broadcast_clientes":
            from modules.module_marketing import ejecutar_broadcast
            resultado = await ejecutar_broadcast(
                context, args["mensaje"], args["segmento"], telegram_id
            )
            log_accion(telegram_id, "copiloto_broadcast", {
                "segmento": args["segmento"],
                "enviados": resultado.get("enviados", 0),
            })
            return (
                f"Broadcast enviado: *{resultado['enviados']}/{resultado['total']}* "
                f"mensajes al segmento '{args['segmento']}'."
            )

        return f"Acción '{tool}' no reconocida."

    except Exception as e:
        logger.error(f"[COPILOTO] Error ejecutando {tool}: {e}")
        return f"Error ejecutando la acción: {e}"


def _invalidar_menu() -> None:
    """Invalida caché del menú después de cambios en productos/sabores."""
    try:
        from modules.module_ai_waiter import invalidar_cache_menu
        invalidar_cache_menu()
    except Exception:
        pass


# ═══════════════════════════════════════════════════════════════════
# SECCIÓN 6 — HANDLER PRINCIPAL (async)
# ═══════════════════════════════════════════════════════════════════

def _append_historial(telegram_id: str, role: str, content: str) -> None:
    """Agrega un mensaje al historial del copiloto, manteniendo el límite."""
    if telegram_id not in _historial_copilot:
        _historial_copilot[telegram_id] = []
    _historial_copilot[telegram_id].append({"role": role, "content": content})
    if len(_historial_copilot[telegram_id]) > _MAX_HISTORIAL:
        _historial_copilot[telegram_id] = _historial_copilot[telegram_id][-_MAX_HISTORIAL:]


def _kbd_confirmacion() -> InlineKeyboardMarkup:
    """Botones de confirmación / cancelación para acciones críticas."""
    return InlineKeyboardMarkup([[
        InlineKeyboardButton("✅ Confirmar", callback_data="cop_ok"),
        InlineKeyboardButton("❌ Cancelar",  callback_data="cop_cancel"),
    ]])


async def procesar_mensaje_copiloto(
    telegram_id: str,
    texto: str,
    update,
    context,
) -> None:
    """
    Handler principal del copiloto. Llamar desde handle_admin_mensaje()
    cuando admin_estado == "copiloto_activo".
    """
    texto_norm = texto.lower().strip()

    # Guard: texto vacío falla en Groq y corrompe el historial
    if not texto_norm:
        await context.bot.send_message(
            chat_id=int(telegram_id),
            text="No recibí tu mensaje. Escribílo directamente en el chat 😊"
        )
        return

    # ── Verificar acción crítica pendiente de confirmación ────────────────
    pending = context.user_data.get("_cop_pending")

    if pending:
        if texto_norm in _CONFIRMAR:
            resultado = await _ejecutar_accion_critica(pending, context, telegram_id)
            respuesta = f"✅ {resultado}"
            _append_historial(telegram_id, "user",      texto)
            _append_historial(telegram_id, "assistant", respuesta)
            context.user_data.pop("_cop_pending", None)
            await context.bot.send_message(
                chat_id=int(telegram_id),
                text=respuesta,
                parse_mode="Markdown"
            )
            return

        if texto_norm in _CANCELAR:
            respuesta = "❌ Cancelado. ¿Qué más necesitás?"
            _append_historial(telegram_id, "user",      texto)
            _append_historial(telegram_id, "assistant", respuesta)
            context.user_data.pop("_cop_pending", None)
            await context.bot.send_message(chat_id=int(telegram_id), text=respuesta)
            return

        # Nueva consulta mientras hay pending → cancelar pending y continuar
        context.user_data.pop("_cop_pending", None)
        await context.bot.send_message(
            chat_id=int(telegram_id),
            text="_(Acción anterior cancelada — respondiendo tu nueva consulta)_",
            parse_mode="Markdown"
        )

    # ── Llamada a Groq con tool calling ───────────────────────────────────
    historial = list(_historial_copilot.get(telegram_id, []))

    # messages completo para Groq (historial limpio + mensaje actual)
    messages: list = [{"role": "system", "content": _build_system_prompt()}]
    messages.extend(historial)
    messages.append({"role": "user", "content": texto})

    respuesta_final: str | None = None

    try:
        for _iteracion in range(5):   # máximo 5 iteraciones de tool calling
            response = _client.chat.completions.create(
                model=GROQ_MODEL,
                messages=messages,
                tools=TOOLS_DEFINICION,
                tool_choice="auto",
                max_tokens=1024,
                temperature=0.3,
            )

            msg = response.choices[0].message

            if not msg.tool_calls:
                # Respuesta final — sin tool calls
                respuesta_final = msg.content or "Sin respuesta del modelo."
                break

            # Construir y agregar el mensaje del asistente con tool_calls
            tc_list = [
                {
                    "id":   tc.id,
                    "type": "function",
                    "function": {
                        "name":      tc.function.name,
                        "arguments": tc.function.arguments,
                    }
                }
                for tc in msg.tool_calls
            ]
            messages.append({
                "role":       "assistant",
                "content":    msg.content or "",
                "tool_calls": tc_list,
            })

            pending_tool: str | None = None   # solo 1 acción crítica por turno

            for tc in msg.tool_calls:
                tool_name = tc.function.name
                try:
                    tool_args = json.loads(tc.function.arguments)
                except (json.JSONDecodeError, TypeError):
                    tool_args = {}

                if tool_name in TOOLS_CRITICAS:
                    if pending_tool:
                        # Ya hay una acción crítica pendiente — ignorar esta
                        result = (
                            "Solo se puede procesar una acción crítica a la vez. "
                            "El admin confirmará la acción anterior primero."
                        )
                    else:
                        # Guardar como pendiente — NO ejecutar todavía
                        context.user_data["_cop_pending"] = {
                            "tool": tool_name,
                            "args": tool_args,
                        }
                        pending_tool = tool_name
                        result = (
                            f"CONFIRMACIÓN_REQUERIDA: La acción '{tool_name}' con "
                            f"parámetros {json.dumps(tool_args, ensure_ascii=False)} "
                            f"está lista para ejecutarse, pero requiere confirmación "
                            f"del administrador."
                        )
                else:
                    result = _ejecutar_tool_consulta(tool_name, tool_args)

                messages.append({
                    "role":         "tool",
                    "tool_call_id": tc.id,
                    "content":      str(result),
                })

            # Si hay pending, continuar el loop para que el modelo
            # genere el mensaje de confirmación con los datos exactos
            if pending_tool:
                continue

        if respuesta_final is None:
            respuesta_final = (
                "Algo salió mal procesando tu solicitud. "
                "Intentá de nuevo o usá /admin."
            )

    except Exception as e:
        logger.error(f"[COPILOTO] Error Groq: {e}")
        respuesta_final = f"⚠️ Error técnico: {e}\n\nIntentá de nuevo."

    # ── Guardar en historial (solo texto limpio, sin tool calls) ──────────
    _append_historial(telegram_id, "user",      texto)
    _append_historial(telegram_id, "assistant", respuesta_final)

    # ── Enviar respuesta — con botones si hay acción pendiente ────────────
    tiene_pending = bool(context.user_data.get("_cop_pending"))

    if tiene_pending:
        await context.bot.send_message(
            chat_id=int(telegram_id),
            text=respuesta_final,
            parse_mode="Markdown",
            reply_markup=_kbd_confirmacion()
        )
    else:
        await context.bot.send_message(
            chat_id=int(telegram_id),
            text=respuesta_final,
            parse_mode="Markdown"
        )


# ═══════════════════════════════════════════════════════════════════
# SECCIÓN 7 — CALLBACK HANDLER (botones cop_ok / cop_cancel)
# ═══════════════════════════════════════════════════════════════════

async def handle_copilot_callback(update, context, telegram_id: str) -> None:
    """
    Maneja los callbacks de confirmación del copiloto (cop_ok / cop_cancel).
    Registrar en handle_admin_callback():
        if query.data.startswith("cop_"): await handle_copilot_callback(...)
    """
    query  = update.callback_query
    accion = query.data

    try:
        await query.answer()
    except Exception:
        pass

    pending = context.user_data.get("_cop_pending")

    if not pending:
        try:
            await query.edit_message_reply_markup(reply_markup=None)
        except Exception:
            pass
        await context.bot.send_message(
            chat_id=int(telegram_id),
            text="No hay acción pendiente. ¿Qué necesitás?"
        )
        return

    if accion == "cop_ok":
        resultado = await _ejecutar_accion_critica(pending, context, telegram_id)
        respuesta = f"✅ {resultado}"
        _append_historial(telegram_id, "user",      "[confirmó con botón]")
        _append_historial(telegram_id, "assistant", respuesta)
        context.user_data.pop("_cop_pending", None)
        try:
            await query.edit_message_text(
                text=(query.message.text or "") + f"\n\n{respuesta}",
                parse_mode="Markdown"
            )
        except Exception:
            await context.bot.send_message(
                chat_id=int(telegram_id),
                text=respuesta,
                parse_mode="Markdown"
            )

    elif accion == "cop_cancel":
        context.user_data.pop("_cop_pending", None)
        _append_historial(telegram_id, "user",      "[canceló con botón]")
        _append_historial(telegram_id, "assistant", "❌ Cancelado.")
        try:
            await query.edit_message_reply_markup(reply_markup=None)
        except Exception:
            pass
        await context.bot.send_message(
            chat_id=int(telegram_id),
            text="❌ Cancelado. ¿Qué más necesitás?"
        )


# ═══════════════════════════════════════════════════════════════════
# SECCIÓN 8 — PANEL INICIAL DEL COPILOTO (mini-dashboard)
# ═══════════════════════════════════════════════════════════════════

async def pant_copiloto(query, tid: str, context) -> None:
    """
    Panel de entrada del copiloto con mini-dashboard de hoy.
    Llamar desde handle_admin_callback() cuando nav == "copiloto".
    """
    # Inicializar sesión limpia
    _historial_copilot[tid] = []
    context.user_data.pop("_cop_pending", None)
    context.user_data["admin_estado"] = "copiloto_activo"

    # Mini-dashboard: ventas de hoy
    kpis_txt = ""
    try:
        from modules.module_reports import get_kpis_ventas, _rango_hoy
        desde, hasta = _rango_hoy()
        v = get_kpis_ventas(desde, hasta)
        kpis_txt = (
            f"\n📦 Hoy: *{v['total_pedidos']}* pedidos  |  "
            f"💰 *${v['ventas_totales']:.2f}* ventas"
        )
    except Exception:
        pass

    # Pedidos activos en este momento
    activos_txt = ""
    try:
        raw = _tool_get_pedidos_activos()
        if raw != "No hay pedidos activos en este momento.":
            activos = json.loads(raw)
            if activos:
                activos_txt = f"\n⏳ Activos ahora: *{len(activos)}* pedido(s) en curso"
    except Exception:
        pass

    mensaje = (
        f"🤖 *COPILOTO RODAVI BAR*\n"
        f"━━━━━━━━━━━━━━━━━━━━━"
        f"{kpis_txt}"
        f"{activos_txt}\n\n"
        f"Escríbeme en lenguaje natural:\n"
        f"• `¿cuánto vendimos esta semana?`\n"
        f"• `sube el precio de la Rusa a $4`\n"
        f"• `desactiva el granizado de tamarindo`\n"
        f"• `activa la promo del martes`\n"
        f"• `mandá un mensaje a los clientes frecuentes`\n\n"
        f"_/cancelar para volver al panel admin_"
    )

    kbd = InlineKeyboardMarkup([[
        InlineKeyboardButton("◀️ Volver al panel", callback_data="adm_nav|main")
    ]])

    try:
        await query.edit_message_text(text=mensaje, parse_mode="Markdown", reply_markup=kbd)
    except Exception:
        try:
            await query.message.reply_text(text=mensaje, parse_mode="Markdown", reply_markup=kbd)
        except Exception as e:
            logger.error(f"[COPILOTO] Error mostrando panel: {e}")


def limpiar_sesion_copiloto(telegram_id: str) -> None:
    """Limpia el historial del copiloto. Llamar si se necesita resetear la sesión."""
    _historial_copilot.pop(telegram_id, None)


# ═══════════════════════════════════════════════════════════════════
# SECCIÓN 9 — JOB DE ALERTAS PROACTIVAS
# ═══════════════════════════════════════════════════════════════════

def _get_pedidos_sin_despachar(minutos: int = 20) -> list:
    """Pedidos con pago confirmado que llevan más de N minutos sin despachar."""
    try:
        conn = get_connection()
        c = conn.cursor()
        limite = (datetime.now() - timedelta(minutes=minutos)).isoformat()
        c.execute("""
            SELECT p.numero_orden, p.tipo, p.total, p.fecha_creacion,
                   u.nombre AS cliente
            FROM pedidos p
            LEFT JOIN usuarios u ON p.telegram_cliente = u.telegram_id
            WHERE p.estado = 'pago_confirmado'
              AND p.fecha_creacion <= ?
            ORDER BY p.fecha_creacion ASC
        """, (limite,))
        rows = [dict(r) for r in c.fetchall()]
        conn.close()
        return rows
    except Exception as e:
        logger.warning(f"[COPILOTO-ALERT] Pedidos sin despachar: {e}")
        return []


def _get_evaluaciones_bajas_recientes(horas: int = 2) -> list:
    """Evaluaciones con puntuación ≤ 2 en las últimas N horas."""
    try:
        conn = get_connection()
        c = conn.cursor()
        desde = (datetime.now() - timedelta(hours=horas)).isoformat()
        c.execute("""
            SELECT e.numero_orden,
                   e.puntuacion_producto, e.puntuacion_servicio,
                   e.puntuacion_delivery, e.resena,
                   u.nombre AS cliente
            FROM evaluaciones e
            LEFT JOIN usuarios u ON e.telegram_cliente = u.telegram_id
            WHERE e.timestamp >= ?
              AND (
                  (e.puntuacion_producto IS NOT NULL AND e.puntuacion_producto <= 2)
               OR (e.puntuacion_servicio IS NOT NULL AND e.puntuacion_servicio <= 2)
               OR (e.puntuacion_delivery IS NOT NULL AND e.puntuacion_delivery <= 2)
              )
            ORDER BY e.timestamp DESC
        """, (desde,))
        rows = [dict(r) for r in c.fetchall()]
        conn.close()
        return rows
    except Exception as e:
        logger.warning(f"[COPILOTO-ALERT] Evaluaciones bajas: {e}")
        return []


def _get_entregas_sin_confirmar(minutos: int = 40) -> list:
    """Entregas en camino que llevan más de N minutos sin confirmarse."""
    try:
        conn = get_connection()
        c = conn.cursor()
        limite = (datetime.now() - timedelta(minutes=minutos)).isoformat()
        c.execute("""
            SELECT e.numero_orden, e.fecha_asignacion,
                   r.nombre AS delivery
            FROM entregas e
            LEFT JOIN repartidores r ON e.telegram_delivery = r.telegram_id
            WHERE e.estado = 'en_camino'
              AND e.fecha_asignacion <= ?
        """, (limite,))
        rows = [dict(r) for r in c.fetchall()]
        conn.close()
        return rows
    except Exception as e:
        logger.warning(f"[COPILOTO-ALERT] Entregas sin confirmar: {e}")
        return []


async def _job_alertas_proactivas(context) -> None:
    """
    Job periódico — envía alertas al admin si hay situaciones críticas.
    Solo actúa en horario de operación del bar (14:00–00:00).
    """
    ahora = datetime.now()
    # Fuera del horario de operación → no hacer nada
    if not (14 <= ahora.hour <= 23):
        return

    alertas: list = []

    # ── 1. Pedidos con pago confirmado sin despachar hace +20 min ──────────
    lentos = _get_pedidos_sin_despachar(minutos=20)
    if lentos:
        lineas = "\n".join(
            f"  • `{p['numero_orden'][-8:]}` — "
            f"{p.get('cliente') or 'cliente'} "
            f"({p.get('tipo', '?')}) ${float(p['total'] or 0):.2f}"
            for p in lentos
        )
        alertas.append(
            f"⚠️ *{len(lentos)} pedido(s) sin despachar* (+20 min):\n{lineas}"
        )

    # ── 2. Evaluaciones bajas en las últimas 2h ────────────────────────────
    bajas = _get_evaluaciones_bajas_recientes(horas=2)
    if bajas:
        lineas = "\n".join(
            f"  • `{b['numero_orden'][-8:]}` — "
            f"prod:{b.get('puntuacion_producto','?')} "
            f"serv:{b.get('puntuacion_servicio','?')}"
            + (f" — \"{(b['resena'] or '')[:50]}\"" if b.get("resena") else "")
            for b in bajas
        )
        alertas.append(
            f"⭐ *{len(bajas)} evaluación(es) baja(s)* (últimas 2h):\n{lineas}"
        )

    # ── 3. Entregas sin confirmar hace +40 min ─────────────────────────────
    sin_confirm = _get_entregas_sin_confirmar(minutos=40)
    if sin_confirm:
        lineas = "\n".join(
            f"  • `{e['numero_orden'][-8:]}` — "
            f"{e.get('delivery') or 'delivery sin nombre'}"
            for e in sin_confirm
        )
        alertas.append(
            f"🛵 *{len(sin_confirm)} entrega(s) sin confirmar* (+40 min):\n{lineas}"
        )

    if not alertas:
        return

    msg  = "🤖 *ALERTA COPILOTO*\n"
    msg += "━━━━━━━━━━━━━━━━━━━━━\n"
    msg += "\n\n".join(alertas)
    msg += "\n\n_/admin → 🤖 Copiloto para gestionar_"

    try:
        await context.bot.send_message(
            chat_id=ADMIN_CHAT_ID,
            text=msg,
            parse_mode="Markdown"
        )
        logger.info(f"[COPILOTO-ALERT] {len(alertas)} alerta(s) enviadas al admin.")
    except Exception as e:
        logger.error(f"[COPILOTO-ALERT] Error enviando alertas: {e}")


# ═══════════════════════════════════════════════════════════════════
# SECCIÓN 10 — SCHEDULER
# ═══════════════════════════════════════════════════════════════════

def iniciar_scheduler_copiloto(app) -> None:
    """
    Registra el job de alertas proactivas en el job_queue.
    Llamar desde main_bot.py antes de app.run_polling().
    """
    if not hasattr(app, "job_queue") or app.job_queue is None:
        logger.warning("[COPILOTO] job_queue no disponible. Alertas proactivas no iniciadas.")
        return

    app.job_queue.run_repeating(
        _job_alertas_proactivas,
        interval=1800,   # cada 30 minutos
        first=120,       # primera verificación 2 min después del arranque del bot
        name="copiloto_alertas_proactivas"
    )
    logger.info("[COPILOTO] Scheduler de alertas proactivas iniciado (cada 30 min, 14-00h).")
