# module_database.py — Base de datos SQLite RODAVI BAR
# REGLA: Nada se borra. Todo queda grabado para auditoría.
import logging
import sqlite3
logger = logging.getLogger(__name__)
import os
import sys
import json

from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from config import DB_PATH

def get_connection():
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def init_database():
    conn = get_connection()
    c = conn.cursor()

    c.execute('''CREATE TABLE IF NOT EXISTS usuarios (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        telegram_id TEXT UNIQUE NOT NULL,
        nombre TEXT,
        rol TEXT DEFAULT 'cliente',
        activo INTEGER DEFAULT 1,
        cedula TEXT,
        direccion TEXT,
        ubicacion_lat REAL,
        ubicacion_lon REAL,
        fecha_registro TEXT DEFAULT CURRENT_TIMESTAMP,
        preferencias TEXT DEFAULT '{}',
        datos_facturacion TEXT DEFAULT '{}'
    )''')

    c.execute('''CREATE TABLE IF NOT EXISTS pedidos (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        numero_orden TEXT UNIQUE,
        telegram_cliente TEXT,
        items TEXT,
        total REAL,
        tipo TEXT,
        estado TEXT DEFAULT 'pendiente',
        metodo_pago TEXT,
        comprobante_file_id TEXT,
        tiempo_estimado INTEGER,
        telegram_delivery TEXT,
        telegram_empleado TEXT,
        fecha_creacion TEXT DEFAULT CURRENT_TIMESTAMP,
        fecha_despacho TEXT,
        fecha_entrega TEXT
    )''')

    c.execute('''CREATE TABLE IF NOT EXISTS conversaciones (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        telegram_id TEXT,
        rol TEXT,
        mensaje TEXT,
        es_bot INTEGER DEFAULT 0,
        timestamp TEXT DEFAULT CURRENT_TIMESTAMP
    )''')

    c.execute('''CREATE TABLE IF NOT EXISTS evaluaciones (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        numero_orden TEXT,
        telegram_cliente TEXT,
        puntuacion_producto INTEGER,
        puntuacion_servicio INTEGER,
        puntuacion_delivery INTEGER,
        resena TEXT,
        timestamp TEXT DEFAULT CURRENT_TIMESTAMP
    )''')

    c.execute('''CREATE TABLE IF NOT EXISTS pagos (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        numero_orden TEXT,
        metodo TEXT,
        valor REAL,
        comprobante_id TEXT,
        estado TEXT DEFAULT 'pendiente',
        confirmado_por TEXT,
        timestamp TEXT DEFAULT CURRENT_TIMESTAMP
    )''')

    c.execute('''CREATE TABLE IF NOT EXISTS auditoria (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        telegram_id TEXT,
        rol TEXT,
        accion TEXT,
        detalle TEXT,
        timestamp TEXT DEFAULT CURRENT_TIMESTAMP
    )''')

    c.execute('''CREATE TABLE IF NOT EXISTS rate_limit (
        telegram_id TEXT PRIMARY KEY,
        contador INTEGER DEFAULT 0,
        ventana_inicio TEXT,
        bloqueado_hasta TEXT
    )''')

    c.execute('''CREATE TABLE IF NOT EXISTS horarios (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        dia TEXT UNIQUE NOT NULL,
        hora_apertura TEXT NOT NULL,
        hora_cierre TEXT NOT NULL,
        activo INTEGER DEFAULT 1,
        modificado_por TEXT,
        fecha_modificacion TEXT DEFAULT CURRENT_TIMESTAMP
    )''')

    c.execute('''CREATE TABLE IF NOT EXISTS repartidores (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        telegram_id TEXT UNIQUE NOT NULL,
        nombre TEXT,
        vehiculo TEXT,
        placa TEXT,
        disponible INTEGER DEFAULT 1,
        entregas_activas INTEGER DEFAULT 0,
        fecha_registro TEXT DEFAULT CURRENT_TIMESTAMP
    )''')

    c.execute('''CREATE TABLE IF NOT EXISTS entregas (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        numero_orden TEXT UNIQUE NOT NULL,
        telegram_delivery TEXT,
        precio_delivery REAL,
        estado TEXT DEFAULT 'asignada',
        direccion_cliente TEXT,
        ubicacion_lat REAL,
        ubicacion_lon REAL,
        fecha_asignacion TEXT DEFAULT CURRENT_TIMESTAMP,
        fecha_entrega TEXT
    )''')

    c.execute('''CREATE TABLE IF NOT EXISTS productos_config (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        codigo TEXT UNIQUE NOT NULL,
        nombre TEXT NOT NULL,
        precio REAL NOT NULL,
        descripcion TEXT,
        categoria TEXT,
        activo INTEGER DEFAULT 1,
        modificado_por TEXT,
        fecha_modificacion TEXT DEFAULT CURRENT_TIMESTAMP
    )''')

    # Sabores gestionables por el admin desde el panel (granizados, jugos, batidos).
    # UNIQUE(categoria, sabor) impide duplicados. Se inactivan en lugar de borrarse.
    c.execute('''CREATE TABLE IF NOT EXISTS sabores_config (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        categoria TEXT NOT NULL,
        sabor TEXT NOT NULL,
        activo INTEGER DEFAULT 1,
        modificado_por TEXT,
        fecha_modificacion TEXT DEFAULT CURRENT_TIMESTAMP,
        UNIQUE(categoria, sabor)
    )''')

    # Múltiples direcciones de entrega por cliente.
    # Cada cliente puede tener Dirección 1, Dirección 2, etc.
    # Nunca se borran — se desactivan con activo=0.
    # El GPS se guarda la primera vez que el cliente comparte ubicación
    # para esa dirección, y se reutiliza en pedidos futuros.
    c.execute('''CREATE TABLE IF NOT EXISTS direcciones_clientes (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        telegram_id TEXT NOT NULL,
        numero INTEGER NOT NULL,
        nombre TEXT,
        direccion TEXT NOT NULL,
        ubicacion_lat REAL,
        ubicacion_lon REAL,
        activo INTEGER DEFAULT 1,
        fecha_registro TEXT DEFAULT CURRENT_TIMESTAMP
    )''')

    # Estado persistente de sesión por cliente.
    # Permite recuperar el flujo si el bot se reinicia en medio de un pedido.
    # Se usa UPSERT para actualizar el mismo registro en cada cambio de estado.
    # Se borra al iniciar una nueva sesión (nueva_sesion() en flow_manager.py).
    # NO es auditoría: solo guarda el estado más reciente, no el historial.
    c.execute('''CREATE TABLE IF NOT EXISTS sesiones_activas (
        telegram_id TEXT PRIMARY KEY,
        estado TEXT NOT NULL,
        pedido_tmp TEXT DEFAULT '{}',
        actualizado TEXT DEFAULT CURRENT_TIMESTAMP
    )''')

    conn.commit()

    # FIX (2026-07-05): _inicializar_sabores() debe correr ANTES de
    # _migrar_columnas(). _migrar_columnas() llama a _migrar_nuevos_sabores()
    # y _migrar_sabores_jugo_naranjilla(), que insertan filas en
    # sabores_config. Si _inicializar_sabores() corriera después, su check
    # "SELECT COUNT(*) FROM sabores_config > 0" ya sería verdadero y se
    # saltaría por completo — dejando una BD NUEVA sin los 10 sabores base
    # de granizado ni el resto de sabores de jugo/batido. No afecta bases
    # de datos ya existentes (siempre tuvieron count > 0), pero era crítico
    # para una instalación nueva (ej. un cliente SaaS futuro).
    _inicializar_horarios(c, conn)
    _inicializar_sabores(c, conn)

    _migrar_columnas(conn)
    conn.commit()

    conn.close()

    _auto_sincronizar_productos()

    # Inicializar tablas del módulo de marketing (llamada segura — no interrumpe si falla)
    # Crea: promociones, incentivos_otorgados, puntos_fidelidad, broadcasts
    try:
        from modules.module_marketing import init_marketing_db
        init_marketing_db()
    except Exception as _mkt_err:
        logger.warning(f"[DB] Módulo de marketing no inicializado: {_mkt_err}")

    logger.info('Base de datos inicializada correctamente')


