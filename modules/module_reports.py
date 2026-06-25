# module_reports.py — Informes y análisis ejecutivo RODAVI BAR
from __future__ import annotations   # anotaciones de tipo evaluadas de forma perezosa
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
#
# EXPORTACIÓN A EXCEL:
#   Todos los reportes (salvo IA) generan automáticamente un .xlsx adjunto
#   además del texto en Telegram. Requiere: pip install openpyxl

import sys
import json
import sqlite3
import os
import logging
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from groq import Groq
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import ContextTypes

from config import DB_PATH, GROQ_API_KEY, GROQ_MODEL, REPORTS_PATH
from modules.module_security import puede_ver_reportes, log_accion
from modules import module_notifications as notif

logger = logging.getLogger(__name__)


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
    ─────────────────────────────────────────────────────────────────────
    """
    conn = _conn()
    c = conn.cursor()

    c.execute("""
        SELECT
            COUNT(*)                                                   AS total_entregas,
            COUNT(CASE WHEN estado IN ('entregado','entregada') THEN 1 END) AS entregadas_ok,
            COALESCE(AVG(precio_delivery), 0)                          AS precio_promedio_delivery
        FROM entregas
        WHERE fecha_asignacion BETWEEN ? AND ?
    """, (desde, hasta))
    row = dict(c.fetchone())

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

    c.execute("""
        SELECT DISTINCT telegram_cliente FROM pedidos
        WHERE fecha_creacion BETWEEN ? AND ?
    """, (desde, hasta))
    activos = {r['telegram_cliente'] for r in c.fetchall()}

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

    txt += "📊 *Por canal de servicio:*\n"
    etiquetas = {'bar': '🪑 Bar', 'llevar': '🥡 Para llevar', 'domicilio': '🛵 Domicilio'}
    for canal, info in v.get('por_tipo', {}).items():
        lbl = etiquetas.get(canal, canal)
        txt += f"  {lbl}: {info['pedidos']} pedidos — ${info['ventas']:.2f}\n"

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

    if v.get('dia_pico'):
        txt += f"\n🔥 Mejor día: *{v['dia_pico']['dia']}*  →  "
        txt += f"${v['dia_pico']['ventas']:.2f} | {v['dia_pico']['pedidos']} pedidos\n"

    txt += "\n👥 *Clientes:*\n"
    txt += f"  Activos este período: *{cli['total_activos']}*\n"
    txt += f"  🆕 Nuevos:            {cli['nuevos']}\n"
    txt += f"  🔄 Recurrentes:       {cli['recurrentes']}  ({cli['tasa_retencion']}%)\n"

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
    """
    periodo     = datos.get('periodo', 'período')
    v           = datos['ventas']
    s           = datos['satisfaccion']
    d           = datos['delivery']
    cli         = datos['clientes']
    op          = datos['operacional']
    top         = datos['top_productos']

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
        logger.error(f"[REPORTS] Error Groq IA: {e}")
        return "❌ Error al conectar con el análisis de IA. Verifica tu clave GROQ_API_KEY."


# ─────────────────────────────────────────────
# GUARDAR REPORTE EN ARCHIVO TXT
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


# ═══════════════════════════════════════════════════════════════════
# EXPORTACIÓN A EXCEL (.xlsx)
# ═══════════════════════════════════════════════════════════════════
#
# Genera un workbook multi-hoja con los mismos KPIs del reporte de texto.
# Se activa automáticamente junto con cada reporte (salvo IA).
# Si openpyxl no está instalado, se registra un warning y se omite
# el Excel sin interrumpir el flujo del reporte en texto.
#
# Instalar: pip install openpyxl
# ═══════════════════════════════════════════════════════════════════

try:
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
    from openpyxl.utils import get_column_letter
    _OPENPYXL_OK = True
except ImportError:
    _OPENPYXL_OK = False
    logger.warning("[REPORTS] openpyxl no instalado. Instala con: pip install openpyxl")

