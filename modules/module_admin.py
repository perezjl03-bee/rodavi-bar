# module_admin.py — Panel de administración por Telegram RODAVI BAR
# Acceso: solo ROL_ADMIN_NEGOCIO y ROL_ADMIN_TECNICO
# Activación: comando /admin en el chat personal del administrador
#
# INTEGRACIÓN EN main_bot.py (ya aplicada si usaste el main_bot.py generado):
#   1. from modules.module_admin import handle_admin_command, handle_admin_callback, handle_admin_mensaje
#   2. app.add_handler(CommandHandler("admin", handle_admin_command))
#   3. En handle_botones → if query.data.startswith("adm_"): await handle_admin_callback(...)
#   4. En handle_texto   → if await handle_admin_mensaje(update, context): return

import sys
import json
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import ContextTypes

from config import (ROL_CLIENTE, ROL_DELIVERY, ROL_EMPLEADO,
                    ROL_ADMIN_NEGOCIO, ROL_ADMIN_TECNICO)
from modules.module_security import (get_rol, check_rol, log_accion,
                                      get_auditoria, ROLES_ADMIN_SISTEMA)
from modules.module_database import (
    get_connection,
    get_horarios, get_horario_dia, actualizar_horario,
    get_productos_config, get_producto_config,
    actualizar_precio_producto, actualizar_descripcion_producto,
    activar_desactivar_producto, sincronizar_productos_desde_menu
)

# ─────────────────────────────────────────────
# CONSTANTES
# ─────────────────────────────────────────────

PFX = "adm_"

ROLES_ADMIN = {ROL_ADMIN_NEGOCIO, ROL_ADMIN_TECNICO}

ETIQUETAS_ROL = {
    ROL_CLIENTE:       "Clientes",
    ROL_DELIVERY:      "Delivery",
    ROL_EMPLEADO:      "Empleado",
    ROL_ADMIN_NEGOCIO: "Admin Negocio",
    ROL_ADMIN_TECNICO: "Admin Tecnico",
}

DIAS_SEMANA = {
    "lunes":     "Lunes",
    "martes":    "Martes",
    "miercoles": "Miercoles",
    "jueves":    "Jueves",
    "viernes":   "Viernes",
    "sabado":    "Sabado",
    "domingo":   "Domingo",
    "feriado":   "Feriados",
}

CATEGORIAS_ORDEN = [
    ("michelada",       "Micheladas"),
    ("granizado",       "Granizados"),
    ("jugo",            "Jugos"),
    ("batido",          "Batidos"),
    ("bebida_caliente", "Bebidas Calientes"),
    ("empanada",        "Empanadas"),
    ("tostada",         "Tostadas"),
]

# ─────────────────────────────────────────────
# HELPERS
# ─────────────────────────────────────────────

def _es_admin(telegram_id: str) -> bool:
    return check_rol(str(telegram_id), ROLES_ADMIN)

def _es_admin_tecnico(telegram_id: str) -> bool:
    return get_rol(str(telegram_id)) == ROL_ADMIN_TECNICO

def _kbd(filas: list) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(filas)

def _btn(texto: str, callback: str) -> InlineKeyboardButton:
    return InlineKeyboardButton(texto, callback_data=callback)

def _btn_volver(destino: str) -> InlineKeyboardButton:
    """
    Boton Volver. El destino puede ser simple ("main", "usuarios")
    o compuesto ("usr_list|0", "prod_cat|michelada").
    Ambos se resuelven en el bloque accion == "nav" del callback handler.
    """
    return _btn("<< Volver", f"{PFX}nav|{destino}")

async def _responder(query, texto: str, teclado=None):
    """Edita el mensaje actual. Si falla envia uno nuevo."""
    kwargs = {"parse_mode": "Markdown"}
    if teclado:
        kwargs["reply_markup"] = teclado
    try:
        await query.edit_message_text(text=texto, **kwargs)
    except Exception:
        try:
            await query.message.reply_text(text=texto, **kwargs)
        except Exception as e:
            print(f"[ADMIN] Error al responder: {e}")


# ─────────────────────────────────────────────
# COMANDO /admin
# ─────────────────────────────────────────────

async def handle_admin_command(update: Update,
                                context: ContextTypes.DEFAULT_TYPE):
    telegram_id = str(update.effective_user.id)
    if not _es_admin(telegram_id):
        await update.message.reply_text(
            "No tienes permiso para acceder al panel de administracion.")
        log_accion(telegram_id, "acceso_denegado_admin", {"cmd": "/admin"})
        return
    context.user_data.pop("admin_estado", None)
    context.user_data.pop("admin_param", None)
    log_accion(telegram_id, "acceso_panel_admin", {})
    await update.message.reply_text(
        text=_texto_menu_principal(),
        reply_markup=_teclado_menu_principal(telegram_id),
        parse_mode="Markdown"
    )


def _texto_menu_principal() -> str:
    return (
        "*PANEL DE ADMINISTRACION - RODAVI BAR*\n"
        "Que deseas gestionar?"
    )

