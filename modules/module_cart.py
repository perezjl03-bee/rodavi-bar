# module_cart.py — Carrito de compras RODAVI BAR
#
# CORRECCIONES EN ESTA VERSIÓN:
#   1. Café y té ahora se detectan con números ("2 cafés", "3 tés")
#      Se amplió el patrón anti-falso-positivo para incluir \d+
#   2. Plurales en español de productos compuestos corregidos:
#      Antes: "empanada hawaianas" | Ahora: "empanadas hawaianas"
#      Función nueva: _pluralizar_espanol() genera el plural correcto
#   3. patron_cantidad ahora incluye el plural correcto en su búsqueda
#      para detectar "2 empanadas hawaianas" y "2 tostadas mixtas"

import re
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from modules.module_orders import calcular_tiempo_estimado

_carritos = {}

CATALOGO = [
    {"nombres": ["michelada tradicional grande", "tradicional grande"], "precio": 4.50, "categoria": "michelada", "sabor": False},
    {"nombres": ["michelada tradicional pequena", "michelada tradicional", "tradicional"], "precio": 3.00, "categoria": "michelada", "sabor": False},
    {"nombres": ["michelada rusa", "rusa"], "precio": 3.50, "categoria": "michelada", "sabor": False},
    {"nombres": ["michelada glacial", "glacial"], "precio": 3.50, "categoria": "michelada", "sabor": False},
    {"nombres": ["michelada luna azul", "luna azul"], "precio": 3.50, "categoria": "michelada", "sabor": False},
    {"nombres": ["michelada luna morada", "luna morada"], "precio": 3.50, "categoria": "michelada", "sabor": False},
    {"nombres": ["michelada sin alcohol", "sin alcohol"], "precio": 2.50, "categoria": "michelada", "sabor": False},
    {"nombres": ["granizado grande"], "precio": 2.50, "categoria": "granizado", "sabor": True},
    {"nombres": ["granizado mediano"], "precio": 2.00, "categoria": "granizado", "sabor": True},
    {"nombres": ["granizado pequeno", "granizado chico", "granizado"], "precio": 1.50, "categoria": "granizado", "sabor": True},
    {"nombres": ["jugo natural", "jugo"], "precio": 1.25, "categoria": "jugo", "sabor": True},
    {"nombres": ["batido con yogurt", "batido yogurt"], "precio": 1.50, "categoria": "batido", "sabor": True},
    {"nombres": ["batido con leche", "batido leche", "batido"], "precio": 1.50, "categoria": "batido", "sabor": True},
    {"nombres": ["empanada hawaiana"], "precio": 1.00, "categoria": "empanada", "sabor": False},
    {"nombres": ["empanada de pollo", "empanada pollo"], "precio": 1.00, "categoria": "empanada", "sabor": False},
    {"nombres": ["empanada de carne", "empanada carne"], "precio": 1.00, "categoria": "empanada", "sabor": False},
    {"nombres": ["empanada de queso", "empanada queso"], "precio": 0.75, "categoria": "empanada", "sabor": False},
    {"nombres": ["tostada mixta", "mixta"], "precio": 1.25, "categoria": "tostada", "sabor": False},
    {"nombres": ["tostada de jamon", "tostada jamon", "jamon"], "precio": 0.75, "categoria": "tostada", "sabor": False},
    {"nombres": ["tostada de queso", "tostada queso"], "precio": 0.75, "categoria": "tostada", "sabor": False},
    {"nombres": ["chocolate caliente"], "precio": 0.75, "categoria": "bebida_caliente", "sabor": False},
    {"nombres": ["cafe caliente", "cafe"], "precio": 0.75, "categoria": "bebida_caliente", "sabor": False},
    {"nombres": ["te caliente", "te"], "precio": 0.75, "categoria": "bebida_caliente", "sabor": False},
]

SABORES = ["coco", "fresa", "mango", "pina", "maracuya", "mora",
           "guanabana", "cafe", "chocolate", "tamarindo", "piña",
           "mamey", "aguacate", "oreo"]

