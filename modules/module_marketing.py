# module_marketing.py — Motor de Marketing y Ventas — RODAVI BAR
#
# PROPÓSITO: Aumentar el ticket promedio, recuperar pedidos abandonados,
# fidelizar clientes y ejecutar campañas de difusión segmentadas.
#
# ═══════════════════════════════════════════════════════════════════
# CARACTERÍSTICAS
# ═══════════════════════════════════════════════════════════════════
#   1. Upselling Engine       → Sugerencias en el contexto de la IA
#   2. Cart Recovery          → Recuperación automática a los 15 min
#   3. Loyalty Program        → Puntos, niveles y recompensas
#   4. Day-Based Promotions   → Ofertas automáticas por día de semana
#   4B. Sorteo Mensual        → Tickets por pedido/nivel, sorteo ponderado
#   5. Broadcast System       → Mensajes masivos segmentados
#      + Broadcast semanal automático de la promo del día (2x/semana,
#        días aleatorios) — ver Sección 9.
#   6. Admin Panel            → Control total desde Telegram
#
# ═══════════════════════════════════════════════════════════════════
# INTEGRACIÓN — cambios mínimos en archivos existentes
# ═══════════════════════════════════════════════════════════════════
#
# ── 1. module_database.py — al final de init_database() ────────────
#    from modules.module_marketing import init_marketing_db
#    init_marketing_db()
#
# ── 2. handler_texto.py — handle_texto() ───────────────────────────
#    IMPORTAR al inicio:
#    from modules.module_marketing import (
#        get_contexto_upsell_para_ia,
#        cancelar_recuperacion_carrito,
#        iniciar_recuperacion_carrito,
#        registrar_sesion_marketing,
#    )
#
#    A) En la llamada a chat_with_ai() — agregar upsell_ctx al sistema:
#       upsell_ctx = get_contexto_upsell_para_ia(telegram_id)
#       # Pasar como parámetro extra a chat_with_ai() o incorporar al
#       # contexto_carrito existente:
#       contexto_carrito_full = contexto_carrito + "\n" + upsell_ctx
#
#    B) En cada mensaje recibido (inicio de handle_texto):
#       cancelar_recuperacion_carrito(telegram_id, context)
#
#    C) Después de sincronizar_carrito_desde_ia(), si hay confirmaciones
#       y estado_actual == "conversando":
#       if _confirmaciones and not carrito_vacio(telegram_id):
#           iniciar_recuperacion_carrito(telegram_id, context)
#
# ── 3. handler_botones.py — acción "despachado" ────────────────────
#    from modules.module_marketing import registrar_pedido_completado
#    # Al final del bloque elif accion == "despachado":
#    if telegram_cliente:
#        total_pd = pedidos_tmp.get(telegram_cliente, {}).get("total", 0)
#        await registrar_pedido_completado(
#            context, telegram_cliente, numero_orden, total_pd
#        )
#
# ── 4. module_admin.py ─────────────────────────────────────────────
#    IMPORTAR:
#    from modules.module_marketing import handle_marketing_callback
#
#    En handle_admin_callback(), al inicio del router:
#    if data.startswith("mkt_"):
#        await handle_marketing_callback(update, context, tid)
#        return
#
#    En handle_admin_callback(), bloque "nav":
#    elif d == "marketing": await _pant_marketing_admin(query, tid)
#
#    En _kbd_main():
#    [_btn("📢 Marketing", f"{PFX}nav|marketing")]
#
#    Agregar la función importada _pant_marketing_admin en el mismo módulo:
#    from modules.module_marketing import pant_marketing_admin as _pant_marketing_admin
#
# ── 5. main_bot.py — función main() ────────────────────────────────
#    from modules.module_marketing import iniciar_scheduler_marketing
#    # Antes de app.run_polling():
#    iniciar_scheduler_marketing(app)
#
# ═══════════════════════════════════════════════════════════════════

import logging
import sqlite3
import json
import os
import sys
import asyncio
import random
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import ContextTypes

from config import DB_PATH, ADMIN_CHAT_ID, MEDIA_PATH

logger = logging.getLogger(__name__)

# ─────────────────────────────────────────────
# CONSTANTES DE MARKETING
# ─────────────────────────────────────────────

# Tiempo de inactividad antes de enviar recuperación (segundos)
RECOVERY_ESPERA = 15 * 60      # 15 minutos

# Incentivo de recuperación: tostada de queso gratis ($0.75)
RECOVERY_INCENTIVO_NOMBRE  = "Tostada de Queso"
RECOVERY_INCENTIVO_PRECIO  = 0.75
RECOVERY_MAX_DIA           = 1   # máximo 1 recuperación por cliente por día

# Puntos: 1 punto por cada $1 gastado
PUNTOS_POR_DOLAR = 1.0
# Puntos adicionales por nivel
PUNTOS_BONUS_NIVEL = {
    "nuevo":     0,
    "regular":   5,
    "frecuente": 10,
    "vip":       15,
}
# Umbrales de nivel (número de pedidos completados)
NIVEL_UMBRALES = {
    "regular":   5,
    "frecuente": 15,
    "vip":       30,
}
# Costo en puntos de un $1 de descuento
PUNTOS_POR_DESCUENTO = 10

# Delay entre mensajes broadcast (segundos) — respeta límites de Telegram
BROADCAST_DELAY = 0.05   # 20 msg/seg máximo para seguridad

# Prefijo de callbacks de marketing
MKT_PFX = "mkt_"

# ─────────────────────────────────────────────
# SORTEO MENSUAL — configuración
# ─────────────────────────────────────────────
# Tickets otorgados por cada pedido completado, según el nivel de fidelidad
# del cliente EN EL MOMENTO del pedido. Premia tanto la frecuencia (más
# pedidos en el mes = más tickets acumulados) como la lealtad (nivel más
# alto = más tickets por cada pedido individual).
RAFFLE_TICKETS_POR_NIVEL = {
    "nuevo":     1,
    "regular":   2,
    "frecuente": 3,
    "vip":       5,
}
# Valor máximo del premio: "pedido gratis hasta $X". FIJO todo el año — José
# decidió (2026-07-08) no variarlo por fecha especial; en su lugar, las
# fechas especiales (San Valentín, Día Madre/Padre, Fin de año) tienen sus
# propias promociones de temporada (ver _PROMOS_ESPECIALES_DEFS). Ajustable
# si José pide cambiar el número en cualquier momento.
RAFFLE_VALOR_PREMIO = 5.00

# ─────────────────────────────────────────────
# BROADCAST DE PROMO DEL DÍA — configuración
# ─────────────────────────────────────────────
# Recomendación de marketing (evita fatiga / riesgo de spam, maximiza
# conversión):
#   - 2 envíos por semana, en DÍAS ALEATORIOS elegidos cada domingo para
#     la semana siguiente — así nunca se siente mecánico ni predecible.
#   - Se excluye Lunes (bajo tráfico, mal primer contacto de semana) y
#     Domingo (ya cubierto por el happy hour propio + es día de descanso).
#   - Segmento: FRECUENTES + VIP — mayor tasa de conversión, y evita que
#     un cliente ocasional sienta que "le llenan el chat". Los clientes
#     nuevos/inactivos ya reciben sus propios toques (recuperación de
#     carrito, hitos de fidelidad) sin duplicar contacto la misma semana.
#   - Hora: 15:30 — después del almuerzo, con margen para decidir la cena.
BROADCAST_PROMO_ENVIOS_SEMANA = 2
BROADCAST_PROMO_DIAS_VALIDOS  = [1, 2, 3, 4, 5]   # martes(1)…sábado(5) — PTB: 0=lunes
BROADCAST_PROMO_HORA          = "15:30"
BROADCAST_PROMO_SEGMENTO      = "frecuentes"

# ─────────────────────────────────────────────
# ESTADO EN MEMORIA
# ─────────────────────────────────────────────

# Rastrea qué reglas de upsell ya se mostraron POR CLIENTE esta sesión.
# Estructura: {telegram_id: set(ids_de_regla_mostradas)}
# Clave de regla: "upgrade" | "empanada_tostada" | "michelada" | "granizado" | "caliente" | "coctel"
# Se limpia con limpiar_upsell_sesion() al iniciar nueva sesión.
# Usar IDs por regla (no un flag global) permite que cada sugerencia
# se muestre exactamente UNA vez aunque el carrito siga creciendo.
_upsell_mostrado: dict = {}   # {telegram_id: set}

# Rastrea si la promo del día ya fue mostrada en esta sesión.
# Una vez mostrada (como sugerencia O después de mostrar el menú),
# NO vuelve a aparecer aunque el cliente siga pidiendo.
# Se limpia en nueva_sesion() → limpiar_promo_sesion().
_promo_mostrada: set = set()  # {telegram_id}


# ═══════════════════════════════════════════════════════════════════
# SECCIÓN 1 — BASE DE DATOS
# ═══════════════════════════════════════════════════════════════════

def _conn() -> sqlite3.Connection:
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_marketing_db() -> None:
    """
    Crea las tablas de marketing si no existen.
    Llamar desde init_database() en module_database.py.
    """
    conn = _conn()
    c = conn.cursor()

    # Promociones configurables por el admin
    c.execute('''CREATE TABLE IF NOT EXISTS promociones (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        nombre TEXT NOT NULL,
        descripcion TEXT,
        tipo TEXT NOT NULL,
        condicion TEXT DEFAULT '{}',
        beneficio TEXT DEFAULT '{}',
        activo INTEGER DEFAULT 1,
        usos_totales INTEGER DEFAULT 0,
        usos_maximos INTEGER,
        fecha_inicio TEXT,
        fecha_fin TEXT,
        creado_por TEXT,
        fecha_creacion TEXT DEFAULT CURRENT_TIMESTAMP
    )''')

    # Historial de incentivos otorgados (anti-abuso)
    c.execute('''CREATE TABLE IF NOT EXISTS incentivos_otorgados (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        telegram_id TEXT NOT NULL,
        promo_id INTEGER,
        numero_orden TEXT,
        tipo TEXT,
        beneficio_desc TEXT,
        fecha TEXT DEFAULT CURRENT_TIMESTAMP
    )''')

    # Puntos y nivel de fidelidad por cliente
    c.execute('''CREATE TABLE IF NOT EXISTS puntos_fidelidad (
        telegram_id TEXT PRIMARY KEY,
        puntos_acumulados INTEGER DEFAULT 0,
        puntos_canjeados INTEGER DEFAULT 0,
        total_pedidos INTEGER DEFAULT 0,
        total_gastado REAL DEFAULT 0,
        nivel TEXT DEFAULT 'nuevo',
        fecha_ultimo_pedido TEXT,
        fecha_actualizacion TEXT DEFAULT CURRENT_TIMESTAMP
    )''')

    # Cola de broadcasts
    c.execute('''CREATE TABLE IF NOT EXISTS broadcasts (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        mensaje TEXT NOT NULL,
        segmento TEXT DEFAULT 'todos',
        estado TEXT DEFAULT 'pendiente',
        enviados INTEGER DEFAULT 0,
        fallidos INTEGER DEFAULT 0,
        total_destinatarios INTEGER DEFAULT 0,
        enviado_por TEXT,
        fecha_creacion TEXT DEFAULT CURRENT_TIMESTAMP,
        fecha_envio TEXT
    )''')

    # ── Sorteo mensual ──────────────────────────────────────────────
    # Tickets del sorteo mensual — 1 fila por cliente por mes.
    c.execute('''CREATE TABLE IF NOT EXISTS sorteo_entradas (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        telegram_id TEXT NOT NULL,
        mes TEXT NOT NULL,
        tickets INTEGER DEFAULT 0,
        fecha_actualizacion TEXT DEFAULT CURRENT_TIMESTAMP,
        UNIQUE(telegram_id, mes)
    )''')

    # Historial de sorteos realizados — regla del proyecto: nunca se borra.
    c.execute('''CREATE TABLE IF NOT EXISTS sorteo_historial (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        mes TEXT NOT NULL,
        telegram_id_ganador TEXT,
        tickets_totales_mes INTEGER,
        participantes INTEGER,
        valor_premio REAL,
        codigo_canje TEXT,
        estado TEXT DEFAULT 'pendiente',
        ejecutado_por TEXT,
        fecha_sorteo TEXT DEFAULT CURRENT_TIMESTAMP,
        fecha_canje TEXT
    )''')

    conn.commit()
    _inicializar_promociones_default(conn)
    conn.close()
    _migrar_mensajes_promos()      # corrige mensajes de promos existentes en BD
    _migrar_promos_v3()            # esquema semanal 2026-07-07 (acordado con José)
    _migrar_promos_especiales()    # San Valentín/Día Madre/Día Padre/Fin de año (2026-07-08)
    _migrar_precios_promos_20260710()  # corrige precios miércoles/vie-sáb (2026-07-10)
    _migrar_promo_martes_pollo_20260714()  # restringe martes a Empanada Verde de Pollo (2026-07-14)
    logger.info("[MARKETING] Tablas de marketing inicializadas.")


# ESQUEMA V3 (2026-07-07) — revisado con José, márgenes verificados contra
# Costo_de_Produccion.md antes de fijar cada precio_combo. Fuente única de
# verdad reutilizada por _inicializar_promociones_default() (instalaciones
# nuevas) y por _migrar_promos_v3() (bases de datos existentes).
#
# CORRECCIÓN 2026-07-14: el combo del Martes ahora incluye
# "productos_requeridos" para restringirlo a Empanada de Verde de POLLO
# específicamente (antes cualquier empanada calificaba, aunque el mensaje
# de la promo siempre prometió "Verde de Pollo" — decisión de José tras un
# caso real donde el cliente pidió Guariche y la IA se contradijo). Ver
# _migrar_promo_martes_pollo_20260714() para bases de datos ya existentes.
_PROMOS_V3_DEFS = [
        # (nombre, descripcion, tipo, condicion_json, beneficio_json)
        (
            "Lunes — Empanada de Queso + Café",
            "Empanada de Queso + Café por $1.25",
            "combo_precio",
            json.dumps({"dia_semana": 0, "categorias_requeridas": ["empanada", "bebida_caliente"]}),
            json.dumps({"precio_combo": 1.25, "ahorro": 0.25,
                        "mensaje": "🎉 Combo del Lunes: Empanada de Queso + Café por solo $1.25!"}),
        ),
        (
            "Martes — Empanada de Verde de Pollo + Batido",
            "Empanada de Verde de Pollo + Batido con leche por $2.00",
            "combo_precio",
            json.dumps({"dia_semana": 1, "categorias_requeridas": ["empanada", "batido"],
                        "productos_requeridos": {"empanada": ["verde de pollo", "verde pollo"]}}),
            json.dumps({"precio_combo": 2.00, "ahorro": 0.25,
                        "mensaje": "🥤 Combo del Martes: Empanada de Verde de Pollo + Batido por solo $2.00!"}),
        ),
        (
            "Miércoles — 3 Granizados",
            "3 Granizados Pequeños por $4.50 — el tamaño está fijo, solo elegir sabores",
            "combo_cantidad",
            json.dumps({"dia_semana": 2, "categoria": "granizado", "cantidad_min": 3,
                        "productos": ["pequeno"]}),
            json.dumps({"precio_combo": 4.50, "ahorro": 0.75,
                        "mensaje": "❄️ Miércoles refrescante: 3 Granizados Pequeños por $4.50 (ahorras $0.75)!"}),
        ),
        (
            "Jueves — Tostada Mixta + Jugo Natural",
            "Tostada Mixta + Jugo Natural por $2.25",
            "combo_precio",
            json.dumps({"dia_semana": 3, "categorias_requeridas": ["tostada", "jugo"]}),
            json.dumps({"precio_combo": 2.25, "ahorro": 0.25,
                        "mensaje": "🍞🥤 Combo del Jueves: Tostada Mixta + Jugo Natural por $2.25!"}),
        ),
        (
            "Viernes y Sábado — Combo Rodavi",
            "1 Michelada Tradicional Pequeña + 3 Empanadas de Verde de Guariche por $4.75 "
            "— solo tamaño Pequeña, no aplica a Grande ni especiales",
            "combo_mixto",
            json.dumps({"dias_semana": [4, 5],
                        "categoria_principal": "michelada", "cantidad_principal": 1,
                        "productos_principal": ["pequena"],
                        "categoria_secundaria": "empanada", "cantidad_secundaria": 3}),
            json.dumps({"precio_combo": 4.75,
                        "mensaje": ("🍹🥟 Combo Rodavi (Vie/Sáb): 1 Michelada Tradicional Pequeña + "
                                    "3 Empanadas de Verde de Guariche por $4.75!")}),
        ),
        (
            "Domingo — Happy Hour Granizados",
            "2 Granizados Pequeños + Galleta por $3.00, entre 14:00 y 16:00",
            "combo_mixto",
            json.dumps({"dia_semana": 6, "hora_inicio": "14:00", "hora_fin": "16:00",
                        "categoria_principal": "granizado", "cantidad_principal": 2,
                        "categoria_secundaria": "snack", "cantidad_secundaria": 1}),
            json.dumps({"precio_combo": 3.00,
                        "mensaje": ("🎁 Happy Hour Domingos (14:00-16:00): 2 Granizados + "
                                    "Galleta por $3.00!")}),
        ),
    ]