def _migrar_columnas(conn):
    migraciones = [
        "ALTER TABLE usuarios ADD COLUMN telefono TEXT",
        "ALTER TABLE productos_config ADD COLUMN costo_produccion REAL DEFAULT 0",
        "ALTER TABLE productos_config ADD COLUMN tiempo_preparacion INTEGER DEFAULT 0",
        "ALTER TABLE productos_config ADD COLUMN imagen_path TEXT",
        # grupo identifica la sección del menú (ej: micheladas_clasicas, micheladas_especiales).
        # Permite agrupar y ordenar el menú sin depender del menu.json.
        "ALTER TABLE productos_config ADD COLUMN grupo TEXT",
        # sesiones_activas: columna actualizado agregada después de la primera versión.
        # Necesaria para expirar sesiones antiguas en get_sesion().
        "ALTER TABLE sesiones_activas ADD COLUMN actualizado TEXT DEFAULT CURRENT_TIMESTAMP",
        # Ubicación en tiempo real del repartidor durante la entrega.
        # Se actualiza cada vez que el delivery comparte/actualiza su live location.
        # Permite al cliente ver la posición del delivery con /estado.
        "ALTER TABLE entregas ADD COLUMN delivery_lat_actual REAL",
        "ALTER TABLE entregas ADD COLUMN delivery_lon_actual REAL",
        "ALTER TABLE entregas ADD COLUMN delivery_ubicacion_ts TEXT",
        # username de Telegram (@handle) del cliente.
        # Permite al admin contactarlo directamente sin consumir tokens del bot.
        # Es NULL si el cliente no tiene @username configurado en su cuenta de Telegram.
        "ALTER TABLE usuarios ADD COLUMN username TEXT",
    ]
    for sql in migraciones:
        try:
            conn.execute(sql)
        except Exception:
            pass

    # ── Índices de rendimiento ────────────────────────────────────────────
    # Se crean con IF NOT EXISTS → idempotentes, seguros en cada reinicio.
    # Impacto por tabla:
    #   rate_limit        → lookup en CADA mensaje entrante (columna más crítica)
    #   pedidos           → reportes usan BETWEEN sobre fecha_creacion; filtros
    #                       de estado y consultas por cliente son constantes
    #   conversaciones    → auditoría y restauración de historial por cliente
    #   auditoria         → panel de sistema filtra por telegram_id y por accion
    #   evaluaciones      → lookup post-pedido por numero_orden
    #   sabores_config    → consultado en cada generación de menú para la IA
    indices = [
        # Anti-spam: se ejecuta en cada mensaje — índice más crítico del sistema
        "CREATE INDEX IF NOT EXISTS idx_rate_limit_tid ON rate_limit (telegram_id)",

        # Pedidos: tres patrones de acceso distintos → tres índices
        "CREATE INDEX IF NOT EXISTS idx_pedidos_cliente   ON pedidos (telegram_cliente)",
        "CREATE INDEX IF NOT EXISTS idx_pedidos_fecha      ON pedidos (fecha_creacion)",
        "CREATE INDEX IF NOT EXISTS idx_pedidos_estado     ON pedidos (estado)",

        # Auditoría y conversaciones: filtradas por telegram_id en el panel admin
        "CREATE INDEX IF NOT EXISTS idx_conversaciones_tid ON conversaciones (telegram_id)",
        "CREATE INDEX IF NOT EXISTS idx_auditoria_tid      ON auditoria (telegram_id)",
        "CREATE INDEX IF NOT EXISTS idx_auditoria_accion   ON auditoria (accion)",

        # Evaluaciones: lookup inmediato al confirmar entrega
        "CREATE INDEX IF NOT EXISTS idx_evaluaciones_orden ON evaluaciones (numero_orden)",

        # Sabores: consultado en cada generación de menú para la IA
        "CREATE INDEX IF NOT EXISTS idx_sabores_cat_activo ON sabores_config (categoria, activo)",
    ]
    for sql in indices:
        try:
            conn.execute(sql)
        except Exception as e:
            logger.warning(f"[DB] No se pudo crear índice: {e}")

    # Asignar grupo a productos existentes que aún no lo tengan.
    _backfill_grupos(conn)
    # Insertar productos nuevos — empanadas de verde y 7 cócteles
    _migrar_nuevos_productos(conn)
    # Desactivar productos eliminados por no rentabilidad
    _migrar_desactivar_emp_pollo(conn)
    _migrar_desactivar_batido_yogurt(conn)
    _migrar_desactivar_emp_carne(conn)
    # Actualizar precios según hoja de costos v2 (incluye corrección 2026-07-05)
    _migrar_precios_actualizados(conn)
    # Agregar Guineo y Melón a jugos y batidos
    _migrar_nuevos_sabores(conn)
    # Corrección 2026-07-05: Naranjilla es de Jugos, no Guineo/Melón
    _migrar_sabores_jugo_naranjilla(conn)
    # Nuevo producto "Galleta" para el combo Happy Hour del domingo (2026-07-07)
    _migrar_producto_galleta(conn)


def _backfill_grupos(conn):
    """
    Rellena la columna 'grupo' en registros que ya existen en la BD
    pero fueron creados antes de que el campo existiera.
    Usa el campo 'codigo' para deducir el grupo correcto.
    Solo actualiza filas donde grupo IS NULL.
    """
    mapa = {
        # Cócteles
        "coctel_margarita":    "cocteles",
        "coctel_mojito":       "cocteles",
        "coctel_daiquiri":     "cocteles",
        "coctel_laguna_azul":  "cocteles",
        "coctel_pina_colada":  "cocteles",
        "coctel_orgasmo":      "cocteles",
        "coctel_saltamontes":  "cocteles",
        # Micheladas
        "mic_trad_pq":    "micheladas_clasicas",
        "mic_trad_gr":    "micheladas_clasicas",
        "mic_sin_alc":    "micheladas_clasicas",
        "mic_rusa":       "micheladas_especiales",
        "mic_glacial":    "micheladas_especiales",
        "mic_luna_azul":  "micheladas_especiales",
        "mic_luna_morada":"micheladas_especiales",
        # Granizados / Jugos / Batidos
        "gran_pq":        "granizados",
        "gran_md":        "granizados",
        "gran_gr":        "granizados",
        "jugo_nat":       "jugos",
        "batido_leche":   "batidos",
        "batido_yogurt":  "batidos",   # inactivo, conservado para historial
        # Bebidas calientes
        "cafe":           "bebidas_calientes",
        "te":             "bebidas_calientes",
        "chocolate":      "bebidas_calientes",
        # Empanadas
        "emp_pollo":           "empanadas",   # inactivo, conservado para historial
        "emp_carne":           "empanadas",
        "emp_hawaiana":        "empanadas",
        "emp_queso":           "empanadas",
        "emp_verde_guariche":  "empanadas",
        "emp_verde_pollo":     "empanadas",
        # Tostadas
        "tos_jamon":      "tostadas",
        "tos_queso":      "tostadas",
        "tos_mixta":      "tostadas",
    }
    for codigo, grupo in mapa.items():
        try:
            conn.execute(
                "UPDATE productos_config SET grupo=? WHERE codigo=? AND (grupo IS NULL OR grupo='')",
                (grupo, codigo)
            )
        except Exception:
            pass
    conn.commit()


def _migrar_nuevos_productos(conn) -> None:
    """
    Inserta productos nuevos en BDs existentes (idempotente: INSERT OR IGNORE).
    Ejecutado en cada arranque dentro de _migrar_columnas().
    """
    from datetime import datetime
    ahora = datetime.now().isoformat()
    nuevos = [
        # Empanadas de verde (primera versión las insertaba a $1.00; la
        # función _migrar_precios_actualizados corrige el precio después)
        ("emp_verde_guariche", "Empanada de Verde de Guariche", 0.75,
         "Empanada artesanal de verde rellena de guariche",
         "empanada", "empanadas", "empanada.jpg"),
        ("emp_verde_pollo", "Empanada de Verde de Pollo", 0.75,
         "Empanada artesanal de verde rellena de pollo",
         "empanada", "empanadas", "empanada.jpg"),
        # 7 Cócteles
        ("coctel_margarita",   "Margarita",      4.00,
         "Tequila blanco + licor de naranja + jugo de limón + sal ahumada",
         "coctel", "cocteles", "coctel_margarita.jpg"),
        ("coctel_mojito",      "Mojito Cubano",  4.00,
         "Ron blanco + hojas de menta + jarabe de goma + agua mineral + limón",
         "coctel", "cocteles", "coctel_mojito.jpg"),
        ("coctel_daiquiri",    "Daiquiri",       4.00,
         "Ron blanco + jugo de limón + jarabe de goma",
         "coctel", "cocteles", "coctel_daiquiri.jpg"),
        ("coctel_laguna_azul", "Laguna Azul",    4.50,
         "Vodka + licor de naranja azul + jugo de limón + agua gasificada",
         "coctel", "cocteles", "coctel_laguna_azul.jpg"),
        ("coctel_pina_colada", "Piña Colada",    4.50,
         "Ron blanco + jugo de piña + crema de coco + leche condensada",
         "coctel", "cocteles", "coctel_pina_colada.jpg"),
        ("coctel_orgasmo",     "Orgasmo",        5.00,
         "Vodka + licor de café + crema de whisky + café expreso + leche condensada",
         "coctel", "cocteles", "coctel_orgasmo.jpg"),
        ("coctel_saltamontes", "Saltamontes",    5.00,
         "Vodka + licor de menta + licor de cacao + crema de leche",
         "coctel", "cocteles", "coctel_saltamontes.jpg"),
    ]
    for (codigo, nombre, precio, desc, cat, grupo, img) in nuevos:
        try:
            conn.execute(
                """INSERT OR IGNORE INTO productos_config
                   (codigo, nombre, precio, descripcion, categoria,
                    grupo, imagen_path, activo, fecha_modificacion)
                   VALUES (?,?,?,?,?,?,?,1,?)""",
                (codigo, nombre, precio, desc, cat, grupo, img, ahora)
            )
        except Exception as e:
            logger.warning(f"[DB] Error insertando {codigo}: {e}")
    conn.commit()


