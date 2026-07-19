# module_menu.py — Gestión del menú RODAVI BAR
# 100% desde BD — sin dependencia de menu.json
#
# Fuentes de datos:
#   productos_config  → productos, precios, descripciones, grupos, imágenes
#   sabores_config    → sabores por categoría (granizado, jugo, batido)
#   horarios          → horarios de apertura/cierre
#
# Constantes importadas desde module_database:
#   GRUPOS_MENU_ORDEN   → orden y nombres de secciones del menú
#   GRUPOS_CON_SABORES  → grupos que tienen sabores gestionables

import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from modules.module_database import (
    get_connection,
    get_productos_config,
    get_producto_config,
    get_sabores,
    get_sabores_todos,
    get_horarios,
    GRUPOS_MENU_ORDEN,
    GRUPOS_CON_SABORES,
)


# ─────────────────────────────────────────────
# MAPEOS DE COMPATIBILIDAD
# ─────────────────────────────────────────────

# Cuando un producto tiene grupo=NULL en la BD (transición desde sistema anterior),
# su categoría se usa para deducir el grupo correcto.
_CAT_TO_GRUPO_FALLBACK = {
    "michelada":       "micheladas_clasicas",   # sin grupo → va a clásicas
    "granizado":       "granizados",
    "jugo":            "jugos",
    "batido":          "batidos",
    "bebida_caliente": "bebidas_calientes",
    "empanada":        "empanadas",
    "tostada":         "tostadas",
}

# Para consultar la tabla sabores_config necesitamos la categoría BD (singular),
# no el nombre del grupo (plural). Este mapa cubre el caso en que la query
# no encuentra ningún producto con ese grupo (BD aún sin backfill).
_GRUPO_A_CAT = {
    "granizados":      "granizado",
    "jugos":           "jugo",
    "batidos":         "batido",
}

# Emoji representativo de cada grupo — usado SOLO en el resumen de grupos
# (get_menu_grupos_para_ia). Grupos no listados aquí usan un emoji genérico.
_EMOJI_GRUPO = {
    "cocteles":              "🍸",
    "micheladas_clasicas":   "🍺",
    "micheladas_especiales": "🌟",
    "granizados":            "❄️",
    "jugos":                 "🥤",
    "batidos":               "🥛",
    "bebidas_calientes":     "☕",
    "empanadas":             "🥟",
    "tostadas":              "🍞",
}


# ─────────────────────────────────────────────
# HELPERS INTERNOS
# ─────────────────────────────────────────────

def _agrupar_productos(solo_activos: bool = True) -> dict:
    """
    Devuelve un dict {grupo: [productos]} ordenado según GRUPOS_MENU_ORDEN.
    Cada producto es el dict completo de productos_config.
    Cuando grupo=NULL usa _CAT_TO_GRUPO_FALLBACK para mantener el orden correcto.
    """
    productos = get_productos_config(solo_activos=solo_activos)
    agrupado = {}
    for p in productos:
        grupo = (p.get("grupo") or
                 _CAT_TO_GRUPO_FALLBACK.get(p.get("categoria", ""), "otros"))
        agrupado.setdefault(grupo, []).append(p)
    # Ordenar según GRUPOS_MENU_ORDEN; grupos desconocidos al final
    orden = [g for g, _ in GRUPOS_MENU_ORDEN]
    resultado = {}
    for g in orden:
        if g in agrupado:
            resultado[g] = agrupado[g]
    for g, prods in agrupado.items():
        if g not in resultado:
            resultado[g] = prods
    return resultado


def _nombre_grupo(grupo: str) -> str:
    """Devuelve el nombre legible de un grupo."""
    for g, nombre in GRUPOS_MENU_ORDEN:
        if g == grupo:
            return nombre
    return grupo.replace("_", " ").upper()


def _categoria_de_grupo(grupo: str) -> str:
    """
    Devuelve la categoría BD del primer producto de un grupo.
    Usado para consultar sabores_config (granizado, jugo, batido).
    Fallback: _GRUPO_A_CAT cubre el caso en que los productos aún no tienen
    el campo grupo seteado (transición desde sistema anterior).
    """
    conn = get_connection()
    c = conn.cursor()
    c.execute(
        "SELECT categoria FROM productos_config WHERE grupo=? AND activo=1 LIMIT 1",
        (grupo,)
    )
    row = c.fetchone()
    conn.close()
    if row:
        return row["categoria"]
    # Fallback: si la query no encontró nada, el campo grupo aún está en NULL
    # en la BD. Usamos el mapeo directo para obtener la categoría correcta.
    return _GRUPO_A_CAT.get(grupo, grupo)


