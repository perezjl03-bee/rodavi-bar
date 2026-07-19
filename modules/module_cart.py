# module_cart.py — Carrito de compras RODAVI BAR
#
# ARQUITECTURA v2 — IA como única fuente de verdad:
#
#   ANTES (con bugs):
#   - Python parseaba el texto del cliente con regex → agregaba ítems al carrito
#   - AI sync también agregaba ítems basándose en "Listo! Nx product anotado"
#   - Resultado: DOBLE ESCRITURA → duplicados, genéricos huérfanos, totales incorrectos
#
#   AHORA (correcto):
#   - Python NO parsea el texto del cliente para el carrito
#   - sincronizar_carrito_desde_ia(): actualiza el carrito turno a turno (solo contexto)
#   - parsear_resumen_y_construir_carrito(): reconstruye el carrito limpio desde el
#     RESUMEN FINAL que la IA presenta al cliente al cerrar el pedido → fuente de verdad
#
#   CORRECCIONES en sincronizar_carrito_desde_ia():
#   1. Sabor en paréntesis: "Jugo Natural (Mora)" → nombre="Jugo Natural", sabor="Mora"
#      Antes: se comparaba "jugo natural (mora)" vs "jugo natural" → NO coincidía → duplicado
#   2. Limpieza de genéricos: al confirmar "Empanada Hawaiana" se elimina el "Empanada"
#      genérico que fue un placeholder temporal mientras el cliente definía el tipo

import logging
logger = logging.getLogger(__name__)
import re
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from modules.module_orders import calcular_tiempo_estimado

_carritos = {}

CATALOGO = [
    # ── Micheladas ────────────────────────────────────────────────────────
    # Especiales: precio actualizado a $4.00 | Grande: $5.00
    {"nombres": ["michelada tradicional grande", "tradicional grande"],
     "precio": 5.00, "categoria": "michelada", "sabor": False},
    {"nombres": ["michelada tradicional pequena", "michelada tradicional pequena",
                 "michelada tradicional", "tradicional"],
     "precio": 3.00, "categoria": "michelada", "sabor": False},
    {"nombres": ["michelada rusa", "rusa"],              "precio": 4.00, "categoria": "michelada", "sabor": False},
    {"nombres": ["michelada glacial", "glacial"],         "precio": 4.00, "categoria": "michelada", "sabor": False},
    {"nombres": ["michelada luna azul", "luna azul"],     "precio": 4.00, "categoria": "michelada", "sabor": False},
    {"nombres": ["michelada luna morada", "luna morada"], "precio": 4.00, "categoria": "michelada", "sabor": False},
    {"nombres": ["michelada sin alcohol", "sin alcohol"], "precio": 2.50, "categoria": "michelada", "sabor": False},
    # ── Granizados — pequeño actualizado a $1.75 ──────────────────────────
    {"nombres": ["granizado pequeno", "granizado chico", "granizado"],
     "precio": 1.75, "categoria": "granizado", "sabor": True},
    {"nombres": ["granizado mediano"],                    "precio": 2.00, "categoria": "granizado", "sabor": True},
    {"nombres": ["granizado grande"],                     "precio": 2.50, "categoria": "granizado", "sabor": True},
    # ── Jugos (sabores: Fresa, Mango, Piña, Maracuyá, Mora, Guanábana, Guineo, Melón)
    {"nombres": ["jugo natural", "jugo"],                 "precio": 1.25, "categoria": "jugo",     "sabor": True},
    # ── Batidos — SOLO CON LECHE (batido_yogurt eliminado) ────────────────
    # Sabores: Fresa, Mango, Piña, Mora, Guanábana, Mamey, Aguacate, Oreo, Guineo, Melón
    {"nombres": ["batido con leche", "batido leche", "batido"],
     "precio": 1.50, "categoria": "batido", "sabor": True},
    # ── Empanadas — Hawaiana $1.00 | Carne ELIMINADA (2026-07-05) ────────
    {"nombres": ["empanada hawaiana"],                    "precio": 1.00, "categoria": "empanada", "sabor": False},
    {"nombres": ["empanada de verde de guariche", "verde guariche",
                 "de guariche", "guariche", "verde de guariche"],
                                                          "precio": 0.75, "categoria": "empanada", "sabor": False},
    {"nombres": ["empanada de verde de pollo", "verde pollo",
                 "de verde pollo", "verde de pollo"],     "precio": 0.75, "categoria": "empanada", "sabor": False},
    {"nombres": ["empanada de queso", "empanada queso"],  "precio": 0.75, "categoria": "empanada", "sabor": False},
    # ── Tostadas — Mixta $1.25 (corregido 2026-07-05) ────────────────────
    {"nombres": ["tostada mixta", "mixta"],               "precio": 1.25, "categoria": "tostada",  "sabor": False},
    {"nombres": ["tostada de jamon", "tostada jamon", "jamon"],
     "precio": 0.75, "categoria": "tostada", "sabor": False},
    {"nombres": ["tostada de queso", "tostada queso"],    "precio": 0.75, "categoria": "tostada",  "sabor": False},
    # ── Bebidas calientes ─────────────────────────────────────────────────
    {"nombres": ["chocolate caliente"],                   "precio": 0.75, "categoria": "bebida_caliente", "sabor": False},
    {"nombres": ["cafe caliente", "cafe"],                "precio": 0.75, "categoria": "bebida_caliente", "sabor": False},
    {"nombres": ["te caliente", "te"],                    "precio": 0.75, "categoria": "bebida_caliente", "sabor": False},
    # ── Cócteles — nuevos ─────────────────────────────────────────────────
    {"nombres": ["margarita"],                             "precio": 4.00, "categoria": "coctel", "sabor": False},
    {"nombres": ["mojito cubano", "mojito"],               "precio": 4.00, "categoria": "coctel", "sabor": False},
    {"nombres": ["daiquiri"],                              "precio": 4.00, "categoria": "coctel", "sabor": False},
    {"nombres": ["laguna azul"],                           "precio": 4.50, "categoria": "coctel", "sabor": False},
    {"nombres": ["pina colada", "piña colada", "pina"],   "precio": 4.50, "categoria": "coctel", "sabor": False},
    {"nombres": ["orgasmo"],                               "precio": 5.00, "categoria": "coctel", "sabor": False},
    {"nombres": ["saltamontes"],                           "precio": 5.00, "categoria": "coctel", "sabor": False},
    # ── Snacks — nuevo (2026-07-07), usado en el combo Happy Hour del domingo
    {"nombres": ["galleta", "galletas", "paquete de galletas"],
     "precio": 0.25, "categoria": "snack", "sabor": False},
]