def _migrar_desactivar_emp_pollo(conn) -> None:
    """Desactiva empanada de pollo (reemplazada por las de verde)."""
    try:
        conn.execute(
            "UPDATE productos_config SET activo=0 "
            "WHERE codigo='emp_pollo' AND activo=1"
        )
        conn.commit()
    except Exception as e:
        logger.warning(f"[DB] Error desactivando emp_pollo: {e}")


def _migrar_desactivar_batido_yogurt(conn) -> None:
    """Desactiva batido con yogurt (eliminado por no rentabilidad)."""
    try:
        conn.execute(
            "UPDATE productos_config SET activo=0 "
            "WHERE codigo='batido_yogurt' AND activo=1"
        )
        conn.commit()
        logger.info("[DB] batido_yogurt desactivado.")
    except Exception as e:
        logger.warning(f"[DB] Error desactivando batido_yogurt: {e}")


def _migrar_desactivar_emp_carne(conn) -> None:
    """Desactiva Empanada de Carne — eliminada del menú (confirmado 2026-07-05)."""
    try:
        conn.execute(
            "UPDATE productos_config SET activo=0 "
            "WHERE codigo='emp_carne' AND activo=1"
        )
        conn.commit()
        logger.info("[DB] emp_carne desactivada.")
    except Exception as e:
        logger.warning(f"[DB] Error desactivando emp_carne: {e}")


def _migrar_precios_actualizados(conn) -> None:
    """
    Actualiza precios a los valores de la hoja de costos v2 (2025).
    Idempotente: solo toca registros cuyo precio difiere del nuevo valor.

    CORRECCIÓN 2026-07-05: en una migración anterior, emp_hawaiana y
    tos_mixta se habían bajado por error a $0.75 y $1.00 respectivamente.
    José confirmó los precios reales: Empanada Hawaiana $1.00 y Tostada
    Mixta $1.25. Al ser esta función idempotente (compara contra el precio
    actual en BD), simplemente actualizar el valor objetivo corrige tanto
    las BDs que ya habían migrado mal como las instalaciones nuevas.
    """
    from datetime import datetime
    ahora = datetime.now().isoformat()
    cambios = [
        # código,           precio nuevo
        ("mic_rusa",        4.00),   # era 3.50
        ("mic_glacial",     4.00),   # era 3.50
        ("mic_luna_azul",   4.00),   # era 3.50
        ("mic_luna_morada", 4.00),   # era 3.50
        ("mic_trad_gr",     5.00),   # era 4.50
        ("gran_pq",         1.75),   # era 1.50
        ("emp_queso",       0.75),   # CORREGIDO 2026-07-06 — era 0.50, José confirmó $0.75 (costos actualizados)
        ("emp_verde_guariche", 0.75), # era 1.00 en versiones anteriores
        ("emp_verde_pollo",    0.75), # era 1.00 en versiones anteriores
        ("emp_hawaiana",    1.00),   # CORREGIDO 2026-07-05 — precio real (no $0.75)
        ("tos_mixta",       1.25),   # CORREGIDO 2026-07-05 — precio real (no $1.00)
    ]
    actualizados = 0
    for codigo, precio_nuevo in cambios:
        try:
            conn.execute(
                "UPDATE productos_config SET precio=?, fecha_modificacion=? "
                "WHERE codigo=? AND precio != ?",
                (precio_nuevo, ahora, codigo, precio_nuevo)
            )
            actualizados += 1
        except Exception as e:
            logger.warning(f"[DB] Error actualizando precio {codigo}: {e}")
    conn.commit()
    if actualizados:
        logger.info(f"[DB] Precios actualizados: {actualizados} producto(s).")


def _migrar_nuevos_sabores(conn) -> None:
    """
    Agrega Guineo y Melón a jugos y batidos (idempotente: UNIQUE(categoria, sabor)).
    """
    from datetime import datetime
    ahora = datetime.now().isoformat()
    nuevos_sabores = [
        ("jugo",   "Guineo"),
        ("jugo",   "Melón"),
        ("batido", "Guineo"),
        ("batido", "Melón"),
    ]
    for cat, sabor in nuevos_sabores:
        try:
            conn.execute(
                "INSERT OR IGNORE INTO sabores_config (categoria, sabor, activo, fecha_modificacion) "
                "VALUES (?,?,1,?)",
                (cat, sabor, ahora)
            )
        except Exception as e:
            logger.warning(f"[DB] Error insertando sabor {cat}/{sabor}: {e}")
    conn.commit()
    logger.info("[DB] Sabores Guineo y Melón sincronizados.")


def _migrar_sabores_jugo_naranjilla(conn) -> None:
    """
    Corrección 2026-07-05: Guineo y Melón NO son sabores de Jugos Naturales
    — se habían agregado por error junto con los de Batidos. El sabor que
    realmente falta en Jugos es Naranjilla.

    Se DESACTIVAN (nunca se borran, regla absoluta del proyecto) Guineo y
    Melón únicamente en la categoría 'jugo'. Batidos NO se toca — ahí
    Guineo y Melón sí son correctos y quedan activos.
    Se inserta/activa 'Naranjilla' en 'jugo'.

    Idempotente: se puede ejecutar en cada arranque sin efectos duplicados.
    """
    from datetime import datetime
    ahora = datetime.now().isoformat()
    try:
        conn.execute(
            "UPDATE sabores_config SET activo=0, fecha_modificacion=? "
            "WHERE categoria='jugo' AND sabor IN ('Guineo','Melón') AND activo=1",
            (ahora,)
        )
        conn.execute(
            "INSERT OR IGNORE INTO sabores_config (categoria, sabor, activo, fecha_modificacion) "
            "VALUES ('jugo','Naranjilla',1,?)",
            (ahora,)
        )
        # Si Naranjilla ya existía inactiva de una carga previa, reactivarla
        conn.execute(
            "UPDATE sabores_config SET activo=1, fecha_modificacion=? "
            "WHERE categoria='jugo' AND sabor='Naranjilla' AND activo=0",
            (ahora,)
        )
        conn.commit()
        logger.info(
            "[DB] Sabores de Jugos corregidos: Naranjilla activada; "
            "Guineo/Melón desactivados SOLO en Jugos (Batidos no se toca)."
        )
    except Exception as e:
        logger.warning(f"[DB] Error corrigiendo sabores de jugo: {e}")


def _migrar_producto_galleta(conn) -> None:
    """
    Inserta el producto "Galleta" (paquete de galletas industrializadas),
    necesario para el combo Happy Hour del domingo: 2 Granizados + Galleta
    por $3.00 (acordado con José el 2026-07-07).

    Precio de venta individual: $0.25 | Costo: $0.20 (margen $0.05, 20%).
    Categoría/grupo nuevos: "snack" / "snacks" — no tiene sabor ni imagen propia.

    Idempotente: INSERT OR IGNORE por código + UPDATE de costo solo si difiere,
    igual que el resto de migraciones de este archivo.
    """
    from datetime import datetime
    ahora = datetime.now().isoformat()
    try:
        conn.execute(
            """INSERT OR IGNORE INTO productos_config
               (codigo, nombre, precio, descripcion, categoria, grupo,
                imagen_path, activo, fecha_modificacion)
               VALUES (?,?,?,?,?,?,?,1,?)""",
            ("galleta", "Galleta", 0.25,
             "Paquete de galletas industrializadas",
             "snack", "snacks", None, ahora)
        )
        # El INSERT arriba no fija costo_produccion (columna agregada después
        # vía ALTER TABLE) — se actualiza aparte, solo si aún no coincide.
        conn.execute(
            "UPDATE productos_config SET costo_produccion=? "
            "WHERE codigo='galleta' AND costo_produccion != ?",
            (0.20, 0.20)
        )
        conn.commit()
        logger.info("[DB] Producto 'Galleta' sincronizado ($0.25 venta / $0.20 costo).")
    except Exception as e:
        logger.warning(f"[DB] Error insertando producto galleta: {e}")


