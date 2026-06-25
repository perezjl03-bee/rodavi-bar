# module_security.py — Seguridad y control de acceso RODAVI BAR
# Responsabilidades:
#   1. Verificación de roles (quién puede hacer qué)
#   2. Anti-spam / rate limiting (30 mensajes/minuto por usuario)
#   3. Registro de auditoría en BD para acciones sensibles
#   4. Validaciones específicas: confirmar pago, despachar pedido

import logging
logger = logging.getLogger(__name__)
import sqlite3
import os
import json
import sys
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from config import (DB_PATH, ROL_CLIENTE, ROL_DELIVERY, ROL_EMPLEADO,
                    ROL_ADMIN_NEGOCIO, ADMIN_CHAT_ID)

# ─────────────────────────────────────────────
# CONFIGURACIÓN DE SEGURIDAD
# ─────────────────────────────────────────────

RATE_LIMIT_MENSAJES   = 30   # mensajes permitidos por ventana
RATE_LIMIT_VENTANA    = 60   # ventana en segundos (1 minuto)
BLOQUEO_DURACION      = 60   # segundos de bloqueo al exceder el límite

# Quién puede confirmar pagos
ROLES_CONFIRMAR_PAGO   = {ROL_ADMIN_NEGOCIO}

# Quién puede marcar un pedido como despachado
ROLES_DESPACHAR        = {ROL_EMPLEADO, ROL_ADMIN_NEGOCIO}

# Quién puede ver reportes
ROLES_REPORTES         = {ROL_ADMIN_NEGOCIO}

# Quién puede gestionar el sistema (admin total)
ROLES_ADMIN_SISTEMA    = {ROL_ADMIN_NEGOCIO}


# ─────────────────────────────────────────────
# CONEXIÓN A BD
# ─────────────────────────────────────────────

def _get_connection():
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


# ─────────────────────────────────────────────
# 1. VERIFICACIÓN DE ROLES
# ─────────────────────────────────────────────

def get_rol(telegram_id: str) -> str:
    """Devuelve el rol actual del usuario. Si no existe lo trata como cliente."""
    conn = _get_connection()
    c = conn.cursor()
    c.execute("SELECT rol FROM usuarios WHERE telegram_id = ?", (str(telegram_id),))
    row = c.fetchone()
    conn.close()
    return row["rol"] if row else ROL_CLIENTE


def check_rol(telegram_id: str, roles_permitidos: list | set) -> bool:
    """
    Verifica si el usuario tiene alguno de los roles permitidos.
    
    Uso:
        if not check_rol(tid, [ROL_ADMIN_NEGOCIO]):
            return  # sin permiso
    """
    rol_actual = get_rol(str(telegram_id))
    return rol_actual in roles_permitidos


def require_admin_negocio(telegram_id: str) -> bool:
    """Atajo: True si es admin_negocio (acceso total)."""
    return check_rol(telegram_id, ROLES_ADMIN_SISTEMA)


def require_empleado(telegram_id: str) -> bool:
    """Atajo: True si es empleado o admin_negocio."""
    return check_rol(telegram_id, {ROL_EMPLEADO, ROL_ADMIN_NEGOCIO})


def require_delivery(telegram_id: str) -> bool:
    """Atajo: True si es delivery (solo gestiona sus propias entregas)."""
    return get_rol(str(telegram_id)) == ROL_DELIVERY


# ─────────────────────────────────────────────
# 2. VALIDACIONES ESPECÍFICAS DE ACCIONES
# ─────────────────────────────────────────────

def puede_confirmar_pago(telegram_id: str) -> bool:
    """
    Solo admin_negocio puede presionar 'Confirmado' en pagos.
    Si el telegram_id coincide con ADMIN_CHAT_ID se autoriza directamente.
    """
    tid = str(telegram_id)
    # ADMIN_CHAT_ID siempre tiene permiso, independientemente del rol en BD
    if tid == str(ADMIN_CHAT_ID):
        log_accion(tid, "intento_confirmar_pago",
                   {"autorizado": True, "via": "admin_chat_id"})
        return True
    resultado = check_rol(tid, ROLES_CONFIRMAR_PAGO)
    log_accion(tid, "intento_confirmar_pago",
               {"autorizado": resultado, "rol": get_rol(tid)})
    return resultado


def puede_despachar(telegram_id: str) -> bool:
    """
    Empleado y admin_negocio pueden marcar 'Pedido despachado'.
    ADMIN_CHAT_ID siempre puede despachar.
    """
    tid = str(telegram_id)
    if tid == str(ADMIN_CHAT_ID):
        log_accion(tid, "intento_despachar",
                   {"autorizado": True, "via": "admin_chat_id"})
        return True
    resultado = check_rol(tid, ROLES_DESPACHAR)
    log_accion(tid, "intento_despachar",
               {"autorizado": resultado, "rol": get_rol(tid)})
    return resultado


def puede_ver_reportes(telegram_id: str) -> bool:
    """Solo admin_negocio puede ver reportes."""
    return check_rol(str(telegram_id), ROLES_REPORTES)