def _formato_grupo_cliente(grupo: str, productos: list) -> str:
    """
    Formatea una sección del menú para el cliente.
    - Grupos con sabores: línea compacta de tamaños/precios + sabores activos.
    - Resto: lista cada producto con nombre y precio.
    """
    lineas = [f"*{_nombre_grupo(grupo)}*"]

    if grupo in GRUPOS_CON_SABORES:
        opciones = []
        for p in productos:
            corto = p["nombre"]
            for pref in ["Granizado ", "Jugo ", "Batido "]:
                corto = corto.replace(pref, "")
            opciones.append(f"{corto} ${p['precio']:.2f}")
        lineas.append("  " + " | ".join(opciones))
        categoria = _categoria_de_grupo(grupo)
        sabores_activos = get_sabores(categoria, solo_activos=True)       # lista de strings
        todos           = get_sabores(categoria, solo_activos=False)      # lista de dicts
        sabores_inactivos = [
            s["sabor"] for s in todos
            if isinstance(s, dict) and not s["activo"]
        ]
        if sabores_activos:
            lineas.append("  Sabores: " + ", ".join(sabores_activos))
        if sabores_inactivos:
            lineas.append("  Agotados hoy: " + ", ".join(s + " ❌" for s in sabores_inactivos))
    else:
        for p in productos:
            lineas.append(f"  • {p['nombre']} — *${p['precio']:.2f}*")

    return "\n".join(lineas)


def _texto_horarios() -> str:
    """Genera el bloque de horarios desde la BD."""
    horarios = get_horarios()
    if not horarios:
        return "Lun-Jue y Dom: 14:00 - 22:00\nVie, Sáb y Feriados: 14:00 - 00:00"

    orden_dia = ["lunes","martes","miercoles","jueves","viernes","sabado","domingo","feriado"]
    grupos_h: dict = {}
    for h in sorted(horarios, key=lambda x: orden_dia.index(x["dia"]) if x["dia"] in orden_dia else 99):
        if not h.get("activo", 1):
            continue
        clave = f"{h['hora_apertura']} - {h['hora_cierre']}"
        grupos_h.setdefault(clave, []).append(h["dia"].capitalize())

    ABREV = {
        "Lunes":"Lun","Martes":"Mar","Miercoles":"Mié",
        "Jueves":"Jue","Viernes":"Vie","Sabado":"Sáb",
        "Domingo":"Dom","Feriado":"Feriados",
    }
    lineas = []
    for horario, dias in grupos_h.items():
        abrevs = [ABREV.get(d, d) for d in dias]
        lineas.append(f"{', '.join(abrevs)}: {horario}")
    return "\n".join(lineas)


# ─────────────────────────────────────────────
# API PÚBLICA
# ─────────────────────────────────────────────

def get_menu_texto() -> str:
    """
    Menú completo en texto para enviar al cliente por Telegram.
    Lee 100% desde la BD.
    """
    agrupado = _agrupar_productos(solo_activos=True)
    texto  = "🍺 *MENÚ RODAVI BAR*\n"
    texto += "━━━━━━━━━━━━━━━━━━━━━\n\n"
    for grupo, productos in agrupado.items():
        texto += _formato_grupo_cliente(grupo, productos) + "\n\n"
    texto += "━━━━━━━━━━━━━━━━━━━━━\n"
    texto += "⏰ *Horario:*\n"
    texto += _texto_horarios()
    return texto


def get_menu_categoria_texto(categoria_busqueda: str) -> str:
    """
    Devuelve el menú de una categoría o grupo específico.
    Acepta tanto la clave del grupo ('micheladas_clasicas') como
    palabras clave del cliente ('micheladas', 'granizados', 'jugos', etc.).
    Devuelve cadena vacía si no encuentra nada.
    """
    busqueda = categoria_busqueda.lower().strip()
    agrupado = _agrupar_productos(solo_activos=True)

    for grupo, productos in agrupado.items():
        nombre = _nombre_grupo(grupo).lower()
        if busqueda in grupo or busqueda in nombre:
            return _formato_grupo_cliente(grupo, productos)
    return ""