def _auto_sincronizar_productos():
    """
    Si la tabla productos_config está vacía, la puebla con los datos
    hardcodeados en Python. Ya no depende de menu.json.
    """
    conn = get_connection()
    c = conn.cursor()
    c.execute("SELECT COUNT(*) as total FROM productos_config")
    total = c.fetchone()["total"]
    conn.close()
    if total == 0:
        _inicializar_productos_default()


# ─────────────────────────────────────────────
# DATOS MAESTROS DEL MENÚ — fuente única de verdad
# ─────────────────────────────────────────────
_PRODUCTOS_DEFAULT = [
    # (codigo, nombre, precio, descripcion, categoria, grupo, imagen_path)
    # Precios actualizados 2025 según hoja de costos v2 — Costo_de_Produccion.md
    # ── Cócteles ──────────────────────────────────────────────────────────
    ("coctel_margarita",    "Margarita",       4.00,
     "Tequila blanco + licor de naranja + jugo de limón + sal ahumada",
     "coctel", "cocteles", "coctel_margarita.jpg"),
    ("coctel_mojito",       "Mojito Cubano",   4.00,
     "Ron blanco + hojas de menta + jarabe de goma + agua mineral + limón",
     "coctel", "cocteles", "coctel_mojito.jpg"),
    ("coctel_daiquiri",     "Daiquiri",        4.00,
     "Ron blanco + jugo de limón + jarabe de goma",
     "coctel", "cocteles", "coctel_daiquiri.jpg"),
    ("coctel_laguna_azul",  "Laguna Azul",     4.50,
     "Vodka + licor de naranja azul + jugo de limón + agua gasificada",
     "coctel", "cocteles", "coctel_laguna_azul.jpg"),
    ("coctel_pina_colada",  "Piña Colada",     4.50,
     "Ron blanco + jugo de piña + crema de coco + leche condensada",
     "coctel", "cocteles", "coctel_pina_colada.jpg"),
    ("coctel_orgasmo",      "Orgasmo",         5.00,
     "Vodka + licor de café + crema de whisky + café expreso + leche condensada",
     "coctel", "cocteles", "coctel_orgasmo.jpg"),
    ("coctel_saltamontes",  "Saltamontes",     5.00,
     "Vodka + licor de menta + licor de cacao + crema de leche",
     "coctel", "cocteles", "coctel_saltamontes.jpg"),
    # ── Micheladas Clásicas ────────────────────────────────────────────────
    ("mic_trad_pq",    "Michelada Tradicional Pequeña", 3.00,
     "Cerveza + mango + grosella + ciruela + maracuyá",
     "michelada", "micheladas_clasicas", "michelada_tradicional.jpg"),
    ("mic_trad_gr",    "Michelada Tradicional Grande",  5.00,
     "Cerveza + mango + grosella + ciruela + maracuyá",
     "michelada", "micheladas_clasicas", "michelada_tradicional.jpg"),
    ("mic_sin_alc",    "Michelada Sin Alcohol",         2.50,
     "Sin cerveza — base power + cola + limón",
     "michelada", "micheladas_clasicas", "michelada_sin_alcohol.jpg"),
    # ── Micheladas Especiales — precios actualizados a $4.00 ──────────────
    ("mic_rusa",       "Michelada Rusa",                4.00,
     "Cerveza + mango + grosella + ciruela + naranja + vodka",
     "michelada", "micheladas_especiales", "michelada_rusa.jpg"),
    ("mic_glacial",    "Michelada Glacial",             4.00,
     "Cerveza + mango + grosella + ciruela + naranja + menta",
     "michelada", "micheladas_especiales", "michelada_glacial.jpg"),
    ("mic_luna_azul",  "Michelada Luna Azul",           4.00,
     "Cerveza + mango + grosella + ciruela + maracuyá + curaçao azul",
     "michelada", "micheladas_especiales", "michelada_luna_azul.jpg"),
    ("mic_luna_morada","Michelada Luna Morada",         4.00,
     "Cerveza + mango + grosella + ciruela + maracuyá + uva + tequila",
     "michelada", "micheladas_especiales", "michelada_luna_morada.jpg"),
    # ── Granizados — precio pequeño actualizado a $1.75 ───────────────────
    ("gran_pq",        "Granizado Pequeño",             1.75,
     "10 oz — elige tu sabor",
     "granizado", "granizados", None),
    ("gran_md",        "Granizado Mediano",             2.00,
     "12 oz — elige tu sabor",
     "granizado", "granizados", None),
    ("gran_gr",        "Granizado Grande",              2.50,
     "14 oz — elige tu sabor",
     "granizado", "granizados", None),
    # ── Jugos ─────────────────────────────────────────────────────────────
    ("jugo_nat",       "Jugo Natural",                  1.25,
     "14 oz — elige tu sabor (Fresa, Mango, Piña, Maracuyá, Mora, Guanábana, Naranjilla)",
     "jugo",      "jugos",      "Jugo.JPG"),
    # ── Batidos — solo con leche (yogurt eliminado) ───────────────────────
    ("batido_leche",   "Batido con Leche",              1.50,
     "14 oz con leche — elige tu sabor (Fresa, Mango, Piña, Mora, Guanábana, Mamey, Aguacate, Oreo, Guineo, Melón)",
     "batido",    "batidos",    "Batido.JPG"),
    ("batido_yogurt",  "Batido con Yogurt",             1.50,
     "INACTIVO — producto eliminado",
     "batido",    "batidos",    "Batido.JPG"),
    # ── Bebidas Calientes ─────────────────────────────────────────────────
    ("cafe",           "Café",                          0.75,
     "Café caliente",
     "bebida_caliente", "bebidas_calientes", "Taza_cafe.png"),
    ("te",             "Té",                            0.75,
     "Té caliente",
     "bebida_caliente", "bebidas_calientes", "taza_te.jpg"),
    ("chocolate",      "Chocolate Caliente",            0.75,
     "Chocolate caliente",
     "bebida_caliente", "bebidas_calientes", "Taza_chocolate.jpg"),
    # ── Empanadas — Carne ELIMINADA (2026-07-05) ──────────────────────────
    ("emp_pollo",          "Empanada de Pollo",             1.00,
     "INACTIVO — producto eliminado",
     "empanada",  "empanadas",  "empanada.jpg"),
    ("emp_carne",          "Empanada de Carne",             1.00,
     "INACTIVO — producto eliminado",
     "empanada",  "empanadas",  "empanada.jpg"),
    ("emp_hawaiana",       "Empanada Hawaiana",             1.00,
     "Empanada estilo hawaiano",
     "empanada",  "empanadas",  "empanada.jpg"),
    ("emp_queso",          "Empanada de Queso",             0.75,
     "Empanada rellena de queso",
     "empanada",  "empanadas",  "empanada_queso.jpg"),
    ("emp_verde_guariche", "Empanada de Verde de Guariche", 0.75,
     "Empanada artesanal de verde rellena de guariche",
     "empanada",  "empanadas",  "empanada.jpg"),
    ("emp_verde_pollo",    "Empanada de Verde de Pollo",    0.75,
     "Empanada artesanal de verde rellena de pollo",
     "empanada",  "empanadas",  "empanada.jpg"),
    # ── Tostadas — Mixta $1.25 (corregido 2026-07-05) ─────────────────────
    ("tos_jamon",      "Tostada de Jamón",              0.75,
     "Tostada con jamón",
     "tostada",   "tostadas",   "Tostada.jpg"),
    ("tos_queso",      "Tostada de Queso",              0.75,
     "Tostada con queso",
     "tostada",   "tostadas",   "Tostada.jpg"),
    ("tos_mixta",      "Tostada Mixta",                 1.25,
     "Tostada con jamón y queso",
     "tostada",   "tostadas",   "Tostada.jpg"),
    # ── Snacks — nuevo (2026-07-07), usado en el combo Happy Hour del domingo
    ("galleta",        "Galleta",                       0.25,
     "Paquete de galletas industrializadas",
     "snack",     "snacks",     None),
]

