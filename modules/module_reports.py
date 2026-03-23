# module_reports.py — Informes y análisis ejecutivo RODAVI BAR
#
# ACTIVACIÓN EN main_bot.py (agregar estas 3 líneas):
#
#   from modules.module_reports import handle_reportes_command, handle_reportes_callback
#
#   app.add_handler(CommandHandler("reportes", handle_reportes_command))
#
#   En handle_botones(), dentro del bloque de callbacks:
#   if query.data.startswith("rpt_"):
#       await handle_reportes_callback(update, context)
#       return
#
# ACCESO: Solo ROL_ADMIN_NEGOCIO y ROL_ADMIN_TECNICO
# COMANDO: /reportes
#
# REPORTES DISPONIBLES:
#   📅 Hoy             → ventas + pedidos del día actual
#   📆 Semanal         → últimos 7 días
#   📊 Mensual         → últimos 30 días
#   🏆 Top productos   → los más pedidos en cualquier período
#   ⭐ Satisfacción    → evaluaciones y reseñas de clientes
#   🧠 Informe IA      → análisis ejecutivo completo con Groq
#      └→ Incluye: operaciones, marketing, finanzas y plan de acción

import sys
import json
import sqlite3
import os
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from groq import Groq
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import ContextTypes

from config import DB_PATH, GROQ_API_KEY, GROQ_MODEL, REPORTS_PATH
from modules.module_security import puede_ver_reportes, log_accion
from modules import module_notifications as notif


# ─────────────────────────────────────────────
# INICIALIZACIÓN
# ─────────────────────────────────────────────

_groq_client = Groq(api_key=GROQ_API_KEY)
os.makedirs(REPORTS_PATH, exist_ok=True)

# Prefijo de todos los callbacks de este módulo
PFX = "rpt_"


# ─────────────────────────────────────────────
# HELPERS DE CONEXIÓN Y FECHAS
# ─────────────────────────────────────────────

def _conn() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def _rango_hoy() -> tuple[str, str]:
    hoy  = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    fin  = hoy.replace(hour=23, minute=59, second=59)
    return hoy.isoformat(), fin.isoformat()


def _rango_semana() -> tuple[str, str]:
    fin   = datetime.now()
    inicio = fin - timedelta(days=7)
    return inicio.isoformat(), fin.isoformat()


def _rango_mes() -> tuple[str, str]:
    fin   = datetime.now()
    inicio = fin - timedelta(days=30)
    return inicio.isoformat(), fin.isoformat()


def _rango_anterior(desde: str, hasta: str) -> tuple[str, str]:
    """Devuelve el período anterior de igual duración (para calcular variación %)."""
    d = datetime.fromisoformat(desde)
    h = datetime.fromisoformat(hasta)
    delta = h - d
    return (d - delta).isoformat(), d.isoformat()


def _variacion(actual: float, anterior: float) -> str:
    """Devuelve '▲ +12%' o '▼ -5%' o '— sin datos previos'."""
    if anterior == 0:
        return "— sin datos previos"
    pct = ((actual - anterior) / anterior) * 100
    flecha = "▲" if pct >= 0 else "▼"
    return f"{flecha} {pct:+.1f}%"


# ─────────────────────────────────────────────
# CONSULTAS A BASE DE DATOS
# ─────────────────────────────────────────────