NUMEROS = {
    "un": 1, "una": 1, "uno": 1,
    "dos": 2, "tres": 3, "cuatro": 4, "cinco": 5,
    "seis": 6, "siete": 7, "ocho": 8, "nueve": 9, "diez": 10
}

VERBOS_ORDEN = ["dame", "deme", "quiero", "quisiera", "ponme", "agrega", "agrame",
                "trae", "traeme", "pide", "si dame", "si quiero", "si deme",
                "si ponme", "si traeme"]


# ─────────────────────────────────────────────
# NUEVA FUNCIÓN: plural correcto en español
# ─────────────────────────────────────────────

def _pluralizar_espanol(nombre_norm: str) -> str:
    """
    Genera el plural correcto en español para nombres de productos.
    
    Para productos de una sola palabra: agrega 's' o 'es'.
    Para productos de múltiples palabras: pluraliza CADA palabra relevante.
    
    Ejemplos:
        "empanada hawaiana"  → "empanadas hawaianas"
        "tostada mixta"      → "tostadas mixtas"
        "michelada rusa"     → "micheladas rusas"
        "granizado pequeno"  → "granizados pequenos"
        "cafe"               → "cafes"
        "te"                 → "tes"
    """
    palabras = nombre_norm.split()
    resultado = []
    for palabra in palabras:
        # Palabras que NO se pluralizan (artículos, preposiciones)
        if palabra in ("de", "con", "sin", "al", "el", "la", "los", "las"):
            resultado.append(palabra)
            continue
        if palabra.endswith("a"):
            resultado.append(palabra[:-1] + "as")
        elif palabra.endswith("o"):
            resultado.append(palabra[:-1] + "os")
        elif palabra.endswith("n") or palabra.endswith("r") or palabra.endswith("l"):
            resultado.append(palabra + "es")
        else:
            resultado.append(palabra + "s")
    return " ".join(resultado)


def detectar_cantidad_sola(texto: str) -> int | None:
    """
    Detecta mensajes como 'dame 2', 'si dame 2', 'quiero 3', 'dos por favor'.
    Retorna la cantidad si se detecta, None si el mensaje no es solo una cantidad.

    ── CORRECCIÓN ───────────────────────────────────────────────────────────
    Antes: "dame 2 de fresa y 2 de mora" devolvía 2 porque encontraba
    "dame" + "2", interceptando el pedido antes de llegar al contexto IA.
    Ahora: si el texto contiene nombres de sabores → retorna None para
    que agregar_desde_mensaje_con_contexto lo maneje correctamente.
    ─────────────────────────────────────────────────────────────────────────
    """
    texto_norm = normalizar(texto)

    # Si contiene un nombre de producto, no es "cantidad sola"
    for producto in CATALOGO:
        for nombre in producto["nombres"]:
            if normalizar(nombre) in texto_norm:
                return None

    # ── NUEVO: Si contiene un sabor, tampoco es "cantidad sola" ─────────────
    # "dame 2 de fresa y 2 de mora" tiene sabores → no es cantidad sola,
    # es un pedido complejo que debe ir a agregar_desde_mensaje_con_contexto.
    for sabor in SABORES:
        if re.search(r"\b" + re.escape(sabor) + r"\b", texto_norm):
            return None

    # Buscar patrón: verbo_orden + número (ej: "dame 2", "quiero tres")
    for verbo in VERBOS_ORDEN:
        if verbo in texto_norm:
            patron = re.escape(verbo) + r"\s+(\d+)"
            m = re.search(patron, texto_norm)
            if m:
                return int(m.group(1))
            for palabra, valor in NUMEROS.items():
                if (verbo + " " + palabra) in texto_norm:
                    return valor

    # Buscar solo número o palabra numérica sola
    m = re.match(r"^(\d+)\s*(?:por favor|gracias|nomás|nomas)?$", texto_norm.strip())
    if m:
        return int(m.group(1))
    for palabra, valor in NUMEROS.items():
        patron = r"^" + re.escape(palabra) + r"\s*(?:por favor|gracias|nomás|nomas)?$"
        if re.match(patron, texto_norm.strip()):
            return valor

    return None