# Orden de visualización de los grupos en el menú del cliente
#
# FIX (2026-07-05): "cocteles" faltaba en esta lista. Sin este registro:
#   - El grupo Cócteles no aparecía en el resumen de grupos del menú.
#   - El admin NO podía ver/editar cócteles en Productos → Ver y Actualizar
#     ni en Activar/Inactivar (ambas pantallas iteran GRUPOS_MENU_ORDEN).
#   - El admin NO podía crear un producto nuevo en la sección Cócteles
#     (el selector de sección en "Ingresar producto" también usa esta lista).
# _agrupar_productos() en module_menu.py igual los mostraba al final por un
# fallback, pero fuera de estos 3 puntos de integración quedaban invisibles.
GRUPOS_MENU_ORDEN = [
    ("cocteles",              "CÓCTELES"),
    ("micheladas_clasicas",   "MICHELADAS CLÁSICAS"),
    ("micheladas_especiales", "MICHELADAS ESPECIALES"),
    ("granizados",            "GRANIZADOS NATURALES"),
    ("jugos",                 "JUGOS NATURALES"),
    ("batidos",               "BATIDOS"),
    ("bebidas_calientes",     "BEBIDAS CALIENTES"),
    ("empanadas",             "EMPANADAS"),
    ("tostadas",              "TOSTADAS"),
    ("snacks",                "SNACKS"),
]

# Grupos que tienen sabores gestionables (usados por module_menu.py)
GRUPOS_CON_SABORES = {"granizados", "jugos", "batidos"}


def _inicializar_productos_default():
    from datetime import datetime
    conn = get_connection()
    insertados = 0
    for (codigo, nombre, precio, descripcion,
         categoria, grupo, imagen_path) in _PRODUCTOS_DEFAULT:
        try:
            conn.execute(
                """INSERT OR IGNORE INTO productos_config
                   (codigo, nombre, precio, descripcion, categoria,
                    grupo, imagen_path, activo, fecha_modificacion)
                   VALUES (?,?,?,?,?,?,?,1,?)""",
                (codigo, nombre, precio, descripcion,
                 categoria, grupo, imagen_path,
                 datetime.now().isoformat())
            )
            insertados += 1
        except Exception as e:
            logger.error(f"[DB] Error insertando {codigo}: {e}")
    conn.commit()
    conn.close()
    logger.info(f"[DB] {insertados} productos inicializados desde datos internos")


def _inicializar_horarios(c, conn):
    c.execute("SELECT COUNT(*) as total FROM horarios")
    if c.fetchone()["total"] > 0:
        return
    horarios_default = [
        ("lunes",     "14:00", "22:00"),
        ("martes",    "14:00", "22:00"),
        ("miercoles", "14:00", "22:00"),
        ("jueves",    "14:00", "22:00"),
        ("viernes",   "14:00", "24:00"),
        ("sabado",    "14:00", "24:00"),
        ("domingo",   "14:00", "22:00"),
        ("feriado",   "14:00", "24:00"),
    ]
    conn.executemany(
        "INSERT INTO horarios (dia, hora_apertura, hora_cierre) VALUES (?, ?, ?)",
        horarios_default
    )
    conn.commit()


def _inicializar_sabores(c, conn):
    c.execute("SELECT COUNT(*) as total FROM sabores_config")
    if c.fetchone()["total"] > 0:
        return

    sabores_default = {
        "granizado": [
            "Coco", "Fresa", "Mango", "Piña", "Maracuyá",
            "Mora", "Guanábana", "Café", "Chocolate", "Tamarindo",
        ],
        "jugo": [
            "Fresa", "Mango", "Piña", "Maracuyá", "Mora", "Guanábana",
            "Naranjilla",
        ],
        "batido": [
            "Fresa", "Mango", "Piña", "Mora", "Guanábana",
            "Mamey", "Aguacate", "Oreo", "Guineo", "Melón",
        ],
    }
    insertados = 0
    for categoria, sabores in sabores_default.items():
        for sabor in sabores:
            try:
                conn.execute(
                    "INSERT OR IGNORE INTO sabores_config (categoria, sabor) VALUES (?, ?)",
                    (categoria, sabor)
                )
                insertados += 1
            except Exception:
                pass
    conn.commit()
    logger.info(f"[DB] {insertados} sabores inicializados desde datos internos")


# ─────────────────────────────────────────────
# FUNCIONES — evaluaciones
# ─────────────────────────────────────────────

def guardar_evaluacion(numero_orden, telegram_cliente, puntuacion_producto,
                       puntuacion_servicio, puntuacion_delivery=None, resena=None):
    conn = get_connection()
    conn.execute(
        '''INSERT INTO evaluaciones
           (numero_orden, telegram_cliente, puntuacion_producto,
            puntuacion_servicio, puntuacion_delivery, resena)
           VALUES (?, ?, ?, ?, ?, ?)''',
        (numero_orden, telegram_cliente, puntuacion_producto,
         puntuacion_servicio, puntuacion_delivery, resena)
    )
    conn.commit()
    conn.close()

def guardar_puntuacion_parcial(numero_orden, telegram_cliente, categoria, puntuacion):
    campos_validos = {
        "producto": "puntuacion_producto",
        "servicio": "puntuacion_servicio",
        "delivery": "puntuacion_delivery"
    }
    campo_db = campos_validos.get(categoria)
    if not campo_db:
        return
    conn = get_connection()
    c = conn.cursor()
    c.execute("SELECT id FROM evaluaciones WHERE numero_orden = ?", (numero_orden,))
    if c.fetchone():
        conn.execute(f"UPDATE evaluaciones SET {campo_db} = ? WHERE numero_orden = ?",
                     (puntuacion, numero_orden))
    else:
        conn.execute(
            f"INSERT INTO evaluaciones (numero_orden, telegram_cliente, {campo_db}) VALUES (?, ?, ?)",
            (numero_orden, telegram_cliente, puntuacion)
        )
    conn.commit()
    conn.close()

def agregar_resena(numero_orden, resena):
    conn = get_connection()
    conn.execute("UPDATE evaluaciones SET resena = ? WHERE numero_orden = ?",
                 (resena, numero_orden))
    conn.commit()
    conn.close()

def get_evaluacion(numero_orden):
    conn = get_connection()
    c = conn.cursor()
    c.execute("SELECT * FROM evaluaciones WHERE numero_orden = ?", (numero_orden,))
    row = c.fetchone()
    conn.close()
    return dict(row) if row else None


# ─────────────────────────────────────────────
# FUNCIONES — horarios
# ─────────────────────────────────────────────

def get_horarios():
    orden = ["lunes","martes","miercoles","jueves","viernes","sabado","domingo","feriado"]
    conn = get_connection()
    c = conn.cursor()
    c.execute("SELECT * FROM horarios ORDER BY id")
    rows = [dict(r) for r in c.fetchall()]
    conn.close()
    rows.sort(key=lambda x: orden.index(x["dia"]) if x["dia"] in orden else 99)
    return rows

def get_horario_dia(dia):
    conn = get_connection()
    c = conn.cursor()
    c.execute("SELECT * FROM horarios WHERE dia = ?", (dia.lower(),))
    row = c.fetchone()
    conn.close()
    return dict(row) if row else None

def actualizar_horario(dia, hora_apertura, hora_cierre, modificado_por):
    from datetime import datetime
    conn = get_connection()
    c = conn.cursor()
    c.execute("SELECT id FROM horarios WHERE dia = ?", (dia.lower(),))
    if not c.fetchone():
        conn.close()
        return False
    conn.execute(
        "UPDATE horarios SET hora_apertura=?, hora_cierre=?, modificado_por=?, fecha_modificacion=? WHERE dia=?",
        (hora_apertura, hora_cierre, str(modificado_por), datetime.now().isoformat(), dia.lower())
    )
    conn.commit()
    conn.close()
    return True


# ─────────────────────────────────────────────
# FUNCIONES — sabores_config
# ─────────────────────────────────────────────

CATEGORIAS_CON_SABORES = {"granizado", "jugo", "batido"}


def get_sabores(categoria: str, solo_activos: bool = True):
    conn = get_connection()
    c = conn.cursor()
    if solo_activos:
        c.execute(
            "SELECT sabor FROM sabores_config WHERE categoria=? AND activo=1 ORDER BY sabor",
            (categoria,)
        )
        rows = [r["sabor"] for r in c.fetchall()]
    else:
        c.execute(
            "SELECT sabor, activo FROM sabores_config WHERE categoria=? ORDER BY activo DESC, sabor",
            (categoria,)
        )
        rows = [dict(r) for r in c.fetchall()]
    conn.close()
    return rows


def get_sabores_todos() -> dict:
    conn = get_connection()
    c = conn.cursor()
    c.execute(
        "SELECT categoria, sabor FROM sabores_config WHERE activo=1 ORDER BY categoria, sabor"
    )
    rows = c.fetchall()
    conn.close()
    resultado = {}
    for r in rows:
        resultado.setdefault(r["categoria"], []).append(r["sabor"])
    return resultado