def get_kpis_ventas(desde: str, hasta: str) -> dict:
    """
    Retorna dict con todos los KPIs de ventas del período.
    Solo considera pedidos en estado 'entregado' o 'despachado' como ventas reales.
    """
    conn = _conn()
    c = conn.cursor()

    # ── Totales generales ────────────────────────────────────
    c.execute("""
        SELECT
            COUNT(*)                                                              AS total_pedidos,
            COUNT(CASE WHEN estado IN ('entregado','despachado') THEN 1 END)      AS completados,
            COUNT(CASE WHEN estado = 'pendiente'                 THEN 1 END)      AS pendientes,
            COUNT(CASE WHEN estado = 'cancelado'                 THEN 1 END)      AS cancelados,
            COALESCE(SUM(CASE WHEN estado IN ('entregado','despachado')
                              THEN total ELSE 0 END), 0)                          AS ventas_totales,
            COALESCE(AVG(CASE WHEN estado IN ('entregado','despachado')
                              THEN total END), 0)                                  AS ticket_promedio,
            COUNT(DISTINCT telegram_cliente)                                       AS clientes_unicos
        FROM pedidos
        WHERE fecha_creacion BETWEEN ? AND ?
    """, (desde, hasta))
    row = dict(c.fetchone())

    # ── Ventas por tipo de servicio ──────────────────────────
    c.execute("""
        SELECT tipo,
               COUNT(*) AS pedidos,
               COALESCE(SUM(total), 0) AS ventas
        FROM pedidos
        WHERE estado IN ('entregado','despachado')
          AND fecha_creacion BETWEEN ? AND ?
        GROUP BY tipo
    """, (desde, hasta))
    por_tipo = {r['tipo']: {'pedidos': r['pedidos'], 'ventas': r['ventas']}
                for r in c.fetchall()}

    # ── Ventas por día (para identificar pico) ───────────────
    c.execute("""
        SELECT DATE(fecha_creacion) AS dia,
               COUNT(*) AS pedidos,
               COALESCE(SUM(total), 0) AS ventas
        FROM pedidos
        WHERE estado IN ('entregado','despachado')
          AND fecha_creacion BETWEEN ? AND ?
        GROUP BY DATE(fecha_creacion)
        ORDER BY ventas DESC
        LIMIT 1
    """, (desde, hasta))
    pico = c.fetchone()
    row['dia_pico'] = dict(pico) if pico else None

    # ── KPIs de pagos ────────────────────────────────────────
    c.execute("""
        SELECT
            metodo,
            COUNT(*) AS usos,
            COALESCE(SUM(valor), 0) AS total_recaudado,
            COUNT(CASE WHEN estado = 'rechazado' THEN 1 END) AS errores
        FROM pagos
        WHERE timestamp BETWEEN ? AND ?
        GROUP BY metodo
    """, (desde, hasta))
    por_metodo = {r['metodo']: dict(r) for r in c.fetchall()}

    conn.close()

    row['por_tipo']   = por_tipo
    row['por_metodo'] = por_metodo
    return row


def get_top_productos(desde: str, hasta: str, n: int = 8) -> list[dict]:
    """
    Retorna los N productos más vendidos en el período.
    Parsea el campo JSON 'items' de cada pedido completado.
    """
    conn = _conn()
    c = conn.cursor()
    c.execute("""
        SELECT items FROM pedidos
        WHERE estado IN ('entregado','despachado')
          AND fecha_creacion BETWEEN ? AND ?
    """, (desde, hasta))
    rows = c.fetchall()
    conn.close()

    conteo: dict[str, dict] = {}
    for row in rows:
        try:
            items = json.loads(row['items'])
        except (json.JSONDecodeError, TypeError):
            continue
        for item in items:
            nombre = item.get('nombre', 'Desconocido')
            cat    = item.get('categoria', '')
            cant   = int(item.get('cantidad', 1))
            precio = float(item.get('precio', 0))
            if nombre not in conteo:
                conteo[nombre] = {'nombre': nombre, 'categoria': cat,
                                  'cantidad': 0, 'ingresos': 0.0}
            conteo[nombre]['cantidad']  += cant
            conteo[nombre]['ingresos']  += cant * precio

    ranking = sorted(conteo.values(), key=lambda x: x['cantidad'], reverse=True)
    return ranking[:n]


def get_kpis_satisfaccion(desde: str, hasta: str) -> dict:
    """
    Retorna promedios de evaluaciones, tasa de respuesta y lista de reseñas.
    """
    conn = _conn()
    c = conn.cursor()

    c.execute("""
        SELECT
            COUNT(*)                          AS total_evaluaciones,
            COALESCE(AVG(puntuacion_producto),0) AS avg_producto,
            COALESCE(AVG(puntuacion_servicio),0) AS avg_servicio,
            COALESCE(AVG(puntuacion_delivery),0) AS avg_delivery
        FROM evaluaciones
        WHERE timestamp BETWEEN ? AND ?
    """, (desde, hasta))
    row = dict(c.fetchone())

    # Reseñas de texto libre
    c.execute("""
        SELECT resena FROM evaluaciones
        WHERE timestamp BETWEEN ? AND ?
          AND resena IS NOT NULL
          AND resena != ''
        ORDER BY timestamp DESC
        LIMIT 20
    """, (desde, hasta))
    row['resenas'] = [r['resena'] for r in c.fetchall()]

    # Total pedidos del período (para calcular tasa de evaluación)
    c.execute("""
        SELECT COUNT(*) AS total
        FROM pedidos
        WHERE estado IN ('entregado','despachado')
          AND fecha_creacion BETWEEN ? AND ?
    """, (desde, hasta))
    total_ped = c.fetchone()['total']
    row['tasa_evaluacion'] = (
        round(row['total_evaluaciones'] / total_ped * 100, 1)
        if total_ped > 0 else 0
    )

    conn.close()
    return row