def puede_gestionar_usuarios(telegram_id: str) -> bool:
    """Solo admins pueden crear/cambiar roles de usuarios."""
    return check_rol(str(telegram_id), ROLES_ADMIN_SISTEMA)


def puede_modificar_menu(telegram_id: str) -> bool:
    """Solo admins pueden cambiar precios y características del menú."""
    return check_rol(str(telegram_id), ROLES_ADMIN_SISTEMA)


# ─────────────────────────────────────────────
# 3. ANTI-SPAM / RATE LIMITING
# ─────────────────────────────────────────────

def check_rate_limit(telegram_id: str) -> tuple[bool, int]:
    """
    Verifica si el usuario puede enviar un mensaje ahora.
    
    Devuelve:
        (True, 0)             → puede enviar, sin restricción
        (False, segundos)     → bloqueado, indica cuántos segundos faltan

    Lógica:
        - Ventana deslizante de 60 segundos
        - Máximo 30 mensajes por ventana
        - Si supera el límite: bloqueo de 60 segundos
    """
    conn = _get_connection()
    c = conn.cursor()
    ahora = datetime.now()
    tid = str(telegram_id)

    c.execute("SELECT * FROM rate_limit WHERE telegram_id = ?", (tid,))
    row = c.fetchone()

    # ── Caso 1: usuario bloqueado ──────────────────
    if row and row["bloqueado_hasta"]:
        bloqueado_hasta = datetime.fromisoformat(row["bloqueado_hasta"])
        if ahora < bloqueado_hasta:
            segundos_restantes = int((bloqueado_hasta - ahora).total_seconds())
            conn.close()
            logger.info(f"[SECURITY] Spam bloqueado: {tid} — {segundos_restantes}s restantes")
            return False, segundos_restantes
        else:
            # Bloqueo expirado: resetear
            conn.execute(
                "UPDATE rate_limit SET contador = 0, ventana_inicio = ?, bloqueado_hasta = NULL "
                "WHERE telegram_id = ?",
                (ahora.isoformat(), tid)
            )
            conn.commit()
            conn.close()
            return True, 0

    # ── Caso 2: sin registro previo ────────────────
    if not row:
        conn.execute(
            "INSERT INTO rate_limit (telegram_id, contador, ventana_inicio) VALUES (?, 1, ?)",
            (tid, ahora.isoformat())
        )
        conn.commit()
        conn.close()
        return True, 0

    # ── Caso 3: dentro de la ventana ──────────────
    ventana_inicio = datetime.fromisoformat(row["ventana_inicio"])
    segundos_transcurridos = (ahora - ventana_inicio).total_seconds()

    if segundos_transcurridos > RATE_LIMIT_VENTANA:
        # Ventana expirada: reiniciar contador
        conn.execute(
            "UPDATE rate_limit SET contador = 1, ventana_inicio = ?, bloqueado_hasta = NULL "
            "WHERE telegram_id = ?",
            (ahora.isoformat(), tid)
        )
        conn.commit()
        conn.close()
        return True, 0

    nuevo_contador = row["contador"] + 1

    if nuevo_contador > RATE_LIMIT_MENSAJES:
        # Supera el límite: bloquear
        bloqueado_hasta = ahora + timedelta(seconds=BLOQUEO_DURACION)
        conn.execute(
            "UPDATE rate_limit SET contador = ?, bloqueado_hasta = ? WHERE telegram_id = ?",
            (nuevo_contador, bloqueado_hasta.isoformat(), tid)
        )
        conn.commit()
        conn.close()
        log_accion(tid, "spam_detectado",
                   {"mensajes_en_ventana": nuevo_contador,
                    "bloqueado_hasta": bloqueado_hasta.isoformat()})
        logger.warning(f"[SECURITY] Spam detectado y bloqueado: {tid}")
        return False, BLOQUEO_DURACION

    # Dentro del límite: incrementar contador
    conn.execute(
        "UPDATE rate_limit SET contador = ? WHERE telegram_id = ?",
        (nuevo_contador, tid)
    )
    conn.commit()
    conn.close()
    return True, 0


def desbloquear_usuario(telegram_id: str):
    """Desbloquea manualmente a un usuario (uso admin)."""
    conn = _get_connection()
    conn.execute(
        "UPDATE rate_limit SET contador = 0, bloqueado_hasta = NULL WHERE telegram_id = ?",
        (str(telegram_id),)
    )
    conn.commit()
    conn.close()
    log_accion(telegram_id, "usuario_desbloqueado_manualmente", {})
    logger.info(f"[SECURITY] Usuario desbloqueado manualmente: {telegram_id}")


# ─────────────────────────────────────────────
# 4. AUDITORÍA DE ACCIONES SENSIBLES
# ─────────────────────────────────────────────