def _teclado_menu_principal(telegram_id: str) -> InlineKeyboardMarkup:
    filas = [
        [_btn("Usuarios",        f"{PFX}nav|usuarios"),
         _btn("Productos",       f"{PFX}nav|productos")],
        [_btn("Horarios",        f"{PFX}nav|horarios"),
         _btn("Pedidos activos", f"{PFX}nav|pedidos")],
        [_btn("Reportes",        f"{PFX}nav|reportes")],
    ]
    if _es_admin_tecnico(telegram_id):
        filas.append([_btn("Sistema (tecnico)", f"{PFX}nav|sistema")])
    return _kbd(filas)


# ─────────────────────────────────────────────
# HANDLER PRINCIPAL DE CALLBACKS
# ─────────────────────────────────────────────

async def handle_admin_callback(update: Update,
                                 context: ContextTypes.DEFAULT_TYPE):
    query       = update.callback_query
    await query.answer()
    telegram_id = str(query.from_user.id)

    if not _es_admin(telegram_id):
        await query.answer("Sin permiso.", show_alert=True)
        return

    # Parsear: quitar prefijo "adm_", luego separar por "|"
    data   = query.data[len(PFX):]
    partes = data.split("|")
    accion = partes[0]
    p1     = partes[1] if len(partes) > 1 else ""
    p2     = partes[2] if len(partes) > 2 else ""

    # ── NAVEGACION ───────────────────────────────────────────────────────
    if accion == "nav":
        destino = p1
        # Destinos simples
        if destino == "main":
            await _responder(query, _texto_menu_principal(),
                             _teclado_menu_principal(telegram_id))
        elif destino == "usuarios":
            await _pantalla_usuarios(query, telegram_id)
        elif destino == "productos":
            await _pantalla_productos(query, telegram_id)
        elif destino == "horarios":
            await _pantalla_horarios(query, telegram_id)
        elif destino == "pedidos":
            await _pantalla_pedidos(query, telegram_id)
        elif destino == "reportes":
            await _pantalla_reportes(query, telegram_id)
        elif destino == "sistema":
            await _pantalla_sistema(query, telegram_id)
        # Destinos compuestos — esto es lo que corrige el bug de Volver
        elif destino == "usr_list":
            pagina = int(p2) if p2.isdigit() else 0
            await _listar_usuarios(query, telegram_id, pagina)
        elif destino == "usr_det":
            await _detalle_usuario(query, telegram_id, target_id=p2)
        elif destino == "prod_cat":
            await _listar_productos_cat(query, telegram_id, categoria=p2)
        elif destino == "prod_det":
            await _detalle_producto(query, telegram_id, codigo=p2)

    # ── USUARIOS ─────────────────────────────────────────────────────────
    elif accion == "usr_list":
        pagina = int(p1) if p1.isdigit() else 0
        await _listar_usuarios(query, telegram_id, pagina)

    elif accion == "usr_det":
        await _detalle_usuario(query, telegram_id, target_id=p1)

    elif accion == "usr_nuevo":
        context.user_data["admin_estado"] = "esperando_id_nuevo_usuario"
        await _responder(
            query,
            "*NUEVO USUARIO*\n"
            "Escribe el *Telegram ID* del nuevo usuario.\n\n"
            "Para saber el ID de alguien, pidele que le escriba a @userinfobot en Telegram.\n\n"
            "_Escribe /cancelar para salir._"
        )

    elif accion == "usr_crear":
        # p1 = target_id, p2 = rol elegido
        await _crear_usuario(query, telegram_id, target_id=p1, rol=p2,
                              nombre=context.user_data.pop("_nombre_nuevo", "Nuevo Usuario"))

    elif accion == "usr_rol":
        await _seleccionar_rol(query, telegram_id, target_id=p1)

    elif accion == "usr_setrole":
        await _aplicar_rol(query, telegram_id, target_id=p1, nuevo_rol=p2)

    elif accion == "usr_toggle":
        await _toggle_usuario(query, telegram_id, target_id=p1, activo=(p2 == "1"))

    elif accion == "usr_edit":
        # p1 = target_id, p2 = campo
        await _iniciar_edicion_usuario(query, context, telegram_id,
                                        target_id=p1, campo=p2)

    # ── PRODUCTOS ────────────────────────────────────────────────────────
    elif accion == "prod_cat":
        await _listar_productos_cat(query, telegram_id, categoria=p1)

    elif accion == "prod_det":
        await _detalle_producto(query, telegram_id, codigo=p1)

    elif accion == "prod_precio":
        prod = get_producto_config(p1)
        nombre = prod["nombre"] if prod else p1
        context.user_data["admin_estado"] = "esperando_precio"
        context.user_data["admin_param"]  = p1
        await _responder(
            query,
            f"*Cambiar precio: {nombre}*\n"
            f"Precio actual: *${prod['precio']:.2f}*\n\n"
            f"Escribe el nuevo precio (solo el numero, ej: 3.50)\n\n"
            f"_Escribe /cancelar para salir._"
        )

    elif accion == "prod_desc":
        prod = get_producto_config(p1)
        nombre      = prod["nombre"] if prod else p1
        desc_actual = (prod.get("descripcion") or "Sin descripcion") if prod else ""
        context.user_data["admin_estado"] = "esperando_descripcion"
        context.user_data["admin_param"]  = p1
        await _responder(
            query,
            f"*Editar descripcion: {nombre}*\n"
            f"Descripcion actual: _{desc_actual}_\n\n"
            f"Escribe la nueva descripcion o ingredientes:\n\n"
            f"_Escribe /cancelar para salir._"
        )

    elif accion == "prod_toggle":
        await _toggle_producto(query, telegram_id, codigo=p1)

    elif accion == "prod_sync":
        await _sincronizar_menu(query, telegram_id)

    # ── HORARIOS ─────────────────────────────────────────────────────────
    elif accion == "hora_edit":
        dia     = p1
        horario = get_horario_dia(dia)
        actual  = f"{horario['hora_apertura']} - {horario['hora_cierre']}" if horario else "No definido"
        context.user_data["admin_estado"] = "esperando_horario"
        context.user_data["admin_param"]  = dia
        await _responder(
            query,
            f"*Editar horario: {DIAS_SEMANA.get(dia, dia)}*\n"
            f"Horario actual: `{actual}`\n\n"
            f"Escribe el nuevo horario en este formato exacto:\n"
            f"`14:00-22:00`\n\n"
            f"_Escribe /cancelar para salir._"
        )

    # ── PEDIDOS ──────────────────────────────────────────────────────────
    elif accion == "ped_det":
        await _detalle_pedido(query, telegram_id, numero_orden=p1)

    # ── SISTEMA ──────────────────────────────────────────────────────────
    elif accion == "sist_audit":
        await _ver_auditoria(query, telegram_id)
    elif accion == "sist_spam":
        await _ver_bloqueados(query, telegram_id)
    elif accion == "sist_stats":
        await _ver_estadisticas(query, telegram_id)