def _inicializar_promociones_default(conn: sqlite3.Connection) -> None:
    """Inserta las promociones base (esquema v3) si la tabla está vacía."""
    c = conn.cursor()
    c.execute("SELECT COUNT(*) as t FROM promociones")
    if c.fetchone()["t"] > 0:
        return

    for (nombre, desc, tipo, condicion, beneficio) in _PROMOS_V3_DEFS:
        try:
            conn.execute(
                """INSERT INTO promociones
                   (nombre, descripcion, tipo, condicion, beneficio, activo)
                   VALUES (?, ?, ?, ?, ?, 1)""",
                (nombre, desc, tipo, condicion, beneficio)
            )
        except Exception as e:
            logger.error(f"[MARKETING] Error insertando promo '{nombre}': {e}")

    conn.commit()
    logger.info("[MARKETING] 6 promociones base inicializadas (esquema v3).")


def _migrar_mensajes_promos() -> None:
    """
    Actualiza mensajes de promos ya existentes en la BD cuando difieren de
    los valores correctos definidos en el código.

    CASO — Miércoles: el mensaje original decía "3 granizados" sin especificar
    el tamaño. La IA preguntaba el tamaño aunque la promo lo define como Pequeños.
    El mensaje correcto dice "3 Granizados Pequeños" para que la IA sepa que el
    tamaño está fijo y solo pida los 3 sabores.

    Se ejecuta en cada inicio del bot. Solo toca registros cuyo mensaje coincide
    con el texto viejo; si el admin ya lo modificó desde el panel, no lo cambia.
    """
    correcciones = [
        {
            "nombre_like": "%Miércoles%",
            "mensaje_viejo": "❄️ Miércoles refrescante: 3 granizados por $4.00 (ahorras $0.50)!",
            "mensaje_nuevo": "❄️ Miércoles refrescante: 3 Granizados Pequeños por $4.00 (ahorras $0.50)!",
            "desc_nueva":    "3 Granizados Pequeños por $4.00 — tamaño fijo, solo elegir sabores",
        },
    ]
    conn = _conn()
    c = conn.cursor()
    actualizados = 0
    for corr in correcciones:
        c.execute(
            "SELECT id, beneficio FROM promociones WHERE nombre LIKE ?",
            (corr["nombre_like"],)
        )
        for row in c.fetchall():
            try:
                ben = json.loads(row["beneficio"] or "{}")
                if ben.get("mensaje") == corr["mensaje_viejo"]:
                    ben["mensaje"] = corr["mensaje_nuevo"]
                    conn.execute(
                        "UPDATE promociones SET beneficio=?, descripcion=? WHERE id=?",
                        (json.dumps(ben, ensure_ascii=False),
                         corr["desc_nueva"], row["id"])
                    )
                    actualizados += 1
                    logger.info(
                        f"[MARKETING] Promo miércoles ID {row['id']}: "
                        f"mensaje actualizado para incluir 'Pequeños'."
                    )
            except Exception as e:
                logger.error(f"[MARKETING] Error migrando promo: {e}")
    if actualizados:
        conn.commit()
    conn.close()


def _migrar_precios_promos_20260710() -> None:
    """
    Corrige dos promos de la semana cuyo precio fijo permitía un descuento
    excesivo con tamaños grandes o quedó desactualizado (reportado por
    José el 2026-07-10):

    1. Miércoles — 3 Granizados: combo calculado cuando el Pequeño costaba
       $1.50. Tras subir a $1.75 el descuento quedó en ~35%. Se sube el
       combo a $4.50 (~14% descuento) y se restringe explícitamente al
       tamaño Pequeño (antes cualquier tamaño calificaba).

    2. Viernes y Sábado — Combo Rodavi: no distinguía tamaño de michelada.
       Pedir la Tradicional GRANDE ($5.00) dentro del combo igual aplicaba
       el precio fijo de $4.75 total. Se restringe a Michelada Tradicional
       PEQUEÑA.

    CORRECCIÓN 2026-07-17 (bug de género gramatical): el filtro de Combo
    Rodavi usaba "pequeno" (masculino) pero el producto real es "Michelada
    Tradicional PequeñA" (femenino, concuerda con "michelada"). Como
    "pequeno" nunca es substring de "pequena" tras normalizar, el filtro
    nunca encontraba la michelada — el descuento del combo NUNCA se
    aplicaba (ni al cliente ni al admin), aunque el resto de la promo
    (empanadas, precio fijo) funcionaba bien. Corregido a "pequena". Este
    mismo tipo de error de concordancia de género puede repetirse en
    futuras promos — verificar siempre que el filtro de producto concuerde
    en género con el nombre real del catálogo (michelada/empanada/tostada
    = femenino → "pequeña/grande"; granizado/jugo/batido = masculino →
    "pequeño/grande" no aplica pero sí otros adjetivos).

    Idempotente — solo actualiza si el valor en BD difiere del esperado.
    """
    correcciones = [
        {
            "nombre": "Miércoles — 3 Granizados",
            "descripcion": ("3 Granizados Pequeños por $4.50 — el tamaño está "
                            "fijo, solo elegir sabores"),
            "condicion": {"dia_semana": 2, "categoria": "granizado",
                          "cantidad_min": 3, "productos": ["pequeno"]},
            "beneficio": {"precio_combo": 4.50, "ahorro": 0.75,
                          "mensaje": ("❄️ Miércoles refrescante: 3 Granizados "
                                      "Pequeños por $4.50 (ahorras $0.75)!")},
        },
        {
            "nombre": "Viernes y Sábado — Combo Rodavi",
            "descripcion": ("1 Michelada Tradicional Pequeña + 3 Empanadas de "
                            "Verde de Guariche por $4.75 — solo tamaño "
                            "Pequeña, no aplica a Grande ni especiales"),
            "condicion": {"dias_semana": [4, 5],
                          "categoria_principal": "michelada", "cantidad_principal": 1,
                          "productos_principal": ["pequena"],
                          "categoria_secundaria": "empanada", "cantidad_secundaria": 3},
            "beneficio": {"precio_combo": 4.75,
                          "mensaje": ("🍹🥟 Combo Rodavi (Vie/Sáb): 1 Michelada "
                                      "Tradicional Pequeña + 3 Empanadas de "
                                      "Verde de Guariche por $4.75!")},
        },
    ]

    conn = _conn()
    c = conn.cursor()
    actualizados = 0
    for corr in correcciones:
        c.execute(
            "SELECT id, condicion, beneficio, descripcion FROM promociones WHERE nombre = ?",
            (corr["nombre"],)
        )
        row = c.fetchone()
        if not row:
            continue
        try:
            cond_actual = json.loads(row["condicion"] or "{}")
            ben_actual  = json.loads(row["beneficio"] or "{}")
        except Exception:
            cond_actual, ben_actual = {}, {}

        necesita_update = (
            cond_actual != corr["condicion"]
            or ben_actual != corr["beneficio"]
            or (row["descripcion"] or "") != corr["descripcion"]
        )
        if necesita_update:
            conn.execute(
                "UPDATE promociones SET condicion=?, beneficio=?, descripcion=? WHERE id=?",
                (json.dumps(corr["condicion"], ensure_ascii=False),
                 json.dumps(corr["beneficio"], ensure_ascii=False),
                 corr["descripcion"], row["id"])
            )
            actualizados += 1
            logger.info(
                f"[MARKETING] Promo '{corr['nombre']}' ID {row['id']} — "
                f"precio/condición actualizados (2026-07-10)."
            )
    if actualizados:
        conn.commit()
    conn.close()


def _migrar_promo_martes_pollo_20260714() -> None:
    """
    Restringe el Combo del Martes a Empanada de Verde de POLLO
    específicamente (decisión de José, 2026-07-14).

    ANTES: la condición solo exigía "categorias_requeridas": ["empanada",
    "batido"] — cualquier empanada calificaba para el descuento, aunque el
    mensaje de la promo siempre prometió "Empanada de Verde de Pollo".

    CASO REAL QUE MOTIVÓ EL CAMBIO: un cliente aceptó el combo, la IA lo
    armó con Empanada de Verde de Pollo, el cliente pidió cambiarla por
    Guariche, la IA primero dijo que la promo "solo aplica a Pollo" (según
    el texto del mensaje) y luego aplicó el descuento igual con Guariche
    (porque el código sí lo permitía) — contradicción visible para el
    cliente. José decidió que el código debe coincidir con el mensaje: la
    promo es específicamente para Verde de Pollo.

    Usa la nueva clave opcional "productos_requeridos" del tipo
    combo_precio (ver get_promo_y_descuento_para_carrito()).

    Idempotente — solo actualiza si la condición en BD difiere de la nueva.
    """
    nueva_condicion = {
        "dia_semana": 1,
        "categorias_requeridas": ["empanada", "batido"],
        "productos_requeridos": {"empanada": ["verde de pollo", "verde pollo"]},
    }
    conn = _conn()
    c = conn.cursor()
    c.execute(
        "SELECT id, condicion FROM promociones WHERE nombre = ?",
        ("Martes — Empanada de Verde de Pollo + Batido",)
    )
    row = c.fetchone()
    if row:
        try:
            cond_actual = json.loads(row["condicion"] or "{}")
        except Exception:
            cond_actual = {}
        if cond_actual != nueva_condicion:
            conn.execute(
                "UPDATE promociones SET condicion=? WHERE id=?",
                (json.dumps(nueva_condicion, ensure_ascii=False), row["id"])
            )
            conn.commit()
            logger.info(
                "[MARKETING] Combo del Martes restringido a Empanada de "
                "Verde de Pollo (2026-07-14)."
            )
    conn.close()


def _migrar_promos_v3() -> None:
    """
    Migra el esquema de promociones al acordado con José el 2026-07-07:
    nuevos combos de Lunes, Martes, Jueves, Viernes/Sábado y Domingo.
    Miércoles no cambia (mismo contenido, se deja intacto).

    REGLA ABSOLUTA DEL PROYECTO — nunca se borra nada:
        Las promos viejas (nombres de la v2) se DESACTIVAN (activo=0),
        nunca se eliminan de la tabla. Quedan como historial.

    Idempotente: se puede ejecutar en cada arranque del bot sin duplicar
    filas ni reactivar promos viejas por accidente. Si el admin ya
    desactivó manualmente alguna promo nueva desde el panel, esta función
    NO la vuelve a activar (solo actúa la primera vez que la crea).
    """
    NOMBRES_VIEJOS = [
        "Lunes — Empanada + Batido",
        "Martes — Empanada + Café",
        "Jueves — 3 Batidos",
        "Viernes y Sábado — 3+1 Micheladas",
        "Domingo — Happy Hour",
    ]
    conn = _conn()
    c = conn.cursor()

    # ── 1. Desactivar promos viejas (solo si siguen activas) ──────────────
    desactivadas = 0
    for nombre_viejo in NOMBRES_VIEJOS:
        c.execute(
            "SELECT id FROM promociones WHERE nombre = ? AND activo = 1",
            (nombre_viejo,)
        )
        if c.fetchone():
            conn.execute(
                "UPDATE promociones SET activo = 0 WHERE nombre = ?",
                (nombre_viejo,)
            )
            desactivadas += 1

    # ── 2. Insertar promos nuevas SOLO si no existen todavía ───────────────
    #     (evita duplicar si el bot ya corrió esta migración antes)
    creadas = 0
    for nombre_nuevo, desc, tipo, condicion, beneficio in _PROMOS_V3_DEFS:
        c.execute("SELECT id FROM promociones WHERE nombre = ?", (nombre_nuevo,))
        if not c.fetchone():
            conn.execute(
                """INSERT INTO promociones
                   (nombre, descripcion, tipo, condicion, beneficio, activo)
                   VALUES (?, ?, ?, ?, ?, 1)""",
                (nombre_nuevo, desc, tipo, condicion, beneficio)
            )
            creadas += 1

    conn.commit()
    conn.close()

    if desactivadas or creadas:
        logger.info(
            f"[MARKETING] Migración esquema v3: {desactivadas} promo(s) vieja(s) "
            f"desactivada(s), {creadas} promo(s) nueva(s) creada(s)."
        )


# ═══════════════════════════════════════════════════════════════════
# PROMOS DE FECHA ESPECIAL (2026-07-08) — acordadas con José:
# San Valentín, Día de la Madre, Día del Padre, Fin de Año.
#
# Usan "ventana_especial" en vez de "dia_semana"/"dias_semana" — se activan
# por RANGO DE FECHA (calculado dinámicamente cada año, ver
# _fecha_ventana_especial() más abajo), no por día de la semana.
#
# Precios y márgenes verificados contra Costo_de_Produccion.md antes de
# fijarlos (ver conversación con José, 2026-07-08):
#   Combo Enamorados:     $7.50 — margen ~66% en el peor caso (2 Mojitos)
#   Detalle para Mamá:    gift-with-purchase, pedidos $6+
#   Combo Papá Campeón:   $5.25 — margen ~43%
#   Brindis RODAVI:       20% OFF (no 2x1 — el 2x1 dejaba solo 17.5% margen)
# ═══════════════════════════════════════════════════════════════════
_PROMOS_ESPECIALES_DEFS = [
    (
        "San Valentín — Combo Enamorados",
        "2 cócteles a elección (Margarita, Mojito o Daiquiri) + 1 Empanada de "
        "Verde de Guariche por $7.50 — del 10 al 14 de febrero",
        "combo_mixto",
        json.dumps({
            "ventana_especial": "san_valentin",
            "categoria_principal": "coctel", "cantidad_principal": 2,
            "productos_principal": ["margarita", "mojito", "daiquiri"],
            "categoria_secundaria": "empanada", "cantidad_secundaria": 1,
            "productos_secundaria": ["guariche"],
        }),
        json.dumps({
            "precio_combo": 7.50,
            "mensaje": ("💘 Combo Enamorados (10-14 feb): 2 cócteles a elección "
                        "(Margarita, Mojito o Daiquiri) + 1 Empanada de Verde de "
                        "Guariche por $7.50!"),
        }),
    ),
    (
        "Día de la Madre — Detalle para Mamá",
        "En pedidos de $6+, un Granizado Pequeño o Michelada Sin Alcohol gratis "
        "a elección — fin de semana del Día de la Madre (2do domingo de mayo)",
        "happy_hour",
        json.dumps({
            "ventana_especial": "dia_madre",
            "total_minimo": 6.0,
        }),
        json.dumps({
            "precio_gratis": 2.50,
            "mensaje": ("👩‍👧 Detalle para Mamá: en pedidos de $6+, un Granizado "
                        "Pequeño o Michelada Sin Alcohol GRATIS a elección!"),
        }),
    ),
    (
        "Día del Padre — Combo Papá Campeón",
        "1 Michelada Tradicional Grande + 1 Empanada de Verde de Guariche por "
        "$5.25 — fin de semana del Día del Padre (3er domingo de junio)",
        "combo_mixto",
        json.dumps({
            "ventana_especial": "dia_padre",
            "categoria_principal": "michelada", "cantidad_principal": 1,
            "productos_principal": ["tradicional grande"],
            "categoria_secundaria": "empanada", "cantidad_secundaria": 1,
            "productos_secundaria": ["guariche"],
        }),
        json.dumps({
            "precio_combo": 5.25,
            "mensaje": ("👨 Combo Papá Campeón: 1 Michelada Tradicional Grande + "
                        "1 Empanada de Verde de Guariche por $5.25!"),
        }),
    ),
    (
        "Fin de Año — Brindis RODAVI",
        "20% OFF en Micheladas Especiales, Piña Colada y Laguna Azul — del 20 "
        "al 31 de diciembre",
        "descuento_porcentaje",
        json.dumps({
            "ventana_especial": "fin_de_anio",
            "productos": ["rusa", "glacial", "luna azul", "luna morada",
                          "pina colada", "laguna azul"],
        }),
        json.dumps({
            "porcentaje": 20,
            "mensaje": ("🎉 Brindis RODAVI (20-31 dic): 20% OFF en Micheladas "
                        "Especiales, Piña Colada y Laguna Azul!"),
        }),
    ),
]