def get_kpis_delivery(desde: str, hasta: str) -> dict:
    """
    Retorna KPIs exclusivos del canal a domicilio.

    CORRECCIONES:
    ─────────────────────────────────────────────────────────────────────
    BUG 1: La query original filtraba `estado = 'entregada'` pero
    module_delivery.py persiste el estado como 'entregado' (sin 'a').
    El contador de entregas completadas siempre devolvía 0.
    FIX: Ahora filtra IN ('entregado', 'entregada') para cubrir ambas
    variantes, presentes y futuras.

    BUG 2: La query de incidencias filtraba `estado IN ('inconforme',
    'no_recibido')` en la tabla pedidos, pero ningún módulo escribe esos
    estados en pedidos. El contador siempre devolvía 0.
    FIX: Ahora usa la tabla evaluaciones como fuente de verdad para
    incidencias. Una incidencia es cualquier entrega a domicilio donde
    el cliente calificó producto o delivery con 2 estrellas o menos.
    Esto cubre tanto el flujo 'inconforme' (cliente evalúa con nota baja)
    como cualquier variante futura del flujo de reclamos.
    ─────────────────────────────────────────────────────────────────────
    """
    conn = _conn()
    c = conn.cursor()

    # ── BUG 1 FIX: IN ('entregado','entregada') en lugar de = 'entregada' ──
    c.execute("""
        SELECT
            COUNT(*)                                                   AS total_entregas,
            COUNT(CASE WHEN estado IN ('entregado','entregada') THEN 1 END) AS entregadas_ok,
            COALESCE(AVG(precio_delivery), 0)                          AS precio_promedio_delivery
        FROM entregas
        WHERE fecha_asignacion BETWEEN ? AND ?
    """, (desde, hasta))
    row = dict(c.fetchone())

    # ── BUG 2 FIX: incidencias desde evaluaciones (fuente real de reclamos) ──
    # Una incidencia = pedido domicilio donde cliente calificó ≤ 2 estrellas
    # en producto O en delivery. Cubre: flujo 'inconforme' y evaluaciones bajas.
    c.execute("""
        SELECT COUNT(DISTINCT e.numero_orden) AS incidencias
        FROM evaluaciones e
        INNER JOIN pedidos p ON e.numero_orden = p.numero_orden
        WHERE p.tipo = 'domicilio'
          AND (
              (e.puntuacion_producto IS NOT NULL AND e.puntuacion_producto <= 2)
              OR
              (e.puntuacion_delivery IS NOT NULL AND e.puntuacion_delivery <= 2)
          )
          AND e.timestamp BETWEEN ? AND ?
    """, (desde, hasta))
    row['incidencias'] = c.fetchone()['incidencias']

    # Tasa de éxito (sobre entregas con estado confirmado)
    if row['total_entregas'] > 0:
        row['tasa_exito'] = round(row['entregadas_ok'] / row['total_entregas'] * 100, 1)
    else:
        row['tasa_exito'] = 0

    conn.close()
    return row


def get_kpis_clientes(desde: str, hasta: str) -> dict:
    """
    Clientes nuevos vs. recurrentes en el período.
    """
    conn = _conn()
    c = conn.cursor()

    # Clientes que hicieron pedido en el período
    c.execute("""
        SELECT DISTINCT telegram_cliente FROM pedidos
        WHERE fecha_creacion BETWEEN ? AND ?
    """, (desde, hasta))
    activos = {r['telegram_cliente'] for r in c.fetchall()}

    # De esos, cuántos ya tenían pedidos ANTES del período
    nuevos = 0
    for tid in activos:
        c.execute("""
            SELECT COUNT(*) AS cnt FROM pedidos
            WHERE telegram_cliente = ? AND fecha_creacion < ?
        """, (tid, desde))
        if c.fetchone()['cnt'] == 0:
            nuevos += 1

    conn.close()
    recurrentes = len(activos) - nuevos
    return {
        'total_activos': len(activos),
        'nuevos':        nuevos,
        'recurrentes':   recurrentes,
        'tasa_retencion': (
            round(recurrentes / len(activos) * 100, 1) if activos else 0
        )
    }


def get_kpis_operacional(desde: str, hasta: str) -> dict:
    """
    Eficiencia del proceso: comprobantes, errores de pago, pedidos sin completar.
    """
    conn = _conn()
    c = conn.cursor()

    c.execute("""
        SELECT
            COUNT(*) AS total_pagos,
            COUNT(CASE WHEN comprobante_id IS NOT NULL THEN 1 END) AS con_comprobante,
            COUNT(CASE WHEN estado = 'rechazado'       THEN 1 END) AS rechazados,
            COUNT(CASE WHEN estado = 'confirmado'      THEN 1 END) AS confirmados
        FROM pagos
        WHERE timestamp BETWEEN ? AND ?
    """, (desde, hasta))
    row = dict(c.fetchone())

    if row['total_pagos'] > 0:
        row['tasa_comprobante'] = round(
            row['con_comprobante'] / row['total_pagos'] * 100, 1)
        row['tasa_error_pago'] = round(
            row['rechazados'] / row['total_pagos'] * 100, 1)
    else:
        row['tasa_comprobante'] = 0
        row['tasa_error_pago']  = 0

    conn.close()
    return row