def buscar_producto(nombre_busqueda: str) -> list:
    """
    Busca productos por nombre o descripción.
    Devuelve lista de dicts (formato productos_config).
    Lee 100% desde la BD.
    """
    busqueda = nombre_busqueda.lower().strip()
    conn = get_connection()
    c = conn.cursor()
    c.execute(
        """SELECT * FROM productos_config
           WHERE activo=1
             AND (LOWER(nombre) LIKE ? OR LOWER(descripcion) LIKE ?)
           ORDER BY grupo, nombre""",
        (f"%{busqueda}%", f"%{busqueda}%")
    )
    rows = [dict(r) for r in c.fetchall()]
    conn.close()
    return rows


def get_producto_por_id(producto_id: str) -> dict:
    """
    Obtiene un producto por su código (id).
    Devuelve dict o None. Lee 100% desde la BD.
    """
    return get_producto_config(producto_id)


def get_menu_para_ia() -> str:
    """Alias mantenido por compatibilidad con module_ai_waiter.py."""
    return get_menu_texto_para_ia()


def get_menu_texto_para_ia() -> str:
    """
    Genera el texto del menú para inyectar al contexto de la IA (Groq).

    Para grupos con sabores:
      - Muestra tamaños/bases con sus precios.
      - Lista los sabores ACTIVOS que el cliente puede pedir.
      - Lista los sabores INACTIVOS para que la IA sepa que existen
        pero no están disponibles hoy.
    Para el resto: lista cada producto con nombre y precio.
    Lee 100% desde la BD.
    """
    agrupado = _agrupar_productos(solo_activos=True)

    try:
        sabores_activos = get_sabores_todos()
        sabores_inactivos: dict = {}
        for cat in ["granizado", "jugo", "batido"]:
            todos = get_sabores(cat, solo_activos=False)
            inact = [s["sabor"] for s in todos if not s["activo"]]
            if inact:
                sabores_inactivos[cat] = inact
    except Exception:
        sabores_activos  = {}
        sabores_inactivos = {}

    lineas = ["MENU RODAVI BAR:\n"]

    for grupo, productos in agrupado.items():
        lineas.append(_nombre_grupo(grupo) + ":")

        if grupo in GRUPOS_CON_SABORES:
            opciones = []
            for p in productos:
                corto = p["nombre"]
                for pref in ["Granizado ", "Jugo ", "Batido "]:
                    corto = corto.replace(pref, "")
                opciones.append(f"{corto} ${p['precio']:.2f}")
            lineas.append("- " + " | ".join(opciones))

            categoria = _categoria_de_grupo(grupo)
            activos   = sabores_activos.get(categoria, [])
            inactivos = sabores_inactivos.get(categoria, [])

            lineas.append("- Sabores disponibles: " + ", ".join(activos))
            if inactivos:
                lineas.append(
                    "- Sabores agotados hoy (puedes mencionarlos si preguntan "
                    "pero di que no están disponibles): " + ", ".join(inactivos)
                )
        else:
            for p in productos:
                lineas.append(f"- {p['nombre']}: ${p['precio']:.2f}")

        lineas.append("")

    return "\n".join(lineas)


def get_menu_grupos_para_ia() -> str:
    """
    Resumen del menú SOLO por grupos, con emoji — una línea por grupo.
    NO incluye precios, ni rangos, ni sabores, ni el detalle de cada producto.

    USO: se inyecta cuando el cliente pide "el menú" de forma genérica
    (ej: "menú", "carta", "menú completo", "qué tienen"). Reemplaza el
    envío del listado exhaustivo de productos y sabores — ese detalle
    (incluidos los precios) solo se muestra cuando el cliente pide una
    categoría específica (ej: "menú granizados"), vía get_seccion_para_ia()
    + carrusel de fotos.

    Lee 100% desde la BD (solo productos activos) — nunca incluye
    productos desactivados (ej: Empanada de Pollo, Batido con Yogurt),
    y refleja automáticamente cualquier grupo nuevo (ej: Cócteles) sin
    necesidad de tocar este archivo, siempre que esté en GRUPOS_MENU_ORDEN.
    """
    agrupado = _agrupar_productos(solo_activos=True)

    lineas = ["🍽️ *MENÚ RODAVI BAR*", ""]
    for grupo, productos in agrupado.items():
        if not productos:
            continue
        emoji  = _EMOJI_GRUPO.get(grupo, "🔸")
        nombre = _nombre_grupo(grupo)
        lineas.append(f"{emoji} {nombre}")

    lineas.append("")
    lineas.append(
        "Pídeme el detalle de la sección que quieras ver, por ejemplo: "
        "\"menú granizados\" o \"menú cócteles\" 😊"
    )
    return "\n".join(lineas)