# Palabras que contienen "te" pero NO son bebida
FALSOS_TE = ["quieres", "tienes", "puedes", "deseas", "nada mas", "nada más", "completo",
             "siguiente", "perfecto", "excelente", "correcto", "solamente",
             "unicamente", "únicamente", "atenderte", "ayudarte", "servarte"]


def normalizar(texto: str) -> str:
    reemplazos = {
        "á": "a", "é": "e", "í": "i", "ó": "o", "ú": "u",
        "ñ": "n", "ü": "u", "piña": "pina"
    }
    texto = texto.lower().strip()
    for k, v in reemplazos.items():
        texto = texto.replace(k, v)
    return texto


def extraer_cantidad(texto: str) -> tuple:
    texto = texto.strip()
    m = re.match(r"^(\d+)\s+", texto)
    if m:
        return int(m.group(1)), texto[m.end():]
    for palabra, valor in NUMEROS.items():
        if texto.startswith(palabra + " "):
            return valor, texto[len(palabra)+1:]
    return 1, texto


PREGUNTAS_INFO = [
    "que tiene", "que lleva", "como es", "que ingredientes", "cuales son",
    "que es la", "que es el", "de que es", "como esta hecha", "como esta hecho",
    "me puedes decir", "me dices", "cuentame", "explicame", "que contiene",
    "que trae", "que le ponen", "como se prepara",
    # Variantes ecuatorianas y coloquiales
    "nomas tiene", "nomás tiene", "solo tiene", "solamente tiene",
    "que nomas", "que nomás", "que solo", "que mas tiene", "que más tiene",
    "que lleva la", "que lleva el", "tiene la", "tiene el",
]

# ── Peticiones de menú/carta ─────────────────────────────────────────────────
# "Menú jugos", "menu empanadas", "carta", etc.
# CRÍTICO: sin esto, "menú jugos" agrega 1x Jugo Natural al carrito aunque
# el cliente solo estaba pidiendo ver el menú, no hacer un pedido.
PETICIONES_MENU = [
    "menu", "menú", "carta", "que tienen", "qué tienen",
    "tienen de", "opciones de", "que hay de", "qué hay de",
    "que ofrecen", "qué ofrecen", "que venden", "qué venden",
    "dame el menu", "dame el menú", "ver el menu", "ver el menú",
    "muestrame el menu", "muéstrame el menu",
]


def es_pregunta_informativa(texto: str) -> bool:
    """
    Detecta si el mensaje es una consulta informativa (NO debe agregarse al carrito).

    Cubre tres casos:
    1. Frases informativas directas: "que tiene la michelada rusa?"
    2. Seguimiento contextual: "Y la rusa?", "Y el glacial?"
    3. Peticiones de menú: "Menú jugos", "menu empanadas", "carta"
    """
    texto_lower = normalizar(texto)

    # Caso 1: frases informativas directas
    if any(p in texto_lower for p in PREGUNTAS_INFO):
        return True

    # Caso 2: seguimiento contextual — mensaje que EMPIEZA con "y la/el/esa/ese"
    if re.match(r'^(y|tambien)\s+(la|el|esa|ese|las|los)\s+\S', texto_lower):
        return True

    # Caso 3: petición de menú — el mensaje EMPIEZA con una petición de carta
    # Se verifica al inicio para no capturar pedidos válidos que contengan estas
    # palabras en otro contexto ("quiero ver el menú de hoy y un jugo").
    if any(texto_lower.startswith(p) or texto_lower == p for p in PETICIONES_MENU):
        return True

    return False