# ── Paleta de colores ──────────────────────────────────────────────
_CLR_HEADER_BG = "1F3864"   # Azul marino oscuro — títulos principales
_CLR_HEADER_FG = "FFFFFF"   # Blanco — texto sobre fondo oscuro
_CLR_SUB_BG    = "2E75B6"   # Azul medio — encabezados de columna
_CLR_ROW_ALT   = "DEEAF1"   # Azul muy claro — filas pares
_CLR_TOTAL_BG  = "BDD7EE"   # Azul total — fila de totales / resumen
_CLR_GOOD      = "C6EFCE"   # Verde claro — métricas positivas (>=4 estrellas)
_CLR_WARN      = "FFEB9C"   # Amarillo — alertas (3-3.9 estrellas)
_CLR_BAD       = "FFC7CE"   # Rojo claro — métricas negativas (<3 estrellas)


def _borde_fino():
    """Border fino gris para todas las celdas de datos."""
    lado = Side(style='thin', color='BFBFBF')
    return Border(left=lado, right=lado, top=lado, bottom=lado)


def _fill(hex_color: str) -> PatternFill:
    return PatternFill("solid", start_color=hex_color, end_color=hex_color)


def _auto_ancho(ws, min_w: int = 10, max_w: int = 45):
    """Ajusta automáticamente el ancho de cada columna al contenido."""
    for col in ws.columns:
        col_letter = get_column_letter(col[0].column)
        max_len = max(
            (len(str(c.value)) for c in col if c.value is not None),
            default=min_w
        )
        ws.column_dimensions[col_letter].width = min(max(max_len + 2, min_w), max_w)


def _titulo_hoja(ws, titulo: str, subtitulo: str = "", ncols: int = 4) -> int:
    """
    Agrega una fila de título (azul marino) y opcionalmente una de subtítulo.
    Retorna el número de la próxima fila disponible para datos.
    """
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=ncols)
    c = ws.cell(row=1, column=1, value=titulo)
    c.font      = Font(bold=True, size=13, color=_CLR_HEADER_FG, name="Arial")
    c.fill      = _fill(_CLR_HEADER_BG)
    c.alignment = Alignment(horizontal='center', vertical='center')
    c.border    = _borde_fino()
    ws.row_dimensions[1].height = 22

    if subtitulo:
        ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=ncols)
        c2 = ws.cell(row=2, column=1, value=subtitulo)
        c2.font      = Font(italic=True, size=9, color="595959", name="Arial")
        c2.alignment = Alignment(horizontal='center')
        return 3
    return 2


def _fila_encabezado(ws, fila: int, columnas: list, fill_hex: str = None):
    """Fila de encabezados de tabla en azul medio con texto blanco en negrita."""
    fill_hex = fill_hex or _CLR_SUB_BG
    for col_idx, valor in enumerate(columnas, 1):
        c = ws.cell(row=fila, column=col_idx, value=valor)
        c.font      = Font(bold=True, color=_CLR_HEADER_FG, name="Arial")
        c.fill      = _fill(fill_hex)
        c.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
        c.border    = _borde_fino()
    ws.row_dimensions[fila].height = 18


def _fila_dato(ws, fila: int, valores: list, alt: bool = False,
               bold: bool = False, fill_hex: str = None):
    """Fila de datos con color alterno, borde fino y formato numérico."""
    bg = fill_hex or (_CLR_ROW_ALT if alt else "FFFFFF")
    for col_idx, valor in enumerate(valores, 1):
        c = ws.cell(row=fila, column=col_idx, value=valor)
        c.fill   = _fill(bg)
        c.border = _borde_fino()
        c.font   = Font(bold=bold, name="Arial")
        # Formato numérico automático para floats
        if isinstance(valor, float):
            c.number_format = '#,##0.00'


# ── Generadores de hojas individuales ─────────────────────────────