# ─────────────────────────────────────────────
# HANDLER DE TEXTO EN FLUJOS ADMIN
# ─────────────────────────────────────────────

async def handle_admin_mensaje(update: Update,
                                context: ContextTypes.DEFAULT_TYPE) -> bool:
    """
    Llamado desde handle_texto en main_bot.py ANTES del flujo normal.
    Retorna True si el mensaje fue procesado aqui (main_bot debe hacer return).
    """
    estado = context.user_data.get("admin_estado")
    if not estado:
        return False

    telegram_id = str(update.effective_user.id)
    if not _es_admin(telegram_id):
        context.user_data.pop("admin_estado", None)
        return False

    texto = update.message.text.strip()
    param = context.user_data.get("admin_param", "")

    # Cancelar cualquier flujo
    if texto.lower() in ["/cancelar", "cancelar"]:
        context.user_data.pop("admin_estado", None)
        context.user_data.pop("admin_param", None)
        await update.message.reply_text(
            "Operacion cancelada. Usa /admin para volver al panel.")
        return True

    # ── Nuevo usuario: recibir Telegram ID ──────────────────────────────
    if estado == "esperando_id_nuevo_usuario":
        if not texto.isdigit():
            await update.message.reply_text(
                "El Telegram ID debe ser solo numeros (ej: 123456789)\n"
                "_Escribe /cancelar para salir._",
                parse_mode="Markdown"
            )
            return True
        context.user_data["admin_estado"] = "esperando_nombre_nuevo_usuario"
        context.user_data["admin_param"]  = texto
        await update.message.reply_text(
            f"ID recibido: `{texto}`\n\n"
            f"Ahora escribe el *nombre* de este usuario:\n\n"
            f"_Escribe /cancelar para salir._",
            parse_mode="Markdown"
        )
        return True

    # ── Nuevo usuario: recibir nombre y mostrar selector de rol ─────────
    if estado == "esperando_nombre_nuevo_usuario":
        if len(texto) < 2:
            await update.message.reply_text(
                "El nombre es muy corto. Intentalo de nuevo.\n"
                "_Escribe /cancelar para salir._",
                parse_mode="Markdown"
            )
            return True
        tid_nuevo = param
        context.user_data["_nombre_nuevo"] = texto  # guardamos para la creacion
        roles = [ROL_CLIENTE, ROL_EMPLEADO, ROL_DELIVERY, ROL_ADMIN_NEGOCIO]
        filas = [[_btn(ETIQUETAS_ROL[r], f"{PFX}usr_crear|{tid_nuevo}|{r}")] for r in roles]
        await update.message.reply_text(
            f"Nombre: *{texto}*\n\nQue rol le asignas?",
            reply_markup=_kbd(filas),
            parse_mode="Markdown"
        )
        context.user_data.pop("admin_estado", None)
        context.user_data.pop("admin_param", None)
        return True

    # ── Editar nombre de usuario ─────────────────────────────────────────
    if estado == "esperando_nuevo_nombre_usuario":
        if len(texto) < 2:
            await update.message.reply_text(
                "Nombre muy corto. Intentalo de nuevo.\n"
                "_Escribe /cancelar para salir._",
                parse_mode="Markdown"
            )
            return True
        conn = get_connection()
        conn.execute("UPDATE usuarios SET nombre = ? WHERE telegram_id = ?", (texto, param))
        conn.commit()
        conn.close()
        log_accion(telegram_id, "usuario_nombre_editado",
                   {"target": param, "nuevo_nombre": texto})
        context.user_data.pop("admin_estado", None)
        context.user_data.pop("admin_param", None)
        await update.message.reply_text(
            f"Nombre actualizado a *{texto}*\n\nUsa /admin para continuar.",
            parse_mode="Markdown"
        )
        return True

    # ── Cambiar precio ───────────────────────────────────────────────────
    if estado == "esperando_precio":
        try:
            nuevo_precio = float(texto.replace(",", "."))
            if nuevo_precio <= 0:
                raise ValueError
        except ValueError:
            await update.message.reply_text(
                "Precio invalido. Escribe solo el numero (ej: 3.50)\n"
                "_Escribe /cancelar para salir._",
                parse_mode="Markdown"
            )
            return True
        prod            = get_producto_config(param)
        precio_anterior = prod["precio"] if prod else "?"
        exito           = actualizar_precio_producto(param, nuevo_precio, telegram_id)
        context.user_data.pop("admin_estado", None)
        context.user_data.pop("admin_param", None)
        if exito:
            log_accion(telegram_id, "precio_actualizado",
                       {"codigo": param, "anterior": precio_anterior, "nuevo": nuevo_precio})
            await update.message.reply_text(
                f"Precio actualizado:\n"
                f"*{prod['nombre'] if prod else param}*\n"
                f"Anterior: ${precio_anterior} -> Nuevo: *${nuevo_precio:.2f}*\n\n"
                f"Usa /admin para continuar.",
                parse_mode="Markdown"
            )
        else:
            await update.message.reply_text("No se encontro el producto. Usa /admin.")
        return True

    # ── Cambiar descripcion ──────────────────────────────────────────────
    if estado == "esperando_descripcion":
        if len(texto) < 5:
            await update.message.reply_text(
                "La descripcion es muy corta. Escribe algo mas descriptivo.\n"
                "_Escribe /cancelar para salir._",
                parse_mode="Markdown"
            )
            return True
        prod  = get_producto_config(param)
        exito = actualizar_descripcion_producto(param, texto, telegram_id)
        context.user_data.pop("admin_estado", None)
        context.user_data.pop("admin_param", None)
        if exito:
            log_accion(telegram_id, "descripcion_actualizada",
                       {"codigo": param, "nueva": texto[:80]})
            await update.message.reply_text(
                f"Descripcion actualizada para *{prod['nombre'] if prod else param}*\n\n"
                f"Usa /admin para continuar.",
                parse_mode="Markdown"
            )
        else:
            await update.message.reply_text("No se encontro el producto. Usa /admin.")
        return True

    # ── Cambiar horario ──────────────────────────────────────────────────
    if estado == "esperando_horario":
        import re
        match = re.match(r'^(\d{1,2}:\d{2})-(\d{1,2}:\d{2})$', texto.strip())
        if not match:
            await update.message.reply_text(
                "Formato incorrecto. Usa exactamente: `14:00-22:00`\n"
                "_Escribe /cancelar para salir._",
                parse_mode="Markdown"
            )
            return True
        apertura = match.group(1)
        cierre   = match.group(2)
        exito    = actualizar_horario(param, apertura, cierre, telegram_id)
        context.user_data.pop("admin_estado", None)
        context.user_data.pop("admin_param", None)
        if exito:
            dia_legible = DIAS_SEMANA.get(param, param)
            log_accion(telegram_id, "horario_actualizado",
                       {"dia": param, "apertura": apertura, "cierre": cierre})
            await update.message.reply_text(
                f"Horario actualizado:\n"
                f"*{dia_legible}*: {apertura} - {cierre}\n\n"
                f"Usa /admin para continuar.",
                parse_mode="Markdown"
            )
        else:
            await update.message.reply_text("No se pudo actualizar. Usa /admin.")
        return True

    return False