def detectar_items_en_mensaje(texto_usuario: str) -> list:
    texto_norm = normalizar(texto_usuario)
    items_detectados = []

    for producto in CATALOGO:
        for nombre_clave in producto["nombres"]:
            nombre_norm   = normalizar(nombre_clave)
            nombre_plural = _pluralizar_espanol(nombre_norm)

            # ── CORRECCIÓN 1: café y té — detectar con números también ──────
            # Antes solo aceptaba verbos (dame, quiero...). Ahora también acepta
            # dígitos: "2 cafés", "3 tés" ya funcionan correctamente.
            if nombre_norm in ["te", "cafe"]:
                patron_explicito = (
                    r"\b(un|una|uno|quiero|dame|trae|\d+)\s+"
                    + re.escape(nombre_norm)
                    + r"\b"
                )
                # También aceptar el plural: "2 cafes", "3 tes"
                patron_plural = (
                    r"\b(un|una|uno|quiero|dame|trae|\d+)\s+"
                    + re.escape(nombre_plural)
                    + r"\b"
                )
                if not (re.search(patron_explicito, texto_norm) or
                        re.search(patron_plural, texto_norm)):
                    continue

            # ── CORRECCIÓN 2: detección de coincidencia con plural correcto ──
            # Antes solo generaba "empanada hawaianas" (incorrecto).
            # Ahora genera "empanadas hawaianas" (correcto en español).
            coincide = (
                nombre_norm   in texto_norm or
                nombre_plural in texto_norm
            )

            # Para nombres de una sola palabra también intentar el plural simple
            if not coincide and " " not in nombre_norm:
                plural_simple = nombre_norm + "s"
                coincide = plural_simple in texto_norm

            if coincide:
                # ── CORRECCIÓN 3: patron_cantidad incluye plural correcto ────
                # Antes buscaba "tostada mixtas" (incorrecto).
                # Ahora busca "tostadas mixtas" (correcto).
                nombres_para_patron = [re.escape(nombre_norm), re.escape(nombre_plural)]
                if " " not in nombre_norm:
                    nombres_para_patron.append(re.escape(nombre_norm + "s"))

                patron_cantidad = (
                    r"(\d+|un|una|uno|dos|tres|cuatro|cinco|seis|siete|ocho|nueve|diez)"
                    r"\s+(?:" + r"|".join(nombres_para_patron) + r")"
                )
                m = re.search(patron_cantidad, texto_norm)
                cantidad = 1
                if m:
                    cant_txt = m.group(1)
                    try:
                        cantidad = int(cant_txt)
                    except Exception:
                        cantidad = NUMEROS.get(cant_txt, 1)

                sabor = None
                if producto["sabor"]:
                    for s in SABORES:
                        if re.search(r"\b" + re.escape(s) + r"\b", texto_norm):
                            sabor = s.capitalize()
                            break

                nombre_display = re.sub(r"^(un|una)\s+", "", producto["nombres"][0],
                                        flags=re.IGNORECASE).strip().title()
                items_detectados.append({
                    "nombre":    nombre_display,
                    "precio":    producto["precio"],
                    "cantidad":  cantidad,
                    "categoria": producto["categoria"],
                    "sabor":     sabor
                })
                break  # Producto encontrado, pasar al siguiente

    return items_detectados


def iniciar_carrito(telegram_id: str):
    _carritos[telegram_id] = []


def agregar_item(telegram_id: str, nombre: str, precio: float,
                 cantidad: int, categoria: str, sabor: str = None) -> dict:
    if telegram_id not in _carritos:
        _carritos[telegram_id] = []
    for item in _carritos[telegram_id]:
        if item["nombre"].lower() == nombre.lower():
            if sabor and not item.get("sabor"):
                item["sabor"] = sabor
                print(f"[CARRITO] Sabor asignado a existente: {nombre} -> {sabor}")
                return item
            if item.get("sabor") == sabor:
                item["cantidad"] += cantidad
                return item
    item = {"nombre": nombre, "precio": precio, "cantidad": cantidad,
            "categoria": categoria, "sabor": sabor}
    _carritos[telegram_id].append(item)
    return item


def agregar_desde_mensaje(telegram_id: str, texto_usuario: str) -> list:
    # No agregar al carrito si es una pregunta informativa o petición de menú
    if es_pregunta_informativa(texto_usuario):
        print(f"[CARRITO] Pregunta/menú detectado, no se agrega: {texto_usuario[:50]}")
        return []
    items = detectar_items_en_mensaje(texto_usuario)
    agregados = []
    for item in items:
        agregar_item(telegram_id, item["nombre"], item["precio"],
                     item["cantidad"], item["categoria"], item.get("sabor"))
        agregados.append(item)
        sabor_txt = f" ({item['sabor']})" if item.get("sabor") else ""
        print(f"[CARRITO+] {item['cantidad']}x {item['nombre']}{sabor_txt}")
    return agregados