# Categorías donde pueden existir ítems genéricos (placeholder) que se deben
# limpiar cuando la IA confirma variantes específicas
CATEGORIAS_CON_VARIANTES = {"empanada", "tostada", "michelada", "batido"}

# Palabra base de cada categoría (el nombre del ítem genérico/placeholder)
PALABRAS_BASE_CATEGORIA = {
    "empanada":  "empanada",
    "tostada":   "tostada",
    "michelada": "michelada",
    "batido":    "batido",
}

SABORES = [
    "coco", "fresa", "mango", "pina", "maracuya", "mora",
    "guanabana", "cafe", "chocolate", "tamarindo", "piña",
    "mamey", "aguacate", "oreo", "guineo", "melon", "melón",
]


# ─────────────────────────────────────────────
# UTILIDADES INTERNAS
# ─────────────────────────────────────────────

def normalizar(texto: str) -> str:
    """Normaliza texto: minúsculas, sin tildes, sin ñ."""
    if not texto:
        return ""
    reemplazos = {
        "á": "a", "é": "e", "í": "i", "ó": "o", "ú": "u",
        "ñ": "n", "ü": "u", "piña": "pina",
    }
    texto = texto.lower().strip()
    for k, v in reemplazos.items():
        texto = texto.replace(k, v)
    return texto


def _singularizar(palabra: str) -> str:
    """
    Singularización simple (NO es un analizador morfológico completo) para
    tolerar que la IA use el plural genérico de una categoría al confirmar
    un ítem — ej. "Granizados" en vez de "Granizado".

    BUG REAL EN PRODUCCIÓN (2026-07-12): el mensaje de la promo Happy Hour
    domingo dice literalmente "2 Granizados + Galleta" (beneficio.mensaje
    en module_marketing.py). Al aceptar la promo, la IA confirmó "¡Listo!
    2x Granizados anotados." usando esa misma palabra plural del mensaje
    de la promo. _buscar_en_catalogo() comparaba por igualdad exacta de
    palabras — {"granizados"} nunca coincide con el alias {"granizado"} —
    así que el match fallaba EN SILENCIO (solo un log WARNING) y el ítem
    jamás se agregaba al carrito. El cliente vio un resumen sin los
    granizados, y cuando se corrigió más tarde el sistema nunca había
    pedido tamaño (se le asignó "Mediano" arbitrariamente en otro punto
    del flujo en vez de preguntar).

    Cubre los dos patrones reales del español: plural en 's' (granizado→
    granizados, empanada→empanadas, michelada→micheladas, jugo→jugos,
    batido→batidos) y plural en 'es' (tostadas ya termina en 's' simple,
    pero se deja el caso 'es' por robustez con categorías futuras).
    """
    if len(palabra) > 4 and palabra.endswith("es"):
        return palabra[:-2]
    if len(palabra) > 3 and palabra.endswith("s"):
        return palabra[:-1]
    return palabra


def _palabras_con_singular(texto_norm: str) -> set:
    """
    Devuelve el conjunto de palabras de un texto normalizado, incluyendo
    además la forma singularizada de cada palabra. Usado por
    _buscar_en_catalogo() para que el matching por intersección de
    palabras tolere plurales genéricos sin afectar el resto de la lógica
    (aliases del catálogo siguen siendo los mismos, solo se amplía qué
    cuenta como "la misma palabra").
    """
    palabras = texto_norm.split()
    resultado = set(palabras)
    for p in palabras:
        resultado.add(_singularizar(p))
    return resultado