def insertar_sabor(categoria: str, sabor: str, creado_por: str = None) -> bool:
    from datetime import datetime
    if categoria not in CATEGORIAS_CON_SABORES:
        return False
    conn = get_connection()
    try:
        conn.execute(
            "INSERT INTO sabores_config (categoria, sabor, activo, modificado_por, fecha_modificacion) VALUES (?,?,1,?,?)",
            (categoria, sabor.strip(),
             str(creado_por) if creado_por else None,
             datetime.now().isoformat())
        )
        conn.commit()
        return True
    except Exception:
        return False
    finally:
        conn.close()


def actualizar_sabor_nombre(categoria: str, sabor_actual: str,
                             nuevo_nombre: str, modificado_por: str = None) -> bool:
    from datetime import datetime
    conn = get_connection()
    c = conn.cursor()
    c.execute("SELECT id FROM sabores_config WHERE categoria=? AND sabor=?",
              (categoria, sabor_actual))
    if not c.fetchone():
        conn.close()
        return False
    c.execute("SELECT id FROM sabores_config WHERE categoria=? AND sabor=?",
              (categoria, nuevo_nombre.strip()))
    if c.fetchone():
        conn.close()
        return False
    conn.execute(
        "UPDATE sabores_config SET sabor=?, modificado_por=?, fecha_modificacion=? WHERE categoria=? AND sabor=?",
        (nuevo_nombre.strip(),
         str(modificado_por) if modificado_por else None,
         datetime.now().isoformat(),
         categoria, sabor_actual)
    )
    conn.commit()
    conn.close()
    return True


def toggle_sabor(categoria: str, sabor: str,
                 activo: bool, modificado_por: str = None) -> bool:
    from datetime import datetime
    conn = get_connection()
    c = conn.cursor()
    c.execute("SELECT id FROM sabores_config WHERE categoria=? AND sabor=?",
              (categoria, sabor))
    if not c.fetchone():
        conn.close()
        return False
    conn.execute(
        "UPDATE sabores_config SET activo=?, modificado_por=?, fecha_modificacion=? WHERE categoria=? AND sabor=?",
        (1 if activo else 0,
         str(modificado_por) if modificado_por else None,
         datetime.now().isoformat(),
         categoria, sabor)
    )
    conn.commit()
    conn.close()
    return True


# ─────────────────────────────────────────────
# FUNCIONES — repartidores
# ─────────────────────────────────────────────

def registrar_repartidor(telegram_id, nombre, vehiculo=None, placa=None):
    conn = get_connection()
    c = conn.cursor()
    c.execute("SELECT id FROM repartidores WHERE telegram_id=?", (str(telegram_id),))
    if c.fetchone():
        conn.execute(
            "UPDATE repartidores SET disponible=1, nombre=?, vehiculo=?, placa=? WHERE telegram_id=?",
            (nombre, vehiculo, placa, str(telegram_id))
        )
    else:
        conn.execute(
            "INSERT INTO repartidores (telegram_id, nombre, vehiculo, placa) VALUES (?,?,?,?)",
            (str(telegram_id), nombre, vehiculo, placa)
        )
    conn.commit()
    conn.close()
    return True

def get_repartidor(telegram_id):
    conn = get_connection()
    c = conn.cursor()
    c.execute("SELECT * FROM repartidores WHERE telegram_id=?", (str(telegram_id),))
    row = c.fetchone()
    conn.close()
    return dict(row) if row else None

def get_repartidores_disponibles():
    conn = get_connection()
    c = conn.cursor()
    c.execute("SELECT * FROM repartidores WHERE disponible=1 ORDER BY entregas_activas ASC")
    rows = [dict(r) for r in c.fetchall()]
    conn.close()
    return rows

def actualizar_disponibilidad_repartidor(telegram_id, disponible):
    conn = get_connection()
    conn.execute("UPDATE repartidores SET disponible=? WHERE telegram_id=?",
                 (1 if disponible else 0, str(telegram_id)))
    conn.commit()
    conn.close()

def incrementar_entregas_activas(telegram_id, delta=1):
    conn = get_connection()
    conn.execute(
        "UPDATE repartidores SET entregas_activas=MAX(0, entregas_activas+?) WHERE telegram_id=?",
        (delta, str(telegram_id))
    )
    conn.commit()
    conn.close()

# Alias semánticamente más claro — usado por module_delivery.py
cambiar_carga_delivery = incrementar_entregas_activas


# ─────────────────────────────────────────────
# FUNCIONES — entregas
# ─────────────────────────────────────────────

def crear_entrega(numero_orden, telegram_delivery, direccion, lat=None, lon=None):
    conn = get_connection()
    try:
        conn.execute(
            "INSERT INTO entregas (numero_orden, telegram_delivery, direccion_cliente, ubicacion_lat, ubicacion_lon) VALUES (?,?,?,?,?)",
            (numero_orden, str(telegram_delivery), direccion, lat, lon)
        )
        conn.commit()
        return True
    except Exception as e:
        logger.error(f"[DB] Error creando entrega: {e}")
        return False
    finally:
        conn.close()

def actualizar_estado_entrega(numero_orden, nuevo_estado, precio=None):
    from datetime import datetime
    conn = get_connection()
    if nuevo_estado in ("entregado", "entregada"):
        conn.execute("UPDATE entregas SET estado=?, fecha_entrega=? WHERE numero_orden=?",
                     (nuevo_estado, datetime.now().isoformat(), numero_orden))
    elif precio is not None:
        conn.execute("UPDATE entregas SET estado=?, precio_delivery=? WHERE numero_orden=?",
                     (nuevo_estado, precio, numero_orden))
    else:
        conn.execute("UPDATE entregas SET estado=? WHERE numero_orden=?",
                     (nuevo_estado, numero_orden))
    conn.commit()
    conn.close()

def get_entrega(numero_orden):
    conn = get_connection()
    c = conn.cursor()
    c.execute("SELECT * FROM entregas WHERE numero_orden=?", (numero_orden,))
    row = c.fetchone()
    conn.close()
    return dict(row) if row else None


def crear_o_actualizar_entrega(numero_orden: str, telegram_delivery: str,
                                precio: float, direccion: str,
                                lat: float = None, lon: float = None) -> bool:
    conn = get_connection()
    try:
        c = conn.cursor()
        c.execute("SELECT id FROM entregas WHERE numero_orden = ?", (numero_orden,))
        existe = c.fetchone()
        if existe:
            conn.execute(
                """UPDATE entregas SET telegram_delivery = ?, precio_delivery = ?,
                   direccion_cliente = ?, ubicacion_lat = ?, ubicacion_lon = ?,
                   estado = 'asignada'
                   WHERE numero_orden = ?""",
                (str(telegram_delivery), precio, direccion, lat, lon, numero_orden)
            )
        else:
            conn.execute(
                """INSERT INTO entregas
                   (numero_orden, telegram_delivery, precio_delivery,
                    direccion_cliente, ubicacion_lat, ubicacion_lon, estado)
                   VALUES (?, ?, ?, ?, ?, ?, 'asignada')""",
                (numero_orden, str(telegram_delivery), precio, direccion, lat, lon)
            )
        conn.commit()
        return True
    except Exception as e:
        logger.error(f"[DB] Error en crear_o_actualizar_entrega: {e}")
        return False
    finally:
        conn.close()


def actualizar_ubicacion_delivery(numero_orden: str, lat: float, lon: float) -> bool:
    """
    Actualiza la posición actual del repartidor durante una entrega activa.

    Llamada desde handler_media.py cada vez que el delivery comparte o actualiza
    su ubicación en tiempo real (live location de Telegram).
    Los datos se leen en /estado para mostrar el enlace de Google Maps actualizado.

    Solo actualiza si la entrega está en estado activo (no 'entregado' ni 'cancelado').
    Retorna True si se actualizó algún registro, False en caso contrario.
    """
    from datetime import datetime
    conn = get_connection()
    try:
        conn.execute(
            """UPDATE entregas
               SET delivery_lat_actual = ?,
                   delivery_lon_actual = ?,
                   delivery_ubicacion_ts = ?
               WHERE numero_orden = ?
                 AND estado NOT IN ('entregado', 'cancelado')""",
            (lat, lon, datetime.now().isoformat(), numero_orden)
        )
        conn.commit()
        cambios = conn.total_changes
        if cambios > 0:
            logger.debug(
                f"[DB] Ubicación delivery actualizada → orden={numero_orden} "
                f"lat={lat:.6f} lon={lon:.6f}"
            )
        return cambios > 0
    except Exception as e:
        logger.error(f"[DB] Error actualizando ubicación delivery: {e}")
        return False
    finally:
        conn.close()