def _hoja_ventas_resumen(wb: 'Workbook', datos: dict, titulo: str):
    """Hoja 'Resumen' con los KPIs principales del período."""
    ws = wb.create_sheet("Resumen")
    v   = datos.get('ventas', {})
    cli = datos.get('clientes', {})

    tasa_conv = (
        round(v.get('completados', 0) / v.get('total_pedidos', 1) * 100, 1)
        if v.get('total_pedidos') else 0
    )
    generado = datetime.now().strftime("%d/%m/%Y %H:%M")
    fila = _titulo_hoja(ws, f"RODAVI BAR — Reporte de Ventas — {titulo}",
                        f"Generado: {generado}", ncols=3)

    _fila_encabezado(ws, fila, ["Indicador", "Valor", "Detalle"])
    fila += 1

    kpis = [
        ("Total pedidos recibidos",  v.get('total_pedidos', 0),       ""),
        ("Pedidos completados",       v.get('completados', 0),         f"{tasa_conv}% conversión"),
        ("Pedidos pendientes",        v.get('pendientes', 0),          ""),
        ("Pedidos cancelados",        v.get('cancelados', 0),          ""),
        ("Ventas totales ($)",        v.get('ventas_totales', 0.0),    ""),
        ("Ticket promedio ($)",       v.get('ticket_promedio', 0.0),   ""),
        ("Clientes activos período",  cli.get('total_activos', 0),     ""),
        ("Clientes nuevos",           cli.get('nuevos', 0),            ""),
        ("Clientes recurrentes",      cli.get('recurrentes', 0),       f"{cli.get('tasa_retencion', 0)}% retención"),
    ]

    pico = v.get('dia_pico')
    if pico:
        kpis.append((
            "Mejor día del período",
            pico.get('dia', ''),
            f"${pico.get('ventas', 0):.2f} | {pico.get('pedidos', 0)} pedidos"
        ))

    for i, (k, val, det) in enumerate(kpis):
        _fila_dato(ws, fila, [k, val, det], alt=(i % 2 == 0))
        fila += 1

    ws.freeze_panes = "A3"
    _auto_ancho(ws)


def _hoja_por_canal(wb: 'Workbook', datos: dict):
    """Hoja 'Por Canal' con ventas desglosadas por tipo de servicio."""
    ws = wb.create_sheet("Por Canal")
    v       = datos.get('ventas', {})
    por_tipo = v.get('por_tipo', {})

    fila = _titulo_hoja(ws, "Ventas por Canal de Servicio", ncols=3)
    _fila_encabezado(ws, fila, ["Canal", "Pedidos", "Ventas ($)"])
    fila += 1

    etiquetas = {'bar': 'En el Bar', 'llevar': 'Para Llevar', 'domicilio': 'A Domicilio'}
    total_ped = 0
    total_ven = 0.0

    for i, (canal, info) in enumerate(por_tipo.items()):
        ped = info.get('pedidos', 0)
        ven = float(info.get('ventas', 0))
        total_ped += ped
        total_ven += ven
        _fila_dato(ws, fila, [etiquetas.get(canal, canal), ped, ven], alt=(i % 2 == 0))
        fila += 1

    # Fila de totales
    _fila_dato(ws, fila, ["TOTAL", total_ped, total_ven], bold=True, fill_hex=_CLR_TOTAL_BG)

    ws.freeze_panes = "A3"
    _auto_ancho(ws)