def _migrar_promos_especiales() -> None:
    """
    Inserta las 4 promociones de fecha especial si no existen todavía.
    Idempotente por nombre — no duplica en cada arranque. Si José desactiva
    alguna manualmente desde el panel, esta función NO la reactiva (solo
    actúa la primera vez que la crea, igual que _migrar_promos_v3()).
    """
    conn = _conn()
    c = conn.cursor()
    creadas = 0
    for nombre, desc, tipo, condicion, beneficio in _PROMOS_ESPECIALES_DEFS:
        c.execute("SELECT id FROM promociones WHERE nombre = ?", (nombre,))
        if not c.fetchone():
            conn.execute(
                """INSERT INTO promociones
                   (nombre, descripcion, tipo, condicion, beneficio, activo)
                   VALUES (?, ?, ?, ?, ?, 1)""",
                (nombre, desc, tipo, condicion, beneficio)
            )
            creadas += 1
    conn.commit()
    conn.close()
    if creadas:
        logger.info(f"[MARKETING] {creadas} promo(s) de fecha especial creada(s).")


def _nth_weekday_date(year: int, month: int, weekday: int, n: int):
    """
    Retorna el n-ésimo día de la semana indicado (0=lunes…6=domingo, estándar
    Python) dentro del mes/año dados. Ej: 2do domingo de mayo → weekday=6, n=2.
    Retorna None si ese mes no tiene un n-ésimo día de ese tipo.
    """
    from datetime import date as _date
    d = _date(year, month, 1)
    encontrados = []
    while d.month == month:
        if d.weekday() == weekday:
            encontrados.append(d)
        d += timedelta(days=1)
    return encontrados[n - 1] if len(encontrados) >= n else None


def _fecha_ventana_especial(clave: str):
    """
    Retorna (fecha_inicio, fecha_fin) como objetos date — la ventana activa
    de una fecha especial, calculada para el año EN CURSO. None si la clave
    no se reconoce.

    - san_valentin: 10-14 de febrero (fijo)
    - dia_madre:    viernes a domingo de la semana del 2do domingo de mayo
    - dia_padre:    viernes a domingo de la semana del 3er domingo de junio
    - fin_de_anio:  20-31 de diciembre (fijo)

    Calculado dinámicamente (no fechas fijas guardadas) para que Día de la
    Madre/Padre caigan en el domingo correcto cada año sin tocar la BD.
    """
    from datetime import date as _date
    anio = datetime.now().year

    if clave == "san_valentin":
        return _date(anio, 2, 10), _date(anio, 2, 14)
    if clave == "fin_de_anio":
        return _date(anio, 12, 20), _date(anio, 12, 31)
    if clave == "dia_madre":
        domingo = _nth_weekday_date(anio, 5, 6, 2)   # 6=domingo, 2do de mayo
        if not domingo:
            return None
        return domingo - timedelta(days=2), domingo   # viernes a domingo
    if clave == "dia_padre":
        domingo = _nth_weekday_date(anio, 6, 6, 3)   # 3er domingo de junio
        if not domingo:
            return None
        return domingo - timedelta(days=2), domingo
    return None


# ═══════════════════════════════════════════════════════════════════
# SECCIÓN 2 — UPSELLING ENGINE
# ═══════════════════════════════════════════════════════════════════
#
# DISEÑO v2 — Mensaje directo, no via IA:
#   La v1 inyectaba el upsell en el contexto de la IA esperando que lo
#   mencionara "naturalmente". El problema: la IA lo ignoraba cuando
#   estaba ocupada mostrando el menú, y el flag global "mostrado"
#   se marcaba igual, bloqueando el upsell para siempre en esa sesión.
#
#   Ahora: get_sugerencia_directa() devuelve el texto listo para que
#   handler_texto.py lo envíe como mensaje independiente del bot,
#   DESPUÉS de que el carrito se actualiza (post-sincronización).
#   Cada regla tiene su propio ID → se muestra exactamente 1 vez.
# ═══════════════════════════════════════════════════════════════════

# Reglas de upsell. Cada dict tiene:
#   id          → clave única para rastrear si ya se mostró
#   trigger_cat → categorías que deben estar en el carrito
#   falta_cat   → categorías que NO deben estar (la oportunidad de venta)
#   mensaje     → texto que el bot envía directamente al cliente
#   prioridad   → menor número = mayor prioridad (se muestra primero)
_REGLAS_UPSELL = [
    {
        "id":          "empanada_sin_bebida",
        "trigger_cat": {"empanada", "tostada"},
        "falta_cat":   {"jugo", "batido", "granizado", "bebida_caliente"},
        "mensaje":     ("🥤 ¿Te gustaría acompañar tu pedido con un Jugo Natural "
                        "frío por solo $1.25? Lo salado siempre pide algo fresco! 😊"),
        "prioridad":   1,
    },
    {
        # PRIORIZA Empanada de Verde de Guariche (producto estrella del negocio).
        "id":          "michelada_sin_comida",
        "trigger_cat": {"michelada"},
        "falta_cat":   {"empanada", "tostada"},
        "mensaje":     ("🥟 Las micheladas combinan perfecto con nuestra Empanada "
                        "de Verde de Guariche ($0.75) — la favorita de la casa. "
                        "¿Te la anoto? 😋"),
        "prioridad":   2,
    },
    {
        "id":          "granizado_sin_comida",
        "trigger_cat": {"granizado"},
        "falta_cat":   {"empanada", "tostada"},
        "mensaje":     ("🥟 ¿Quieres completar con una Empanada de Verde de Guariche "
                        "por solo $0.75 más? Es la favorita de la casa! 😄"),
        "prioridad":   3,
    },
    {
        "id":          "caliente_sin_tostada",
        "trigger_cat": {"bebida_caliente"},
        "falta_cat":   {"tostada", "empanada"},
        "mensaje":     ("🥟 El café o chocolate sienta mejor con una Empanada de "
                        "Verde de Guariche ($0.75). ¿La agrego a tu pedido? ☕"),
        "prioridad":   4,
    },
    {
        "id":          "coctel_sin_comida",
        "trigger_cat": {"coctel"},
        "falta_cat":   {"empanada", "tostada"},
        "mensaje":     ("🥟 Tus cócteles van perfecto con una Empanada de Verde de "
                        "Guariche ($0.75). ¿Te la anoto? 🍸"),
        "prioridad":   5,
    },
]

# Regla de respaldo: empuja específicamente la Empanada de Verde de Guariche
# (producto que José quiere posicionar como el más vendido del negocio) cuando
# ninguna otra regla de _REGLAS_UPSELL aplicó y el cliente todavía no la tiene
# en el carrito. Se evalúa DESPUÉS de las reglas normales — es el último recurso,
# no compite con sugerencias más específicas (bebida fría, café, etc).
_UPSELL_GUARICHE = {
    "id":      "empuja_guariche",
    "mensaje": ("🥟 Dato: nuestras Empanadas de Verde de Guariche son las más "
                "pedidas de RODAVI BAR — rellenas con guariche fresco por solo "
                "$0.75. ¿Te agrego una o dos? 😋"),
}

# Regla especial de upgrade (no usa categorías, compara nombres)
#
# FIX (2026-07-20): el campo "mensaje" quedó hardcodeado con "$1.50 más" —
# cuando José subió el precio de la Michelada Tradicional Grande, la
# diferencia real con la Pequeña pasó a $2.00 pero este texto nunca se
# actualizó. El resumen final SÍ calculaba el total correcto desde el
# catálogo (get_resumen_carrito() nunca usó este campo), pero el mensaje
# de upsell que el cliente veía antes de aceptar el cambio mostraba una
# cifra incorrecta. Ver _mensaje_upgrade_tradicional() más abajo — ahora
# el mensaje se construye dinámicamente desde el precio real del catálogo
# en cada llamada, así nunca vuelve a desincronizarse si el precio cambia
# de nuevo. El campo "mensaje" de este dict queda sin uso (se conserva
# solo por referencia/documentación del texto base).
_UPSELL_UPGRADE = {
    "id":                    "upgrade_tradicional",
    "producto_trigger_norm": "michelada tradicional peque",   # substr normalizado
    "mensaje":               ("🍺 Por solo $1.50 más te llevás la Michelada Tradicional "
                              "Grande — ¡casi el doble de contenido para refrescar más "
                              "tu tarde! ¿Te la cambio?"),
}


def _normalizar_simple(texto: str) -> str:
    """Normalización rápida sin importar module_cart."""
    reemplazos = {"á":"a","é":"e","í":"i","ó":"o","ú":"u","ñ":"n","ü":"u"}
    t = texto.lower().strip()
    for k, v in reemplazos.items():
        t = t.replace(k, v)
    return t


def _precio_producto_catalogo(alias_busqueda: str) -> float | None:
    """
    Busca el precio actual de un producto en el catálogo de module_cart.py
    por alias exacto (normalizado). Se usa para mantener sincronizados los
    mensajes de upsell con el precio real, evitando que queden desactualizados
    si el admin cambia precios en el futuro.

    FIX (2026-07-20): el mensaje de upgrade de michelada ofrecía "$1.50 más"
    cuando la diferencia real ya era $2.00 tras una subida de precio de la
    Grande que nunca se reflejó en ese texto hardcodeado. Esta función
    permite que cualquier mensaje de marketing calcule precios/diferencias
    en tiempo real desde la fuente única de verdad (CATALOGO en
    module_cart.py) en vez de repetir números fijos que se desactualizan.

    Importación lazy (dentro de la función) para evitar cualquier riesgo de
    ciclo de importación entre module_marketing.py y module_cart.py.
    """
    try:
        from modules.module_cart import CATALOGO, normalizar
    except Exception:
        return None
    alias_norm = normalizar(alias_busqueda)
    for producto in CATALOGO:
        for alias in producto["nombres"]:
            if normalizar(alias) == alias_norm:
                return producto["precio"]
    return None


def _mensaje_upgrade_tradicional() -> str:
    """
    Construye el mensaje del upsell Pequeña→Grande con la diferencia de
    precio SIEMPRE calculada desde el catálogo real (module_cart.py),
    nunca hardcodeada como texto fijo.

    Si por alguna razón no se pueden obtener ambos precios (ej: catálogo
    modificado de forma inesperada), se usa un mensaje de respaldo sin
    monto — es preferible omitir la cifra a arriesgarse a mostrar un
    número incorrecto al cliente.
    """
    precio_pq = _precio_producto_catalogo("michelada tradicional pequena")
    precio_gr = _precio_producto_catalogo("michelada tradicional grande")
    if precio_pq is not None and precio_gr is not None and precio_gr > precio_pq:
        diferencia = precio_gr - precio_pq
        return (
            f"🍺 Por solo ${diferencia:.2f} más te llevás la Michelada Tradicional "
            f"Grande — ¡casi el doble de contenido para refrescar más tu tarde! "
            f"¿Te la cambio?"
        )
    return (
        "🍺 ¿Sabías que puedes llevarte la Michelada Tradicional Grande por "
        "un poco más? ¡Casi el doble de contenido para refrescar más tu "
        "tarde! ¿Te la cambio?"
    )


def get_sugerencia_directa(telegram_id: str) -> str:
    """
    Evalúa el carrito ACTUAL y devuelve un mensaje de upsell listo para
    enviar directamente al cliente, o cadena vacía si no aplica nada.

    CUÁNDO LLAMAR: desde handler_texto.py, DESPUÉS de sincronizar_carrito_desde_ia(),
    y SÓLO si hubo confirmaciones nuevas en ese turno.

    LÓGICA:
    - Cada regla tiene un ID único.
    - Si la regla ya se mostró esta sesión → se salta.
    - Si aplica → se devuelve su mensaje y se marca como mostrada.
    - Máximo 1 sugerencia por turno (la de mayor prioridad).
    - El upgrade (pequeña→grande) se evalúa solo si la grande no está en carrito.
    """
    try:
        from modules.module_cart import get_carrito
        carrito = get_carrito(telegram_id)
    except Exception:
        return ""

    if not carrito:
        return ""

    mostradas = _upsell_mostrado.get(telegram_id, set())
    categorias = {i.get("categoria", "") for i in carrito}
    nombres    = {_normalizar_simple(i.get("nombre", "")) for i in carrito}

    candidatas = []

    # ── Upgrade Tradicional Pequeña → Grande ──────────────────────
    trigger = _UPSELL_UPGRADE["producto_trigger_norm"]
    uid     = _UPSELL_UPGRADE["id"]
    if uid not in mostradas:
        if any(trigger in n for n in nombres):
            if not any("grande" in n and "tradicional" in n for n in nombres):
                candidatas.append((0, uid, _mensaje_upgrade_tradicional()))

    # ── Reglas de categoría ────────────────────────────────────────
    for regla in _REGLAS_UPSELL:
        if regla["id"] in mostradas:
            continue
        if (regla["trigger_cat"] & categorias and
                not (regla["falta_cat"] & categorias)):
            candidatas.append((regla["prioridad"], regla["id"], regla["mensaje"]))

    # ── Respaldo: empuja Guariche si ninguna regla específica aplicó ──────
    # Solo si el carrito ya tiene algo, la regla no se mostró antes en esta
    # sesión, y el cliente no tiene ya una guariche en el carrito.
    if not candidatas:
        uid_g = _UPSELL_GUARICHE["id"]
        tiene_guariche = any("guariche" in n for n in nombres)
        if uid_g not in mostradas and not tiene_guariche:
            candidatas.append((99, uid_g, _UPSELL_GUARICHE["mensaje"]))

    if not candidatas:
        return ""

    candidatas.sort(key=lambda x: x[0])
    _, uid_elegido, mensaje = candidatas[0]

    # Marcar esta regla específica como mostrada
    if telegram_id not in _upsell_mostrado:
        _upsell_mostrado[telegram_id] = set()
    _upsell_mostrado[telegram_id].add(uid_elegido)

    # ── Agregar promo del día si hay una activa Y no se ha mostrado aún ───
    if not promo_ya_mostrada(telegram_id):
        promo_hoy = _get_promo_dia_actual(verificar_hora=False)
        if promo_hoy:
            try:
                ben = json.loads(promo_hoy.get("beneficio") or "{}")
                msg_promo = ben.get("mensaje", "")
                if msg_promo:
                    mensaje += f"\n\n🎉 *Promo de hoy:* {msg_promo}"
                    marcar_promo_mostrada(telegram_id)
            except Exception:
                pass

    return mensaje


def get_contexto_upsell_para_ia(telegram_id: str) -> str:
    """
    Alias de compatibilidad — ya no se usa para inyectar en la IA.
    Mantenido para que los imports existentes no fallen.
    Retorna siempre cadena vacía.
    """
    return ""


def limpiar_upsell_sesion(telegram_id: str) -> None:
    """Resetea el estado de upsell al iniciar nueva sesión."""
    _upsell_mostrado.pop(telegram_id, None)