# ─────────────────────────────────────────────
# RECOPILAR TODOS LOS DATOS PARA IA
# ─────────────────────────────────────────────

def _compilar_datos_completos(desde: str, hasta: str, etiqueta_periodo: str) -> dict:
    """Reúne todos los KPIs en un solo dict para pasarle a Groq."""
    return {
        'periodo':      etiqueta_periodo,
        'desde':        desde,
        'hasta':        hasta,
        'ventas':       get_kpis_ventas(desde, hasta),
        'satisfaccion': get_kpis_satisfaccion(desde, hasta),
        'delivery':     get_kpis_delivery(desde, hasta),
        'clientes':     get_kpis_clientes(desde, hasta),
        'operacional':  get_kpis_operacional(desde, hasta),
        'top_productos': get_top_productos(desde, hasta, n=10),
    }


# ─────────────────────────────────────────────
# FORMATEO DE REPORTES — TEXTO TELEGRAM
# ─────────────────────────────────────────────

def _estrellas(promedio: float) -> str:
    """Convierte un promedio (1-5) a estrellas visuales."""
    llenas  = int(round(promedio))
    vacias  = 5 - llenas
    return "⭐" * llenas + "☆" * vacias + f"  {promedio:.1f}/5"


def formatear_reporte_ventas(datos: dict, titulo: str) -> str:
    v   = datos['ventas']
    cli = datos['clientes']
    op  = datos['operacional']

    tasa_conversion = (
        round(v['completados'] / v['total_pedidos'] * 100, 1)
        if v['total_pedidos'] > 0 else 0
    )

    txt  = f"💰 *VENTAS — {titulo.upper()}*\n"
    txt += "━━━━━━━━━━━━━━━━━━━━━━━\n"
    txt += f"📦 Pedidos recibidos:  *{v['total_pedidos']}*\n"
    txt += f"✅ Completados:        *{v['completados']}*  ({tasa_conversion}%)\n"
    txt += f"⏳ Pendientes:         {v['pendientes']}\n"
    txt += f"❌ Cancelados:         {v['cancelados']}\n\n"
    txt += f"💵 Ventas totales:     *${v['ventas_totales']:.2f}*\n"
    txt += f"🧾 Ticket promedio:    *${v['ticket_promedio']:.2f}*\n\n"

    # Por canal
    txt += "📊 *Por canal de servicio:*\n"
    etiquetas = {'bar': '🪑 Bar', 'llevar': '🥡 Para llevar', 'domicilio': '🛵 Domicilio'}
    for canal, info in v.get('por_tipo', {}).items():
        lbl = etiquetas.get(canal, canal)
        txt += f"  {lbl}: {info['pedidos']} pedidos — ${info['ventas']:.2f}\n"

    # Por método de pago
    txt += "\n💳 *Por método de pago:*\n"
    etiquetas_pago = {
        'efectivo':     '💵 Efectivo',
        'transferencia': '🏦 Transferencia',
        'de_una':       '📲 De Una!'
    }
    for metodo, info in v.get('por_metodo', {}).items():
        lbl = etiquetas_pago.get(metodo, metodo)
        txt += f"  {lbl}: {info['usos']} usos"
        if info['errores'] > 0:
            txt += f"  ⚠️ {info['errores']} error(es)"
        txt += "\n"

    # Día pico
    if v.get('dia_pico'):
        txt += f"\n🔥 Mejor día: *{v['dia_pico']['dia']}*  →  "
        txt += f"${v['dia_pico']['ventas']:.2f} | {v['dia_pico']['pedidos']} pedidos\n"

    # Clientes
    txt += "\n👥 *Clientes:*\n"
    txt += f"  Activos este período: *{cli['total_activos']}*\n"
    txt += f"  🆕 Nuevos:            {cli['nuevos']}\n"
    txt += f"  🔄 Recurrentes:       {cli['recurrentes']}  ({cli['tasa_retencion']}%)\n"

    # Operacional
    txt += "\n⚙️ *Eficiencia operacional:*\n"
    txt += f"  Tasa de comprobante:  {op['tasa_comprobante']}%\n"
    txt += f"  Errores de pago:      {op['tasa_error_pago']}%\n"

    return txt