def _hoja_por_metodo(wb: 'Workbook', datos: dict):
    """Hoja 'Metodos Pago' con ventas por método y conteo de errores."""
    ws = wb.create_sheet("Metodos Pago")
    v         = datos.get('ventas', {})
    por_metodo = v.get('por_metodo', {})

    fila = _titulo_hoja(ws, "Ventas por Método de Pago", ncols=3)
    _fila_encabezado(ws, fila, ["Método", "Usos", "Errores"])
    fila += 1

    etiquetas = {
        'efectivo':     'Efectivo',
        'transferencia': 'Transferencia Bancaria',
        'de_una':       'De Una! (QR Pichincha)',
    }
    total_usos = 0
    total_err  = 0

    for i, (metodo, info) in enumerate(por_metodo.items()):
        usos    = info.get('usos', 0)
        errores = info.get('errores', 0)
        total_usos += usos
        total_err  += errores
        # Colorear rojo si hay errores
        fill = _CLR_BAD if errores > 0 else None
        _fila_dato(ws, fila, [etiquetas.get(metodo, metodo), usos, errores],
                   alt=(i % 2 == 0), fill_hex=fill)
        fila += 1

    _fila_dato(ws, fila, ["TOTAL", total_usos, total_err], bold=True, fill_hex=_CLR_TOTAL_BG)

    ws.freeze_panes = "A3"
    _auto_ancho(ws)


def _hoja_clientes_operacional(wb: 'Workbook', datos: dict):
    """Hoja 'Clientes' con métricas de retención y eficiencia operacional."""
    ws  = wb.create_sheet("Clientes")
    cli = datos.get('clientes', {})
    op  = datos.get('operacional', {})

    fila = _titulo_hoja(ws, "Clientes y Eficiencia Operacional", ncols=2)
    _fila_encabezado(ws, fila, ["Métrica", "Valor"])
    fila += 1

    metricas = [
        ("Clientes activos en el período", cli.get('total_activos', 0)),
        ("Clientes nuevos",                cli.get('nuevos', 0)),
        ("Clientes recurrentes",           cli.get('recurrentes', 0)),
        ("Tasa de retención (%)",          cli.get('tasa_retencion', 0)),
        ("— Eficiencia de Pagos —",        ""),
        ("Total pagos registrados",        op.get('total_pagos', 0)),
        ("Pagos confirmados",              op.get('confirmados', 0)),
        ("Pagos rechazados",               op.get('rechazados', 0)),
        ("Tasa de comprobante enviado (%)", op.get('tasa_comprobante', 0)),
        ("Tasa de errores de pago (%)",    op.get('tasa_error_pago', 0)),
    ]

    for i, (k, v_val) in enumerate(metricas):
        # Separador de sección
        if str(v_val) == "" and "—" in k:
            ws.merge_cells(start_row=fila, start_column=1, end_row=fila, end_column=2)
            c = ws.cell(row=fila, column=1, value=k)
            c.font = Font(bold=True, color=_CLR_HEADER_FG, name="Arial")
            c.fill = _fill(_CLR_HEADER_BG)
            c.alignment = Alignment(horizontal='center')
            c.border = _borde_fino()
        else:
            _fila_dato(ws, fila, [k, v_val], alt=(i % 2 == 0))
        fila += 1

    ws.freeze_panes = "A3"
    _auto_ancho(ws)


def _hoja_top_productos(wb: 'Workbook', top: list):
    """Hoja 'Top Productos' con el ranking de productos más vendidos."""
    ws = wb.create_sheet("Top Productos")

    fila = _titulo_hoja(ws, "Top Productos Mas Vendidos", ncols=4)
    _fila_encabezado(ws, fila, ["#", "Producto", "Unidades Vendidas", "Ingresos ($)"])
    fila += 1

    medallas = {1: "1 - Oro", 2: "2 - Plata", 3: "3 - Bronce"}
    total_uds = 0
    total_ing = 0.0

    for i, p in enumerate(top, 1):
        pos  = medallas.get(i, str(i))
        uds  = p.get('cantidad', 0)
        ing  = float(p.get('ingresos', 0))
        total_uds += uds
        total_ing += ing
        # Destacar podio con color diferente
        fill = _CLR_GOOD if i <= 3 else None
        _fila_dato(ws, fila, [pos, p.get('nombre', ''), uds, ing],
                   alt=(i % 2 == 0), fill_hex=fill)
        fila += 1

    _fila_dato(ws, fila, ["", "TOTAL", total_uds, total_ing],
               bold=True, fill_hex=_CLR_TOTAL_BG)

    ws.freeze_panes = "A3"
    _auto_ancho(ws)