def agregar_desde_mensaje_con_contexto(telegram_id: str,
                                        texto_usuario: str,
                                        ultimo_bot_msg: str = "") -> list:
    """
    Versión extendida de agregar_desde_mensaje que usa el último mensaje
    del bot como contexto para detectar pedidos shorthand del tipo:
      "1 de mango y 2 de mora"  →  cliente pide jugos/granizados/batidos
    cuando el bot previamente preguntó por un sabor de ese producto.

    Llamada desde main_bot.py pasando historiales[telegram_id][-1]["content"]
    como ultimo_bot_msg.

    Si se detecta el patrón shorthand pero no hay contexto suficiente,
    cae al comportamiento estándar de agregar_desde_mensaje.
    """
    if es_pregunta_informativa(texto_usuario):
        print(f"[CARRITO] Pregunta/menú detectado, no se agrega: {texto_usuario[:50]}")
        return []

    # Intentar detección normal primero
    items_normales = detectar_items_en_mensaje(texto_usuario)
    if items_normales:
        # Hay productos detectados normalmente, usarlos
        agregados = []
        for item in items_normales:
            agregar_item(telegram_id, item["nombre"], item["precio"],
                         item["cantidad"], item["categoria"], item.get("sabor"))
            agregados.append(item)
            sabor_txt = f" ({item['sabor']})" if item.get("sabor") else ""
            print(f"[CARRITO+] {item['cantidad']}x {item['nombre']}{sabor_txt}")
        return agregados

    # ── DETECCIÓN SHORTHAND: "N de [sabor] y N de [sabor]" ──────────────────
    # El cliente responde con solo sabores y cantidades cuando el bot preguntó
    # algo como "¿Qué sabor de jugo te gustaría?" o similar.
    # Usamos el último mensaje del bot para inferir la categoría del producto.
    texto_norm = normalizar(texto_usuario)
    bot_norm   = normalizar(ultimo_bot_msg)

    # Inferir categoría del producto desde el contexto del bot
    categoria_ctx = None
    producto_ctx  = None

    # ── CONTEXTOS CON SABOR (jugo, granizado, batido) ────────────────────────
    CONTEXTOS_SABOR = [
        # (palabras_clave_en_bot, categoria, producto_display, precio)
        (["jugo"],                           "jugo",     "Jugo Natural",      1.25),
        (["granizado grande"],                "granizado", "Granizado Grande",  2.50),
        (["granizado mediano"],               "granizado", "Granizado Mediano", 2.00),
        (["granizado"],                       "granizado", "Granizado Pequeno", 1.50),
        (["batido con yogurt", "yogurt"],   "batido",   "Batido Con Yogurt", 1.50),
        (["batido con leche", "batido"],    "batido",   "Batido Con Leche",  1.50),
    ]

    for palabras_clave, cat, prod, precio in CONTEXTOS_SABOR:
        if any(pk in bot_norm for pk in palabras_clave):
            categoria_ctx = cat
            producto_ctx  = (prod, precio)
            break

    if categoria_ctx:
        # Extraer pares "N de [sabor]" del mensaje del cliente
        patron_sabor = (
            r"(\d+|un|una|dos|tres|cuatro|cinco)\s+(?:de\s+)?"
            r"(" + "|".join(re.escape(s) for s in SABORES) + r")"
        )
        matches = re.findall(patron_sabor, texto_norm)
        if not matches:
            print(f"[CARRITO] Shorthand sin matches de sabor: '{texto_usuario[:50]}'")
            return []
        nombre_prod, precio_prod = producto_ctx
        agregados = []
        for cant_txt, sabor_norm in matches:
            try:
                cantidad = int(cant_txt)
            except ValueError:
                cantidad = NUMEROS.get(cant_txt, 1)
            sabor = sabor_norm.capitalize()
            agregar_item(telegram_id, nombre_prod, precio_prod, cantidad, categoria_ctx, sabor)
            agregados.append({"nombre": nombre_prod, "precio": precio_prod,
                              "cantidad": cantidad, "categoria": categoria_ctx, "sabor": sabor})
            print(f"[CARRITO+ ctx] {cantidad}x {nombre_prod} ({sabor}) — ctx: {categoria_ctx}")
        return agregados

    # ── CONTEXTOS CON VARIANTE (empanadas, tostadas, micheladas) ─────────────
    # Cuando el bot mencionó una categoría y el cliente dice "dos de carne",
    # "una rusa", "dos mixtas", etc. sin repetir el nombre del producto.
    CONTEXTOS_VARIANTE = [
        # (palabras_clave_bot, categoria, [(palabras_cliente, nombre_producto, precio)])
        (["empanada"], "empanada", [
            (["carne"],                      "Empanada de Carne",   1.00),
            (["pollo"],                      "Empanada de Pollo",   1.00),
            (["hawaiana"],                   "Empanada Hawaiana",   1.00),
            (["queso"],                      "Empanada de Queso",   0.75),
        ]),
        (["tostada"], "tostada", [
            (["mixta"],                      "Tostada Mixta",       1.25),
            (["jamon"],                      "Tostada de Jamon",    0.75),
            (["queso"],                      "Tostada de Queso",    0.75),
        ]),
        (["michelada"], "michelada", [
            (["rusa"],                       "Michelada Rusa",               3.50),
            (["glacial"],                    "Michelada Glacial",             3.50),
            (["luna azul", "azul"],        "Michelada Luna Azul",           3.50),
            (["luna morada", "morada"],    "Michelada Luna Morada",         3.50),
            (["sin alcohol"],                "Michelada Sin Alcohol",         2.50),
            (["tradicional grande", "grande"], "Michelada Tradicional Grande", 4.50),
            (["tradicional"],                "Michelada Tradicional",         3.00),
        ]),
    ]

    for palabras_bot, cat, variantes in CONTEXTOS_VARIANTE:
        if not any(pk in bot_norm for pk in palabras_bot):
            continue
        # Contexto de categoría detectado — buscar variante en el texto del cliente
        # Patrón de cantidad: "dos", "2", "un", "una", etc.
        patron_cant = (
            r"(\d+|un|una|dos|tres|cuatro|cinco|seis|siete|ocho|nueve|diez)"
            r"(?:\s+de)?\s+"
        )
        agregados = []
        for palabras_cli, nombre_prod, precio_prod in variantes:
            for pc in palabras_cli:
                if pc in texto_norm:
                    # Extraer cantidad antes de la palabra clave
                    idx = texto_norm.find(pc)
                    fragmento = texto_norm[:idx].strip()
                    m = re.search(r"(\d+|un|una|dos|tres|cuatro|cinco)\s*(?:de)?\s*$",
                                  fragmento)
                    if m:
                        cant_txt = m.group(1)
                        try:
                            cantidad = int(cant_txt)
                        except ValueError:
                            cantidad = NUMEROS.get(cant_txt, 1)
                    else:
                        # Si no hay número antes, buscar en todo el texto
                        m2 = re.search(r"(\d+|dos|tres|cuatro|cinco)\s+(?:de\s+)?" +
                                       re.escape(pc), texto_norm)
                        cantidad = int(m2.group(1)) if m2 and m2.group(1).isdigit() \
                                   else NUMEROS.get(m2.group(1), 1) if m2 else 1
                    agregar_item(telegram_id, nombre_prod, precio_prod, cantidad, cat, None)
                    agregados.append({"nombre": nombre_prod, "precio": precio_prod,
                                      "cantidad": cantidad, "categoria": cat, "sabor": None})
                    print(f"[CARRITO+ var] {cantidad}x {nombre_prod} — ctx: {cat}")
                    break
        if agregados:
            return agregados
        # Categoría detectada pero sin variante clara → avisar
        print(f"[CARRITO] Ctx {cat} detectado pero sin variante en: '{texto_usuario[:50]}'")
        return []

    print(f"[CARRITO] Sin contexto para shorthand: '{texto_usuario[:50]}'")
    return []