# ─────────────────────────────────────────────
# SECCIÓN: USUARIOS
# ─────────────────────────────────────────────

async def _pantalla_usuarios(query, telegram_id: str):
    await _responder(
        query,
        "*GESTION DE USUARIOS*\n"
        "Que deseas hacer?",
        _kbd([
            [_btn("Ver lista de usuarios",    f"{PFX}usr_list|0")],
            [_btn("Registrar nuevo usuario",  f"{PFX}usr_nuevo|")],
            [_btn_volver("main")],
        ])
    )


async def _listar_usuarios(query, telegram_id: str, pagina: int = 0):
    POR_PAGINA = 8
    conn   = get_connection()
    c      = conn.cursor()
    c.execute("SELECT COUNT(*) as total FROM usuarios")
    total  = c.fetchone()["total"]
    offset = pagina * POR_PAGINA
    c.execute(
        "SELECT telegram_id, nombre, rol, activo FROM usuarios "
        "ORDER BY fecha_registro DESC LIMIT ? OFFSET ?",
        (POR_PAGINA, offset)
    )
    usuarios = [dict(r) for r in c.fetchall()]
    conn.close()

    if not usuarios:
        await _responder(query, "No hay usuarios registrados aun.",
                         _kbd([[_btn_volver("usuarios")]]))
        return

    total_pags = -(-total // POR_PAGINA)
    texto = f"*USUARIOS* (pagina {pagina + 1} de {total_pags}) — Total: {total}\n"
    filas = []
    for u in usuarios:
        icono  = "OK" if u["activo"] else "XX"
        rol    = ETIQUETAS_ROL.get(u["rol"], u["rol"])
        nombre = (u["nombre"] or "Sin nombre")[:15]
        filas.append([_btn(
            f"[{icono}] {nombre} - {rol}",
            f"{PFX}usr_det|{u['telegram_id']}"
        )])
    nav = []
    if pagina > 0:
        nav.append(_btn("<< Anterior", f"{PFX}usr_list|{pagina - 1}"))
    if offset + POR_PAGINA < total:
        nav.append(_btn("Siguiente >>", f"{PFX}usr_list|{pagina + 1}"))
    if nav:
        filas.append(nav)
    filas.append([_btn_volver("usuarios")])
    await _responder(query, texto, _kbd(filas))


async def _detalle_usuario(query, telegram_id: str, target_id: str):
    conn = get_connection()
    c    = conn.cursor()
    c.execute("SELECT * FROM usuarios WHERE telegram_id = ?", (target_id,))
    u = c.fetchone()
    c.execute("SELECT COUNT(*) as t FROM pedidos WHERE telegram_cliente = ?", (target_id,))
    total_pedidos = c.fetchone()["t"]
    conn.close()

    if not u:
        await _responder(query, "Usuario no encontrado.",
                         _kbd([[_btn_volver("usr_list|0")]]))
        return

    u          = dict(u)
    estado_txt = "Activo" if u["activo"] else "Suspendido"
    rol_txt    = ETIQUETAS_ROL.get(u["rol"], u["rol"])
    fecha_reg  = (u.get("fecha_registro") or "")[:10]
    direccion  = (u.get("direccion") or "No registrada")[:50]

    texto = (
        f"*USUARIO*\n"
        f"ID: `{u['telegram_id']}`\n"
        f"Nombre: {u['nombre'] or 'Sin nombre'}\n"
        f"Rol: {rol_txt}\n"
        f"Estado: {estado_txt}\n"
        f"Registro: {fecha_reg}\n"
        f"Pedidos: {total_pedidos}\n"
        f"Direccion: {direccion}"
    )

    toggle_lbl = "Suspender" if u["activo"] else "Reactivar"
    toggle_val = "0" if u["activo"] else "1"
    filas = [
        [_btn("Cambiar rol",   f"{PFX}usr_rol|{target_id}"),
         _btn("Editar nombre", f"{PFX}usr_edit|{target_id}|nombre")],
        [_btn(toggle_lbl,      f"{PFX}usr_toggle|{target_id}|{toggle_val}")],
        [_btn_volver("usr_list|0")],
    ]
    await _responder(query, texto, _kbd(filas))


async def _iniciar_edicion_usuario(query, context, telegram_id: str,
                                    target_id: str, campo: str):
    conn = get_connection()
    c    = conn.cursor()
    c.execute("SELECT nombre FROM usuarios WHERE telegram_id = ?", (target_id,))
    u      = c.fetchone()
    conn.close()
    nombre = u["nombre"] if u else target_id

    if campo == "nombre":
        context.user_data["admin_estado"] = "esperando_nuevo_nombre_usuario"
        context.user_data["admin_param"]  = target_id
        await _responder(
            query,
            f"*Editar nombre de {nombre}*\n\n"
            f"Escribe el nuevo nombre:\n\n"
            f"_Escribe /cancelar para salir._"
        )


async def _crear_usuario(query, telegram_id: str, target_id: str,
                          rol: str, nombre: str = "Nuevo Usuario"):
    if rol not in {ROL_CLIENTE, ROL_EMPLEADO, ROL_DELIVERY, ROL_ADMIN_NEGOCIO}:
        await query.answer("Rol no valido.", show_alert=True)
        return
    conn = get_connection()
    c    = conn.cursor()
    c.execute("SELECT id FROM usuarios WHERE telegram_id = ?", (target_id,))
    existe = c.fetchone()
    if existe:
        conn.execute("UPDATE usuarios SET rol = ? WHERE telegram_id = ?", (rol, target_id))
        msg = f"El usuario ya existia. Rol actualizado a *{ETIQUETAS_ROL.get(rol, rol)}*."
    else:
        conn.execute(
            "INSERT INTO usuarios (telegram_id, nombre, rol) VALUES (?, ?, ?)",
            (target_id, nombre, rol)
        )
        msg = (
            f"*Usuario registrado*\n"
            f"ID: `{target_id}`\n"
            f"Nombre: {nombre}\n"
            f"Rol: {ETIQUETAS_ROL.get(rol, rol)}\n\n"
            f"El nombre se actualizara cuando el usuario use el bot por primera vez."
        )
    conn.commit()
    conn.close()
    log_accion(telegram_id, "usuario_creado", {"target": target_id, "rol": rol})
    await _responder(query, msg, _kbd([[_btn_volver("usuarios")]]))


async def _seleccionar_rol(query, telegram_id: str, target_id: str):
    conn = get_connection()
    c    = conn.cursor()
    c.execute("SELECT nombre, rol FROM usuarios WHERE telegram_id = ?", (target_id,))
    u      = c.fetchone()
    conn.close()
    nombre = (u["nombre"] or target_id) if u else target_id
    roles  = [ROL_CLIENTE, ROL_EMPLEADO, ROL_DELIVERY, ROL_ADMIN_NEGOCIO]
    filas  = [[_btn(ETIQUETAS_ROL[r], f"{PFX}usr_setrole|{target_id}|{r}")] for r in roles]
    filas.append([_btn_volver(f"usr_det|{target_id}")])
    await _responder(query,
                     f"*Cambiar rol de {nombre}*\nA que rol deseas asignarlo?",
                     _kbd(filas))


async def _aplicar_rol(query, telegram_id: str, target_id: str, nuevo_rol: str):
    if nuevo_rol not in {ROL_CLIENTE, ROL_EMPLEADO, ROL_DELIVERY, ROL_ADMIN_NEGOCIO}:
        await query.answer("Rol no valido.", show_alert=True)
        return
    conn = get_connection()
    c    = conn.cursor()
    c.execute("SELECT nombre, rol FROM usuarios WHERE telegram_id = ?", (target_id,))
    u = c.fetchone()
    if not u:
        conn.close()
        await query.answer("Usuario no encontrado.", show_alert=True)
        return
    rol_anterior = u["rol"]
    nombre       = u["nombre"] or target_id
    conn.execute("UPDATE usuarios SET rol = ? WHERE telegram_id = ?", (nuevo_rol, target_id))
    conn.commit()
    conn.close()
    log_accion(telegram_id, "rol_cambiado",
               {"target": target_id, "anterior": rol_anterior, "nuevo": nuevo_rol})
    await _responder(
        query,
        f"Rol actualizado:\n"
        f"*{nombre}*\n"
        f"Anterior: {ETIQUETAS_ROL.get(rol_anterior, rol_anterior)}\n"
        f"Nuevo: *{ETIQUETAS_ROL.get(nuevo_rol, nuevo_rol)}*",
        _kbd([[_btn_volver("usuarios")]])
    )


async def _toggle_usuario(query, telegram_id: str, target_id: str, activo: bool):
    conn = get_connection()
    c    = conn.cursor()
    c.execute("SELECT nombre FROM usuarios WHERE telegram_id = ?", (target_id,))
    u = c.fetchone()
    if not u:
        conn.close()
        await query.answer("Usuario no encontrado.", show_alert=True)
        return
    nombre = u["nombre"] or target_id
    conn.execute("UPDATE usuarios SET activo = ? WHERE telegram_id = ?",
                 (1 if activo else 0, target_id))
    conn.commit()
    conn.close()
    log_accion(telegram_id, "usuario_activado" if activo else "usuario_suspendido",
               {"target": target_id})
    estado_txt = "reactivado" if activo else "suspendido"
    await _responder(
        query,
        f"Usuario *{nombre}* ha sido {estado_txt}.\n"
        f"_(El historial y conversaciones se conservan.)_",
        _kbd([[_btn_volver("usuarios")]])
    )


# ─────────────────────────────────────────────
# SECCIÓN: PRODUCTOS
# ─────────────────────────────────────────────

async def _pantalla_productos(query, telegram_id: str):
    productos = get_productos_config(solo_activos=False)
    if not productos:
        await _responder(
            query,
            "*GESTION DE PRODUCTOS*\n"
            "No hay productos en la base de datos.\n"
            "Sincroniza el menu desde menu.json para comenzar.",
            _kbd([
                [_btn("Sincronizar desde menu.json", f"{PFX}prod_sync|")],
                [_btn_volver("main")]
            ])
        )
        return
    filas = []
    for cat_id, cat_nombre in CATEGORIAS_ORDEN:
        if any(p["categoria"] == cat_id for p in productos):
            filas.append([_btn(cat_nombre, f"{PFX}prod_cat|{cat_id}")])
    filas.append([_btn("Sincronizar menu.json", f"{PFX}prod_sync|")])
    filas.append([_btn_volver("main")])
    await _responder(query,
                     "*GESTION DE PRODUCTOS*\nElige una categoria:",
                     _kbd(filas))


async def _listar_productos_cat(query, telegram_id: str, categoria: str):
    productos  = get_productos_config(solo_activos=False)
    cat_prods  = [p for p in productos if p["categoria"] == categoria]
    cat_nombre = dict(CATEGORIAS_ORDEN).get(categoria, categoria)
    if not cat_prods:
        await _responder(query, f"No hay productos en {cat_nombre}.",
                         _kbd([[_btn_volver("productos")]]))
        return
    filas = []
    for p in cat_prods:
        estado = "OK" if p["activo"] else "XX"
        filas.append([_btn(
            f"[{estado}] {p['nombre'][:22]} - ${p['precio']:.2f}",
            f"{PFX}prod_det|{p['codigo']}"
        )])
    filas.append([_btn_volver("productos")])
    await _responder(query,
                     f"*{cat_nombre}*\nToca un producto para editar:",
                     _kbd(filas))


async def _detalle_producto(query, telegram_id: str, codigo: str):
    p = get_producto_config(codigo)
    if not p:
        await _responder(query, "Producto no encontrado.",
                         _kbd([[_btn_volver("productos")]]))
        return
    cat_nombre  = dict(CATEGORIAS_ORDEN).get(p["categoria"], p["categoria"])
    estado_txt  = "Activo" if p["activo"] else "Inactivo"
    modificado  = (p.get("fecha_modificacion") or "")[:10] or "Sin cambios"
    descripcion = (p.get("descripcion") or "Sin descripcion")[:80]
    texto = (
        f"*{p['nombre']}*\n"
        f"Categoria: {cat_nombre}\n"
        f"Precio: *${p['precio']:.2f}*\n"
        f"Estado: {estado_txt}\n"
        f"Descripcion: _{descripcion}_\n"
        f"Ultima modificacion: {modificado}"
    )
    toggle_lbl = "Desactivar" if p["activo"] else "Activar"
    filas = [
        [_btn("Cambiar precio",    f"{PFX}prod_precio|{codigo}"),
         _btn("Editar descripcion",f"{PFX}prod_desc|{codigo}")],
        [_btn(toggle_lbl,          f"{PFX}prod_toggle|{codigo}")],
        [_btn_volver(f"prod_cat|{p['categoria']}")],
    ]
    await _responder(query, texto, _kbd(filas))


async def _toggle_producto(query, telegram_id: str, codigo: str):
    p = get_producto_config(codigo)
    if not p:
        await query.answer("Producto no encontrado.", show_alert=True)
        return
    nuevo = not bool(p["activo"])
    activar_desactivar_producto(codigo, nuevo, telegram_id)
    log_accion(telegram_id, "producto_toggle", {"codigo": codigo, "activo": nuevo})
    await _responder(
        query,
        f"Producto *{p['nombre']}* {'activado' if nuevo else 'desactivado'}.",
        _kbd([[_btn_volver(f"prod_cat|{p['categoria']}")]])
    )


async def _sincronizar_menu(query, telegram_id: str):
    insertados = sincronizar_productos_desde_menu()
    log_accion(telegram_id, "menu_sincronizado", {"insertados": insertados})
    msg = (f"Sincronizacion completada. Se agregaron *{insertados}* productos nuevos."
           if insertados > 0
           else "Todos los productos ya estaban en la BD. No se realizaron cambios.")
    await _responder(query, msg, _kbd([[_btn_volver("productos")]]))


# ─────────────────────────────────────────────
# SECCIÓN: HORARIOS
# ─────────────────────────────────────────────

async def _pantalla_horarios(query, telegram_id: str):
    horarios = get_horarios()
    filas    = []
    for h in horarios:
        dia_nombre = DIAS_SEMANA.get(h["dia"], h["dia"])
        estado     = "OK" if h["activo"] else "XX"
        filas.append([_btn(
            f"[{estado}] {dia_nombre}: {h['hora_apertura']} - {h['hora_cierre']}",
            f"{PFX}hora_edit|{h['dia']}"
        )])
    filas.append([_btn_volver("main")])
    await _responder(query,
                     "*HORARIOS DEL LOCAL*\nToca un dia para editarlo:",
                     _kbd(filas))


# ─────────────────────────────────────────────
# SECCIÓN: PEDIDOS
# ─────────────────────────────────────────────

async def _pantalla_pedidos(query, telegram_id: str):
    conn = get_connection()
    c    = conn.cursor()
    c.execute(
        "SELECT numero_orden, telegram_cliente, total, tipo, estado, fecha_creacion "
        "FROM pedidos WHERE estado NOT IN ('completado','cancelado','entregado') "
        "ORDER BY fecha_creacion DESC LIMIT 15"
    )
    pedidos = [dict(r) for r in c.fetchall()]
    conn.close()
    if not pedidos:
        await _responder(query,
                         "*PEDIDOS ACTIVOS*\nNo hay pedidos activos en este momento.",
                         _kbd([[_btn_volver("main")]]))
        return
    filas = []
    for p in pedidos:
        tipo = p["tipo"] or ""
        hora = (p["fecha_creacion"] or "")[11:16]
        filas.append([_btn(
            f"{tipo.upper()} | {p['numero_orden'][-8:]} | ${p['total']:.2f} | {hora}",
            f"{PFX}ped_det|{p['numero_orden']}"
        )])
    filas.append([_btn_volver("main")])
    await _responder(query,
                     f"*PEDIDOS ACTIVOS* ({len(pedidos)})",
                     _kbd(filas))


async def _detalle_pedido(query, telegram_id: str, numero_orden: str):
    conn = get_connection()
    c    = conn.cursor()
    c.execute("SELECT * FROM pedidos WHERE numero_orden = ?", (numero_orden,))
    p = c.fetchone()
    conn.close()
    if not p:
        await _responder(query, "Pedido no encontrado.",
                         _kbd([[_btn_volver("pedidos")]]))
        return
    p = dict(p)
    try:
        items = json.loads(p["items"]) if p["items"] else []
    except Exception:
        items = []
    texto = (
        f"*{p['numero_orden']}*\n"
        f"Tipo: {(p['tipo'] or '').upper()}\n"
        f"Estado: {p['estado']}\n"
        f"Total: ${p['total']:.2f}\n"
        f"Pago: {p.get('metodo_pago') or 'No definido'}\n"
        f"Cliente: `{p['telegram_cliente']}`\n"
        f"Creado: {(p['fecha_creacion'] or '')[:16]}\n"
    )
    for item in items:
        sub   = item.get("precio", 0) * item.get("cantidad", 1)
        sabor = f" ({item['sabor']})" if item.get("sabor") else ""
        texto += f"- {item.get('cantidad',1)}x {item.get('nombre','?')}{sabor} ${sub:.2f}\n"
    await _responder(query, texto, _kbd([[_btn_volver("pedidos")]]))


# ─────────────────────────────────────────────
# SECCIÓN: REPORTES (stub)
# ─────────────────────────────────────────────

async def _pantalla_reportes(query, telegram_id: str):
    await _responder(
        query,
        "*REPORTES*\n"
        "Proximamente disponible.\n\n"
        "Incluira:\n"
        "- Ventas del dia / semana / mes\n"
        "- Productos mas vendidos\n"
        "- Calificaciones y evaluaciones\n"
        "- KPIs de eficiencia\n"
        "- Archivos exportables",
        _kbd([[_btn_volver("main")]])
    )


# ─────────────────────────────────────────────
# SECCIÓN: SISTEMA (solo admin_tecnico)
# ─────────────────────────────────────────────

async def _pantalla_sistema(query, telegram_id: str):
    if not _es_admin_tecnico(telegram_id):
        await query.answer("Solo disponible para Admin Tecnico.", show_alert=True)
        return
    await _responder(
        query,
        "*SISTEMA*\nHerramientas tecnicas:",
        _kbd([
            [_btn("Auditoria reciente",  f"{PFX}sist_audit|")],
            [_btn("Usuarios bloqueados", f"{PFX}sist_spam|")],
            [_btn("Estadisticas de BD",  f"{PFX}sist_stats|")],
            [_btn_volver("main")],
        ])
    )


async def _ver_auditoria(query, telegram_id: str):
    if not _es_admin_tecnico(telegram_id):
        await query.answer("Sin permiso.", show_alert=True)
        return
    registros = get_auditoria(limite=15)
    if not registros:
        await _responder(query, "No hay registros de auditoria aun.",
                         _kbd([[_btn_volver("sistema")]]))
        return
    texto = "*AUDITORIA* (ultimas 15)\n"
    for r in registros:
        hora   = (r.get("timestamp") or "")[:16]
        accion = r.get("accion", "")
        rol    = r.get("rol", "")
        texto += f"`{hora}` | {rol} | {accion}\n"
    await _responder(query, texto, _kbd([[_btn_volver("sistema")]]))


async def _ver_bloqueados(query, telegram_id: str):
    if not _es_admin_tecnico(telegram_id):
        await query.answer("Sin permiso.", show_alert=True)
        return
    conn  = get_connection()
    c     = conn.cursor()
    ahora = datetime.now().isoformat()
    c.execute(
        "SELECT r.telegram_id, u.nombre, r.bloqueado_hasta "
        "FROM rate_limit r LEFT JOIN usuarios u ON r.telegram_id = u.telegram_id "
        "WHERE r.bloqueado_hasta > ? ORDER BY r.bloqueado_hasta DESC",
        (ahora,)
    )
    bloqueados = [dict(r) for r in c.fetchall()]
    conn.close()
    if not bloqueados:
        texto = "*BLOQUEADOS*\nNingun usuario bloqueado en este momento."
    else:
        texto = f"*BLOQUEADOS* ({len(bloqueados)})\n"
        for b in bloqueados:
            nombre = b.get("nombre") or b["telegram_id"]
            hasta  = (b["bloqueado_hasta"] or "")[:16]
            texto += f"- {nombre} hasta {hasta}\n"
    await _responder(query, texto, _kbd([[_btn_volver("sistema")]]))


async def _ver_estadisticas(query, telegram_id: str):
    if not _es_admin_tecnico(telegram_id):
        await query.answer("Sin permiso.", show_alert=True)
        return
    conn = get_connection()
    c    = conn.cursor()

    def count(sql, params=()):
        c.execute(sql, params)
        return c.fetchone()[0]

    total_usu    = count("SELECT COUNT(*) FROM usuarios")
    activos_usu  = count("SELECT COUNT(*) FROM usuarios WHERE activo = 1")
    total_ped    = count("SELECT COUNT(*) FROM pedidos")
    activos_ped  = count("SELECT COUNT(*) FROM pedidos WHERE estado NOT IN ('completado','entregado','cancelado')")
    total_msg    = count("SELECT COUNT(*) FROM conversaciones")
    total_audit  = count("SELECT COUNT(*) FROM auditoria")
    c.execute("SELECT SUM(total) FROM pedidos WHERE estado IN ('completado','entregado')")
    ventas = c.fetchone()[0] or 0.0
    conn.close()

    await _responder(
        query,
        "*ESTADISTICAS DEL SISTEMA*\n"
        f"Usuarios registrados: {total_usu}\n"
        f"Usuarios activos: {activos_usu}\n"
        f"Pedidos totales: {total_ped}\n"
        f"Pedidos en curso: {activos_ped}\n"
        f"Mensajes guardados: {total_msg}\n"
        f"Registros auditoria: {total_audit}\n"
        f"Ventas totales: ${ventas:.2f}",
        _kbd([[_btn_volver("sistema")]])
    )