def _hoja_satisfaccion(wb: 'Workbook', datos: dict):
    """Hoja 'Satisfaccion' con promedios de evaluaciones y reseñas."""
    ws = wb.create_sheet("Satisfaccion")
    s  = datos.get('satisfaccion', {})
    d  = datos.get('delivery', {})

    fila = _titulo_hoja(ws, "Satisfaccion del Cliente", ncols=3)
    _fila_encabezado(ws, fila, ["Métrica", "Valor", "Referencia"])
    fila += 1

    def _color_promedio(val: float) -> str | None:
        if val == 0:
            return None
        return _CLR_GOOD if val >= 4.0 else (_CLR_WARN if val >= 3.0 else _CLR_BAD)

    avg_prod = s.get('avg_producto', 0.0)
    avg_serv = s.get('avg_servicio', 0.0)
    avg_del  = s.get('avg_delivery', 0.0)

    metricas = [
        ("Evaluaciones recibidas",   s.get('total_evaluaciones', 0),  ""),
        ("Tasa de evaluacion (%)",    s.get('tasa_evaluacion', 0),     "de pedidos completados"),
        ("Promedio Producto (1-5)",   round(avg_prod, 2),              ">=4 Excelente | >=3 Aceptable"),
        ("Promedio Servicio (1-5)",   round(avg_serv, 2),              ">=4 Excelente | >=3 Aceptable"),
        ("Promedio Delivery (1-5)",   round(avg_del, 2),               ">=4 Excelente | >=3 Aceptable"),
    ]

    # KPIs de delivery si hay entregas
    if d.get('total_entregas', 0) > 0:
        metricas += [
            ("Total entregas domicilio",  d.get('total_entregas', 0),         ""),
            ("Tasa de exito delivery (%)", d.get('tasa_exito', 0),             "Entregas sin incidencias"),
            ("Incidencias (<=2 estrellas)", d.get('incidencias', 0),           ""),
            ("Costo promedio delivery ($)", round(float(d.get('precio_promedio_delivery', 0)), 2), ""),
        ]

    color_map = {
        "Promedio Producto (1-5)": _color_promedio(avg_prod),
        "Promedio Servicio (1-5)": _color_promedio(avg_serv),
        "Promedio Delivery (1-5)": _color_promedio(avg_del),
    }

    for i, (k, v_val, det) in enumerate(metricas):
        fill = color_map.get(k)
        _fila_dato(ws, fila, [k, v_val, det], alt=(i % 2 == 0), fill_hex=fill)
        fila += 1

    # Sección de reseñas
    resenas = s.get('resenas', [])
    if resenas:
        fila += 1
        ws.merge_cells(start_row=fila, start_column=1, end_row=fila, end_column=3)
        c = ws.cell(row=fila, column=1, value=f"Resenas de clientes ({len(resenas)})")
        c.font      = Font(bold=True, color=_CLR_HEADER_FG, name="Arial")
        c.fill      = _fill(_CLR_HEADER_BG)
        c.alignment = Alignment(horizontal='center')
        c.border    = _borde_fino()
        fila += 1

        for i, resena in enumerate(resenas):
            ws.merge_cells(start_row=fila, start_column=1, end_row=fila, end_column=3)
            c2 = ws.cell(row=fila, column=1, value=resena)
            c2.fill      = _fill(_CLR_ROW_ALT if i % 2 == 0 else "FFFFFF")
            c2.border    = _borde_fino()
            c2.alignment = Alignment(wrap_text=True)
            c2.font      = Font(name="Arial")
            ws.row_dimensions[fila].height = 30
            fila += 1

    ws.freeze_panes = "A3"
    _auto_ancho(ws)