def actualizar_sabor(telegram_id: str, sabor: str) -> bool:
    if telegram_id not in _carritos:
        return False
    for item in reversed(_carritos[telegram_id]):
        if item.get("sabor") is None and item["categoria"] in ["granizado", "jugo", "batido"]:
            item["sabor"] = sabor.capitalize()
            print(f"[CARRITO] Sabor actualizado: {item['nombre']} -> {sabor}")
            return True
    return False


def tiene_items_sin_sabor(telegram_id: str) -> bool:
    for item in _carritos.get(telegram_id, []):
        if item["categoria"] in ["granizado", "jugo", "batido"] and not item.get("sabor"):
            return True
    return False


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
    texto = "RESUMEN DE TU PEDIDO\n"
    if numero_orden:
        texto += f"Orden: {numero_orden}\n"
    texto += "---\n"
    for item in items:
        subtotal = item["precio"] * item["cantidad"]
        linea = f"- {item['cantidad']}x {item['nombre']}"
        if item.get("sabor"):
            linea += f" ({item['sabor']})"
        linea += f" - ${subtotal:.2f}"
        texto += linea + "\n"
    texto += f"---\nTotal: ${get_total(telegram_id):.2f}\n"
    texto += f"Tiempo estimado: {get_tiempo(telegram_id)} minutos"
    return texto


