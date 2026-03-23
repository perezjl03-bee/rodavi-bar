# module_payments.py — Gestión de pagos RODAVI BAR
import sqlite3
import sys

from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from config import (DB_PATH, BANCO_PICHINCHA_CUENTA, BANCO_TITULAR,
                    CEDULA_PARA_OTROS_BANCOS)

def get_connection():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def get_instrucciones_pago(tipo_servicio: str, metodo: str,
                            banco_cliente: str = None) -> str:
    """Devuelve las instrucciones de pago según el tipo de servicio y método"""

    if tipo_servicio in ['domicilio', 'llevar']:
        # Solo transferencia para domicilio y para llevar
        msg = "💳 *Datos para transferencia bancaria:*\n"
        msg += "━━━━━━━━━━━━━━━━━━━━━\n"
        msg += f"🏦 Banco Pichincha\n"
        msg += f"📋 Cuenta Ahorro: `{BANCO_PICHINCHA_CUENTA}`\n"
        msg += f"👤 Titular: {BANCO_TITULAR}\n"
        if banco_cliente and 'pichincha' not in banco_cliente.lower():
            msg += f"🪪 Cédula: `{CEDULA_PARA_OTROS_BANCOS}`\n"
        msg += "━━━━━━━━━━━━━━━━━━━━━\n"
        msg += "📸 Por favor envíame una foto del comprobante de pago."
        return msg

    elif tipo_servicio == 'bar':
        if metodo == 'transferencia':
            msg = "💳 *Datos para transferencia bancaria:*\n"
            msg += "━━━━━━━━━━━━━━━━━━━━━\n"
            msg += f"🏦 Banco Pichincha\n"
            msg += f"📋 Cuenta Ahorro: `{BANCO_PICHINCHA_CUENTA}`\n"
            msg += f"👤 Titular: {BANCO_TITULAR}\n"
            if banco_cliente and 'pichincha' not in banco_cliente.lower():
                msg += f"🪪 Cédula: `{CEDULA_PARA_OTROS_BANCOS}`\n"
            msg += "━━━━━━━━━━━━━━━━━━━━━\n"
            msg += "📸 Por favor envíame una foto del comprobante de pago."
            return msg

        elif metodo == 'deuna':
            # De Una! solo en bar: el cliente pide el QR al administrador
            msg = "📱 *Pago con De Una! (Banco Pichincha):*\n"
            msg += "━━━━━━━━━━━━━━━━━━━━━\n"
            msg += "Por favor solicita al administrador del local "
            msg += "que te muestre el código QR para realizar el pago. 😊\n"
            msg += "━━━━━━━━━━━━━━━━━━━━━\n"
            msg += "📸 Una vez realizado el pago, envíame una foto "
            msg += "del comprobante."
            return msg

        elif metodo == 'efectivo':
            return ("💵 *Pago al contado:*\n"
                    "Por favor acércate a la barra y paga directamente "
                    "al administrador del local. 😊")

    return "Método de pago no reconocido."

def get_opciones_pago_texto(tipo_servicio: str) -> str:
    """Devuelve las opciones de pago disponibles según el tipo de servicio"""
    if tipo_servicio in ['domicilio', 'llevar']:
        return ("💳 Para este pedido el pago es únicamente por "
                "*transferencia bancaria*.\n\n"
                "¿Desde qué banco vas a transferir? 😊\n"
                "(Aceptamos: Banco Pichincha, Banco Guayaquil, Produbanco)")
    elif tipo_servicio == 'bar':
        return ("¿Cómo deseas pagar? 😊\n\n"
                "1️⃣ Efectivo — pago en caja\n"
                "2️⃣ Transferencia bancaria\n"
                "3️⃣ De Una! — solo Banco Pichincha, "
                "solicita el QR al administrador")

def registrar_pago(numero_orden: str, metodo: str, valor: float):
    """Registra un intento de pago en la base de datos"""
    conn = get_connection()
    conn.execute(
        '''INSERT INTO pagos (numero_orden, metodo, valor)
           VALUES (?, ?, ?)''',
        (numero_orden, metodo, valor)
    )
    conn.commit()
    conn.close()

def confirmar_pago(numero_orden: str, confirmado_por: str):
    """
    Marca el pago como confirmado.

    ── CORRECCIÓN BUG #1 ───────────────────────────────────────────────────
    Antes: el segundo UPDATE guardaba 'confirmado_por' (el ID de Telegram del
    admin, ej: "123456789") en el campo metodo_pago de la tabla pedidos.
    Esto corrompía la BD y rompería los reportes.

    Ahora: se recupera el método real (efectivo / transferencia / deuna) desde
    la tabla 'pagos', donde registrar_pago() lo guarda correctamente.
    Si por alguna razón no hay registro previo (edge case), se usa 'efectivo'
    como valor por defecto seguro en lugar del ID del admin.
    ────────────────────────────────────────────────────────────────────────
    """
    conn = get_connection()
    c = conn.cursor()

    # Recuperar el método real registrado por registrar_pago()
    c.execute(
        "SELECT metodo FROM pagos WHERE numero_orden = ? ORDER BY id DESC LIMIT 1",
        (numero_orden,)
    )
    row = c.fetchone()
    metodo_real = row["metodo"] if row else "efectivo"

    conn.execute(
        '''UPDATE pagos SET estado = 'confirmado', confirmado_por = ?
           WHERE numero_orden = ?''',
        (confirmado_por, numero_orden)
    )
    conn.execute(
        "UPDATE pedidos SET estado = 'pago_confirmado', metodo_pago = ? WHERE numero_orden = ?",
        (metodo_real, numero_orden)   # ← ahora guarda el método correcto
    )
    conn.commit()
    conn.close()

def rechazar_pago(numero_orden: str):
    """Marca el pago como con error"""
    conn = get_connection()
    conn.execute(
        "UPDATE pagos SET estado = 'error' WHERE numero_orden = ?",
        (numero_orden,)
    )
    conn.commit()
    conn.close()

if __name__ == '__main__':
    print("=== PRUEBA MÓDULO DE PAGOS ===\n")
    print("--- Opciones pago en bar ---")
    print(get_opciones_pago_texto('bar'))
    print("\n--- Pago De Una! en bar ---")
    print(get_instrucciones_pago('bar', 'deuna'))
    print("\n--- Pago domicilio desde Banco Guayaquil ---")
    print(get_instrucciones_pago('domicilio', 'transferencia', 'Banco Guayaquil'))
    print("\n--- Opciones pago domicilio ---")
    print(get_opciones_pago_texto('domicilio'))
