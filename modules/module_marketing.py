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
#   5. Broadcast System       → Mensajes masivos segmentados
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
# ESTADO EN MEMORIA
# ─────────────────────────────────────────────

# Rastrea qué reglas de upsell ya se mostraron POR CLIENTE esta sesión.
# Estructura: {telegram_id: set(ids_de_regla_mostradas)}
# Clave de regla: "upgrade" | "empanada_tostada" | "michelada" | "granizado" | "caliente"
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

    conn.commit()
    _inicializar_promociones_default(conn)
    conn.close()
    _migrar_mensajes_promos()   # corrige mensajes de promos existentes en BD
    logger.info("[MARKETING] Tablas de marketing inicializadas.")


def _inicializar_promociones_default(conn: sqlite3.Connection) -> None:
    """Inserta las promociones base si la tabla está vacía."""
    c = conn.cursor()
    c.execute("SELECT COUNT(*) as t FROM promociones")
    if c.fetchone()["t"] > 0:
        return

    promos_default = [
        # (nombre, descripcion, tipo, condicion_json, beneficio_json)
        (
            "Lunes — Empanada + Batido",
            "Empanada cualquiera + Batido con leche o yogurt por $2.00",
            "combo_precio",
            json.dumps({"dia_semana": 0, "categorias_requeridas": ["empanada", "batido"]}),
            json.dumps({"precio_combo": 2.00, "ahorro": 0.50,
                        "mensaje": "🎉 Combo del Lunes: Empanada + Batido por solo $2.00 (ahorras $0.50)!"}),
        ),
        (
            "Martes — Empanada + Café",
            "Empanada cualquiera + Café por $1.00",
            "combo_precio",
            json.dumps({"dia_semana": 1, "categorias_requeridas": ["empanada", "bebida_caliente"]}),
            json.dumps({"precio_combo": 1.00, "ahorro": 0.75,
                        "mensaje": "☕ Combo del Martes: Empanada + Café por solo $1.00 (ahorras $0.75)!"}),
        ),
        (
            "Miércoles — 3 Granizados",
            "3 Granizados Pequeños por $4.00 — el tamaño está fijo, solo elegir sabores",
            "combo_cantidad",
            json.dumps({"dia_semana": 2, "categoria": "granizado", "cantidad_min": 3}),
            json.dumps({"precio_combo": 4.00, "ahorro": 0.50,
                        "mensaje": "❄️ Miércoles refrescante: 3 Granizados Pequeños por $4.00 (ahorras $0.50)!"}),
        ),
        (
            "Jueves — 3 Batidos",
            "3 batidos (leche o yogurt) por $4.00",
            "combo_cantidad",
            json.dumps({"dia_semana": 3, "categoria": "batido", "cantidad_min": 3}),
            json.dumps({"precio_combo": 4.00, "ahorro": 0.50,
                        "mensaje": "🥛 Jueves de batidos: 3 batidos por $4.00 (ahorras $0.50)!"}),
        ),
        (
            "Viernes y Sábado — 3+1 Micheladas",
            "Compra 3 Micheladas Especiales y la 4ta va por nuestra cuenta",
            "nxm",
            json.dumps({"dias_semana": [4, 5], "categoria": "michelada",
                        "cantidad_paga": 3, "cantidad_gratis": 1}),
            json.dumps({"mensaje": "🍺 Fin de semana: Compra 3 Micheladas Especiales y la 4ta ¡va por nuestra cuenta!"}),
        ),
        (
            "Domingo — Happy Hour",
            "Tostada gratis en compras de $8+ entre 14:00 y 16:00",
            "happy_hour",
            json.dumps({"dia_semana": 6, "hora_inicio": "14:00", "hora_fin": "16:00",
                        "total_minimo": 8.00}),
            json.dumps({"producto_gratis": "Tostada de Queso", "precio_gratis": 0.75,
                        "mensaje": "🎁 Happy Hour Domingos (14:00-16:00): Tostada de Queso gratis en compras de $8+!"}),
        ),
    ]

    for (nombre, desc, tipo, condicion, beneficio) in promos_default:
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
    logger.info("[MARKETING] 6 promociones base inicializadas.")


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
        "id":          "michelada_sin_comida",
        "trigger_cat": {"michelada"},
        "falta_cat":   {"empanada", "tostada"},
        "mensaje":     ("🍞 Las micheladas combinan perfecto con una Tostada Mixta "
                        "($1.25) o una Empanada ($1.00). ¿Te la anoto? 😋"),
        "prioridad":   2,
    },
    {
        "id":          "granizado_sin_comida",
        "trigger_cat": {"granizado"},
        "falta_cat":   {"empanada", "tostada"},
        "mensaje":     ("🥟 ¿Quieres completar con una Empanada Hawaiana o de Pollo "
                        "por solo $1.00 más? Son perfectas para el calor! 😄"),
        "prioridad":   3,
    },
    {
        "id":          "caliente_sin_tostada",
        "trigger_cat": {"bebida_caliente"},
        "falta_cat":   {"tostada", "empanada"},
        "mensaje":     ("🍞 El café o chocolate sienta mejor con una Tostada de "
                        "Queso ($0.75). ¿La agrego a tu pedido? ☕"),
        "prioridad":   4,
    },
]