def promo_ya_mostrada(telegram_id: str) -> bool:
    """Retorna True si la promo del día ya fue mostrada en esta sesión."""
    return telegram_id in _promo_mostrada


def marcar_promo_mostrada(telegram_id: str) -> None:
    """Marca la promo como ya mostrada para evitar repetición en la sesión."""
    _promo_mostrada.add(telegram_id)


def limpiar_promo_sesion(telegram_id: str) -> None:
    """Resetea el estado de promo al iniciar nueva sesión."""
    _promo_mostrada.discard(telegram_id)


# SECCIÓN 3 — RECUPERACIÓN DE CARRITO ABANDONADO
# ═══════════════════════════════════════════════════════════════════

def _ya_recibio_recuperacion_hoy(telegram_id: str) -> bool:
    """Retorna True si el cliente ya recibió un incentivo de recuperación hoy."""
    conn = _conn()
    c = conn.cursor()
    hoy = datetime.now().strftime("%Y-%m-%d")
    c.execute(
        """SELECT COUNT(*) as t FROM incentivos_otorgados
           WHERE telegram_id=? AND tipo='recuperacion'
           AND fecha >= ?""",
        (str(telegram_id), hoy)
    )
    count = c.fetchone()["t"]
    conn.close()
    return count >= RECOVERY_MAX_DIA


def _registrar_incentivo_recuperacion(telegram_id: str) -> None:
    conn = _conn()
    conn.execute(
        "INSERT INTO incentivos_otorgados (telegram_id, tipo, beneficio_desc) VALUES (?,?,?)",
        (str(telegram_id), "recuperacion",
         f"{RECOVERY_INCENTIVO_NOMBRE} gratis por recuperación de carrito")
    )
    conn.commit()
    conn.close()


async def _job_recuperacion_carrito(context: ContextTypes.DEFAULT_TYPE) -> None:
    """
    Job que se ejecuta 15 minutos después de la última actividad del cliente
    si tiene ítems en el carrito pero no completó el pedido.
    Envía un mensaje con incentivo (Tostada de Queso gratis).
    """
    data        = context.job.data
    telegram_id = data["telegram_id"]

    try:
        from modules.module_cart import carrito_vacio
        from modules.module_users import get_or_create_user
    except Exception as e:
        logger.error(f"[MARKETING] Error en job de recuperación: {e}")
        return

    # Verificar que el carrito sigue con ítems y no completó el pedido
    if carrito_vacio(telegram_id):
        return

    # Verificar que no esté en un estado avanzado del flujo
    try:
        from flow_manager import estados
        estado_actual = estados.get(telegram_id, "conversando")
        estados_bloqueados = {
            "esperando_comprobante", "pago_verificando",
            "esperando_ubicacion", "pedido_completo", "evaluando",
            "despedida", "esperando_tipo_servicio",
            "esperando_metodo_pago_bar", "esperando_banco_transferencia",
        }
        if estado_actual in estados_bloqueados:
            return
    except Exception:
        return

    # Verificar límite diario de recuperación
    if _ya_recibio_recuperacion_hoy(telegram_id):
        return

    # Obtener nombre del cliente
    try:
        cliente = get_or_create_user(telegram_id)
        nombre  = cliente.get("nombre", "")
        nombre_str = f" {nombre}," if nombre else ","
    except Exception:
        nombre_str = ","

    # Construir mensaje de recuperación
    try:
        from modules.module_cart import get_resumen_carrito
        resumen = get_resumen_carrito(telegram_id)
    except Exception:
        resumen = ""

    mensaje = (
        f"¡Hola{nombre_str} veo que dejaste algo pendiente! 😊\n\n"
        f"Tu pedido te está esperando:\n{resumen}\n\n"
        f"🎁 Si lo confirmas ahora mismo, te regalamos una "
        f"*{RECOVERY_INCENTIVO_NOMBRE}* (${RECOVERY_INCENTIVO_PRECIO:.2f}) "
        f"sin costo adicional!\n\n"
        f"¿Seguimos con tu pedido? Escríbeme y listo 🍺"
    )

    try:
        await context.bot.send_message(
            chat_id=int(telegram_id),
            text=mensaje,
            parse_mode="Markdown"
        )
        _registrar_incentivo_recuperacion(telegram_id)
        logger.info(f"[MARKETING] Recuperación enviada a {telegram_id}")
    except Exception as e:
        logger.error(f"[MARKETING] Error enviando recuperación a {telegram_id}: {e}")


def iniciar_recuperacion_carrito(telegram_id: str,
                                  context: ContextTypes.DEFAULT_TYPE) -> None:
    """
    Programa (o resetea) el job de recuperación de carrito.
    Llamar desde handler_texto.py cada vez que el cliente confirma un ítem.
    """
    nombre_job = f"mkt_recovery_{telegram_id}"
    # Cancelar job anterior si existe
    for job in context.job_queue.get_jobs_by_name(nombre_job):
        job.schedule_removal()

    context.job_queue.run_once(
        _job_recuperacion_carrito,
        when=RECOVERY_ESPERA,
        data={"telegram_id": telegram_id},
        name=nombre_job
    )
    logger.debug(f"[MARKETING] Recovery programado para {telegram_id} en {RECOVERY_ESPERA}s")


def cancelar_recuperacion_carrito(telegram_id: str,
                                   context: ContextTypes.DEFAULT_TYPE) -> None:
    """
    Cancela el job de recuperación cuando el cliente vuelve a estar activo.
    Llamar desde handler_texto.py al inicio de cada mensaje.
    """
    nombre_job = f"mkt_recovery_{telegram_id}"
    for job in context.job_queue.get_jobs_by_name(nombre_job):
        job.schedule_removal()


# ═══════════════════════════════════════════════════════════════════
# SECCIÓN 4 — PROGRAMA DE LEALTAD
# ═══════════════════════════════════════════════════════════════════

def _calcular_nivel(total_pedidos: int) -> str:
    """Determina el nivel de fidelidad basado en número de pedidos."""
    if total_pedidos >= NIVEL_UMBRALES["vip"]:
        return "vip"
    if total_pedidos >= NIVEL_UMBRALES["frecuente"]:
        return "frecuente"
    if total_pedidos >= NIVEL_UMBRALES["regular"]:
        return "regular"
    return "nuevo"


def get_fidelidad_cliente(telegram_id: str) -> dict:
    """Retorna datos de fidelidad del cliente (puntos, nivel, estadísticas)."""
    conn = _conn()
    c = conn.cursor()
    c.execute("SELECT * FROM puntos_fidelidad WHERE telegram_id=?",
              (str(telegram_id),))
    row = c.fetchone()
    conn.close()
    if row:
        return dict(row)
    return {
        "telegram_id":       telegram_id,
        "puntos_acumulados": 0,
        "puntos_canjeados":  0,
        "total_pedidos":     0,
        "total_gastado":     0.0,
        "nivel":             "nuevo",
        "fecha_ultimo_pedido": None,
    }


def get_puntos_disponibles(telegram_id: str) -> int:
    """Retorna puntos disponibles para canjear (acumulados - canjeados)."""
    datos = get_fidelidad_cliente(telegram_id)
    return max(0, datos["puntos_acumulados"] - datos["puntos_canjeados"])


async def registrar_pedido_completado(context: ContextTypes.DEFAULT_TYPE,
                                       telegram_id: str,
                                       numero_orden: str,
                                       total: float) -> None:
    """
    Registra un pedido completado: suma puntos, actualiza nivel, envía resumen.
    También suma tickets del sorteo mensual (Sección 4B).
    Llamar desde handler_botones.py cuando el empleado confirma despacho.
    También cancela el recovery job ya que el pedido fue completado.
    """
    # Cancelar recovery (pedido completado)
    nombre_job = f"mkt_recovery_{telegram_id}"
    for job in context.job_queue.get_jobs_by_name(nombre_job):
        job.schedule_removal()

    # Limpiar upsell de sesión
    limpiar_upsell_sesion(telegram_id)

    conn = _conn()
    c = conn.cursor()

    # Leer estado actual
    c.execute("SELECT * FROM puntos_fidelidad WHERE telegram_id=?",
              (str(telegram_id),))
    row = c.fetchone()
    ahora = datetime.now().isoformat()

    if row:
        total_pedidos = row["total_pedidos"] + 1
        total_gastado = row["total_gastado"] + total
        nivel_nuevo   = _calcular_nivel(total_pedidos)
        # Puntos base + bonus por nivel
        pts_base      = int(total * PUNTOS_POR_DOLAR)
        pts_bonus     = PUNTOS_BONUS_NIVEL.get(nivel_nuevo, 0)
        pts_ganados   = pts_base + pts_bonus
        puntos_nuevos = row["puntos_acumulados"] + pts_ganados
        nivel_anterior = row["nivel"]

        conn.execute(
            """UPDATE puntos_fidelidad
               SET puntos_acumulados=?, total_pedidos=?, total_gastado=?,
                   nivel=?, fecha_ultimo_pedido=?, fecha_actualizacion=?
               WHERE telegram_id=?""",
            (puntos_nuevos, total_pedidos, total_gastado,
             nivel_nuevo, ahora, ahora, str(telegram_id))
        )

        # ¿Subió de nivel?
        if nivel_nuevo != nivel_anterior:
            await _notificar_subida_nivel(context, telegram_id, nivel_nuevo,
                                          nivel_anterior, puntos_nuevos)

    else:
        # Primer pedido del cliente
        total_pedidos = 1
        nivel_nuevo   = "nuevo"
        pts_ganados   = int(total * PUNTOS_POR_DOLAR)
        puntos_nuevos = pts_ganados

        conn.execute(
            """INSERT INTO puntos_fidelidad
               (telegram_id, puntos_acumulados, total_pedidos, total_gastado,
                nivel, fecha_ultimo_pedido, fecha_actualizacion)
               VALUES (?,?,?,?,?,?,?)""",
            (str(telegram_id), puntos_nuevos, 1, total,
             "nuevo", ahora, ahora)
        )

    conn.commit()
    conn.close()

    # ── Sumar tickets del sorteo mensual (según nivel actual) ─────────────
    # Se hace aquí, no dentro del bloque if/else, para que aplique tanto a
    # clientes nuevos como recurrentes sin duplicar lógica.
    try:
        agregar_tickets_sorteo(telegram_id, nivel_nuevo)
    except Exception as e:
        logger.error(f"[MARKETING] Error sumando tickets de sorteo: {e}")

    # ── Enviar resumen de puntos ganados ──────────────────────────
    try:
        puntos_disp = get_puntos_disponibles(telegram_id)
        descuento_potencial = puntos_disp // PUNTOS_POR_DESCUENTO

        nivel_emoji = {"nuevo": "🌱", "regular": "⭐", "frecuente": "🌟", "vip": "👑"}
        emoji_nivel = nivel_emoji.get(nivel_nuevo, "⭐")

        msg_pts = (
            f"\n\n{emoji_nivel} *+{pts_ganados} puntos RODAVI!*\n"
            f"Acumulados: {puntos_disp} puntos"
        )
        if descuento_potencial > 0:
            msg_pts += f" (equivale a ${descuento_potencial:.2f} de descuento)"
        if pts_ganados > int(total * PUNTOS_POR_DOLAR):
            msg_pts += f"\n_(+{pts_ganados - int(total * PUNTOS_POR_DOLAR)} pts bonus por nivel {nivel_nuevo})_"

        await context.bot.send_message(
            chat_id=int(telegram_id),
            text=msg_pts,
            parse_mode="Markdown"
        )
    except Exception as e:
        logger.error(f"[MARKETING] Error enviando resumen de puntos: {e}")

    # ── Verificar si aplica pedido especial (cada 10°, cada 20°…) ─
    await _verificar_recompensa_pedido(context, telegram_id, total_pedidos)


async def _notificar_subida_nivel(context, telegram_id: str,
                                   nivel_nuevo: str, nivel_anterior: str,
                                   puntos_actuales: int) -> None:
    """Notifica al cliente que subió de nivel de fidelidad."""
    mensajes = {
        "regular": (
            "⭐ *¡Felicidades, ya eres cliente REGULAR de RODAVI BAR!*\n\n"
            "Beneficios:\n"
            "• +5 puntos bonus en cada pedido\n"
            "• Acceso a ofertas exclusivas de temporada\n\n"
            "¡Gracias por seguir eligiéndonos! 🍺"
        ),
        "frecuente": (
            "🌟 *¡Eres cliente FRECUENTE de RODAVI BAR!*\n\n"
            "Beneficios:\n"
            "• +10 puntos bonus en cada pedido\n"
            "• Prioridad en notificaciones de nuevos productos\n"
            "• 5% de descuento en tu próximo pedido (aplica al confirmar)\n\n"
            "¡Tu lealtad nos motiva a mejorar cada día! 🙌"
        ),
        "vip": (
            "👑 *¡ERES CLIENTE VIP DE RODAVI BAR!*\n\n"
            "Beneficios exclusivos:\n"
            "• +15 puntos bonus en cada pedido\n"
            "• 10% de descuento permanente\n"
            "• Producto sorpresa gratis una vez al mes\n"
            "• Atención prioritaria\n\n"
            "¡Eres parte de la familia RODAVI! 🏆🍺"
        ),
    }
    msg = mensajes.get(nivel_nuevo)
    if not msg:
        return
    try:
        await context.bot.send_message(
            chat_id=int(telegram_id),
            text=msg,
            parse_mode="Markdown"
        )
        # Notificar al admin también
        await context.bot.send_message(
            chat_id=ADMIN_CHAT_ID,
            text=(f"🎉 Cliente ID {telegram_id} subió a nivel *{nivel_nuevo.upper()}*\n"
                  f"Anterior: {nivel_anterior} | Puntos actuales: {puntos_actuales}"),
            parse_mode="Markdown"
        )
    except Exception as e:
        logger.error(f"[MARKETING] Error notificando subida de nivel: {e}")


async def _verificar_recompensa_pedido(context, telegram_id: str,
                                        total_pedidos: int) -> None:
    """Envía recompensas por hitos de pedidos (10°, 20°, 30°, 50°)."""
    hitos = {
        10:  "🎁 ¡Tu pedido número 10 con nosotros! Escríbenos 'REGALO10' en tu próximo pedido y te damos un granizado mediano gratis. 🎉",
        20:  "🎁 ¡20 pedidos en RODAVI BAR! Escríbenos 'REGALO20' y te damos una Michelada Tradicional Pequeña gratis en tu próxima visita. 🍺",
        30:  "👑 ¡30 pedidos! Eres historia viva de RODAVI BAR. Tu próximo pedido tiene 15% de descuento. Escríbenos 'VIP30' para aplicarlo.",
        50:  "🏆 ¡50 PEDIDOS! Eres una leyenda de RODAVI BAR. Tienes un pedido GRATIS hasta $10. Contáctanos para coordinarlo.",
    }
    msg = hitos.get(total_pedidos)
    if not msg:
        return
    try:
        await context.bot.send_message(
            chat_id=int(telegram_id),
            text=f"🎊 *HITO ESPECIAL — {total_pedidos} PEDIDOS*\n\n{msg}",
            parse_mode="Markdown"
        )
        await context.bot.send_message(
            chat_id=ADMIN_CHAT_ID,
            text=(f"🎯 Cliente ID {telegram_id} alcanzó {total_pedidos} pedidos.\n"
                  f"Se envió recompensa automática.")
        )
    except Exception as e:
        logger.error(f"[MARKETING] Error enviando recompensa de hito: {e}")