def _buscar_en_catalogo(nombre_norm: str) -> dict | None:
    """
    Busca el producto en CATALOGO por coincidencia de palabras (fuzzy).
    Retorna el producto con mayor puntuación o None.

    Tolera plurales genéricos (ver _singularizar()) comparando también la
    forma singularizada de cada palabra, tanto del nombre a buscar como de
    los alias del catálogo.
    """
    max_score = 0
    producto_match = None
    palabras_nombre = _palabras_con_singular(nombre_norm)
    for producto in CATALOGO:
        for alias in producto["nombres"]:
            alias_norm     = normalizar(alias)
            palabras_alias = _palabras_con_singular(alias_norm)
            score = len(palabras_alias & palabras_nombre)
            if score > max_score:
                max_score     = score
                producto_match = producto
    return producto_match if max_score > 0 else None


def _extraer_nombre_y_sabor(nombre_ia: str) -> tuple[str, str | None]:
    """
    Separa el sabor entre paréntesis del nombre del producto.

    Ejemplo: "Jugo Natural (Mora)"      → ("Jugo Natural", "Mora")
    Ejemplo: "Michelada Sin Alcohol"    → ("Michelada Sin Alcohol", None)
    Ejemplo: "Granizado Grande (Fresa)" → ("Granizado Grande", "Fresa")
    """
    m = re.match(r'^(.+?)\s*\(([^)]+)\)\s*$', nombre_ia.strip())
    if m:
        return m.group(1).strip(), m.group(2).strip()
    return nombre_ia.strip(), None


def _es_variante_especifica(nombre_norm: str, categoria: str) -> bool:
    """
    Retorna True si el nombre es una variante específica de su categoría,
    NO el genérico puro.

    Ejemplo:
        "empanada"          → False (genérico puro)
        "empanada hawaiana" → True  (variante específica)
        "michelada rusa"    → True  (variante específica)
    """
    if categoria not in CATEGORIAS_CON_VARIANTES:
        return False
    base = PALABRAS_BASE_CATEGORIA.get(categoria, "")
    return nombre_norm != base and base in nombre_norm


# ─────────────────────────────────────────────
# OPERACIONES DE CARRITO
# ─────────────────────────────────────────────

def iniciar_carrito(telegram_id: str):
    """Inicia o resetea el carrito del cliente."""
    _carritos[telegram_id] = []


def agregar_item(telegram_id: str, nombre: str, precio: float,
                 cantidad: int, categoria: str, sabor: str = None) -> dict:
    """
    Agrega un ítem al carrito o acumula cantidad si ya existe.
    La coincidencia se basa en nombre normalizado + sabor normalizado.
    """
    if telegram_id not in _carritos:
        _carritos[telegram_id] = []

    nombre_norm = normalizar(nombre)
    sabor_norm  = normalizar(sabor) if sabor else ""

    for item in _carritos[telegram_id]:
        if (normalizar(item["nombre"]) == nombre_norm and
                normalizar(item.get("sabor") or "") == sabor_norm):
            item["cantidad"] += cantidad
            return item

    item = {"nombre": nombre, "precio": precio, "cantidad": cantidad,
            "categoria": categoria, "sabor": sabor}
    _carritos[telegram_id].append(item)
    return item


def actualizar_sabor(telegram_id: str, sabor: str) -> bool:
    """Asigna sabor al último ítem pendiente (granizado/jugo/batido)."""
    if telegram_id not in _carritos:
        return False
    for item in reversed(_carritos[telegram_id]):
        if item.get("sabor") is None and item["categoria"] in ["granizado", "jugo", "batido"]:
            item["sabor"] = sabor.capitalize()
            logger.debug(f"[CARRITO] Sabor actualizado: {item['nombre']} → {sabor}")
            return True
    return False


def tiene_items_sin_sabor(telegram_id: str) -> bool:
    for item in _carritos.get(telegram_id, []):
        if item["categoria"] in ["granizado", "jugo", "batido"] and not item.get("sabor"):
            return True
    return False