def get_contexto_para_ia(telegram_id: str, numero_orden: str = None) -> str:
    items = get_carrito(telegram_id)
    if not items:
        return "CARRITO: vacío. El cliente aún no ha pedido nada."
    lineas = []
    for item in items:
        linea = f"- {item['cantidad']}x {item['nombre']}"
        if item.get("sabor"):
            linea += f" ({item['sabor']})"
        elif item["categoria"] in ["granizado", "jugo", "batido"]:
            linea += " (SABOR PENDIENTE)"
        linea += f" ${item['precio'] * item['cantidad']:.2f}"
        lineas.append(linea)
    total = get_total(telegram_id)
    tiempo = get_tiempo(telegram_id)
    ctx = "CARRITO ACTUAL - SIEMPRE INCLUYE TODOS ESTOS ITEMS EN EL RESUMEN:\n"
    ctx += "\n".join(lineas)
    ctx += f"\nSubtotal: ${total:.2f}"
    ctx += f"\nTiempo estimado: {tiempo} minutos"
    if numero_orden:
        ctx += f"\nNúmero de orden: {numero_orden}"
    return ctx


def actualizar_cantidad_ultimo(telegram_id: str, cantidad: int) -> bool:
    """Actualiza la cantidad del último item agregado al carrito."""
    items = _carritos.get(telegram_id, [])
    if not items:
        return False
    ultimo = items[-1]
    ultimo["cantidad"] = cantidad
    print(f"[CARRITO] Cantidad actualizada: {cantidad}x {ultimo['nombre']}")
    return True


# ─────────────────────────────────────────────
# PRUEBA RÁPIDA (python module_cart.py)
# ─────────────────────────────────────────────

if __name__ == "__main__":
    print("=== PRUEBA CARRITO ===\n")
    tid = "test"
    iniciar_carrito(tid)
    casos = [
        ("2 cafés",                         "2x Cafe Caliente - $1.50"),
        ("3 tés",                            "3x Te Caliente - $2.25"),
        ("una michelada glacial",            "1x Michelada Glacial - $3.50"),
        ("Y la rusa?",                       "[informativa - no agrega]"),
        ("2 empanadas hawaianas y 2 tostadas mixtas", "2x Empanada Hawaiana + 2x Tostada Mixta"),
        ("dame 2 micheladas tradicionales",  "2x Michelada Tradicional - $6.00"),
        ("un granizado pequeno de mora",     "1x Granizado Pequeno (Mora) - $1.50"),
    ]
    for texto, esperado in casos:
        iniciar_carrito(tid)
        print(f"Texto:    '{texto}'")
        print(f"Esperado: {esperado}")
        informativa = es_pregunta_informativa(texto)
        if informativa:
            print(f"Resultado: [pregunta informativa - correcto]")
        else:
            resultado = agregar_desde_mensaje(tid, texto)
            print(f"Resultado: {resultado}")
        print()
    print("=== FIN PRUEBA ===")