# ═══════════════════════════════════════════════════════════════════
# SECCIÓN 4B — SORTEO MENSUAL
# ═══════════════════════════════════════════════════════════════════
#
# MECÁNICA (acordada con José el 2026-07-07):
#   - Cada pedido COMPLETADO (despachado/entregado) suma tickets al
#     cliente para el mes en curso. Los tickets por pedido dependen del
#     nivel de fidelidad del cliente en ese momento (RAFFLE_TICKETS_POR_NIVEL).
#   - Más pedidos en el mes = más tickets acumulados.
#   - Nivel más alto = más tickets por cada pedido individual.
#   - Al final del mes (o cuando el admin lo dispare manualmente desde el
#     panel) se hace un sorteo ponderado: cada ticket es una "papeleta",
#     así que un cliente con más tickets tiene más probabilidad de ganar,
#     pero cualquier participante puede salir sorteado.
#   - Premio: un pedido gratis hasta $RAFFLE_VALOR_PREMIO. Se genera un
#     código de canje que el admin valida manualmente al confirmar el
#     pedido del ganador (mismo patrón que la confirmación de pagos).
# ═══════════════════════════════════════════════════════════════════

def _mes_actual() -> str:
    """Retorna el mes actual en formato 'YYYY-MM'."""
    return datetime.now().strftime("%Y-%m")


def agregar_tickets_sorteo(telegram_id: str, nivel: str) -> int:
    """
    Suma tickets del sorteo mensual al cliente por un pedido completado.
    Llamada desde registrar_pedido_completado() en cada pedido despachado.
    Retorna el total de tickets acumulados por el cliente en el mes actual.
    """
    tickets_nuevos = RAFFLE_TICKETS_POR_NIVEL.get(nivel, 1)
    mes = _mes_actual()
    ahora = datetime.now().isoformat()

    conn = _conn()
    try:
        conn.execute(
            """INSERT INTO sorteo_entradas (telegram_id, mes, tickets, fecha_actualizacion)
               VALUES (?, ?, ?, ?)
               ON CONFLICT(telegram_id, mes)
               DO UPDATE SET tickets = tickets + excluded.tickets,
                             fecha_actualizacion = excluded.fecha_actualizacion""",
            (str(telegram_id), mes, tickets_nuevos, ahora)
        )
        conn.commit()
        c = conn.cursor()
        c.execute(
            "SELECT tickets FROM sorteo_entradas WHERE telegram_id=? AND mes=?",
            (str(telegram_id), mes)
        )
        row = c.fetchone()
        total = row["tickets"] if row else tickets_nuevos
        logger.debug(f"[SORTEO] +{tickets_nuevos} tickets para {telegram_id} "
                     f"(nivel={nivel}) — total mes {mes}: {total}")
        return total
    except Exception as e:
        logger.error(f"[SORTEO] Error sumando tickets: {e}")
        return 0
    finally:
        conn.close()


def get_ranking_sorteo_mes(mes: str = None, limite: int = 10) -> list:
    """Retorna el ranking de participantes del sorteo del mes indicado (o actual)."""
    mes = mes or _mes_actual()
    conn = _conn()
    c = conn.cursor()
    c.execute("""
        SELECT se.telegram_id, se.tickets, u.nombre
        FROM sorteo_entradas se
        LEFT JOIN usuarios u ON se.telegram_id = u.telegram_id
        WHERE se.mes = ?
        ORDER BY se.tickets DESC
        LIMIT ?
    """, (mes, limite))
    rows = [dict(r) for r in c.fetchall()]
    conn.close()
    return rows


def get_resumen_sorteo_mes(mes: str = None) -> dict:
    """Retorna participantes totales y tickets totales del mes (para el panel admin)."""
    mes = mes or _mes_actual()
    conn = _conn()
    c = conn.cursor()
    c.execute(
        "SELECT COUNT(*) AS participantes, COALESCE(SUM(tickets),0) AS tickets_totales "
        "FROM sorteo_entradas WHERE mes=?",
        (mes,)
    )
    row = dict(c.fetchone())
    conn.close()
    row["mes"] = mes
    return row


def _generar_codigo_canje(mes: str) -> str:
    sufijo = "".join(random.choices("ABCDEFGHJKLMNPQRSTUVWXYZ23456789", k=5))
    return f"RODAVI-{mes.replace('-', '')}-{sufijo}"


async def realizar_sorteo_mensual(context: ContextTypes.DEFAULT_TYPE,
                                   ejecutado_por: str,
                                   mes: str = None) -> dict:
    """
    Ejecuta el sorteo ponderado por tickets del mes indicado (o el actual).

    Ponderado: cada ticket es una papeleta — un cliente con más tickets
    tiene más probabilidad, pero el sorteo sigue siendo aleatorio para todos.

    Notifica al ganador y al admin, guarda el resultado en sorteo_historial
    (nunca se borra), y retorna un dict con el resultado.
    """
    mes = mes or _mes_actual()
    conn = _conn()
    c = conn.cursor()
    c.execute("SELECT telegram_id, tickets FROM sorteo_entradas WHERE mes=? AND tickets>0", (mes,))
    entradas = [dict(r) for r in c.fetchall()]
    conn.close()

    if not entradas:
        return {"ok": False, "motivo": "Sin participantes este mes."}

    ids     = [e["telegram_id"] for e in entradas]
    pesos   = [e["tickets"] for e in entradas]
    ganador = random.choices(ids, weights=pesos, k=1)[0]
    tickets_ganador = next(e["tickets"] for e in entradas if e["telegram_id"] == ganador)
    total_tickets   = sum(pesos)
    codigo = _generar_codigo_canje(mes)

    conn = _conn()
    conn.execute(
        """INSERT INTO sorteo_historial
           (mes, telegram_id_ganador, tickets_totales_mes, participantes,
            valor_premio, codigo_canje, estado, ejecutado_por)
           VALUES (?,?,?,?,?,?, 'pendiente', ?)""",
        (mes, ganador, total_tickets, len(entradas),
         RAFFLE_VALOR_PREMIO, codigo, str(ejecutado_por))
    )
    conn.commit()
    conn.close()

    # ── Notificar al ganador ────────────────────────────────────────
    try:
        await context.bot.send_message(
            chat_id=int(ganador),
            text=(
                f"🎉🎊 *¡FELICIDADES, GANASTE EL SORTEO DE RODAVI BAR!* 🎊🎉\n\n"
                f"Tuviste {tickets_ganador} papeletas de {total_tickets} en juego este mes.\n\n"
                f"🎁 Tu premio: *un pedido GRATIS hasta ${RAFFLE_VALOR_PREMIO:.2f}*\n"
                f"🔖 Código de canje: `{codigo}`\n\n"
                f"Para reclamarlo, escríbeme cuando quieras hacer tu pedido y "
                f"menciona este código. ¡Felicidades y gracias por tu preferencia! 🍺"
            ),
            parse_mode="Markdown"
        )
    except Exception as e:
        logger.error(f"[SORTEO] No se pudo notificar al ganador {ganador}: {e}")

    # ── Notificar al admin ──────────────────────────────────────────
    try:
        await context.bot.send_message(
            chat_id=ADMIN_CHAT_ID,
            text=(
                f"🎲 *SORTEO {mes} REALIZADO*\n"
                f"━━━━━━━━━━━━━━━━━━━━━\n"
                f"👤 Ganador ID: `{ganador}`\n"
                f"🎟️ Tickets del ganador: {tickets_ganador}/{total_tickets}\n"
                f"👥 Participantes: {len(entradas)}\n"
                f"🔖 Código: `{codigo}`\n\n"
                f"Cuando el ganador haga su pedido y mencione el código, "
                f"aplica el descuento manualmente y márcalo como canjeado "
                f"desde 📢 Marketing → 🎟️ Sorteo del mes → Historial."
            ),
            parse_mode="Markdown"
        )
    except Exception as e:
        logger.error(f"[SORTEO] Error notificando al admin: {e}")

    logger.info(f"[SORTEO] Mes {mes} — ganador={ganador} tickets={tickets_ganador}/{total_tickets}")
    return {
        "ok": True, "mes": mes, "ganador": ganador,
        "tickets_ganador": tickets_ganador, "total_tickets": total_tickets,
        "participantes": len(entradas), "codigo": codigo,
    }


def get_historial_sorteos(limite: int = 6) -> list:
    conn = _conn()
    c = conn.cursor()
    c.execute("""
        SELECT sh.*, u.nombre AS nombre_ganador
        FROM sorteo_historial sh
        LEFT JOIN usuarios u ON sh.telegram_id_ganador = u.telegram_id
        ORDER BY sh.fecha_sorteo DESC
        LIMIT ?
    """, (limite,))
    rows = [dict(r) for r in c.fetchall()]
    conn.close()
    return rows


def marcar_sorteo_canjeado(historial_id: int, por: str) -> bool:
    """Marca el premio de un sorteo como ya canjeado (usado desde el panel admin)."""
    conn = _conn()
    try:
        conn.execute(
            "UPDATE sorteo_historial SET estado='canjeado', fecha_canje=? WHERE id=?",
            (datetime.now().isoformat(), historial_id)
        )
        conn.commit()
        logger.info(f"[SORTEO] Historial #{historial_id} marcado como canjeado por {por}")
        return True
    except Exception as e:
        logger.error(f"[SORTEO] Error marcando canje: {e}")
        return False
    finally:
        conn.close()


def ya_hubo_sorteo_este_mes(mes: str = None) -> bool:
    mes = mes or _mes_actual()
    conn = _conn()
    c = conn.cursor()
    c.execute("SELECT COUNT(*) AS t FROM sorteo_historial WHERE mes=?", (mes,))
    existe = c.fetchone()["t"] > 0
    conn.close()
    return existe


# ═══════════════════════════════════════════════════════════════════
# SECCIÓN 5 — PROMOCIONES POR DÍA Y HORA
# ═══════════════════════════════════════════════════════════════════

def _get_promo_dia_actual(verificar_hora: bool = True) -> dict | None:
    """
    Retorna la promoción activa para el día actual, o None.

    Parámetro verificar_hora:
        True  (default) → aplica el filtro de rango horario (para cálculo de descuento)
        False           → ignora el filtro de hora (para mostrar el mensaje todo el día)

    Separar ambos usos evita que el mensaje de promo desaparezca fuera del horario
    de happy hour, mientras el descuento real sigue respetando la ventana horaria.
    """
    ahora     = datetime.now()
    dia_sem   = ahora.weekday()   # 0=lunes … 6=domingo
    hora_str  = ahora.strftime("%H:%M")
    hoy_fecha = ahora.date()

    conn = _conn()
    c = conn.cursor()
    c.execute("SELECT * FROM promociones WHERE activo=1")
    promos = [dict(r) for r in c.fetchall()]
    conn.close()

    # ── Pase 1: promos de FECHA ESPECIAL (San Valentín, Día Madre/Padre,
    # Fin de año). Tienen prioridad sobre las promos semanales normales si
    # coinciden — son eventos puntuales, más relevantes que el combo del día.
    for promo in promos:
        try:
            cond = json.loads(promo.get("condicion") or "{}")
        except Exception:
            continue
        clave_ventana = cond.get("ventana_especial")
        if not clave_ventana:
            continue
        ventana = _fecha_ventana_especial(clave_ventana)
        if not ventana or not (ventana[0] <= hoy_fecha <= ventana[1]):
            continue
        if verificar_hora and cond.get("hora_inicio") and cond.get("hora_fin"):
            if not (cond["hora_inicio"] <= hora_str <= cond["hora_fin"]):
                continue
        return promo

    # ── Pase 2: promos semanales normales (día de la semana / rango horario) ──
    for promo in promos:
        try:
            cond = json.loads(promo.get("condicion") or "{}")
        except Exception:
            cond = {}

        if "ventana_especial" in cond:
            continue   # ya evaluadas en el pase 1

        # Promo de día específico
        if "dia_semana" in cond:
            if cond["dia_semana"] != dia_sem:
                continue

        # Promo de varios días
        if "dias_semana" in cond:
            if dia_sem not in cond["dias_semana"]:
                continue

        # Happy hour: verificar rango horario SOLO cuando se necesita para el descuento.
        # Al mostrar el mensaje (verificar_hora=False) se omite este filtro para que
        # el cliente vea la promo todo el día y se motive a pedir durante el horario.
        if verificar_hora and cond.get("hora_inicio") and cond.get("hora_fin"):
            if not (cond["hora_inicio"] <= hora_str <= cond["hora_fin"]):
                continue

        return promo

    return None


def get_mensaje_promo_dia() -> str:
    """
    Retorna el mensaje de la promo del día para mostrar en saludo o menú.
    Retorna cadena vacía si no hay promo activa hoy.

    Usa verificar_hora=False para que el mensaje aparezca durante TODO el día
    (no solo durante la ventana de happy hour). El descuento real se aplica por
    separado en get_promo_y_descuento_para_carrito(), que sí verifica la hora.
    """
    promo = _get_promo_dia_actual(verificar_hora=False)
    if not promo:
        return ""
    try:
        ben = json.loads(promo.get("beneficio") or "{}")
        return ben.get("mensaje", "")
    except Exception:
        return ""


_DIAS_ES = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]


def _texto_ancla_dia_actual() -> str:
    """
    Genera la línea de anclaje con el día/fecha REAL del sistema, en
    mayúsculas para que resalte como hecho no negociable.

    FIX (2026-07-30) — causa raíz de que la IA aceptara que "hoy es
    miércoles" cuando el cliente lo afirmó en su propio mensaje, siendo en
    realidad jueves: el contexto de promo nunca le decía a la IA qué día
    es hoy — solo el nombre comercial de la promo activa (ej. "Combo del
    Jueves"), que la IA puede malinterpretar o de plano ignorar. Sin un
    hecho explícito con el que contrastar, la IA no tenía forma de saber
    que el cliente se equivocaba, y terminó inventando además un rango de
    días ("válida de jueves a viernes") que no existe en ninguna promo.

    Se expone como función aparte (no solo dentro de
    get_contexto_promo_para_ia) para poder reutilizarla en el futuro si
    algún otro contexto de la IA necesita el mismo anclaje de fecha.
    """
    ahora = datetime.now()
    return f"HOY ES {_DIAS_ES[ahora.weekday()].upper()} ({ahora.strftime('%d/%m/%Y')})."


def get_contexto_promo_para_ia() -> str:
    """
    Genera el bloque de contexto de promo para inyectar al prompt de la IA.

    SIEMPRE incluye primero el día/fecha real del sistema ("HOY ES...") —
    ver _texto_ancla_dia_actual() — independientemente de si hay o no una
    promo activa. Este hecho es el ancla que le permite a la IA detectar y
    corregir cualquier afirmación incorrecta del cliente sobre qué día es
    hoy, en vez de aceptarla sin poder contrastarla contra nada.

    Distingue tres situaciones para que la IA responda correctamente:
        Sin promo hoy                       → solo el ancla de fecha, para
                                               que la IA sepa que no debe
                                               inventar ninguna promo.
        PROMO ACTIVA HOY (disponible ahora) → promo dentro del horario, ofrecer al cliente.
        PROMO HOY (FUERA DE HORARIO)        → promo del día pero fuera de su ventana horaria.

    A diferencia de la versión anterior, esta función YA NO retorna cadena
    vacía cuando no hay promo — el ancla de fecha debe llegar a la IA en
    todos los casos.
    """
    ancla = _texto_ancla_dia_actual()
    msg = get_mensaje_promo_dia()   # solo verifica día, no hora
    if not msg:
        return f"{ancla} No hay ninguna promoción activa hoy."
    activa_ahora = _get_promo_dia_actual(verificar_hora=True) is not None
    if activa_ahora:
        return f"{ancla} PROMO ACTIVA HOY (disponible ahora): {msg}"
    else:
        return f"{ancla} PROMO HOY (FUERA DE HORARIO — todavía no disponible): {msg}"