def formatear_top_productos(top: list[dict], titulo: str) -> str:
    txt  = f"🏆 *TOP PRODUCTOS — {titulo.upper()}*\n"
    txt += "━━━━━━━━━━━━━━━━━━━━━━━\n"
    if not top:
        return txt + "_Sin ventas registradas en este período._"
    medallas = ["🥇", "🥈", "🥉"]
    for i, p in enumerate(top, 1):
        medalla = medallas[i - 1] if i <= 3 else f"{i}."
        txt += (f"{medalla} *{p['nombre']}*\n"
                f"     {p['cantidad']} unidades — ${p['ingresos']:.2f}\n")
    return txt


def formatear_satisfaccion(datos: dict, titulo: str) -> str:
    s = datos['satisfaccion']
    txt  = f"⭐ *SATISFACCIÓN — {titulo.upper()}*\n"
    txt += "━━━━━━━━━━━━━━━━━━━━━━━\n"
    txt += f"📝 Evaluaciones recibidas:  *{s['total_evaluaciones']}*\n"
    txt += f"📊 Tasa de evaluación:      *{s['tasa_evaluacion']}%* de pedidos completados\n\n"

    txt += f"🍺 Producto:   {_estrellas(s['avg_producto'])}\n"
    txt += f"🤝 Servicio:   {_estrellas(s['avg_servicio'])}\n"
    txt += f"🛵 Delivery:   {_estrellas(s['avg_delivery'])}\n"

    # Delivery KPIs
    d = datos['delivery']
    if d['total_entregas'] > 0:
        txt += f"\n🛵 *Delivery:*\n"
        txt += f"  Total entregas:  {d['total_entregas']}\n"
        txt += f"  Tasa de éxito:   {d['tasa_exito']}%\n"
        txt += f"  Incidencias:     {d['incidencias']}"
        if d['incidencias'] > 0:
            txt += "  _(puntuación ≤ 2 ⭐)_"
        txt += "\n"
        txt += f"  Costo promedio:  ${d['precio_promedio_delivery']:.2f}\n"

    # Reseñas
    if s['resenas']:
        txt += f"\n💬 *Últimas reseñas ({len(s['resenas'])}):*\n"
        for r in s['resenas'][:5]:
            txt += f"  • _{r}_\n"
        if len(s['resenas']) > 5:
            txt += f"  _...y {len(s['resenas']) - 5} más en el archivo adjunto._\n"
    else:
        txt += "\n_No hay reseñas escritas en este período._\n"

    return txt


# ─────────────────────────────────────────────
# ANÁLISIS EJECUTIVO CON IA (GROQ)
# ─────────────────────────────────────────────