def get_items_pendientes(telegram_id: str) -> list:
    """
    Red de seguridad para el RESUMEN FINAL — retorna los ítems del carrito
    que aún tienen tamaño o sabor pendiente (granizado/jugo/batido sin sabor,
    o granizado sin tamaño definido en el nombre).

    Se usa en handler_texto.py para bloquear el envío del resumen si la IA
    ignoró la instrucción de ai_prompt.py ("NO generes RESUMEN si el carrito
    tiene ítems con ⚠️ pendientes") — mismo criterio que ya usa
    get_contexto_para_ia() para marcar ⚠️ SABOR/TAMAÑO PENDIENTE, expuesto
    aquí como función independiente para poder actuar sobre el resultado,
    no solo mostrarlo en el contexto de la IA.

    BUG REAL EN PRODUCCIÓN (2026-07-14): con Groq Scout, la IA generó el
    RESUMEN DE TU PEDIDO con un batido sin sabor pese a la instrucción
    explícita de ai_prompt.py de no hacerlo. El pedido llegó ambiguo hasta
    caja. Esta función NO depende de que el modelo obedezca la regla del
    prompt — vuelve a leer el carrito real después de reconstruirlo.
    """
    pendientes = []
    for item in get_carrito(telegram_id):
        categoria   = item.get("categoria", "")
        nombre_norm = normalizar(item.get("nombre", ""))

        falta_sabor  = categoria in ["granizado", "jugo", "batido"] and not item.get("sabor")
        falta_tamano = categoria == "granizado" and not any(
            t in nombre_norm for t in ["pequeno", "mediano", "grande"]
        )

        if falta_sabor or falta_tamano:
            pendientes.append({
                "nombre":           item.get("nombre", ""),
                "sabor_pendiente":  falta_sabor,
                "tamano_pendiente": falta_tamano,
            })
    return pendientes


def quitar_item(telegram_id: str, nombre: str) -> bool:
    if telegram_id not in _carritos:
        return False
    antes = len(_carritos[telegram_id])
    _carritos[telegram_id] = [
        i for i in _carritos[telegram_id]
        if nombre.lower() not in i["nombre"].lower()
    ]
    return len(_carritos[telegram_id]) < antes


def get_carrito(telegram_id: str) -> list:
    return _carritos.get(telegram_id, [])


def get_total(telegram_id: str) -> float:
    return sum(i["precio"] * i["cantidad"] for i in get_carrito(telegram_id))


def get_tiempo(telegram_id: str) -> int:
    return calcular_tiempo_estimado(get_carrito(telegram_id))


def carrito_vacio(telegram_id: str) -> bool:
    return len(get_carrito(telegram_id)) == 0


def limpiar_carrito(telegram_id: str):
    _carritos[telegram_id] = []


def get_resumen_carrito(telegram_id: str, numero_orden: str = None) -> str:
    items = get_carrito(telegram_id)
    if not items:
        return "Carrito vacío."
    texto = "📋 RESUMEN DE TU PEDIDO\n"
    if numero_orden:
        texto += f"Orden: {numero_orden}\n"
    texto += "---\n"
    for item in items:
        subtotal = item["precio"] * item["cantidad"]
        linea = f"• {item['cantidad']}x {item['nombre']}"
        if item.get("sabor"):
            linea += f" ({item['sabor']})"
        linea += f" — ${subtotal:.2f}"
        texto += linea + "\n"
    texto += f"---\nTotal: ${get_total(telegram_id):.2f}\n"
    texto += f"Tiempo estimado: ~{get_tiempo(telegram_id)} min"
    return texto


def get_contexto_para_ia(telegram_id: str, numero_orden: str = None) -> str:
    """Genera el bloque de contexto que se inyecta al prompt de la IA."""
    items = get_carrito(telegram_id)
    if not items:
        return "CARRITO: vacío. El cliente aún no ha pedido nada."
    lineas = []
    hay_pendientes = False
    for item in items:
        linea = f"- {item['cantidad']}x {item['nombre']}"
        if item.get("sabor"):
            linea += f" ({item['sabor']})"
        elif item["categoria"] in ["granizado", "jugo", "batido"]:
            linea += " ⚠️ SABOR PENDIENTE"
            hay_pendientes = True
        # Marcar granizados sin tamaño definido (nombre genérico sin pequeño/mediano/grande)
        nombre_norm = normalizar(item["nombre"])
        if item["categoria"] == "granizado" and not any(
            t in nombre_norm for t in ["pequeno", "mediano", "grande"]
        ):
            linea += " ⚠️ TAMAÑO PENDIENTE"
            hay_pendientes = True
        linea += f" ${item['precio'] * item['cantidad']:.2f}"
        lineas.append(linea)
    total  = get_total(telegram_id)
    tiempo = get_tiempo(telegram_id)
    ctx  = "CARRITO ACTUAL — USA ESTOS ÍTEMS EXACTOS EN EL RESUMEN FINAL:\n"
    ctx += "\n".join(lineas)
    ctx += f"\nSubtotal: ${total:.2f}"
    ctx += f"\nTiempo estimado: {tiempo} minutos"
    if hay_pendientes:
        ctx += "\n⚠️ ATENCIÓN: Hay ítems con TAMAÑO o SABOR PENDIENTE — NO generes el resumen final hasta resolverlos."
    if numero_orden:
        ctx += f"\nNúmero de orden: {numero_orden}"
    return ctx


# ─────────────────────────────────────────────
# SINCRONIZACIÓN CARRITO DESDE RESPUESTA IA
# ─────────────────────────────────────────────