def get_promo_y_descuento_para_carrito(carrito: list) -> tuple:
    """
    Verifica si la promo activa del día aplica al carrito actual.

    Retorna:
        (mensaje_para_cliente, monto_descuento, nombre_promo)
        o ("", 0.0, "") si no hay promo activa o no aplica al carrito.

    La lógica evalúa AUTOMÁTICAMENTE si las condiciones se cumplen:
        combo_precio   → cart contiene al menos 1 ítem de cada categoría requerida
                         (con filtro opcional por producto — ver "productos_requeridos")
        combo_cantidad → cart contiene >= cantidad_min de la categoría indicada
        nxm            → cart contiene >= (paga + gratis) de la categoría indicada
        happy_hour     → total del carrito >= total_minimo del día y hora correcta

    El descuento retornado es el valor en dólares a descontar del total.
    El caller debe mostrar los ítems a precio normal y agregar una línea de descuento.
    """
    promo = _get_promo_dia_actual()
    if not promo or not carrito:
        return "", 0.0, ""

    try:
        cond = json.loads(promo.get("condicion") or "{}")
        ben  = json.loads(promo.get("beneficio")  or "{}")
    except Exception:
        return "", 0.0, ""

    tipo = promo.get("tipo", "")

    # Agrupar carrito por categoría (suma de cantidades)
    cats: dict = {}
    for item in carrito:
        cat = item.get("categoria", "")
        cats[cat] = cats.get(cat, 0) + item.get("cantidad", 1)

    descuento = 0.0

    if tipo == "combo_precio":
        # Requiere al menos 1 ítem de cada categoría listada.
        # Filtro opcional por PRODUCTO específico dentro de la categoría
        # (clave "productos_requeridos": {categoria: [substrings]}) — mismo
        # patrón que productos_principal/productos_secundaria de combo_mixto.
        # Necesario para combos que prometen un producto puntual (ej: Martes
        # exige Empanada de Verde de POLLO, no cualquier empanada) en vez de
        # aceptar toda la categoría. Sin esta clave, comportamiento idéntico
        # al anterior (toda la categoría califica) — retrocompatible con
        # Lunes y Jueves, que no la usan.
        #
        # FIX (2026-07-16) — MÚLTIPLES COMBOS EN EL MISMO PEDIDO:
        # BUG REAL: cliente pidió "2 promos" (2x Tostada Mixta + 2x Jugo
        # Natural). El cálculo anterior solo consideraba UN combo sin
        # importar cuántas veces se repitiera la condición en el carrito
        # — descontaba $0.25 en vez de $0.50 (2 combos). Ahora se calcula
        # n_combos = la cantidad de veces que el carrito puede formar el
        # combo completo (mínimo entre las cantidades totales disponibles
        # de cada categoría requerida) y el descuento se multiplica por
        # ese número. Aplica también a combo_cantidad, nxm y combo_mixto
        # más abajo — el mismo problema existía en los cuatro tipos.
        cats_req      = cond.get("categorias_requeridas", [])
        productos_req = cond.get("productos_requeridos", {})

        def _items_cat_filtrados(cat_req):
            items = [i for i in carrito if i.get("categoria") == cat_req]
            filtro = productos_req.get(cat_req)
            if filtro:
                items = [
                    i for i in items
                    if any(f in _normalizar_simple(i.get("nombre", "")) for f in filtro)
                ]
            return items

        items_por_cat = {c: _items_cat_filtrados(c) for c in cats_req}
        if cats_req and all(items_por_cat[c] for c in cats_req):
            n_combos = min(
                sum(i.get("cantidad", 1) for i in items_por_cat[c])
                for c in cats_req
            )
            if n_combos > 0:
                # Precio normal de UN combo = precio más bajo de cada
                # categoría requerida (respetando el filtro de producto)
                precio_normal_1 = 0.0
                for cat_req in cats_req:
                    precios = [i["precio"] for i in items_por_cat[cat_req]]
                    if precios:
                        precio_normal_1 += min(precios)
                precio_combo_1 = float(ben.get("precio_combo", precio_normal_1))
                descuento = round((precio_normal_1 - precio_combo_1) * n_combos, 2)

    elif tipo == "combo_cantidad":
        # Requiere >= cantidad_min ítems de la categoría indicada.
        # Filtro opcional por PRODUCTO específico (clave "productos", lista de
        # substrings normalizados) — mismo patrón que productos_principal/
        # productos_secundaria de combo_mixto. Necesario para promos que solo
        # aplican a una variante concreta (ej: Miércoles — 3 Granizados
        # PEQUEÑOS, no cualquier tamaño). Sin esta clave se comporta igual
        # que antes (toda la categoría califica).
        #
        # FIX (2026-07-16): n_combos = división entera de la cantidad en
        # carrito entre cantidad_min — si pide 6 granizados con
        # cantidad_min=3, aplica el descuento DOS veces (2 combos de 3),
        # no solo una.
        cat_obj     = cond.get("categoria", "")
        cant_min    = int(cond.get("cantidad_min", 3))
        prod_filtro = cond.get("productos")

        items_cat = [i for i in carrito if i.get("categoria") == cat_obj]
        if prod_filtro:
            items_cat = [
                i for i in items_cat
                if any(f in _normalizar_simple(i.get("nombre", "")) for f in prod_filtro)
            ]
        cant_en_carrito = sum(i.get("cantidad", 1) for i in items_cat)
        n_combos = cant_en_carrito // cant_min if cant_min > 0 else 0

        if n_combos > 0:
            precios          = [i["precio"] for i in items_cat]
            precio_unit      = min(precios) if precios else 0.0
            precio_normal_1  = precio_unit * cant_min
            precio_combo_1   = float(ben.get("precio_combo", precio_normal_1))
            descuento = round((precio_normal_1 - precio_combo_1) * n_combos, 2)

    elif tipo == "nxm":
        # Paga N y recibe N+gratis; requiere (paga+gratis) ítems en carrito.
        # FIX (2026-07-16): n_combos = división entera de la cantidad total
        # entre (paga+gratis) — si pide 6 micheladas con paga=3/gratis=1
        # (grupo de 4), aplica el descuento por 1 grupo completo de 4
        # (n_combos=1, sobran 2 sin agrupar); con 8 aplicaría 2 grupos.
        cat_obj     = cond.get("categoria", "")
        cant_paga   = int(cond.get("cantidad_paga",   3))
        cant_gratis = int(cond.get("cantidad_gratis", 1))
        grupo       = cant_paga + cant_gratis
        n_combos    = cats.get(cat_obj, 0) // grupo if grupo > 0 else 0
        if n_combos > 0:
            precios     = [i["precio"] for i in carrito if i.get("categoria") == cat_obj]
            precio_unit = min(precios) if precios else 0.0
            descuento = round(precio_unit * cant_gratis * n_combos, 2)

    elif tipo == "happy_hour":
        # Total del carrito debe superar el mínimo
        total_carrito = sum(i["precio"] * i.get("cantidad", 1) for i in carrito)
        total_min = float(cond.get("total_minimo", 8.0))
        if total_carrito >= total_min:
            descuento = round(float(ben.get("precio_gratis", 0.75)), 2)

    elif tipo == "combo_mixto":
        # Combo de 2 categorías distintas con cantidades específicas de cada una
        # a un precio fijo total. Ej: 1 michelada + 3 empanadas por $4.75, o
        # 2 granizados + 1 galleta por $3.00 (Combo Rodavi / Happy Hour domingo).
        #
        # Filtro opcional por PRODUCTO específico (productos_principal /
        # productos_secundaria): lista de substrings normalizados que
        # restringen la categoría a solo ciertos productos. Necesario para
        # promos de fecha especial que no aplican a toda la categoría, ej:
        # Combo Enamorados (solo Margarita/Mojito/Daiquiri, no cualquier
        # cóctel) o Combo Papá Campeón (solo Tradicional Grande, no
        # cualquier michelada). Si no se especifica, se comporta igual que
        # antes (toda la categoría califica).
        cat_p  = cond.get("categoria_principal", "")
        cant_p = int(cond.get("cantidad_principal", 1))
        cat_s  = cond.get("categoria_secundaria", "")
        cant_s = int(cond.get("cantidad_secundaria", 1))
        prod_p_filtro = cond.get("productos_principal")
        prod_s_filtro = cond.get("productos_secundaria")

        def _items_filtrados(categoria, filtro):
            items = [i for i in carrito if i.get("categoria") == categoria]
            if filtro:
                items = [
                    i for i in items
                    if any(f in _normalizar_simple(i.get("nombre", "")) for f in filtro)
                ]
            return items

        items_p = _items_filtrados(cat_p, prod_p_filtro)
        items_s = _items_filtrados(cat_s, prod_s_filtro)
        cant_p_carrito = sum(i.get("cantidad", 1) for i in items_p)
        cant_s_carrito = sum(i.get("cantidad", 1) for i in items_s)

        # FIX (2026-07-16): n_combos = mínimo de combos completos que se
        # pueden formar con lo que hay de cada lado (principal/secundaria)
        # — antes solo se verificaba "hay suficiente para 1 combo" y el
        # descuento nunca se multiplicaba si el cliente pedía para 2+.
        n_combos_p = cant_p_carrito // cant_p if cant_p > 0 else 0
        n_combos_s = cant_s_carrito // cant_s if cant_s > 0 else 0
        n_combos   = min(n_combos_p, n_combos_s)

        if n_combos > 0:
            precio_normal_1 = ((min(i["precio"] for i in items_p) * cant_p) +
                                (min(i["precio"] for i in items_s) * cant_s))
            precio_combo_1  = float(ben.get("precio_combo", precio_normal_1))
            descuento = round((precio_normal_1 - precio_combo_1) * n_combos, 2)

    elif tipo == "descuento_porcentaje":
        # % de descuento sobre productos específicos (ej: Brindis RODAVI —
        # 20% OFF en Micheladas Especiales + Piña Colada + Laguna Azul).
        # No requiere cantidad mínima: aplica sobre cada unidad de los
        # productos listados que estén en el carrito.
        productos_obj = cond.get("productos", [])
        porcentaje    = float(ben.get("porcentaje", 0))
        if productos_obj and porcentaje > 0:
            subtotal_afectado = sum(
                i["precio"] * i.get("cantidad", 1)
                for i in carrito
                if any(p in _normalizar_simple(i.get("nombre", "")) for p in productos_obj)
            )
            descuento = round(subtotal_afectado * porcentaje / 100, 2)

    if descuento <= 0:
        return "", 0.0, ""

    msg = ben.get("mensaje", f"Promo: {promo.get('nombre', '')}")
    return msg, descuento, promo.get("nombre", "")

def formatear_total_con_promo(carrito: list, total_bruto: float) -> tuple[str, float]:
    """
    Calcula el descuento de promo aplicable al carrito y devuelve:
        (bloque_texto_para_mostrar, total_real_a_cobrar)

    FIX (2026-07-16) — descuento ausente en el mensaje de pago en efectivo:
    El flujo de pago en TRANSFERENCIA/QR (handler_media.py → _caption_con_
    promo) ya calculaba el descuento correctamente para el comprobante que
    ve el admin. El flujo de pago en EFECTIVO (handler_texto.py y
    handler_botones.py) NUNCA lo hacía — le mostraba al admin el total
    BRUTO sin descuento y registraba ese mismo total bruto como el monto
    a cobrar (registrar_pago), aunque el cliente ya había visto el total
    CON descuento en el resumen del chat. Resultado: el admin no sabía
    cuánto cobrar realmente.

    Esta función centraliza el cálculo para que CUALQUIER punto que deba
    mostrar el total al cliente o al admin (resumen del pedido, mensaje de
    efectivo, comprobante de transferencia, orden de despacho, etc.) use
    la MISMA fuente de verdad — nunca "Total: $X.XX" a secas cuando hay
    una promo activa aplicable al carrito.

    Retorna:
        Sin descuento → ("💰 Total: $X.XX", total_bruto)
        Con descuento → (bloque de 3 líneas Total/Descuento/Total con
                          descuento, total_real)
    """
    try:
        _, descuento, _ = get_promo_y_descuento_para_carrito(carrito)
    except Exception as e:
        logger.warning(f"[MARKETING] Error calculando descuento para total: {e}")
        descuento = 0.0

    if descuento <= 0:
        return f"💰 Total: ${total_bruto:.2f}", total_bruto

    total_real = max(round(total_bruto - descuento, 2), 0.0)
    bloque = (
        f"💰 Total del Pedido: ${total_bruto:.2f}\n"
        f"💸 Descuento Promo del día: -${descuento:.2f}\n"
        f"✅ Total a cobrar: ${total_real:.2f}"
    )
    return bloque, total_real


def get_promo_combo_cantidad_info() -> dict | None:
    """
    Retorna la promo de tipo 'combo_cantidad' activa para el día actual,
    o None. Simétrica a get_promo_nxm_info() — mismo patrón.

    Usada por handler_texto.py (_detectar_sabores_mal_distribuidos) para
    verificar que el carrito no tenga la cantidad de un combo repartida
    incorrectamente entre sabores antes de mostrar el RESUMEN FINAL.

    Verifica hora (verificar_hora=True) para respetar ventanas horarias.
    """
    promo = _get_promo_dia_actual(verificar_hora=True)
    if promo and promo.get("tipo") == "combo_cantidad":
        return promo
    return None


def get_promo_nxm_info() -> dict | None:
    """
    Retorna la promo de tipo 'nxm' activa para el día actual, o None.

    Usada por handler_texto._auto_agregar_items_nxm() para detectar si
    el carrito cumple la condición NxM y auto-agregar el ítem gratis
    antes de generar el resumen final.

    Verifica hora (verificar_hora=True) para respetar ventanas horarias.
    """
    promo = _get_promo_dia_actual(verificar_hora=True)
    if promo and promo.get("tipo") == "nxm":
        return promo
    return None

def get_todas_las_promos() -> list:
    """Retorna todas las promociones (activas e inactivas) para el admin."""
    conn = _conn()
    c = conn.cursor()
    c.execute("SELECT * FROM promociones ORDER BY activo DESC, id ASC")
    rows = [dict(r) for r in c.fetchall()]
    conn.close()
    return rows


def toggle_promo(promo_id: int, activo: bool, por: str) -> bool:
    """Activa o desactiva una promoción desde el panel admin."""
    conn = _conn()
    try:
        conn.execute("UPDATE promociones SET activo=? WHERE id=?",
                     (1 if activo else 0, promo_id))
        conn.commit()
        logger.info(f"[MARKETING] Promo {promo_id} → {'activa' if activo else 'inactiva'} por {por}")
        return True
    except Exception as e:
        logger.error(f"[MARKETING] Error toggling promo {promo_id}: {e}")
        return False
    finally:
        conn.close()


# ═══════════════════════════════════════════════════════════════════
# SECCIÓN 6 — BROADCAST SYSTEM
# ═══════════════════════════════════════════════════════════════════

def _get_destinatarios(segmento: str) -> list[str]:
    """
    Retorna lista de telegram_ids según el segmento seleccionado.

    Segmentos disponibles:
        todos       → todos los clientes activos con al menos 1 pedido
        frecuentes  → 5+ pedidos completados
        nuevos      → 1 pedido, registrado en los últimos 30 días
        inactivos   → último pedido hace más de 30 días
        vip         → nivel VIP (30+ pedidos)
    """
    conn = _conn()
    c = conn.cursor()

    hace_30_dias = (datetime.now() - timedelta(days=30)).isoformat()

    if segmento == "todos":
        c.execute("""
            SELECT DISTINCT telegram_cliente FROM pedidos
            WHERE estado IN ('entregado','despachado')
        """)
    elif segmento == "frecuentes":
        c.execute("""
            SELECT telegram_id FROM puntos_fidelidad
            WHERE total_pedidos >= 5
        """)
    elif segmento == "nuevos":
        c.execute("""
            SELECT telegram_id FROM puntos_fidelidad
            WHERE total_pedidos = 1
              AND fecha_ultimo_pedido >= ?
        """, (hace_30_dias,))
    elif segmento == "inactivos":
        c.execute("""
            SELECT telegram_id FROM puntos_fidelidad
            WHERE fecha_ultimo_pedido IS NOT NULL
              AND fecha_ultimo_pedido < ?
        """, (hace_30_dias,))
    elif segmento == "vip":
        c.execute("""
            SELECT telegram_id FROM puntos_fidelidad
            WHERE nivel = 'vip'
        """)
    else:
        conn.close()
        return []

    rows = c.fetchall()
    conn.close()
    return [str(r[0]) for r in rows]