def analizar_con_ia(datos: dict) -> str:
    """
    Envía todos los KPIs a Groq y solicita un informe ejecutivo completo
    con análisis de operaciones, marketing, finanzas y un plan de acción.

    Retorna el texto generado por la IA.
    """
    periodo     = datos.get('periodo', 'período')
    v           = datos['ventas']
    s           = datos['satisfaccion']
    d           = datos['delivery']
    cli         = datos['clientes']
    op          = datos['operacional']
    top         = datos['top_productos']

    # Construir resumen legible de KPIs para el prompt
    top_str = "\n".join(
        f"  {i+1}. {p['nombre']}: {p['cantidad']} uds — ${p['ingresos']:.2f}"
        for i, p in enumerate(top[:5])
    ) or "  Sin ventas registradas"

    resenas_str = "\n".join(f'  - "{r}"' for r in s.get('resenas', [])[:10]) or "  Sin reseñas"

    canal_str = "\n".join(
        f"  {canal}: {info['pedidos']} pedidos — ${info['ventas']:.2f}"
        for canal, info in v.get('por_tipo', {}).items()
    ) or "  Sin datos"

    prompt = f"""Eres un consultor experto en gestión de pequeños negocios de gastronomía y bebidas en Ecuador.
Analiza los siguientes datos de RODAVI BAR para el período: {periodo}.

RODAVI BAR es un emprendimiento familiar (2 personas: propietario y esposa) ubicado en Tosagua, Manabí, Ecuador. Vende micheladas, granizados, jugos, batidos, bebidas calientes y comida rápida. Actualmente tiene ventas mensuales de referencia de $240 y el objetivo es crecer especialmente en pedidos para llevar y a domicilio. Gestiona pedidos por un bot de Telegram.

═══════════════════════════
DATOS DEL PERÍODO: {periodo}
═══════════════════════════

VENTAS Y PEDIDOS:
- Total pedidos recibidos: {v['total_pedidos']}
- Pedidos completados: {v['completados']}
- Tasa de conversión: {round(v['completados']/v['total_pedidos']*100,1) if v['total_pedidos'] > 0 else 0}%
- Ventas totales: ${v['ventas_totales']:.2f}
- Ticket promedio: ${v['ticket_promedio']:.2f}
- Pedidos pendientes: {v['pendientes']}
- Pedidos cancelados: {v['cancelados']}

VENTAS POR CANAL:
{canal_str}

TOP 5 PRODUCTOS MÁS VENDIDOS:
{top_str}

CLIENTES:
- Clientes activos: {cli['total_activos']}
- Nuevos clientes: {cli['nuevos']}
- Clientes recurrentes: {cli['recurrentes']} ({cli['tasa_retencion']}% retención)

SATISFACCIÓN DEL CLIENTE (escala 1-5):
- Producto: {s['avg_producto']:.1f}
- Servicio del bot: {s['avg_servicio']:.1f}
- Delivery: {s['avg_delivery']:.1f}
- Evaluaciones recibidas: {s['total_evaluaciones']} ({s['tasa_evaluacion']}% de pedidos evaluados)

RESEÑAS Y COMENTARIOS DE CLIENTES:
{resenas_str}

DELIVERY (domicilio):
- Total entregas: {d['total_entregas']}
- Tasa de éxito: {d['tasa_exito']}%
- Incidencias (puntuación ≤ 2 estrellas): {d['incidencias']}
- Costo promedio al cliente: ${d['precio_promedio_delivery']:.2f}

EFICIENCIA OPERACIONAL:
- Tasa de comprobante enviado: {op['tasa_comprobante']}%
- Tasa de errores de pago: {op['tasa_error_pago']}%

═══════════════════════════
TU ANÁLISIS
═══════════════════════════

Redacta un INFORME EJECUTIVO en español claro y directo, usando estos 5 bloques exactamente:

1. 📊 RESUMEN EJECUTIVO (3 oraciones máximo: qué pasó, qué es bueno, qué es urgente)

2. ✅ LO QUE ESTÁ FUNCIONANDO (máximo 4 puntos concretos, con datos)

3. ⚠️ LO QUE NECESITA ATENCIÓN (máximo 4 problemas concretos, con datos y causa probable)

4. 💡 RECOMENDACIONES POR ÁREA
   - Operaciones y productividad: (2-3 acciones)
   - Marketing y crecimiento de ventas: (2-3 acciones específicas para Tosagua, Ecuador)
   - Finanzas: (2-3 acciones para mejorar ticket promedio, reducir pérdidas o mejorar caja)

5. 🚀 PLAN DE ACCIÓN — PRÓXIMOS 7 DÍAS (exactamente 3 acciones prioritarias, ordenadas por impacto, con responsable y cómo hacerlo)

Sé específico, práctico y realista para un negocio pequeño familiar. Usa números cuando sea posible. No hagas introducción ni conclusión fuera de los bloques indicados."""

    try:
        response = _groq_client.chat.completions.create(
            model=GROQ_MODEL,
            messages=[{"role": "user", "content": prompt}],
            max_tokens=1500,
            temperature=0.5
        )
        return response.choices[0].message.content
    except Exception as e:
        print(f"[REPORTS] Error Groq IA: {e}")
        return "❌ Error al conectar con el análisis de IA. Verifica tu clave GROQ_API_KEY."


# ─────────────────────────────────────────────
# GUARDAR REPORTE EN ARCHIVO
# ─────────────────────────────────────────────

def _guardar_reporte(contenido: str, nombre: str) -> str:
    """
    Guarda el reporte como .txt en la carpeta reports/.
    Retorna la ruta del archivo guardado.
    """
    fecha_str = datetime.now().strftime("%Y%m%d_%H%M")
    ruta = os.path.join(REPORTS_PATH, f"{nombre}_{fecha_str}.txt")
    with open(ruta, "w", encoding="utf-8") as f:
        f.write(f"RODAVI BAR — {nombre.upper()} — {fecha_str}\n")
        f.write("=" * 50 + "\n\n")
        f.write(contenido)
    return ruta


# ─────────────────────────────────────────────
# TECLADO MENÚ DE REPORTES
# ─────────────────────────────────────────────