def parsear_confirmaciones_ia(respuesta: str) -> list:
    """
    Extrae confirmaciones del estilo "Listo! Nx [producto] anotado".

    CORRECCIÓN multi-producto:
    Cuando la IA confirma varios items en el mismo turno puede usar:
    1. "Listo! 2x Rusa anotado. Listo! 2x Glacial anotado."
    2. "Listo! 1x Batido Mora y 1x Batido Aguacate anotados."  ← problemático

    Para el caso 2, pre-procesamos el texto dividiendo por el patrón
    "y Nx" antes de aplicar el regex principal, evitando que el parser
    capture "Batido Mora y 1x Batido Aguacate" como un solo ítem.
    """
    tiene_listo = bool(re.search(r'[Ll]isto', respuesta))

    # Pre-procesar: expandir "Ax Prod1 y Bx Prod2 anotados" en dos líneas separadas.
    # Reemplaza " y Nx" que aparece dentro de una confirmación por ".\nListo! Nx"
    # para que el regex principal los trate como dos confirmaciones independientes.
    texto_expandido = re.sub(
        r'\s+[Yy]\s+(\d+)\s*[xX]\s+',
        r'. \1x ',
        respuesta
    )

    if tiene_listo:
        patron = re.compile(
            r'(\d+)\s*[xX]\s+(.+?)\s+anotado',
            re.IGNORECASE
        )
    else:
        patron = re.compile(
            r'[Ll]isto[!.]?\s+(\d+)[xX]\s+(.+?)\s+anotado',
            re.IGNORECASE
        )

    resultado = []
    vistos = set()  # evitar duplicados si el expand generó texto repetido
    for m in patron.finditer(texto_expandido):
        nombre_ia = m.group(2).strip()
        cantidad  = int(m.group(1))

        # FIX: ignorar líneas de combo — la IA no debería generarlas, pero si
        # lo hace igual (ej: "1x Combo del Lunes anotado"), el carrito no tiene
        # ese ítem en el catálogo y el fuzzy match lo asignaría incorrectamente
        # a otro producto (ej: "batido" por palabras en común), generando duplicados.
        if "combo" in normalizar(nombre_ia):
            logger.warning(f"[SYNC-IA] Ignorando confirmación de combo: {nombre_ia!r}")
            continue

        # ── Safety net: sabores compuestos ────────────────────────────────────
        # La IA a veces confirma "3x Granizado Pequeño (Maracuyá, Fresa, Mora)"
        # cuando debería confirmar 3 ítems separados.
        # Si cantidad == número de sabores en la lista → expandir en N ítems.
        _m_multi = re.match(r'^(.+?)\s*\(([^)]+)\)\s*$', nombre_ia)
        if _m_multi:
            _base_prod = _m_multi.group(1).strip()
            _sabs_raw  = re.split(r'[,]+', _m_multi.group(2))
            # Dividir también por " y " dentro de cada fragmento
            _sabs_clean = []
            for _s in _sabs_raw:
                for _s2 in re.split(r'\s+y\s+', _s.strip()):
                    if _s2.strip():
                        _sabs_clean.append(_s2.strip())
            if len(_sabs_clean) > 1 and cantidad == len(_sabs_clean):
                # Expandir en N confirmaciones separadas (una por sabor)
                for _sab in _sabs_clean:
                    _ck = (normalizar(_base_prod + "_" + _sab), 1)
                    if _ck not in vistos:
                        vistos.add(_ck)
                        resultado.append({"nombre_ia": f"{_base_prod} ({_sab})", "cantidad": 1})
                logger.info(
                    f"[SYNC-IA] Expandidos {cantidad}x sabores compuestos de "
                    f"'{_base_prod}': {_sabs_clean}"
                )
                continue  # No agregar el ítem compuesto original

        clave = (normalizar(nombre_ia), cantidad)
        if clave not in vistos:
            vistos.add(clave)
            resultado.append({"nombre_ia": nombre_ia, "cantidad": cantidad})
    return resultado


# ─────────────────────────────────────────────
# REMOCIÓN / REEMPLAZO DE ÍTEMS — fix 2026-07-11
#
# BUG REAL EN PRODUCCIÓN: sincronizar_carrito_desde_ia() y
# parsear_confirmaciones_ia() SOLO agregan o actualizan cantidad — nunca
# quitan un ítem del carrito. Cuando el cliente pide CAMBIAR o REEMPLAZAR
# un ítem por otro (ej: "cambia mi pedido a la promo" cuando la promo
# exige Michelada Pequeña y el cliente ya tenía Grande en el carrito), la
# IA confirmaba el ítem nuevo pero el viejo se quedaba silenciosamente en
# el carrito — el resumen final terminaba mostrando AMBAS variantes y un
# total inflado.
#
# FIX GENERAL: se agrega un segundo canal de parseo simétrico al de
# confirmaciones, para la frase "Quité Nx [producto]." / "Eliminé Nx
# [producto]." que la IA debe usar (ver ai_prompt.py, REGLA DE CAMBIO /
# REEMPLAZO DE ÍTEMS) ANTES de confirmar el ítem de reemplazo. El sistema
# sigue sin parsear el texto del CLIENTE — solo el texto que la propia IA
# genera como confirmación, exactamente el mismo principio arquitectónico
# que ya rige parsear_confirmaciones_ia().
# ─────────────────────────────────────────────