def _guardar_reporte_xlsx(datos: dict, titulo: str, nombre: str) -> str | None:
    """
    Genera un archivo .xlsx con todos los KPIs disponibles en `datos`.
    Retorna la ruta del archivo generado, o None si openpyxl no está
    instalado o si ocurre un error inesperado.

    Hojas generadas según contenido de `datos`:
        'ventas'        → Resumen + Por Canal + Metodos Pago
        'clientes'      → Clientes (combinado con operacional)
        'top_productos' → Top Productos
        'satisfaccion'  → Satisfaccion (incluye delivery + reseñas)
    """
    if not _OPENPYXL_OK:
        logger.warning("[REPORTS] openpyxl no disponible — omitiendo exportación Excel.")
        return None

    try:
        wb = Workbook()
        # Eliminar hoja vacía por defecto
        if wb.worksheets:
            wb.remove(wb.active)

        sheets_creadas = 0

        if 'ventas' in datos:
            _hoja_ventas_resumen(wb, datos, titulo)
            sheets_creadas += 1
            if datos['ventas'].get('por_tipo'):
                _hoja_por_canal(wb, datos)
                sheets_creadas += 1
            if datos['ventas'].get('por_metodo'):
                _hoja_por_metodo(wb, datos)
                sheets_creadas += 1

        if 'clientes' in datos or 'operacional' in datos:
            _hoja_clientes_operacional(wb, datos)
            sheets_creadas += 1

        if datos.get('top_productos'):
            _hoja_top_productos(wb, datos['top_productos'])
            sheets_creadas += 1

        if 'satisfaccion' in datos:
            _hoja_satisfaccion(wb, datos)
            sheets_creadas += 1

        if sheets_creadas == 0:
            logger.warning("[REPORTS] Sin datos suficientes para generar Excel.")
            return None

        fecha_str = datetime.now().strftime("%Y%m%d_%H%M")
        ruta = os.path.join(REPORTS_PATH, f"{nombre}_{fecha_str}.xlsx")
        wb.save(ruta)
        logger.info(f"[REPORTS] Excel generado ({sheets_creadas} hojas): {ruta}")
        return ruta

    except Exception as e:
        logger.error(f"[REPORTS] Error generando Excel: {e}")
        return None


async def _enviar_xlsx(context, chat_id: int, ruta: str, titulo: str = "") -> None:
    """Envía el archivo .xlsx al admin como documento adjunto."""
    try:
        with open(ruta, "rb") as f:
            caption = "📊 *Reporte Excel — RODAVI BAR*"
            if titulo:
                caption += f" | {titulo}"
            await context.bot.send_document(
                chat_id=chat_id,
                document=f,
                filename=os.path.basename(ruta),
                caption=caption,
                parse_mode="Markdown"
            )
    except Exception as e:
        logger.error(f"[REPORTS] Error enviando Excel: {e}")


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
        [
            InlineKeyboardButton("◀️ Panel admin", callback_data="adm_nav|main"),
        ],
    ])