def pre_guardar_ubicacion_entrega(numero_orden: str, direccion: str,
                                   lat: float, lon: float) -> None:
    conn = get_connection()
    try:
        c = conn.cursor()
        c.execute("SELECT id FROM entregas WHERE numero_orden = ?", (numero_orden,))
        existe = c.fetchone()
        if existe:
            conn.execute(
                "UPDATE entregas SET direccion_cliente = ?, "
                "ubicacion_lat = ?, ubicacion_lon = ? WHERE numero_orden = ?",
                (direccion, lat, lon, numero_orden)
            )
        else:
            conn.execute(
                "INSERT INTO entregas (numero_orden, direccion_cliente, "
                "ubicacion_lat, ubicacion_lon, estado) VALUES (?, ?, ?, ?, 'pendiente')",
                (numero_orden, direccion, lat, lon)
            )
        conn.commit()
        logger.debug(f"[DB] Ubicación pre-guardada para orden {numero_orden}: lat={lat:.6f}, lon={lon:.6f}")
    except Exception as e:
        logger.error(f"[DB] Error pre-guardando ubicación: {e}")
    finally:
        conn.close()


# ─────────────────────────────────────────────
# FUNCIONES — productos_config
# ─────────────────────────────────────────────

def get_productos_config(solo_activos=True):
    conn = get_connection()
    c = conn.cursor()
    if solo_activos:
        c.execute("SELECT * FROM productos_config WHERE activo=1 ORDER BY categoria, nombre")
    else:
        c.execute("SELECT * FROM productos_config ORDER BY categoria, nombre")
    rows = [dict(r) for r in c.fetchall()]
    conn.close()
    return rows

def get_producto_config(codigo):
    conn = get_connection()
    c = conn.cursor()
    c.execute("SELECT * FROM productos_config WHERE codigo=?", (codigo,))
    row = c.fetchone()
    conn.close()
    return dict(row) if row else None

def actualizar_precio_producto(codigo, precio, por):
    return actualizar_campo_producto(codigo, "precio", precio, por)

def actualizar_descripcion_producto(codigo, desc, por):
    return actualizar_campo_producto(codigo, "descripcion", desc, por)

def activar_desactivar_producto(codigo, activo, por):
    return actualizar_campo_producto(codigo, "activo", 1 if activo else 0, por)


def actualizar_campo_producto(codigo, campo, valor, modificado_por=None):
    campos_validos = {
        "nombre", "precio", "descripcion", "costo_produccion",
        "tiempo_preparacion", "imagen_path", "activo", "categoria"
    }
    if campo not in campos_validos:
        return False
    from datetime import datetime
    conn = get_connection()
    c = conn.cursor()
    c.execute("SELECT id FROM productos_config WHERE codigo=?", (codigo,))
    if not c.fetchone():
        conn.close()
        return False
    conn.execute(
        f"UPDATE productos_config SET {campo}=?, modificado_por=?, fecha_modificacion=? WHERE codigo=?",
        (valor, str(modificado_por) if modificado_por else None,
         datetime.now().isoformat(), codigo)
    )
    conn.commit()
    conn.close()
    return True


def insertar_producto_nuevo(nombre, categoria, precio, descripcion="",
                             costo_produccion=0.0, tiempo_preparacion=0,
                             imagen_path=None, activo=True, creado_por=None,
                             grupo=None):
    from datetime import datetime
    grupo_final = grupo or categoria
    codigo_base = _generar_codigo(nombre, categoria)
    codigo = codigo_base
    conn = get_connection()
    c = conn.cursor()
    c.execute("SELECT id FROM productos_config WHERE codigo=?", (codigo,))
    if c.fetchone():
        sufijo = 2
        while True:
            codigo = f"{codigo_base}_{sufijo}"
            c.execute("SELECT id FROM productos_config WHERE codigo=?", (codigo,))
            if not c.fetchone():
                break
            sufijo += 1
    try:
        conn.execute(
            """INSERT INTO productos_config
               (codigo, nombre, precio, descripcion, categoria, grupo,
                costo_produccion, tiempo_preparacion, imagen_path, activo,
                modificado_por, fecha_modificacion)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
            (codigo, nombre.strip(), precio, descripcion.strip(),
             categoria, grupo_final,
             costo_produccion, tiempo_preparacion, imagen_path,
             1 if activo else 0,
             str(creado_por) if creado_por else None,
             datetime.now().isoformat())
        )
        conn.commit()
        return codigo
    except Exception as e:
        logger.error(f"[DB] Error insertando producto: {e}")
        return None
    finally:
        conn.close()


def actualizar_campo_usuario(telegram_id, campo, valor, modificado_por=None):
    campos_validos = {"nombre", "telefono", "direccion", "rol", "activo", "cedula"}
    if campo not in campos_validos:
        return False
    conn = get_connection()
    c = conn.cursor()
    c.execute("SELECT id FROM usuarios WHERE telegram_id=?", (str(telegram_id),))
    if not c.fetchone():
        conn.close()
        return False
    conn.execute(f"UPDATE usuarios SET {campo}=? WHERE telegram_id=?",
                 (valor, str(telegram_id)))
    conn.commit()
    conn.close()
    return True


def sincronizar_productos_desde_menu(menu_path=None):
    """Herramienta de migración legacy — mantener para compatibilidad."""
    from config import MEDIA_PATH
    ruta = menu_path or str(Path(__file__).resolve().parent.parent / 'data' / 'menu.json')
    if not os.path.exists(ruta):
        logger.info(f"[DB] menu.json no encontrado en {ruta}. Nada que migrar.")
        return 0
    with open(ruta, "r", encoding="utf-8") as f:
        menu = json.load(f)
    conn = get_connection()
    c = conn.cursor()
    insertados = 0
    categorias = menu.get("categorias", menu)
    for cat_key, cat_data in categorias.items():
        if isinstance(cat_data, list):
            productos_lista = cat_data
        elif isinstance(cat_data, dict) and "productos" in cat_data:
            productos_lista = cat_data["productos"]
        else:
            continue
        for p in productos_lista:
            codigo = (p.get("id") or p.get("codigo") or
                      _generar_codigo(p.get("nombre", ""), cat_key))
            c.execute("SELECT id FROM productos_config WHERE codigo=?", (codigo,))
            if c.fetchone():
                conn.execute(
                    "UPDATE productos_config SET grupo=? WHERE codigo=? AND (grupo IS NULL OR grupo='')",
                    (cat_key, codigo)
                )
                continue
            categoria = p.get("categoria") or cat_key
            conn.execute(
                """INSERT INTO productos_config
                   (codigo, nombre, precio, descripcion, categoria, grupo, activo)
                   VALUES (?,?,?,?,?,?,?)""",
                (codigo, p.get("nombre", ""), p.get("precio", 0),
                 p.get("descripcion", ""), categoria, cat_key,
                 1 if p.get("disponible", True) else 0)
            )
            insertados += 1
    conn.commit()
    conn.close()
    logger.info(f"[DB] Migración desde menu.json: {insertados} productos nuevos insertados.")
    return insertados


def _generar_codigo(nombre, categoria):
    import re
    base = f"{categoria}_{nombre}".lower()
    base = re.sub(r'[^a-z0-9_]', '_', base)
    base = re.sub(r'_+', '_', base).strip('_')
    return base[:40]


# ─────────────────────────────────────────────
# FUNCIONES — direcciones_clientes
#
# Sistema de múltiples direcciones de entrega por cliente.
# Cada dirección se numera automáticamente (1, 2, 3...).
# Las coordenadas GPS se guardan la primera vez que el cliente
# comparte su ubicación para esa dirección y se reusan en pedidos futuros.
# Nunca se borran — se desactivan con activo=0.
# ─────────────────────────────────────────────

def get_direcciones_cliente(telegram_id: str) -> list:
    """
    Retorna todas las direcciones activas del cliente, ordenadas por número.
    Cada elemento es un dict con: id, numero, nombre, direccion,
    ubicacion_lat, ubicacion_lon, activo.
    """
    conn = get_connection()
    c = conn.cursor()
    c.execute(
        "SELECT * FROM direcciones_clientes WHERE telegram_id=? AND activo=1 ORDER BY numero",
        (str(telegram_id),)
    )
    rows = [dict(r) for r in c.fetchall()]
    conn.close()
    return rows


def get_direccion_cliente(dir_id: int) -> dict:
    """Obtiene una dirección específica por su id. Retorna dict o None."""
    conn = get_connection()
    c = conn.cursor()
    c.execute("SELECT * FROM direcciones_clientes WHERE id=?", (dir_id,))
    row = c.fetchone()
    conn.close()
    return dict(row) if row else None


def guardar_direccion_cliente(telegram_id: str, direccion: str,
                               lat: float = None, lon: float = None) -> int:
    """
    Guarda una nueva dirección de entrega para el cliente.
    Asigna automáticamente el siguiente número disponible
    (Dirección 1, Dirección 2, etc.).
    Retorna el id de la nueva dirección, o None si falló.
    """
    conn = get_connection()
    c = conn.cursor()
    c.execute(
        "SELECT COALESCE(MAX(numero), 0) AS ultimo FROM direcciones_clientes WHERE telegram_id=?",
        (str(telegram_id),)
    )
    ultimo = c.fetchone()["ultimo"]
    nuevo_numero = ultimo + 1
    nombre = f"Dirección {nuevo_numero}"
    try:
        conn.execute(
            """INSERT INTO direcciones_clientes
               (telegram_id, numero, nombre, direccion, ubicacion_lat, ubicacion_lon)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (str(telegram_id), nuevo_numero, nombre, direccion.strip(), lat, lon)
        )
        conn.commit()
        # Recuperar el id generado
        c.execute(
            "SELECT id FROM direcciones_clientes WHERE telegram_id=? AND numero=?",
            (str(telegram_id), nuevo_numero)
        )
        row = c.fetchone()
        return row["id"] if row else None
    except Exception as e:
        logger.error(f"[DB] Error guardando dirección: {e}")
        return None
    finally:
        conn.close()