def parsear_remociones_ia(respuesta: str) -> list:
    """
    Extrae remociones/reemplazos confirmados por la IA, del estilo:
        "Quité 2x Michelada Tradicional Grande."
        "Eliminé 1x Granizado Pequeño (Mora)."

    Retorna lista de dicts {"nombre_ia": str, "cantidad": int}, mismo
    formato que parsear_confirmaciones_ia() para reutilizar
    _extraer_nombre_y_sabor() y la lógica de normalización existente.
    """
    patron = re.compile(
        r'(?:Quit[eé]|Elimin[eé])\s+(\d+)\s*[xX]\s+(.+?)(?:\.|$)',
        re.IGNORECASE | re.MULTILINE
    )
    resultado = []
    for m in patron.finditer(respuesta):
        cantidad  = int(m.group(1))
        nombre_ia = m.group(2).strip()
        if nombre_ia:
            resultado.append({"nombre_ia": nombre_ia, "cantidad": cantidad})
    return resultado


def procesar_remociones_carrito(telegram_id: str, remociones: list) -> None:
    """
    Aplica al carrito real las remociones/reemplazos confirmados por la IA.

    Para cada remoción:
        - Busca el ítem por nombre normalizado (+ sabor normalizado si la
          IA lo especificó entre paréntesis) — mismo criterio de matching
          que sincronizar_carrito_desde_ia().
        - Si la cantidad a quitar >= cantidad en el carrito → elimina el
          ítem por completo.
        - Si es menor → resta la cantidad (queda una porción del ítem).

    Debe llamarse ANTES de sincronizar_carrito_desde_ia() en el mismo
    turno, para que un reemplazo (ej. Grande → Pequeña) no deje ambas
    variantes conviviendo en el carrito.
    """
    if not remociones or telegram_id not in _carritos:
        return

    for rem in remociones:
        nombre_limpio, sabor_ia = _extraer_nombre_y_sabor(rem["nombre_ia"])
        nombre_norm = normalizar(nombre_limpio)
        sabor_norm  = normalizar(sabor_ia) if sabor_ia else None
        cant_quitar = rem["cantidad"]

        carrito_actual = _carritos.get(telegram_id, [])
        for item in list(carrito_actual):
            if normalizar(item["nombre"]) != nombre_norm:
                continue
            if sabor_norm is not None and normalizar(item.get("sabor") or "") != sabor_norm:
                continue

            if item["cantidad"] <= cant_quitar:
                carrito_actual.remove(item)
                logger.info(
                    f"[REMOCION-IA] Quitado por completo: "
                    f"{item['cantidad']}x {item['nombre']}"
                    + (f" ({item['sabor']})" if item.get("sabor") else "")
                )
            else:
                item["cantidad"] -= cant_quitar
                logger.info(
                    f"[REMOCION-IA] Cantidad reducida: {item['nombre']} "
                    f"→ quedan {item['cantidad']}"
                )
            break   # un solo ítem coincide por remoción — no seguir buscando