def _registrar_broadcast(mensaje: str, segmento: str, enviado_por: str) -> int:
    """Registra el broadcast en la BD y retorna su ID."""
    conn = _conn()
    c = conn.cursor()
    conn.execute(
        """INSERT INTO broadcasts (mensaje, segmento, enviado_por)
           VALUES (?, ?, ?)""",
        (mensaje, segmento, str(enviado_por))
    )
    conn.commit()
    bid = c.lastrowid
    conn.close()
    return bid


def _actualizar_broadcast_stats(bid: int, enviados: int, fallidos: int,
                                  total: int, estado: str) -> None:
    conn = _conn()
    conn.execute(
        """UPDATE broadcasts SET enviados=?, fallidos=?, total_destinatarios=?,
           estado=?, fecha_envio=? WHERE id=?""",
        (enviados, fallidos, total, estado,
         datetime.now().isoformat(), bid)
    )
    conn.commit()
    conn.close()


async def ejecutar_broadcast(context: ContextTypes.DEFAULT_TYPE,
                              mensaje: str, segmento: str,
                              enviado_por: str) -> dict:
    """
    Envía un mensaje masivo a todos los clientes del segmento indicado.
    Respeta los límites de Telegram con un delay entre mensajes.
    Retorna dict con estadísticas del envío.
    """
    destinatarios = _get_destinatarios(segmento)
    total         = len(destinatarios)

    if not destinatarios:
        return {"total": 0, "enviados": 0, "fallidos": 0,
                "error": "No hay destinatarios en este segmento."}

    bid      = _registrar_broadcast(mensaje, segmento, enviado_por)
    enviados = 0
    fallidos = 0

    logger.info(f"[MARKETING] Broadcast #{bid} iniciado: {total} destinatarios, segmento={segmento}")

    for tid in destinatarios:
        try:
            await context.bot.send_message(
                chat_id=int(tid),
                text=mensaje,
                parse_mode="Markdown"
            )
            enviados += 1
        except Exception as e:
            fallidos += 1
            logger.warning(f"[MARKETING] Broadcast fallido para {tid}: {e}")
        # Rate limiting para no superar límites de Telegram
        await asyncio.sleep(BROADCAST_DELAY)

    estado = "completado" if fallidos == 0 else "completado_con_errores"
    _actualizar_broadcast_stats(bid, enviados, fallidos, total, estado)

    logger.info(f"[MARKETING] Broadcast #{bid} completado: {enviados}/{total} enviados, {fallidos} fallidos.")

    return {"total": total, "enviados": enviados, "fallidos": fallidos, "id": bid}


def get_historial_broadcasts(limite: int = 10) -> list:
    """Retorna el historial de broadcasts para el panel admin."""
    conn = _conn()
    c = conn.cursor()
    c.execute("""
        SELECT id, segmento, estado, enviados, fallidos, total_destinatarios,
               fecha_creacion, fecha_envio
        FROM broadcasts
        ORDER BY fecha_creacion DESC
        LIMIT ?
    """, (limite,))
    rows = [dict(r) for r in c.fetchall()]
    conn.close()
    return rows


# ═══════════════════════════════════════════════════════════════════
# SECCIÓN 7 — ESTADÍSTICAS DE MARKETING
# ═══════════════════════════════════════════════════════════════════

def get_estadisticas_marketing() -> dict:
    """
    Retorna un dict con KPIs de marketing para el panel admin.
    """
    conn = _conn()
    c = conn.cursor()

    # Distribución de niveles
    c.execute("""
        SELECT nivel, COUNT(*) as cnt
        FROM puntos_fidelidad
        GROUP BY nivel
    """)
    niveles = {r["nivel"]: r["cnt"] for r in c.fetchall()}

    # Total de puntos en circulación
    c.execute("""
        SELECT
            COALESCE(SUM(puntos_acumulados), 0) AS total_acumulados,
            COALESCE(SUM(puntos_canjeados),  0) AS total_canjeados,
            COALESCE(SUM(total_pedidos),     0) AS pedidos_totales,
            COALESCE(SUM(total_gastado),     0) AS ventas_totales,
            COUNT(*) AS clientes_con_puntos
        FROM puntos_fidelidad
    """)
    pts = dict(c.fetchone())

    # Recuperaciones enviadas (últimos 30 días)
    hace_30 = (datetime.now() - timedelta(days=30)).isoformat()
    c.execute("""
        SELECT COUNT(*) AS cnt FROM incentivos_otorgados
        WHERE tipo='recuperacion' AND fecha >= ?
    """, (hace_30,))
    recuperaciones = c.fetchone()["cnt"]

    # Broadcasts enviados (últimos 30 días)
    c.execute("""
        SELECT COUNT(*) AS cnt, COALESCE(SUM(enviados), 0) AS mensajes
        FROM broadcasts
        WHERE fecha_creacion >= ?
    """, (hace_30,))
    bc = dict(c.fetchone())

    conn.close()

    return {
        "niveles":          niveles,
        "puntos":           pts,
        "recuperaciones":   recuperaciones,
        "broadcasts":       bc,
    }


# ═══════════════════════════════════════════════════════════════════
# SECCIÓN 8 — PANEL DE ADMIN (MARKETING)
# ═══════════════════════════════════════════════════════════════════

def _kbd(filas):
    return InlineKeyboardMarkup(filas)


def _btn(txt, cb):
    return InlineKeyboardButton(txt, callback_data=cb)


async def _resp(query, texto, teclado=None):
    kw = {"parse_mode": "Markdown"}
    if teclado:
        kw["reply_markup"] = teclado
    try:
        await query.edit_message_text(text=texto, **kw)
    except Exception:
        try:
            await query.message.reply_text(text=texto, **kw)
        except Exception as e:
            logger.error(f"[MARKETING] _resp error: {e}")


async def pant_marketing_admin(query, tid: str) -> None:
    """Panel principal de marketing — se llama desde module_admin.py."""
    stats = get_estadisticas_marketing()
    pts   = stats["puntos"]
    niv   = stats["niveles"]

    texto = (
        "*📢 MARKETING Y VENTAS*\n"
        "━━━━━━━━━━━━━━━━━━━━━\n"
        f"👥 Clientes con puntos: *{pts['clientes_con_puntos']}*\n"
        f"⭐ Regulares: {niv.get('regular', 0)}  "
        f"🌟 Frecuentes: {niv.get('frecuente', 0)}  "
        f"👑 VIP: {niv.get('vip', 0)}\n"
        f"🔁 Recuperaciones (30d): {stats['recuperaciones']}\n"
        f"📤 Broadcasts (30d): {stats['broadcasts'].get('cnt', 0)} "
        f"({stats['broadcasts'].get('mensajes', 0)} mensajes)\n\n"
        "¿Qué deseas gestionar?"
    )
    await _resp(query, texto, _kbd([
        [_btn("🎉 Promociones",         f"{MKT_PFX}promos|")],
        [_btn("🎟️ Sorteo del mes",      f"{MKT_PFX}sorteo|")],
        [_btn("📤 Enviar Broadcast",    f"{MKT_PFX}bc_seg|")],
        [_btn("📊 Historial Broadcasts",f"{MKT_PFX}bc_hist|")],
        [_btn("🏆 Top Clientes",        f"{MKT_PFX}top_cli|")],
        [_btn("📈 Estadísticas",        f"{MKT_PFX}stats|")],
        [_btn("<< Volver",              "adm_nav|main")],
    ]))


async def handle_marketing_callback(update: Update,
                                     context: ContextTypes.DEFAULT_TYPE,
                                     tid: str) -> None:
    """
    Router de todos los callbacks que empiezan con 'mkt_'.
    Registrar en module_admin.py → handle_admin_callback():
        if data.startswith("mkt_"):
            await handle_marketing_callback(update, context, tid)
            return
    """
    query  = update.callback_query
    data   = query.data[len(MKT_PFX):]
    partes = data.split("|")
    accion = partes[0]
    p1     = partes[1] if len(partes) > 1 else ""

    # ── Panel principal ───────────────────────────────────────────
    if accion == "main":
        await pant_marketing_admin(query, tid)

    # ── Promociones ───────────────────────────────────────────────
    elif accion == "promos":
        await _pant_promos(query, tid)

    elif accion == "promo_tog":
        promo_id = int(p1)
        conn = _conn()
        c = conn.cursor()
        c.execute("SELECT activo, nombre FROM promociones WHERE id=?", (promo_id,))
        row = c.fetchone()
        conn.close()
        if row:
            nuevo = not bool(row["activo"])
            toggle_promo(promo_id, nuevo, tid)
            await query.answer(
                f"{row['nombre']} → {'ACTIVADA' if nuevo else 'INACTIVADA'}",
                show_alert=True
            )
        await _pant_promos(query, tid)

    # ── Sorteo mensual ────────────────────────────────────────────
    elif accion == "sorteo":
        await _pant_sorteo(query, tid)

    elif accion == "sorteo_hist":
        await _pant_historial_sorteo(query, tid)

    elif accion == "sorteo_confirmar":
        await _resp(query,
            "⚠️ *¿Realizar el sorteo del mes ahora?*\n\n"
            "Se elegirá un ganador entre todos los participantes registrados "
            "este mes (ponderado por tickets). Esta acción no se puede deshacer.\n\n"
            "¿Confirmas?",
            _kbd([
                [_btn("✅ Sí, sortear ahora", f"{MKT_PFX}sorteo_ejecutar|")],
                [_btn("<< Cancelar", f"{MKT_PFX}sorteo|")],
            ])
        )

    elif accion == "sorteo_ejecutar":
        resultado = await realizar_sorteo_mensual(context, tid)
        if resultado.get("ok"):
            await _resp(query,
                f"✅ *Sorteo realizado*\n\n"
                f"Ganador ID: `{resultado['ganador']}`\n"
                f"Tickets: {resultado['tickets_ganador']}/{resultado['total_tickets']}\n"
                f"Participantes: {resultado['participantes']}\n"
                f"Código: `{resultado['codigo']}`\n\n"
                f"Ya se notificó al ganador por Telegram.",
                _kbd([[_btn("<< Volver", f"{MKT_PFX}main|")]])
            )
        else:
            await _resp(query,
                f"❌ No se pudo realizar el sorteo: {resultado.get('motivo', 'error desconocido')}",
                _kbd([[_btn("<< Volver", f"{MKT_PFX}sorteo|")]])
            )

    elif accion == "sorteo_canjear":
        marcar_sorteo_canjeado(int(p1), tid)
        await query.answer("Marcado como canjeado ✅", show_alert=True)
        await _pant_historial_sorteo(query, tid)

    # ── Broadcast: elegir segmento ────────────────────────────────
    elif accion == "bc_seg":
        await _pant_bc_segmento(query, tid, context)

    elif accion == "bc_confirmar":
        segmento    = p1
        destinatarios = _get_destinatarios(segmento)
        total         = len(destinatarios)
        nombres_seg = {
            "todos": "Todos los clientes",
            "frecuentes": "Clientes frecuentes (5+ pedidos)",
            "nuevos": "Clientes nuevos (últimos 30 días)",
            "inactivos": "Clientes inactivos (sin pedido en 30 días)",
            "vip": "Clientes VIP (30+ pedidos)",
        }
        context.user_data["_mkt_bc_segmento"] = segmento
        await _resp(query,
            f"*BROADCAST — {nombres_seg.get(segmento, segmento)}*\n\n"
            f"Destinatarios: *{total} clientes*\n\n"
            f"Escribe el mensaje a enviar.\n"
            f"Puedes usar *negrita*, _cursiva_ y saltos de línea.\n\n"
            f"_Escribe /cancelar para salir._"
        )
        context.user_data["admin_estado"] = "mkt_bc_esperando_mensaje"

    elif accion == "bc_hist":
        await _pant_bc_historial(query, tid)

    # ── Top clientes ──────────────────────────────────────────────
    elif accion == "top_cli":
        await _pant_top_clientes(query, tid)

    # ── Estadísticas ──────────────────────────────────────────────
    elif accion == "stats":
        await _pant_stats_marketing(query, tid)

    else:
        await query.answer("Opción no reconocida.", show_alert=True)


async def _pant_promos(query, tid: str) -> None:
    promos = get_todas_las_promos()
    if not promos:
        await _resp(query, "No hay promociones configuradas.",
                    _kbd([[_btn("<< Volver", f"{MKT_PFX}main|")]]))
        return
    filas = []
    for p in promos:
        ic  = "🟢" if p["activo"] else "🔴"
        etq = (p["nombre"][:28] + "…") if len(p["nombre"]) > 28 else p["nombre"]
        filas.append([_btn(f"{ic} {etq}", f"{MKT_PFX}promo_tog|{p['id']}")])
    filas.append([_btn("<< Volver", f"{MKT_PFX}main|")])
    promo_hoy = _get_promo_dia_actual()
    hoy_str   = f" | HOY ACTIVA: {promo_hoy['nombre']}" if promo_hoy else ""
    await _resp(query,
        f"*PROMOCIONES*{hoy_str}\n"
        f"🟢 activa  |  🔴 inactiva\nToca para activar/inactivar:",
        _kbd(filas)
    )


async def _pant_sorteo(query, tid: str) -> None:
    """Pantalla principal del sorteo mensual: ranking de tickets y acciones."""
    resumen  = get_resumen_sorteo_mes()
    ranking  = get_ranking_sorteo_mes(limite=10)
    ya_sorteado = ya_hubo_sorteo_este_mes()

    texto = (
        f"*🎟️ SORTEO DEL MES — {resumen['mes']}*\n"
        "━━━━━━━━━━━━━━━━━━━━━\n"
        f"👥 Participantes: *{resumen['participantes']}*\n"
        f"🎫 Tickets en juego: *{resumen['tickets_totales']}*\n"
        f"🎁 Premio: pedido gratis hasta ${RAFFLE_VALOR_PREMIO:.2f}\n\n"
    )
    if ya_sorteado:
        texto += "✅ _Ya se realizó el sorteo de este mes._\n\n"

    if ranking:
        texto += "*Top participantes:*\n"
        for i, r in enumerate(ranking, 1):
            nombre = (r.get("nombre") or r["telegram_id"])[:16]
            texto += f"{i}. {nombre} — {r['tickets']} 🎫\n"
    else:
        texto += "_Aún no hay participantes este mes._"

    filas = []
    if not ya_sorteado and ranking:
        filas.append([_btn("🎲 Realizar sorteo ahora", f"{MKT_PFX}sorteo_confirmar|")])
    filas.append([_btn("📜 Historial de sorteos", f"{MKT_PFX}sorteo_hist|")])
    filas.append([_btn("<< Volver", f"{MKT_PFX}main|")])
    await _resp(query, texto, _kbd(filas))


async def _pant_historial_sorteo(query, tid: str) -> None:
    """Historial de sorteos realizados, con opción de marcar premios canjeados."""
    historial = get_historial_sorteos(limite=6)
    if not historial:
        await _resp(query, "Aún no se ha realizado ningún sorteo.",
                    _kbd([[_btn("<< Volver", f"{MKT_PFX}sorteo|")]]))
        return

    texto = "*📜 HISTORIAL DE SORTEOS*\n━━━━━━━━━━━━━━━━━━━━━\n"
    filas = []
    for h in historial:
        nombre = h.get("nombre_ganador") or h.get("telegram_id_ganador") or "?"
        estado_ic = "✅ canjeado" if h["estado"] == "canjeado" else "⏳ pendiente"
        texto += (
            f"• *{h['mes']}* — {nombre} "
            f"({h['tickets_totales_mes']} tickets, {h['participantes']} participantes) "
            f"— {estado_ic}\n"
        )
        if h["estado"] != "canjeado":
            etiqueta = f"Marcar canjeado: {h['mes']} — {nombre}"[:40]
            filas.append([_btn(etiqueta, f"{MKT_PFX}sorteo_canjear|{h['id']}")])
    filas.append([_btn("<< Volver", f"{MKT_PFX}sorteo|")])
    await _resp(query, texto, _kbd(filas))