def _teclado_reportes() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("📅 Hoy",        callback_data=f"{PFX}hoy"),
            InlineKeyboardButton("📆 Semanal",    callback_data=f"{PFX}semanal"),
        ],
        [
            InlineKeyboardButton("📊 Mensual",    callback_data=f"{PFX}mensual"),
            InlineKeyboardButton("🏆 Top productos", callback_data=f"{PFX}top"),
        ],
        [
            InlineKeyboardButton("⭐ Satisfacción",  callback_data=f"{PFX}satisfaccion"),
        ],
        [
            InlineKeyboardButton("🧠 Informe IA ejecutivo (semanal)",
                                 callback_data=f"{PFX}ia_semanal"),
        ],
        [
            InlineKeyboardButton("🧠 Informe IA ejecutivo (mensual)",
                                 callback_data=f"{PFX}ia_mensual"),
        ],
    ])


def _teclado_volver() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([[
        InlineKeyboardButton("◀️ Volver a reportes", callback_data=f"{PFX}menu")
    ]])


# ─────────────────────────────────────────────
# HANDLER — COMANDO /reportes
# ─────────────────────────────────────────────

async def handle_reportes_command(update: Update,
                                  context: ContextTypes.DEFAULT_TYPE) -> None:
    """
    Punto de entrada: /reportes
    Solo accesible para admin_negocio y admin_tecnico.
    """
    tid = str(update.effective_user.id)

    if not puede_ver_reportes(tid):
        await update.message.reply_text(
            "No tienes permiso para ver los reportes del negocio."
        )
        return

    log_accion(tid, "ver_reportes", {"accion": "abrio_menu"})

    await update.message.reply_text(
        "📊 *REPORTES RODAVI BAR*\n"
        "━━━━━━━━━━━━━━━━━━━━━\n"
        "Selecciona el informe que deseas ver:",
        parse_mode="Markdown",
        reply_markup=_teclado_reportes()
    )


# ─────────────────────────────────────────────
# HANDLER — CALLBACKS rpt_*
# ─────────────────────────────────────────────

async def handle_reportes_callback(update: Update,
                                   context: ContextTypes.DEFAULT_TYPE) -> None:
    """
    Procesa todos los callbacks que empiecen con 'rpt_'.

    Agregar en main_bot.py dentro de handle_botones():
        if query.data.startswith("rpt_"):
            await handle_reportes_callback(update, context)
            return
    """
    query = update.callback_query
    await query.answer()
    tid   = str(query.from_user.id)
    accion = query.data  # ej: "rpt_hoy", "rpt_semanal", etc.

    if not puede_ver_reportes(tid):
        await query.edit_message_text("No tienes permiso para ver los reportes.")
        return

    # ── Volver al menú ───────────────────────────────────────
    if accion == f"{PFX}menu":
        await query.edit_message_text(
            "📊 *REPORTES RODAVI BAR*\n"
            "━━━━━━━━━━━━━━━━━━━━━\n"
            "Selecciona el informe que deseas ver:",
            parse_mode="Markdown",
            reply_markup=_teclado_reportes()
        )
        return

    # ── Aviso de carga (puede tardar con IA) ────────────────
    await query.edit_message_text(
        "⏳ _Generando informe, un momento..._",
        parse_mode="Markdown"
    )

    log_accion(tid, "ver_reportes", {"tipo": accion})

    try:
        # ── Reportes de ventas ───────────────────────────────
        if accion == f"{PFX}hoy":
            desde, hasta = _rango_hoy()
            datos = {
                'ventas':       get_kpis_ventas(desde, hasta),
                'clientes':     get_kpis_clientes(desde, hasta),
                'operacional':  get_kpis_operacional(desde, hasta),
                'satisfaccion': get_kpis_satisfaccion(desde, hasta),
                'delivery':     get_kpis_delivery(desde, hasta),
            }
            texto = formatear_reporte_ventas(datos, "HOY")
            await _enviar_reporte(query, context, texto, "reporte_hoy")

        elif accion == f"{PFX}semanal":
            desde, hasta = _rango_semana()
            datos = {
                'ventas':       get_kpis_ventas(desde, hasta),
                'clientes':     get_kpis_clientes(desde, hasta),
                'operacional':  get_kpis_operacional(desde, hasta),
                'satisfaccion': get_kpis_satisfaccion(desde, hasta),
                'delivery':     get_kpis_delivery(desde, hasta),
            }
            texto = formatear_reporte_ventas(datos, "ÚLTIMOS 7 DÍAS")
            await _enviar_reporte(query, context, texto, "reporte_semanal")

        elif accion == f"{PFX}mensual":
            desde, hasta = _rango_mes()
            datos = {
                'ventas':       get_kpis_ventas(desde, hasta),
                'clientes':     get_kpis_clientes(desde, hasta),
                'operacional':  get_kpis_operacional(desde, hasta),
                'satisfaccion': get_kpis_satisfaccion(desde, hasta),
                'delivery':     get_kpis_delivery(desde, hasta),
            }
            texto = formatear_reporte_ventas(datos, "ÚLTIMOS 30 DÍAS")
            await _enviar_reporte(query, context, texto, "reporte_mensual")

        # ── Top productos ────────────────────────────────────
        elif accion == f"{PFX}top":
            desde, hasta = _rango_mes()
            top   = get_top_productos(desde, hasta, n=10)
            texto = formatear_top_productos(top, "ÚLTIMOS 30 DÍAS")
            await _enviar_reporte(query, context, texto, "top_productos")

        # ── Satisfacción ─────────────────────────────────────
        elif accion == f"{PFX}satisfaccion":
            desde, hasta = _rango_mes()
            datos = {
                'satisfaccion': get_kpis_satisfaccion(desde, hasta),
                'delivery':     get_kpis_delivery(desde, hasta),
            }
            texto = formatear_satisfaccion(datos, "ÚLTIMOS 30 DÍAS")
            await _enviar_reporte(query, context, texto, "satisfaccion")

        # ── Informe IA semanal ───────────────────────────────
        elif accion == f"{PFX}ia_semanal":
            desde, hasta = _rango_semana()
            datos = _compilar_datos_completos(desde, hasta, "Últimos 7 días")
            await query.edit_message_text(
                "🧠 _Analizando datos con IA... esto puede tomar 15-30 segundos._",
                parse_mode="Markdown"
            )
            analisis = analizar_con_ia(datos)
            await _enviar_reporte(query, context, analisis, "informe_ia_semanal",
                                  titulo="🧠 INFORME IA — ÚLTIMOS 7 DÍAS")

        # ── Informe IA mensual ───────────────────────────────
        elif accion == f"{PFX}ia_mensual":
            desde, hasta = _rango_mes()
            datos = _compilar_datos_completos(desde, hasta, "Últimos 30 días")
            await query.edit_message_text(
                "🧠 _Analizando datos con IA... esto puede tomar 15-30 segundos._",
                parse_mode="Markdown"
            )
            analisis = analizar_con_ia(datos)
            await _enviar_reporte(query, context, analisis, "informe_ia_mensual",
                                  titulo="🧠 INFORME IA — ÚLTIMOS 30 DÍAS")

        else:
            await query.edit_message_text("Opción no reconocida.")

    except Exception as e:
        print(f"[REPORTS] Error inesperado en callback {accion}: {e}")
        await query.edit_message_text(
            f"❌ Error generando el informe: `{e}`\n\nIntenta de nuevo.",
            parse_mode="Markdown",
            reply_markup=_teclado_volver()
        )


