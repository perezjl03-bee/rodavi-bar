# module_menu.py — Gestión del menú RODAVI BAR
import json
import sys

from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from config import MENU_PATH

def cargar_menu() -> dict:
    """Carga el menú desde el archivo JSON"""
    with open(MENU_PATH, 'r', encoding='utf-8') as f:
        return json.load(f)

def get_menu_texto() -> str:
    """Devuelve el menú completo en formato texto para enviar por Telegram"""
    menu = cargar_menu()
    texto = "🍺 *MENÚ RODAVI BAR*\n"
    texto += "━━━━━━━━━━━━━━━━━━━━━\n\n"
    for categoria in menu['categorias'].values():
        texto += f"*{categoria['nombre']}*\n"
        for p in categoria['productos']:
            texto += f"  • {p['nombre']} — *${p['precio']:.2f}*\n"
            texto += f"    _{p['descripcion']}_\n"
        texto += "\n"
    texto += "━━━━━━━━━━━━━━━━━━━━━\n"
    texto += "⏰ *Horario:*\n"
    texto += "Lun-Jue y Dom: 14:00 - 22:00\n"
    texto += "Vie, Sáb y Feriados: 14:00 - 00:00"
    return texto

def buscar_producto(nombre_busqueda: str) -> list:
    """Busca productos por nombre, devuelve lista de coincidencias"""
    menu = cargar_menu()
    resultados = []
    busqueda = nombre_busqueda.lower()
    for categoria in menu['categorias'].values():
        for p in categoria['productos']:
            if busqueda in p['nombre'].lower() or busqueda in p['descripcion'].lower():
                resultados.append(p)
    return resultados

def get_producto_por_id(producto_id: str) -> dict:
    """Devuelve un producto específico por su ID"""
    menu = cargar_menu()
    for categoria in menu['categorias'].values():
        for p in categoria['productos']:
            if p['id'] == producto_id:
                return p
    return None

def get_menu_para_ia() -> str:
    """Devuelve el menú en formato compacto para el contexto de la IA"""
    menu = cargar_menu()
    texto = "MENÚ DISPONIBLE:\n"
    for categoria in menu['categorias'].values():
        texto += f"\n{categoria['nombre']}:\n"
        for p in categoria['productos']:
            texto += f"- {p['nombre']}: ${p['precio']:.2f} ({p['descripcion']})\n"
    return texto

if __name__ == '__main__':
    print(get_menu_texto())