def log_accion(telegram_id: str, accion: str, detalle: dict = None):
    """
    Registra en la tabla 'auditoria' cualquier acción sensible del sistema.
    
    Acciones que se deben registrar:
        confirmar_pago, error_pago, despachar_pedido, cambiar_rol,
        modificar_menu, crear_usuario, spam_detectado, acceso_denegado,
        cambiar_precio, ver_reportes, etc.

    Uso:
        log_accion(telegram_id, "confirmar_pago", {"numero_orden": "ORD-001"})
    """
    try:
        conn = _get_connection()
        rol = get_rol(str(telegram_id))
        detalle_json = json.dumps(detalle or {}, ensure_ascii=False)
        conn.execute(
            "INSERT INTO auditoria (telegram_id, rol, accion, detalle) VALUES (?, ?, ?, ?)",
            (str(telegram_id), rol, accion, detalle_json)
        )
        conn.commit()
        conn.close()
    except Exception as e:
        # Nunca debe romper el flujo principal
        logger.error(f"[SECURITY] Error al registrar auditoría: {e}")


def get_auditoria(telegram_id: str = None, limite: int = 50) -> list[dict]:
    """
    Devuelve los últimos registros de auditoría.
    
    Si se pasa telegram_id filtra por ese usuario.
    Si se pasa None devuelve todos (para el admin del negocio).
    
    Uso en module_admin.py:
        registros = get_auditoria(limite=20)
        registros = get_auditoria(telegram_id="123456", limite=10)
    """
    conn = _get_connection()
    c = conn.cursor()
    if telegram_id:
        c.execute(
            "SELECT * FROM auditoria WHERE telegram_id = ? ORDER BY timestamp DESC LIMIT ?",
            (str(telegram_id), limite)
        )
    else:
        c.execute(
            "SELECT * FROM auditoria ORDER BY timestamp DESC LIMIT ?",
            (limite,)
        )
    rows = [dict(r) for r in c.fetchall()]
    conn.close()
    return rows


def get_auditoria_accion(accion: str, limite: int = 50) -> list[dict]:
    """
    Filtra auditoría por tipo de acción.
    
    Uso: ver todos los intentos de confirmar pago, o todos los spams detectados.
        registros = get_auditoria_accion("spam_detectado")
        registros = get_auditoria_accion("acceso_denegado")
    """
    conn = _get_connection()
    c = conn.cursor()
    c.execute(
        "SELECT * FROM auditoria WHERE accion = ? ORDER BY timestamp DESC LIMIT ?",
        (accion, limite)
    )
    rows = [dict(r) for r in c.fetchall()]
    conn.close()
    return rows


# ─────────────────────────────────────────────
# MENSAJE DE ACCESO DENEGADO ESTÁNDAR
# ─────────────────────────────────────────────

def msg_acceso_denegado(rol_actual: str = None) -> str:
    """
    Devuelve un mensaje estándar cuando se niega el acceso.
    Usado en main_bot.py y en los módulos futuros.
    """
    return "No tienes permiso para realizar esta acción."


def msg_spam_bloqueado(segundos: int) -> str:
    """Mensaje estándar cuando un usuario es bloqueado por spam."""
    return (f"Estás enviando mensajes muy rápido. "
            f"Por favor espera {segundos} segundos antes de continuar.")


# ─────────────────────────────────────────────
# VALIDACIÓN DE CÉDULA ECUATORIANA
# ─────────────────────────────────────────────

def validar_cedula_ecuatoriana(cedula: str) -> bool:
    """
    Valida una cédula de identidad ecuatoriana con el algoritmo oficial (módulo 10).

    Reglas del Registro Civil:
      1. Exactamente 10 dígitos numéricos.
      2. Dígitos 1-2: código de provincia (01–24) o 30 (extranjero).
      3. Dígito 3: 0-5 → persona natural | 6 → entidad pública | 9 → persona jurídica.
         (Los tres tipos son aceptados por el bot para facturación.)
      4. Dígito 10: verificador.
         Algoritmo módulo 10:
           - Multiplicar dígitos 1-9 por [2,1,2,1,2,1,2,1,2]
           - Si producto >= 10 → restar 9
           - Sumar todos los resultados
           - Verificador = (10 - suma % 10) % 10

    Uso en flujo domicilio:
        from modules.module_security import validar_cedula_ecuatoriana
        if not validar_cedula_ecuatoriana(cedula):
            await msg.reply_text(MSG_CEDULA_INVALIDA, parse_mode='Markdown')
            return

    Retorna True si la cédula es válida, False en cualquier otro caso.
    """
    if not cedula or not isinstance(cedula, str):
        return False
    cedula = cedula.strip()
    if not cedula.isdigit() or len(cedula) != 10:
        return False

    provincia = int(cedula[:2])
    if not (1 <= provincia <= 24 or provincia == 30):
        return False

    tercer = int(cedula[2])
    # Acepta: natural (0-5), pública (6), jurídica (9)
    if tercer >= 6 and tercer not in (6, 9):
        return False

    coeficientes = [2, 1, 2, 1, 2, 1, 2, 1, 2]
    suma = 0
    for i, coef in enumerate(coeficientes):
        val = int(cedula[i]) * coef
        if val >= 10:
            val -= 9
        suma += val

    verificador = (10 - (suma % 10)) % 10
    return verificador == int(cedula[9])