def sincronizar_carrito_desde_ia(telegram_id: str, confirmaciones: list):
    """
    Actualiza el carrito según lo que la IA confirmó en este turno.

    CORRECCIONES v2:
    ─────────────────────────────────────────────────────────────────────
    CORRECCIÓN 1 — Sabor en paréntesis:
        La IA confirma "2x Jugo Natural (Mora) anotado".
        Antes: se normalizaba "Jugo Natural (Mora)" → "jugo natural (mora)" y se
        comparaba con el nombre del ítem en carrito ("jugo natural") → NO coincidía
        → se agregaba como ítem nuevo → DUPLICADO.
        Ahora: se separa el sabor antes de comparar. Se busca ítem con
        nombre_norm="jugo natural" Y sabor_norm="mora" → COINCIDE → no duplica.

    CORRECCIÓN 2 — Limpieza de genéricos:
        Cuando la IA confirma "1x Empanada Hawaiana" y "3x Empanada De Carne",
        el carrito puede tener un "4x Empanada" genérico (placeholder temporal).
        Ahora se elimina el genérico cuando aparecen variantes específicas del mismo
        tipo, evitando que el resumen final incluya "4x Empanada + 1x Hawaiana + 3x Carne".

    ESTRATEGIA: acumulativa — nunca elimina ítems de otras categorías.
    """
    if not confirmaciones:
        return

    items_a_sincronizar = []

    for conf in confirmaciones:
        nombre_ia = conf["nombre_ia"]
        cantidad  = conf["cantidad"]

        # ── CORRECCIÓN 1: separar sabor entre paréntesis ──────────────────
        nombre_limpio, sabor_ia = _extraer_nombre_y_sabor(nombre_ia)
        nombre_norm = normalizar(nombre_limpio)

        # Buscar en catálogo
        producto_match = _buscar_en_catalogo(nombre_norm)
        if not producto_match:
            logger.warning(f"[SYNC-IA] Producto no encontrado en catálogo: {nombre_ia!r}")
            continue

        # Resolver sabor final
        sabor_final = None
        if sabor_ia:
            sabor_final = sabor_ia.capitalize()
        elif producto_match["sabor"]:
            # Intentar extraer sabor del nombre completo (ej: "Jugo de Mora")
            nombre_norm_full = normalizar(nombre_ia)
            for s in SABORES:
                if re.search(r"\b" + re.escape(normalizar(s)) + r"\b", nombre_norm_full):
                    sabor_final = s.capitalize()
                    break

        items_a_sincronizar.append({
            "nombre":               nombre_limpio.strip().title(),
            "nombre_norm":          nombre_norm,
            "cantidad":             cantidad,
            "precio":               producto_match["precio"],
            "categoria":            producto_match["categoria"],
            "sabor":                sabor_final,
            "es_variante_especifica": _es_variante_especifica(
                nombre_norm, producto_match["categoria"]
            ),
        })

    if not items_a_sincronizar:
        return

    # ── CORRECCIÓN 2: eliminar genéricos antes de agregar variantes ───────
    _limpiar_genericos_si_variante(telegram_id, items_a_sincronizar)

    # Agregar o actualizar en carrito
    for item in items_a_sincronizar:
        carrito_ahora = _carritos.get(telegram_id, [])

        # Buscar por nombre_norm + sabor_norm (match exacto)
        existente = next(
            (i for i in carrito_ahora
             if normalizar(i["nombre"]) == item["nombre_norm"]
             and normalizar(i.get("sabor") or "") == normalizar(item["sabor"] or "")),
            None
        )

        # Si no hay match exacto pero el ítem tiene sabor,
        # buscar placeholder pendiente (mismo nombre, sin sabor) y actualizarlo
        if not existente and item["sabor"]:
            pendiente = next(
                (i for i in carrito_ahora
                 if normalizar(i["nombre"]) == item["nombre_norm"]
                 and not i.get("sabor")),
                None
            )
            if pendiente:
                pendiente["sabor"]    = item["sabor"]
                pendiente["cantidad"] = item["cantidad"]
                pendiente["precio"]   = item["precio"]
                logger.debug(f"[SYNC-IA] Placeholder actualizado con sabor: "
                             f"{item['cantidad']}x {item['nombre']} ({item['sabor']})")
                continue

        if existente:
            if existente["cantidad"] != item["cantidad"]:
                existente["cantidad"] = item["cantidad"]
                logger.debug(f"[SYNC-IA] Cantidad actualizada: {item['cantidad']}x {item['nombre']}"
                             + (f" ({item['sabor']})" if item["sabor"] else ""))
        else:
            agregar_item(telegram_id, item["nombre"], item["precio"],
                         item["cantidad"], item["categoria"], item["sabor"])
            logger.debug(f"[SYNC-IA] Agregado: {item['cantidad']}x {item['nombre']}"
                         + (f" ({item['sabor']})" if item["sabor"] else ""))


def _limpiar_genericos_si_variante(telegram_id: str, items_nuevos: list):
    """
    Elimina ítems genéricos del carrito cuando se van a agregar variantes específicas.

    Ejemplo:
        Carrito tiene: 4x Empanada  (genérico - placeholder mientras el cliente decide)
        IA confirma:   1x Empanada Hawaiana + 3x Empanada De Carne  (variantes)
        Resultado:     Se elimina "Empanada" genérico y se agregan las variantes.
    """
    if telegram_id not in _carritos:
        return

    categorias_con_variante_nueva = {
        item["categoria"]
        for item in items_nuevos
        if item.get("es_variante_especifica")
    }

    if not categorias_con_variante_nueva:
        return

    nuevos = []
    for item in _carritos[telegram_id]:
        cat        = item["categoria"]
        nombre_n   = normalizar(item["nombre"])
        base       = PALABRAS_BASE_CATEGORIA.get(cat, "")
        # Conservar el ítem a menos que sea un genérico puro de una categoría
        # que está recibiendo variantes específicas en este turno
        if cat in categorias_con_variante_nueva and nombre_n == base:
            logger.debug(f"[SYNC-IA] Eliminando genérico '{item['nombre']}' "
                      f"(reemplazado por variante específica de '{cat}')")
            continue
        nuevos.append(item)

    _carritos[telegram_id] = nuevos


# ─────────────────────────────────────────────
# CONSTRUCCIÓN DE CARRITO DESDE RESUMEN FINAL IA
# ─────────────────────────────────────────────