# Regla especial de upgrade (no usa categorías, compara nombres)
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
                candidatas.append((0, uid, _UPSELL_UPGRADE["mensaje"]))

    # ── Reglas de categoría ────────────────────────────────────────
    for regla in _REGLAS_UPSELL:
        if regla["id"] in mostradas:
            continue
        if (regla["trigger_cat"] & categorias and
                not (regla["falta_cat"] & categorias)):
            candidatas.append((regla["prioridad"], regla["id"], regla["mensaje"]))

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

    conn = _conn()
    c = conn.cursor()
    c.execute("SELECT * FROM promociones WHERE activo=1")
    promos = [dict(r) for r in c.fetchall()]
    conn.close()

    for promo in promos:
        try:
            cond = json.loads(promo.get("condicion") or "{}")
        except Exception:
            cond = {}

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


def get_contexto_promo_para_ia() -> str:
    """
    Genera el bloque de contexto de promo para inyectar al prompt de la IA.

    Distingue dos situaciones para que la IA responda correctamente:
        PROMO ACTIVA HOY (disponible ahora) → promo dentro del horario, ofrecer al cliente.
        PROMO HOY (FUERA DE HORARIO)        → promo del día pero fuera de su ventana horaria.

    Si no hay promo hoy, retorna cadena vacía.
    """
    msg = get_mensaje_promo_dia()   # solo verifica día, no hora
    if not msg:
        return ""
    activa_ahora = _get_promo_dia_actual(verificar_hora=True) is not None
    if activa_ahora:
        return f"PROMO ACTIVA HOY (disponible ahora): {msg}"
    else:
        return f"PROMO HOY (FUERA DE HORARIO — todavía no disponible): {msg}"


def get_promo_y_descuento_para_carrito(carrito: list) -> tuple:
    """
    Verifica si la promo activa del día aplica al carrito actual.

    Retorna:
        (mensaje_para_cliente, monto_descuento, nombre_promo)
        o ("", 0.0, "") si no hay promo activa o no aplica al carrito.

    La lógica evalúa AUTOMÁTICAMENTE si las condiciones se cumplen:
        combo_precio   → cart contiene al menos 1 ítem de cada categoría requerida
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
        # Requiere al menos 1 ítem de cada categoría listada
        cats_req = cond.get("categorias_requeridas", [])
        if all(cats.get(c, 0) >= 1 for c in cats_req):
            # Precio normal = precio más bajo de cada categoría requerida
            precio_normal = 0.0
            for cat_req in cats_req:
                precios = [i["precio"] for i in carrito if i.get("categoria") == cat_req]
                if precios:
                    precio_normal += min(precios)
            precio_combo = float(ben.get("precio_combo", precio_normal))
            descuento = round(precio_normal - precio_combo, 2)

    elif tipo == "combo_cantidad":
        # Requiere >= cantidad_min ítems de la categoría indicada
        cat_obj  = cond.get("categoria", "")
        cant_min = int(cond.get("cantidad_min", 3))
        if cats.get(cat_obj, 0) >= cant_min:
            precios = [i["precio"] for i in carrito if i.get("categoria") == cat_obj]
            precio_unit  = min(precios) if precios else 0.0
            precio_normal = precio_unit * cant_min
            precio_combo  = float(ben.get("precio_combo", precio_normal))
            descuento = round(precio_normal - precio_combo, 2)

    elif tipo == "nxm":
        # Paga N y recibe N+gratis; requiere (paga+gratis) ítems en carrito
        cat_obj     = cond.get("categoria", "")
        cant_paga   = int(cond.get("cantidad_paga",   3))
        cant_gratis = int(cond.get("cantidad_gratis", 1))
        if cats.get(cat_obj, 0) >= (cant_paga + cant_gratis):
            precios  = [i["precio"] for i in carrito if i.get("categoria") == cat_obj]
            precio_unit = min(precios) if precios else 0.0
            descuento = round(precio_unit * cant_gratis, 2)

    elif tipo == "happy_hour":
        # Total del carrito debe superar el mínimo
        total_carrito = sum(i["precio"] * i.get("cantidad", 1) for i in carrito)
        total_min = float(cond.get("total_minimo", 8.0))
        if total_carrito >= total_min:
            descuento = round(float(ben.get("precio_gratis", 0.75)), 2)

    if descuento <= 0:
        return "", 0.0, ""

    msg = ben.get("mensaje", f"Promo: {promo.get('nombre', '')}")
    return msg, descuento, promo.get("nombre", "")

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


def iniciar_scheduler_marketing(app) -> None:
    """
    Registra los jobs periódicos de marketing en el job_queue de la app.
    Llamar desde main_bot.py antes de app.run_polling().
    """
    if not hasattr(app, "job_queue") or app.job_queue is None:
        logger.warning("[MARKETING] job_queue no disponible. Scheduler no iniciado.")
        return

    # Job de promo de viernes: cada viernes a las 16:00 hora local
    # Se ejecuta diariamente y verifica internamente si es viernes
    from datetime import time as dtime
    app.job_queue.run_daily(
        _job_promo_viernes,
        time=dtime(hour=16, minute=0),
        name="mkt_promo_viernes"
    )

    logger.info("[MARKETING] Scheduler de marketing iniciado. "
                "Promo viernes programada para las 16:00.")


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

    print("\n--- CONTEXTO UPSELL (carrito vacío) ---")
    ctx = get_contexto_upsell_para_ia("test_user_123")
    print(ctx if ctx else "(Sin sugerencia — carrito vacío)")

    print("\n✅ Módulo de marketing listo.")