def get_menu_compacto_para_ia() -> str:
    """
    Versión compacta del menú inyectada en TODOS los mensajes de la IA.

    OBJETIVO: Reducir el uso de tokens de ~800 (menú completo) a ~150 (compacto).
    La IA siempre sabe qué categorías y precios existen, y cuándo el cliente
    pregunta por una sección específica se inyecta además el detalle de esa sección.

    FORMATO: Una línea por categoría con precios y sabores disponibles.
    Los sabores inactivos se omiten — la IA solo ofrecerá los disponibles.
    """
    agrupado = _agrupar_productos(solo_activos=True)

    try:
        sabores_todos    = get_sabores_todos()
        sabores_inactivos: dict = {}
        for cat in ["granizado", "jugo", "batido"]:
            todos = get_sabores(cat, solo_activos=False)
            inact = [s["sabor"] for s in todos if isinstance(s, dict) and not s["activo"]]
            if inact:
                sabores_inactivos[cat] = inact
    except Exception:
        sabores_todos    = {}
        sabores_inactivos = {}

    lineas = ["MENÚ RODAVI BAR (resumen — para detalle de una sección el sistema lo inyecta automáticamente):"]

    for grupo, productos in agrupado.items():
        nombre_g = _nombre_grupo(grupo)

        if grupo in GRUPOS_CON_SABORES:
            # Granizados / Jugos / Batidos: mostrar tamaños + sabores
            opciones  = []
            for p in productos:
                corto = p["nombre"]
                for pref in ["Granizado ", "Jugo Natural", "Batido con Leche", "Batido con Yogurt", "Batido "]:
                    corto = corto.replace(pref, "").strip()
                opciones.append(f"{corto or p['nombre']} ${p['precio']:.2f}")
            opciones_str = " | ".join(opciones)

            categoria       = _categoria_de_grupo(grupo)
            activos         = sabores_todos.get(categoria, [])
            inact_cat       = sabores_inactivos.get(categoria, [])
            sabores_str     = ", ".join(activos) if activos else "sin sabores activos"
            inact_str       = f" | Agotados: {', '.join(inact_cat)}" if inact_cat else ""
            lineas.append(f"- {nombre_g}: {opciones_str} — Sabores: {sabores_str}{inact_str}")

        else:
            # Micheladas, empanadas, tostadas, bebidas calientes: nombre + precio
            items = " | ".join(f"{p['nombre']} ${p['precio']:.2f}" for p in productos)
            lineas.append(f"- {nombre_g}: {items}")

    return "\n".join(lineas)


def get_seccion_para_ia(grupo: str) -> str:
    """
    Devuelve el detalle completo de UNA sección del menú para inyectar
    cuando el cliente pregunta específicamente por esa categoría.

    Parámetros:
        grupo : clave del grupo según GRUPOS_MENU_ORDEN
                (ej: 'micheladas_especiales', 'granizados', 'empanadas')

    Retorna cadena vacía si el grupo no existe o no tiene productos activos.
    """
    agrupado = _agrupar_productos(solo_activos=True)
    productos = agrupado.get(grupo, [])
    if not productos:
        return ""
    return _formato_grupo_cliente(grupo, productos)


if __name__ == "__main__":
    print("=== MENU CLIENTE ===")
    print(get_menu_texto())
    print("\n=== MENU IA (COMPLETO) ===")
    print(get_menu_texto_para_ia())
    print("\n=== MENU IA (COMPACTO) ===")
    print(get_menu_compacto_para_ia())
    print("\n=== SECCIÓN GRANIZADOS ===")
    print(get_seccion_para_ia("granizados"))