def _teclado_volver() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("◀️ Volver a reportes", callback_data=f"{PFX}menu")],
        [InlineKeyboardButton("🏠 Panel admin",        callback_data="adm_nav|main")],
    ])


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
        "Selecciona el informe que deseas ver:\n"
        "_Todos los reportes incluyen exportación a Excel (.xlsx)_",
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
    accion = query.data

    if not puede_ver_reportes(tid):
        await query.edit_message_text("No tienes permiso para ver los reportes.")
        return

    # ── Volver al menú ───────────────────────────────────────
    if accion == f"{PFX}menu":
        await query.edit_message_text(
            "📊 *REPORTES RODAVI BAR*\n"
            "━━━━━━━━━━━━━━━━━━━━━\n"
            "Selecciona el informe que deseas ver:\n"
            "_Todos los reportes incluyen exportación a Excel (.xlsx)_",
            parse_mode="Markdown",
            reply_markup=_teclado_reportes()
        )
        return

    # ── Aviso de carga ───────────────────────────────────────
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
            ruta_xlsx = _guardar_reporte_xlsx(datos, "HOY", "reporte_hoy")
            if ruta_xlsx:
                await _enviar_xlsx(context, query.message.chat_id, ruta_xlsx, "HOY")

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
            ruta_xlsx = _guardar_reporte_xlsx(datos, "ULTIMOS 7 DIAS", "reporte_semanal")
            if ruta_xlsx:
                await _enviar_xlsx(context, query.message.chat_id, ruta_xlsx, "Semanal")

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
            ruta_xlsx = _guardar_reporte_xlsx(datos, "ULTIMOS 30 DIAS", "reporte_mensual")
            if ruta_xlsx:
                await _enviar_xlsx(context, query.message.chat_id, ruta_xlsx, "Mensual")

        # ── Top productos ────────────────────────────────────
        elif accion == f"{PFX}top":
            desde, hasta = _rango_mes()
            top   = get_top_productos(desde, hasta, n=10)
            texto = formatear_top_productos(top, "ÚLTIMOS 30 DÍAS")
            await _enviar_reporte(query, context, texto, "top_productos")
            datos_xlsx = {'top_productos': top}
            ruta_xlsx = _guardar_reporte_xlsx(datos_xlsx, "TOP PRODUCTOS", "top_productos")
            if ruta_xlsx:
                await _enviar_xlsx(context, query.message.chat_id, ruta_xlsx, "Top Productos")

        # ── Satisfacción ─────────────────────────────────────
        elif accion == f"{PFX}satisfaccion":
            desde, hasta = _rango_mes()
            datos = {
                'satisfaccion': get_kpis_satisfaccion(desde, hasta),
                'delivery':     get_kpis_delivery(desde, hasta),
            }
            texto = formatear_satisfaccion(datos, "ÚLTIMOS 30 DÍAS")
            await _enviar_reporte(query, context, texto, "satisfaccion")
            ruta_xlsx = _guardar_reporte_xlsx(datos, "SATISFACCION", "satisfaccion")
            if ruta_xlsx:
                await _enviar_xlsx(context, query.message.chat_id, ruta_xlsx, "Satisfacción")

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
            # Sin Excel para informes IA — es texto libre, no tabular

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
            # Sin Excel para informes IA — es texto libre, no tabular

        else:
            await query.edit_message_text("Opción no reconocida.")

    except Exception as e:
        logger.error(f"[REPORTS] Error inesperado en callback {accion}: {e}")
        await query.edit_message_text(
            f"❌ Error generando el informe: `{e}`\n\nIntenta de nuevo.",
            parse_mode="Markdown",
            reply_markup=_teclado_volver()
        )


# ─────────────────────────────────────────────
# HELPER — ENVIAR REPORTE TXT (divide si es muy largo)
# ─────────────────────────────────────────────

async def _enviar_reporte(query, context, texto: str,
                           nombre_archivo: str, titulo: str = None) -> None:
    """
    Envía el reporte de texto al admin.
    — Si cabe en un mensaje (<= 3900 chars): edita el mensaje de carga.
    — Si es más largo: lo divide en partes de 3900 chars.
    — Siempre guarda el archivo .txt en reports/ y lo adjunta.
    — Agrega botón "Volver" al final.
    """
    ruta = _guardar_reporte(texto, nombre_archivo)

    MAX = 3900
    partes = [texto[i:i+MAX] for i in range(0, len(texto), MAX)]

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
        await query.edit_message_text(primer_bloque, parse_mode="Markdown")
        for parte in partes[1:-1]:
            await context.bot.send_message(
                chat_id=query.message.chat_id,
                text=parte,
                parse_mode="Markdown"
            )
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
                caption="📄 Reporte TXT — RODAVI BAR"
            )
    except Exception as e:
        logger.error(f"[REPORTS] No se pudo adjuntar el TXT: {e}")