# ─────────────────────────────────────────────
# HELPER — ENVIAR REPORTE (texto largo → divide en partes)
# ─────────────────────────────────────────────

async def _enviar_reporte(query, context, texto: str,
                           nombre_archivo: str, titulo: str = None) -> None:
    """
    Envía el reporte al admin.
    — Si el texto cabe en un mensaje (<= 4000 chars): lo edita en el mismo mensaje.
    — Si es más largo: lo divide en partes de 4000 chars.
    — Siempre guarda el archivo .txt en reports/ y lo adjunta.
    — Agrega botón "Volver" al final.
    """
    ruta = _guardar_reporte(texto, nombre_archivo)

    # Dividir en fragmentos seguros para Telegram (límite 4096 chars)
    MAX = 3900
    partes = [texto[i:i+MAX] for i in range(0, len(texto), MAX)]

    # Primera parte: editar el mensaje de "cargando"
    encabezado = (titulo + "\n━━━━━━━━━━━━━━━━━━━━━━━\n") if titulo else ""
    primer_bloque = encabezado + partes[0]

    teclado_final = _teclado_volver()

    if len(partes) == 1:
        await query.edit_message_text(
            primer_bloque,
            parse_mode="Markdown",
            reply_markup=teclado_final
        )
    else:
        # Primera parte sin teclado
        await query.edit_message_text(primer_bloque, parse_mode="Markdown")
        # Partes intermedias
        for parte in partes[1:-1]:
            await context.bot.send_message(
                chat_id=query.message.chat_id,
                text=parte,
                parse_mode="Markdown"
            )
        # Última parte con botón volver
        await context.bot.send_message(
            chat_id=query.message.chat_id,
            text=partes[-1],
            parse_mode="Markdown",
            reply_markup=teclado_final
        )

    # Adjuntar archivo .txt
    try:
        with open(ruta, "rb") as f:
            await context.bot.send_document(
                chat_id=query.message.chat_id,
                document=f,
                filename=os.path.basename(ruta),
                caption="📄 Reporte guardado — RODAVI BAR"
            )
    except Exception as e:
        print(f"[REPORTS] No se pudo adjuntar el archivo: {e}")
