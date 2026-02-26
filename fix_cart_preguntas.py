
import sys
sys.path.insert(0, "C:/rodavi_bar_bot")

content = open("C:/rodavi_bar_bot/modules/module_cart.py", "r", encoding="utf-8").read()

# Agregar funcion para detectar si el mensaje es una pregunta informativa
old = "def detectar_items_en_mensaje(texto_usuario: str) -> list:"
new = """PREGUNTAS_INFO = [
    "que tiene", "que lleva", "como es", "que ingredientes", "cuales son",
    "que es la", "que es el", "de que es", "como esta hecha", "como esta hecho",
    "me puedes decir", "me dices", "cuentame", "explicame", "que contiene",
    "que trae", "que le ponen", "como se prepara"
]

def es_pregunta_informativa(texto: str) -> bool:
    texto_lower = normalizar(texto)
    return any(p in texto_lower for p in PREGUNTAS_INFO)

def detectar_items_en_mensaje(texto_usuario: str) -> list:"""

if old in content:
    content = content.replace(old, new)
    print("Funcion es_pregunta_informativa agregada OK")
else:
    print("ERROR: texto no encontrado")

# Modificar agregar_desde_mensaje para saltar preguntas
old2 = """def agregar_desde_mensaje(telegram_id: str, texto_usuario: str) -> list:
    items = detectar_items_en_mensaje(texto_usuario)"""

new2 = """def agregar_desde_mensaje(telegram_id: str, texto_usuario: str) -> list:
    # No agregar al carrito si es una pregunta informativa
    if es_pregunta_informativa(texto_usuario):
        print(f"[CARRITO] Pregunta informativa detectada, no se agrega: {texto_usuario[:50]}")
        return []
    items = detectar_items_en_mensaje(texto_usuario)"""

if old2 in content:
    content = content.replace(old2, new2)
    print("agregar_desde_mensaje actualizado OK")
else:
    print("ERROR: texto agregar_desde_mensaje no encontrado")

open("C:/rodavi_bar_bot/modules/module_cart.py", "w", encoding="utf-8").write(content)
print("module_cart.py guardado")
