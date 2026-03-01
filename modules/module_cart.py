# module_cart.py — Carrito de compras RODAVI BAR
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

def detectar_cantidad_sola(texto: str) -> int | None:
    """Detecta mensajes como 'dame 2', 'si dame 2', 'quiero 3', 'dos por favor'.
    Retorna la cantidad si se detecta, None si el mensaje no es solo una cantidad."""
    texto_norm = normalizar(texto)

    # Si contiene un nombre de producto, no es "cantidad sola"
    for producto in CATALOGO:
        for nombre in producto["nombres"]:
            if normalizar(nombre) in texto_norm:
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


def es_pregunta_informativa(texto: str) -> bool:
    """
    Detecta si el mensaje es una consulta informativa sobre un producto
    (NO debe agregarse al carrito).

    Cubre dos casos:
    1. Frases directas: "que tiene la michelada rusa?"
    2. Seguimiento contextual: "Y la rusa?", "Y el glacial?", "También la luna azul?"

    Para el caso 2 se usa re.match con inicio de mensaje para evitar falsos
    positivos en pedidos reales como "quiero una rusa y la luna azul".
    """
    texto_lower = normalizar(texto)

    # Caso 1: frases informativas directas
    if any(p in texto_lower for p in PREGUNTAS_INFO):
        return True

    # Caso 2: seguimiento contextual — mensaje que EMPIEZA con "y la/el/esa/ese"
    # "Y la rusa?" → True  |  "quiero una y la otra" → False (no empieza con "y la")
    if re.match(r'^(y|tambien)\s+(la|el|esa|ese|las|los)\s+\S', texto_lower):
        return True

    return False


def detectar_items_en_mensaje(texto_usuario: str) -> list:
    texto_norm = normalizar(texto_usuario)
    items_detectados = []

    for producto in CATALOGO:
        for nombre_clave in producto["nombres"]:
            nombre_norm = normalizar(nombre_clave)

            # Para "te" y "cafe" verificar contexto para evitar falsos positivos
            if nombre_norm in ["te", "cafe"]:
                patron_explicito = r"\b(un|una|quiero|dame|trae)\s+" + re.escape(nombre_norm) + r"\b"
                if not re.search(patron_explicito, texto_norm):
                    continue

            nombre_plural  = nombre_norm + "s"
            nombre_plural2 = nombre_norm[:-1] + "as" if nombre_norm.endswith("a") else nombre_norm + "s"
            coincide = (nombre_norm in texto_norm or
                        nombre_plural in texto_norm or
                        nombre_plural2 in texto_norm)
            if coincide:
                patron_cantidad = (r"(\d+|un|una|uno|dos|tres|cuatro|cinco)\s+(?:"
                                   + re.escape(nombre_norm) + r"|" + re.escape(nombre_plural) + r")")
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
                    "nombre": nombre_display,
                    "precio": producto["precio"],
                    "cantidad": cantidad,
                    "categoria": producto["categoria"],
                    "sabor": sabor
                })
                break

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
    # No agregar al carrito si es una pregunta informativa
    if es_pregunta_informativa(texto_usuario):
        print(f"[CARRITO] Pregunta informativa detectada, no se agrega: {texto_usuario[:50]}")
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


if __name__ == "__main__":
    print("=== PRUEBA CARRITO ===")
    tid = "test"
    iniciar_carrito(tid)
    casos = [
        "una michelada glacial",
        "Y la rusa?",           # ← debe ser informativa, NO agregar al carrito
        "Y el glacial?",        # ← ídem
        "dame 2 micheladas tradicionales",
        "un granizado pequeno de mora",
    ]
    for caso in casos:
        print(f"\nTexto: '{caso}'")
        print(f"  Informativa: {es_pregunta_informativa(caso)}")
        resultado = agregar_desde_mensaje(tid, caso)
        print(f"  Agregado: {resultado}")
    print()
    print(get_resumen_carrito(tid, "RDB-TEST-0001"))