def parsear_resumen_y_construir_carrito(telegram_id: str, resumen_texto: str) -> bool:
    """
    Reconstruye el carrito limpio desde el RESUMEN FINAL que la IA presenta al cliente.

    Este es el paso que garantiza un carrito correcto para el pago.
    La IA genera el resumen consolidando toda la conversación, lo que es
    más confiable que la acumulación incremental turno a turno.

    Formato esperado en el texto de la IA:
        • Nx Nombre Del Producto (Sabor) — $X.XX
        • Nx Nombre Del Producto — $X.XX
    También acepta:
        - Nx ... — $X.XX
        * Nx ... — $X.XX
          Nx ... — $X.XX   (sin viñeta)

    Retorna True si se parsearon ítems, False si no se encontró nada válido.
    """
    # Patrón más flexible: acepta variaciones de formato que diferentes modelos generan:
    # • 1x Producto — $3.00  (formato esperado, llama-3.3-70b-versatile)
    # • 1 x Producto — $3.00 (espacio entre número y x)
    # • 1x Producto: $3.00   (dos puntos como separador)
    # • 1x Producto – $3.00  (guión medio/en-dash)
    # * 1x Producto — $3.00  (asterisco como viñeta)
    patron = re.compile(
        r'[•\-\*►]?\s*(\d+)\s*[xX×]\s+(.+?)\s*(?:[—–\-]{1,2}|[:→|])\s*\$\s*[\d.,]+',
        re.MULTILINE
    )
    
    items_encontrados = []
    for m in patron.finditer(resumen_texto):
        cantidad  = int(m.group(1))
        nombre_ia = m.group(2).strip()

        # FIX: ignorar líneas de combo en el resumen.
        # La IA no debería generarlas (instrucción en ai_prompt.py), pero si lo hace,
        # el fuzzy match podría asignar "Combo del Lunes (Empanada + Batido)" a
        # "batido con yogurt" por coincidencia de palabras, agregando un batido extra.
        # Filtrar aquí garantiza que el carrito nunca tenga ítems fantasma de combo.
        if "combo" in normalizar(nombre_ia):
            logger.warning(f"[RESUMEN] Ignorando línea de combo: {nombre_ia!r}")
            continue

        nombre_limpio, sabor_ia = _extraer_nombre_y_sabor(nombre_ia)
        nombre_norm = normalizar(nombre_limpio)

        producto_match = _buscar_en_catalogo(nombre_norm)
        if not producto_match:
            logger.warning(f"[RESUMEN] Producto no encontrado en catálogo: {nombre_ia!r}")
            continue

        sabor_final = None
        if sabor_ia:
            sabor_final = sabor_ia.capitalize()
        elif producto_match["sabor"]:
            nombre_norm_full = normalizar(nombre_ia)
            for s in SABORES:
                if re.search(r"\b" + re.escape(normalizar(s)) + r"\b", nombre_norm_full):
                    sabor_final = s.capitalize()
                    break

        # ── Safety net: sabores compuestos en el resumen ──────────────────────
        # La IA a veces escribe "3x Granizado Pequeño (Maracuyá, Fresa, Mora) — $4.50"
        # cuando deberían ser 3 ítems separados.
        # Si cantidad == número de sabores en la lista → expandir en N ítems individuales.
        if sabor_final and re.search(r',', sabor_final):
            _sabs_split = re.split(r'[,]+', sabor_final)
            _sabs_exp   = []
            for _s in _sabs_split:
                for _s2 in re.split(r'\s+y\s+', _s.strip()):
                    if _s2.strip():
                        _sabs_exp.append(_s2.strip())
            if len(_sabs_exp) > 1 and cantidad == len(_sabs_exp):
                for _sab_e in _sabs_exp:
                    items_encontrados.append({
                        "nombre":    nombre_limpio.strip().title(),
                        "precio":    producto_match["precio"],
                        "cantidad":  1,
                        "categoria": producto_match["categoria"],
                        "sabor":     _sab_e.capitalize(),
                    })
                logger.info(
                    f"[RESUMEN] Expandidos {cantidad}x sabores compuestos de "
                    f"'{nombre_limpio}': {_sabs_exp}"
                )
                continue  # Skip el append normal abajo

        items_encontrados.append({
            "nombre":    nombre_limpio.strip().title(),
            "precio":    producto_match["precio"],
            "cantidad":  cantidad,
            "categoria": producto_match["categoria"],
            "sabor":     sabor_final,
        })

    if not items_encontrados:
        logger.warning("[RESUMEN] No se encontraron ítems parseables en el resumen IA.")
        return False

    # Reconstruir carrito limpio desde cero
    _carritos[telegram_id] = []
    for item in items_encontrados:
        agregar_item(telegram_id, item["nombre"], item["precio"],
                     item["cantidad"], item["categoria"], item["sabor"])
        sabor_txt = f" ({item['sabor']})" if item["sabor"] else ""
        logger.debug(f"[RESUMEN] {item['cantidad']}x {item['nombre']}{sabor_txt} — ${item['precio']:.2f}")

    logger.info(f"[RESUMEN] Carrito reconstruido: {len(items_encontrados)} ítems | Total ${get_total(telegram_id):.2f}")
    return True