async def _pant_bc_segmento(query, tid: str, context) -> None:
    segmentos = [
        ("todos",       "👥 Todos los clientes"),
        ("frecuentes",  "⭐ Frecuentes (5+ pedidos)"),
        ("nuevos",      "🆕 Nuevos (últimos 30 días)"),
        ("inactivos",   "💤 Inactivos (sin pedido 30d)"),
        ("vip",         "👑 VIP (30+ pedidos)"),
    ]
    filas = [[_btn(nombre, f"{MKT_PFX}bc_confirmar|{seg}")]
             for seg, nombre in segmentos]
    filas.append([_btn("<< Volver", f"{MKT_PFX}main|")])
    await _resp(query,
        "*ENVIAR BROADCAST*\n\nElige el segmento de clientes:",
        _kbd(filas)
    )


async def _pant_bc_historial(query, tid: str) -> None:
    historial = get_historial_broadcasts(limite=8)
    if not historial:
        await _resp(query, "No hay broadcasts enviados aún.",
                    _kbd([[_btn("<< Volver", f"{MKT_PFX}main|")]]))
        return
    texto = "*HISTORIAL DE BROADCASTS*\n━━━━━━━━━━━━━━━━━━━━━\n"
    for b in historial:
        fecha = (b.get("fecha_envio") or b.get("fecha_creacion") or "")[:10]
        texto += (
            f"• {fecha} | {b['segmento']} | "
            f"{b['enviados']}/{b['total_destinatarios']} enviados "
            f"| {b['estado']}\n"
        )
    await _resp(query, texto, _kbd([[_btn("<< Volver", f"{MKT_PFX}main|")]]))


async def _pant_top_clientes(query, tid: str) -> None:
    conn = _conn()
    c = conn.cursor()
    c.execute("""
        SELECT pf.telegram_id, u.nombre, pf.total_pedidos,
               pf.total_gastado, pf.puntos_acumulados, pf.nivel
        FROM puntos_fidelidad pf
        LEFT JOIN usuarios u ON pf.telegram_id = u.telegram_id
        ORDER BY pf.total_gastado DESC
        LIMIT 10
    """)
    top = [dict(r) for r in c.fetchall()]
    conn.close()

    if not top:
        await _resp(query, "Aún no hay datos de fidelidad.",
                    _kbd([[_btn("<< Volver", f"{MKT_PFX}main|")]]))
        return

    nivel_emoji = {"nuevo": "🌱", "regular": "⭐", "frecuente": "🌟", "vip": "👑"}
    texto = "*TOP 10 CLIENTES*\n━━━━━━━━━━━━━━━━━━━━━\n"
    for i, cl in enumerate(top, 1):
        emoji  = nivel_emoji.get(cl["nivel"], "⭐")
        nombre = (cl.get("nombre") or cl["telegram_id"])[:15]
        texto += (
            f"{i}. {emoji} *{nombre}* — "
            f"{cl['total_pedidos']} pedidos | "
            f"${cl['total_gastado']:.2f} | "
            f"{cl['puntos_acumulados']} pts\n"
        )
    await _resp(query, texto, _kbd([[_btn("<< Volver", f"{MKT_PFX}main|")]]))


async def _pant_stats_marketing(query, tid: str) -> None:
    stats = get_estadisticas_marketing()
    pts   = stats["puntos"]
    niv   = stats["niveles"]

    puntos_libres = pts["total_acumulados"] - pts["total_canjeados"]
    ticket_prom   = (pts["ventas_totales"] / pts["pedidos_totales"]
                     if pts["pedidos_totales"] > 0 else 0)

    texto = (
        "*📈 ESTADÍSTICAS DE MARKETING*\n"
        "━━━━━━━━━━━━━━━━━━━━━\n"
        "*Niveles de clientes:*\n"
        f"  🌱 Nuevos:    {niv.get('nuevo', 0)}\n"
        f"  ⭐ Regulares: {niv.get('regular', 0)}\n"
        f"  🌟 Frecuentes:{niv.get('frecuente', 0)}\n"
        f"  👑 VIP:       {niv.get('vip', 0)}\n\n"
        "*Puntos de fidelidad:*\n"
        f"  Acumulados:  {pts['total_acumulados']}\n"
        f"  Canjeados:   {pts['total_canjeados']}\n"
        f"  Disponibles: {puntos_libres} "
        f"(≈ ${puntos_libres // PUNTOS_POR_DESCUENTO:.2f} en descuentos)\n\n"
        "*Ventas a través del bot:*\n"
        f"  Pedidos totales:  {pts['pedidos_totales']}\n"
        f"  Ventas totales:   ${pts['ventas_totales']:.2f}\n"
        f"  Ticket promedio:  ${ticket_prom:.2f}\n\n"
        "*Campañas (últimos 30 días):*\n"
        f"  Recuperaciones enviadas: {stats['recuperaciones']}\n"
        f"  Broadcasts realizados:   {stats['broadcasts'].get('cnt', 0)}\n"
        f"  Mensajes de broadcast:   {stats['broadcasts'].get('mensajes', 0)}"
    )
    await _resp(query, texto, _kbd([[_btn("<< Volver", f"{MKT_PFX}main|")]]))


async def handle_marketing_texto(update: Update,
                                  context: ContextTypes.DEFAULT_TYPE) -> bool:
    """
    Maneja mensajes de texto relacionados con flujos de marketing (broadcast).
    Retorna True si el mensaje fue manejado (para que el handler padre haga return).

    Registrar en module_admin.py → handle_admin_mensaje(), ANTES del bloque
    de estados de usuario/producto:
        manejado = await handle_marketing_texto(update, context)
        if manejado:
            return True
    """
    estado = context.user_data.get("admin_estado")
    if estado != "mkt_bc_esperando_mensaje":
        return False

    texto = (update.message.text or "").strip()
    if texto.lower() in ["/cancelar", "cancelar"]:
        context.user_data.pop("admin_estado", None)
        context.user_data.pop("_mkt_bc_segmento", None)
        await update.message.reply_text(
            "Broadcast cancelado. Usa /admin para volver al panel."
        )
        return True

    if len(texto) < 10:
        await update.message.reply_text(
            "El mensaje es muy corto (mínimo 10 caracteres).\n_/cancelar para salir._",
            parse_mode="Markdown"
        )
        return True

    segmento = context.user_data.pop("_mkt_bc_segmento", "todos")
    context.user_data.pop("admin_estado", None)

    destinatarios = _get_destinatarios(segmento)
    total         = len(destinatarios)

    await update.message.reply_text(
        f"📤 Enviando broadcast a *{total}* clientes (segmento: {segmento})...\n"
        f"Esto puede tardar unos segundos.",
        parse_mode="Markdown"
    )

    tid = str(update.effective_user.id)
    resultado = await ejecutar_broadcast(context, texto, segmento, tid)

    await update.message.reply_text(
        f"✅ *Broadcast completado*\n"
        f"Enviados: {resultado['enviados']}/{resultado['total']}\n"
        f"Fallidos: {resultado['fallidos']}\n\n"
        f"Usa /admin para continuar.",
        parse_mode="Markdown"
    )
    return True


# ═══════════════════════════════════════════════════════════════════
# SECCIÓN 9 — SCHEDULER (JOBS PERIÓDICOS)
# ═══════════════════════════════════════════════════════════════════

async def _job_promo_viernes(context: ContextTypes.DEFAULT_TYPE) -> None:
    """
    Job que se ejecuta los viernes a las 16:00 para enviar la promo
    de fin de semana a los clientes frecuentes.
    """
    hoy = datetime.now()
    if hoy.weekday() != 4:   # Solo viernes
        return

    promo = _get_promo_dia_actual()
    if not promo:
        return

    try:
        ben = json.loads(promo.get("beneficio") or "{}")
        msg = ben.get("mensaje", "")
    except Exception:
        return

    if not msg:
        return

    mensaje_broadcast = (
        f"🍺 *¡PROMO DE FIN DE SEMANA!*\n\n"
        f"{msg}\n\n"
        f"Disponible hoy viernes y mañana sábado.\n"
        f"¡Pide ahora! Escríbeme y te atiendo de inmediato 😊"
    )

    logger.info("[MARKETING] Ejecutando job promo viernes...")
    resultado = await ejecutar_broadcast(
        context, mensaje_broadcast, "frecuentes",
        enviado_por="scheduler_viernes"
    )
    logger.info(f"[MARKETING] Promo viernes enviada: {resultado}")

    await context.bot.send_message(
        chat_id=ADMIN_CHAT_ID,
        text=(f"📢 Broadcast automático del viernes enviado:\n"
              f"Enviados: {resultado['enviados']}/{resultado['total']}")
    )


async def _job_planificar_semana_promos(context: ContextTypes.DEFAULT_TYPE) -> None:
    """
    Se ejecuta cada domingo a las 20:00. Elige aleatoriamente
    BROADCAST_PROMO_ENVIOS_SEMANA días (martes a sábado) para la semana
    que comienza, y programa un job de broadcast en cada uno a las
    BROADCAST_PROMO_HORA.

    Esto evita que el broadcast de promo se sienta mecánico (mismo día
    cada semana) y reparte los envíos para no saturar al cliente.
    Ver constantes BROADCAST_PROMO_* al inicio del archivo para ajustar
    frecuencia, días válidos, hora o segmento.
    """
    dias_elegidos = random.sample(
        BROADCAST_PROMO_DIAS_VALIDOS,
        k=min(BROADCAST_PROMO_ENVIOS_SEMANA, len(BROADCAST_PROMO_DIAS_VALIDOS))
    )
    hoy = datetime.now()
    hora, minuto = map(int, BROADCAST_PROMO_HORA.split(":"))

    # Limpiar jobs de la semana anterior por si el bot se reinició a mitad
    # de la planificación (evita duplicados).
    for job in context.job_queue.get_jobs_by_name("mkt_promo_semana_envio"):
        job.schedule_removal()

    for dia_semana in dias_elegidos:
        dias_hasta = (dia_semana - hoy.weekday()) % 7
        fecha_envio = (hoy + timedelta(days=dias_hasta)).replace(
            hour=hora, minute=minuto, second=0, microsecond=0
        )
        if fecha_envio <= hoy:
            continue
        context.job_queue.run_once(
            _job_enviar_promo_broadcast,
            when=fecha_envio,
            name="mkt_promo_semana_envio"
        )

    logger.info(
        f"[MARKETING] Semana planificada — broadcast de promo en días "
        f"{dias_elegidos} (0=lunes) a las {BROADCAST_PROMO_HORA}."
    )


async def _job_enviar_promo_broadcast(context: ContextTypes.DEFAULT_TYPE) -> None:
    """Envía la promo del día por broadcast al segmento configurado (frecuentes/VIP)."""
    msg = get_mensaje_promo_dia()
    if not msg:
        logger.info("[MARKETING] Sin promo activa hoy — se omite el broadcast programado.")
        return

    mensaje_broadcast = (
        f"🍺 *¡Promo de hoy en RODAVI BAR!*\n\n"
        f"{msg}\n\n"
        f"¡Pide ahora! Escríbeme y te atiendo de inmediato 😊"
    )
    resultado = await ejecutar_broadcast(
        context, mensaje_broadcast, BROADCAST_PROMO_SEGMENTO,
        enviado_por="scheduler_promo_semanal"
    )
    logger.info(f"[MARKETING] Broadcast de promo del día enviado: {resultado}")
    try:
        await context.bot.send_message(
            chat_id=ADMIN_CHAT_ID,
            text=(f"📢 Broadcast automático de promo del día enviado "
                  f"(segmento: {BROADCAST_PROMO_SEGMENTO}):\n"
                  f"Enviados: {resultado['enviados']}/{resultado['total']}")
        )
    except Exception:
        pass


async def _job_sorteo_automatico_fin_mes(context: ContextTypes.DEFAULT_TYPE) -> None:
    """
    Verifica diariamente a las 21:00 si HOY es el último día del mes. Si lo
    es y aún no se ha realizado el sorteo de este mes, lo ejecuta
    automáticamente (sin necesidad de que el admin lo dispare a mano).

    Si no hay participantes este mes, no hace nada (evita un sorteo vacío).
    """
    hoy = datetime.now()
    manana = hoy + timedelta(days=1)
    es_ultimo_dia = manana.month != hoy.month

    if not es_ultimo_dia:
        return
    if ya_hubo_sorteo_este_mes():
        return

    resumen = get_resumen_sorteo_mes()
    if resumen["participantes"] == 0:
        logger.info("[SORTEO] Fin de mes sin participantes — no se realiza sorteo automático.")
        return

    logger.info("[SORTEO] Ejecutando sorteo automático de fin de mes...")
    await realizar_sorteo_mensual(context, ejecutado_por="scheduler_automatico")


def iniciar_scheduler_marketing(app) -> None:
    """
    Registra los jobs periódicos de marketing en el job_queue de la app.
    Llamar desde main_bot.py antes de app.run_polling().
    """
    if not hasattr(app, "job_queue") or app.job_queue is None:
        logger.warning("[MARKETING] job_queue no disponible. Scheduler no iniciado.")
        return

    from datetime import time as dtime

    # Job de promo de viernes: cada viernes a las 16:00 hora local
    # Se ejecuta diariamente y verifica internamente si es viernes
    app.job_queue.run_daily(
        _job_promo_viernes,
        time=dtime(hour=16, minute=0),
        name="mkt_promo_viernes"
    )

    # Planificación semanal del broadcast de promo del día: domingos 20:00.
    # Elige 2 días aleatorios (martes-sábado) para la semana que empieza.
    app.job_queue.run_daily(
        _job_planificar_semana_promos,
        time=dtime(hour=20, minute=0),
        days=(6,),   # PTB: 0=lunes … 6=domingo
        name="mkt_planificar_semana_promos"
    )

    # Verificación diaria de fin de mes para el sorteo automático — 21:00
    app.job_queue.run_daily(
        _job_sorteo_automatico_fin_mes,
        time=dtime(hour=21, minute=0),
        name="mkt_sorteo_fin_mes"
    )

    logger.info(
        "[MARKETING] Scheduler de marketing iniciado. "
        "Promo viernes 16:00 | Broadcast semanal (2x aleatorio, mar-sáb 15:30) "
        "planificado los domingos 20:00 | Sorteo automático fin de mes 21:00."
    )


# ═══════════════════════════════════════════════════════════════════
# SECCIÓN 10 — FUNCIÓN DE REGISTRO DE SESIÓN (llamada desde /start)
# ═══════════════════════════════════════════════════════════════════

def registrar_sesion_marketing(telegram_id: str) -> None:
    """
    Limpia el estado de marketing al iniciar una nueva sesión.
    Llamar desde nueva_sesion() en flow_manager.py o desde cmd_start.
    """
    limpiar_upsell_sesion(telegram_id)
    limpiar_promo_sesion(telegram_id)


# ═══════════════════════════════════════════════════════════════════
# TEST EN MODO CONSOLA
# ═══════════════════════════════════════════════════════════════════

if __name__ == "__main__":
    print("=== INICIALIZANDO MÓDULO DE MARKETING ===\n")
    init_marketing_db()
    print("\n--- PROMO DÍA ACTUAL ---")
    promo_hoy = _get_promo_dia_actual()
    if promo_hoy:
        ben = json.loads(promo_hoy.get("beneficio") or "{}")
        print(f"Promo: {promo_hoy['nombre']}")
        print(f"Mensaje: {ben.get('mensaje', 'Sin mensaje')}")
    else:
        print("No hay promo activa hoy.")

    print("\n--- ESTADÍSTICAS ---")
    stats = get_estadisticas_marketing()
    print(f"Niveles: {stats['niveles']}")
    print(f"Puntos totales acumulados: {stats['puntos']['total_acumulados']}")

    print("\n--- SORTEO DEL MES ---")
    resumen_sorteo = get_resumen_sorteo_mes()
    print(f"Mes: {resumen_sorteo['mes']} — Participantes: {resumen_sorteo['participantes']} "
          f"— Tickets: {resumen_sorteo['tickets_totales']}")

    print("\n--- CONTEXTO UPSELL (carrito vacío) ---")
    ctx = get_contexto_upsell_para_ia("test_user_123")
    print(ctx if ctx else "(Sin sugerencia — carrito vacío)")

    print("\n✅ Módulo de marketing listo.")
