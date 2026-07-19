# module_orders.py — Gestión de pedidos RODAVI BAR
import json
import uuid
import sqlite3
import sys
from datetime import datetime

from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from config import DB_PATH

def get_connection():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def generar_numero_orden() -> str:
    """Genera un número de orden único"""
    fecha = datetime.now().strftime("%Y%m%d")
    codigo = str(uuid.uuid4())[:4].upper()
    return f"RDB-{fecha}-{codigo}"

def calcular_tiempo_estimado(items: list) -> int:
    """Calcula tiempo total en minutos considerando preparación en paralelo"""
    conteos = {
        'michelada': 0, 'granizado': 0, 'jugo': 0,
        'batido': 0, 'bebida_caliente': 0, 'empanada': 0,
        'tostada': 0, 'coctel': 0,
    }
    for item in items:
        cat = item.get('categoria', '')
        if cat in conteos:
            conteos[cat] += item.get('cantidad', 1)

    tiempos = {}
    if conteos['michelada'] > 0:
        tiempos['michelada'] = 4 + (conteos['michelada'] - 1) * 3
    if conteos['granizado'] > 0:
        tiempos['granizado'] = 3 * conteos['granizado']
    if conteos['jugo'] > 0:
        tiempos['jugo'] = 3 * conteos['jugo']
    if conteos['batido'] > 0:
        tiempos['batido'] = 3 * conteos['batido']
    if conteos['bebida_caliente'] > 0:
        tiempos['bebida_caliente'] = 4 + (conteos['bebida_caliente'] - 1) * 3
    if conteos['empanada'] > 0:
        tiempos['empanada'] = 5 + (conteos['empanada'] - 1) * 2
    if conteos['tostada'] > 0:
        tiempos['tostada'] = 5 + (conteos['tostada'] - 1) * 3
    if conteos['coctel'] > 0:
        tiempos['coctel'] = 5 + (conteos['coctel'] - 1) * 4

    # Procesos en paralelo: el tiempo total es el MÁXIMO
    return max(tiempos.values()) if tiempos else 10

def crear_pedido(telegram_cliente: str, items: list, tipo: str,
                 numero_orden: str = None) -> dict:
    """
    Crea un nuevo pedido en la base de datos.

    Parámetro numero_orden (opcional):
        Si se pasa, usa ese número en lugar de generar uno nuevo.
        Útil cuando el número ya fue generado en memoria (pedidos_tmp)
        y necesitamos persistirlo en la BD sin cambiar la referencia.

    Usa INSERT OR IGNORE para ser idempotente: si el pedido ya existe
    (llamada duplicada por reintentos), no lanza error ni crea duplicados.
    """
    numero = numero_orden or generar_numero_orden()
    total  = sum(i['precio'] * i['cantidad'] for i in items)
    tiempo = calcular_tiempo_estimado(items)
    conn = get_connection()
    try:
        conn.execute(
            '''INSERT OR IGNORE INTO pedidos
               (numero_orden, telegram_cliente, items, total, tipo, tiempo_estimado)
               VALUES (?, ?, ?, ?, ?, ?)''',
            (numero, telegram_cliente, json.dumps(items), total, tipo, tiempo)
        )
        conn.commit()
    except Exception as e:
        print(f"[ORDERS] Error guardando pedido {numero}: {e}")
    finally:
        conn.close()
    return {
        'numero':          numero,
        'numero_orden':    numero,   # alias para compatibilidad con get_pedido()
        'total':           total,
        'tiempo':          tiempo,
        'tiempo_estimado': tiempo,   # alias
        'items':           items,
        'tipo':            tipo,
    }

def actualizar_estado_pedido(numero_orden: str, nuevo_estado: str):
    """Actualiza el estado de un pedido"""
    conn = get_connection()
    conn.execute(
        'UPDATE pedidos SET estado = ? WHERE numero_orden = ?',
        (nuevo_estado, numero_orden)
    )
    conn.commit()
    conn.close()

def get_pedido(numero_orden: str) -> dict:
    """Obtiene un pedido por su número"""
    conn = get_connection()
    c = conn.cursor()
    c.execute('SELECT * FROM pedidos WHERE numero_orden = ?', (numero_orden,))
    row = c.fetchone()
    conn.close()
    return dict(row) if row else None

def get_resumen_pedido(pedido: dict) -> str:
    """
    Genera texto de confirmación del pedido para enviar al cliente.

    FIX: antes accedía directamente a pedido['numero'] y pedido['tiempo'],
    lo que causaba KeyError cuando el pedido venía de get_pedido() (BD),
    donde las claves son 'numero_orden' y 'tiempo_estimado'.
    Ahora es tolerante a ambas fuentes: crear_pedido() y get_pedido().
    """
    # ── Claves tolerantes: dict de crear_pedido() O dict de get_pedido() ──
    numero = pedido.get('numero') or pedido.get('numero_orden', 'N/A')
    tiempo = pedido.get('tiempo') or pedido.get('tiempo_estimado', '?')
    total  = pedido.get('total', 0)

    # items puede venir como lista (crear_pedido) o como JSON string (BD)
    raw_items = pedido.get('items', [])
    if isinstance(raw_items, str):
        try:
            items = json.loads(raw_items)
        except (json.JSONDecodeError, TypeError):
            items = []
    else:
        items = raw_items

    texto  = f"📋 *RESUMEN DE TU PEDIDO*\n"
    texto += f"━━━━━━━━━━━━━━━━━━━━━\n"
    texto += f"🔖 Orden: `{numero}`\n\n"
    for item in items:
        subtotal = item['precio'] * item['cantidad']
        texto += f"• {item['cantidad']}x {item['nombre']}"
        if item.get('sabor'):
            texto += f" ({item['sabor']})"
        texto += f" — ${subtotal:.2f}\n"
    texto += f"\n━━━━━━━━━━━━━━━━━━━━━\n"
    texto += f"💰 *Total: ${total:.2f}*\n"
    texto += f"⏱️ Tiempo estimado: *{tiempo} minutos*\n\n"
    texto += "¿Está correcto tu pedido o deseas hacer algún cambio? 😊"
    return texto


if __name__ == '__main__':
    # Prueba del módulo
    items_prueba = [
        {'nombre': 'Tradicional', 'precio': 3.00, 'cantidad': 2,
         'categoria': 'michelada', 'sabor': None},
        {'nombre': 'Granizado Grande', 'precio': 2.50, 'cantidad': 1,
         'categoria': 'granizado', 'sabor': 'Mango'},
        {'nombre': 'Empanada de Pollo', 'precio': 1.00, 'cantidad': 3,
         'categoria': 'empanada', 'sabor': None},
    ]
    pedido = crear_pedido('123456789', items_prueba, 'bar')
    print(get_resumen_pedido(pedido))
    print(f"\n✅ Tiempo calculado: {pedido['tiempo']} minutos")