def actualizar_ubicacion_direccion(dir_id: int, lat: float, lon: float) -> bool:
    """
    Actualiza las coordenadas GPS de una dirección existente.
    Se llama desde handle_ubicacion() en main_bot.py después de que
    el cliente comparte su ubicación por primera vez para esa dirección.
    """
    conn = get_connection()
    try:
        conn.execute(
            "UPDATE direcciones_clientes SET ubicacion_lat=?, ubicacion_lon=? WHERE id=?",
            (lat, lon, dir_id)
        )
        conn.commit()
        return True
    except Exception as e:
        logger.error(f"[DB] Error actualizando ubicación de dirección: {e}")
        return False
    finally:
        conn.close()


def migrar_direccion_legacy(telegram_id: str) -> bool:
    """
    Migración automática de dirección única a múltiples direcciones.

    Si el cliente tiene una dirección en usuarios.direccion pero no tiene
    registros en direcciones_clientes, crea el primer registro migrando
    los datos existentes (incluyendo coordenadas GPS si las tiene).

    Llamada desde solicitar_datos_domicilio() en main_bot.py.
    Retorna True si se migró algo, False si no había nada que migrar
    o si la migración ya fue realizada anteriormente.

    Esta función garantiza que clientes existentes no pierdan su historial
    de direcciones al actualizar el sistema.
    """
    conn = get_connection()
    c = conn.cursor()

    # Si ya tiene registros en la nueva tabla → ya fue migrado
    c.execute(
        "SELECT COUNT(*) as cnt FROM direcciones_clientes WHERE telegram_id=?",
        (str(telegram_id),)
    )
    if c.fetchone()["cnt"] > 0:
        conn.close()
        return False

    # Buscar dirección legacy en usuarios
    c.execute(
        "SELECT direccion, ubicacion_lat, ubicacion_lon FROM usuarios WHERE telegram_id=?",
        (str(telegram_id),)
    )
    u = c.fetchone()
    conn.close()

    if not u or not u["direccion"]:
        return False  # No hay nada que migrar

    # Migrar a nueva tabla preservando GPS si existe
    nuevo_id = guardar_direccion_cliente(
        str(telegram_id),
        u["direccion"],
        u["ubicacion_lat"],
        u["ubicacion_lon"]
    )
    if nuevo_id:
        logger.info(f"[DB] Dirección legacy migrada para {telegram_id} → ID {nuevo_id}: {u['direccion'][:50]}")
        return True
    return False


# ─────────────────────────────────────────────
# FUNCIONES — sesiones_activas
#
# Persistencia del estado de conversación entre reinicios del bot.
# Permite que un cliente en medio de un pedido pueda retomar el flujo
# exactamente donde lo dejó si el bot se reinicia.
#
# DISEÑO:
#   guardar_sesion()          → UPSERT en cada cambio de estado significativo
#   get_sesion()              → lee el último estado; ignora sesiones >24h
#   eliminar_sesion()         → llamada desde nueva_sesion() en flow_manager.py
#   get_historial_conversacion() → últimos N mensajes en formato Groq
#
# NOTA: eliminar_sesion() es la ÚNICA función en este módulo que borra datos.
# Las sesiones son temporales y no forman parte de la auditoría del negocio.
# ─────────────────────────────────────────────

def guardar_sesion(telegram_id: str, estado: str, pedido_tmp_json: str) -> None:
    """
    Guarda o actualiza el estado de sesión del cliente (UPSERT).
    Se llama desde _guardar_sesion_bd() en flow_manager.py en cada cambio
    de estado que vale la pena persistir (_ESTADOS_PERSISTIBLES).
    """
    from datetime import datetime
    conn = get_connection()
    try:
        conn.execute(
            """INSERT OR REPLACE INTO sesiones_activas
               (telegram_id, estado, pedido_tmp, actualizado)
               VALUES (?, ?, ?, ?)""",
            (str(telegram_id), estado,
             pedido_tmp_json or "{}",
             datetime.now().isoformat())
        )
        conn.commit()
    except Exception as e:
        logger.error(f"[DB] Error guardando sesión para {telegram_id}: {e}")
    finally:
        conn.close()


def get_sesion(telegram_id: str) -> dict | None:
    """
    Recupera el estado de sesión guardado.
    Retorna dict con 'estado' y 'pedido_tmp', o None si:
      - No existe el registro
      - El registro tiene más de 24 horas (flujo expirado)
    """
    from datetime import datetime, timedelta
    conn = get_connection()
    c = conn.cursor()
    try:
        c.execute(
            "SELECT estado, pedido_tmp, actualizado FROM sesiones_activas WHERE telegram_id = ?",
            (str(telegram_id),)
        )
        row = c.fetchone()
        if not row:
            return None
        # Ignorar sesiones muy antiguas — el flujo ya expiró naturalmente
        try:
            actualizado = datetime.fromisoformat(row["actualizado"])
            if datetime.now() - actualizado > timedelta(hours=24):
                logger.info(f"[DB] Sesión de {telegram_id} expirada (>24h), ignorando.")
                return None
        except Exception:
            pass  # timestamp malformado: igual retornamos la sesión
        return {
            "estado":     row["estado"],
            "pedido_tmp": row["pedido_tmp"] or "{}",
        }
    except Exception as e:
        logger.error(f"[DB] Error leyendo sesión de {telegram_id}: {e}")
        return None
    finally:
        conn.close()


def eliminar_sesion(telegram_id: str) -> None:
    """
    Elimina la sesión persistida del cliente.
    Se llama desde nueva_sesion() en flow_manager.py cuando el cliente
    inicia un pedido nuevo o escribe /start.
    Es la única función que elimina datos en este módulo.
    """
    conn = get_connection()
    try:
        conn.execute(
            "DELETE FROM sesiones_activas WHERE telegram_id = ?",
            (str(telegram_id),)
        )
        conn.commit()
    except Exception as e:
        logger.error(f"[DB] Error eliminando sesión de {telegram_id}: {e}")
    finally:
        conn.close()


def get_historial_conversacion(telegram_id: str, limite: int = 6) -> list:
    """
    Recupera los últimos N mensajes de la tabla conversaciones y los convierte
    al formato que espera Groq: [{role: "user"/"assistant", content: str}, ...]

    Usado por _restaurar_sesion_si_necesario() en flow_manager.py para
    reconstituir el historial en memoria después de un reinicio del bot.

    Los mensajes se recuperan en DESC para tomar los más recientes y luego
    se invierten para entregarlos en orden cronológico (el que espera Groq).
    """
    conn = get_connection()
    c = conn.cursor()
    try:
        c.execute(
            """SELECT mensaje, es_bot FROM conversaciones
               WHERE telegram_id = ?
               ORDER BY id DESC
               LIMIT ?""",
            (str(telegram_id), limite)
        )
        rows = c.fetchall()
    except Exception as e:
        logger.error(f"[DB] Error leyendo historial de {telegram_id}: {e}")
        return []
    finally:
        conn.close()

    # Revertir a orden cronológico (más antiguo primero)
    historial = []
    for row in reversed(rows):
        role = "assistant" if row["es_bot"] else "user"
        historial.append({"role": role, "content": row["mensaje"]})
    return historial


if __name__ == '__main__':
    init_database()
    print("\nSabores:")
    for cat, sabores in get_sabores_todos().items():
        print(f"  {cat}: {', '.join(sabores)}")
