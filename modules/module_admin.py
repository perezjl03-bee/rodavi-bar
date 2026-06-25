# module_admin.py — Panel de administración por Telegram RODAVI BAR
# Acceso: solo ROL_ADMIN_NEGOCIO
# Activación: comando /admin en el chat personal del administrador
#
# INTEGRACIÓN EN main_bot.py:
#   1. from modules.module_admin import (handle_admin_command, handle_admin_callback,
#                                        handle_admin_mensaje, handle_cancelar_command)
#   2. app.add_handler(CommandHandler("admin",    handle_admin_command))
#      app.add_handler(CommandHandler("cancelar", handle_cancelar_command))
#   3. En handle_botones  → if query.data.startswith("adm_"): await handle_admin_callback(...)
#   4. En handle_texto    → if await handle_admin_mensaje(update, context): return

import sys
import json
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# Invalidar caché del menú cuando el admin cambia productos.
# Función wrapper para evitar importación circular en el arranque.
def _invalidar_menu():
    try:
        from modules.module_ai_waiter import invalidar_cache_menu
        invalidar_cache_menu()
    except Exception:
        pass

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import ContextTypes

from config import (ROL_CLIENTE, ROL_DELIVERY, ROL_EMPLEADO, ROL_ADMIN_NEGOCIO)
from modules.module_security import (get_rol, check_rol, log_accion,
                                      get_auditoria, ROLES_ADMIN_SISTEMA)
from modules.module_marketing import (
    pant_marketing_admin        as _pant_marketing_admin_fn,
    handle_marketing_callback   as _handle_marketing_callback_fn,
    handle_marketing_texto      as _handle_marketing_texto_fn,
)
from modules.module_copilot import (
    pant_copiloto,
    procesar_mensaje_copiloto,
    handle_copilot_callback,
)
from modules.module_database import (
    get_connection,
    get_horarios, get_horario_dia, actualizar_horario,
    get_productos_config, get_producto_config,
    actualizar_precio_producto, actualizar_descripcion_producto,
    activar_desactivar_producto,
    registrar_repartidor, get_repartidor, get_repartidores_disponibles,
    actualizar_disponibilidad_repartidor,
    insertar_producto_nuevo, actualizar_campo_usuario, actualizar_campo_producto,
    get_sabores, insertar_sabor, actualizar_sabor_nombre,
    toggle_sabor, CATEGORIAS_CON_SABORES,
    GRUPOS_MENU_ORDEN,
)

# ─────────────────────────────────────────────
# CONSTANTES
# ─────────────────────────────────────────────
PFX = "adm_"
ROLES_ADMIN = {ROL_ADMIN_NEGOCIO}

ETIQUETAS_ROL = {
    ROL_CLIENTE:       "Cliente",
    ROL_DELIVERY:      "Delivery",
    ROL_EMPLEADO:      "Empleado",
    ROL_ADMIN_NEGOCIO: "Admin Negocio",
}

DIAS_SEMANA = {
    "lunes": "Lunes", "martes": "Martes", "miercoles": "Miercoles",
    "jueves": "Jueves", "viernes": "Viernes", "sabado": "Sabado",
    "domingo": "Domingo", "feriado": "Feriados",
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

LABEL_CAT_SABOR = {
    "granizado": "Granizados",
    "jugo":      "Jugos",
    "batido":    "Batidos",
}

# Mapeo grupo → categoría BD. Permite que el admin elija la sección del menú
# al crear un producto y el sistema deduzca la categoría automáticamente.
GRUPO_A_CATEGORIA = {
    "micheladas_clasicas":   "michelada",
    "micheladas_especiales": "michelada",
    "granizados":            "granizado",
    "jugos":                 "jugo",
    "batidos":               "batido",
    "bebidas_calientes":     "bebida_caliente",
    "empanadas":             "empanada",
    "tostadas":              "tostada",
}

# ─────────────────────────────────────────────
# HELPERS
# ─────────────────────────────────────────────
def _es_admin(tid):          return check_rol(str(tid), ROLES_ADMIN)
def _kbd(filas):             return InlineKeyboardMarkup(filas)
def _btn(txt, cb):           return InlineKeyboardButton(txt, callback_data=cb)
def _btn_v(dest):            return _btn("<< Volver", f"{PFX}nav|{dest}")
def _label_cat_sabor(cat):   return LABEL_CAT_SABOR.get(cat, cat.capitalize())
def _sabor_key(s):           return s.replace(" ", "~")
def _sabor_decode(s):        return s.replace("~", " ")

async def _resp(query, texto, teclado=None):
    kw = {"parse_mode": "Markdown"}
    if teclado:
        kw["reply_markup"] = teclado
    try:
        await query.edit_message_text(text=texto, **kw)
    except Exception:
        try:
            await query.message.reply_text(text=texto, **kw)
        except Exception as e:
            print(f"[ADMIN] _resp error: {e}")

def _limpiar_tmp(ctx):
    for k in ["_nu_tid","_nu_nombre","_nu_dir","_nu_tel",
              "_nu_vehiculo","_nu_target_id","_nu_rol",
              "_np_nombre","_np_cat","_np_grupo","_np_precio","_np_desc",
              "_np_costo","_np_tiempo","_np_imagen","_np_activo",
              "_nombre_nuevo","_deliv_id","_deliv_nombre","_deliv_vehiculo",
              "_sab_actual","_cop_pending"]:
        ctx.user_data.pop(k, None)

# ─────────────────────────────────────────────
# /admin
# ─────────────────────────────────────────────
async def handle_admin_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    tid = str(update.effective_user.id)
    if not _es_admin(tid):
        await update.message.reply_text("No tienes permiso para acceder al panel.")
        log_accion(tid, "acceso_denegado_admin", {"cmd": "/admin"})
        return
    context.user_data.pop("admin_estado", None)
    context.user_data.pop("admin_param", None)
    _limpiar_tmp(context)
    log_accion(tid, "acceso_panel_admin", {})
    await update.message.reply_text(
        text=_txt_main(),
        reply_markup=_kbd_main(tid),
        parse_mode="Markdown"
    )

def _txt_main():
    return "*PANEL DE ADMINISTRACION — RODAVI BAR*\nQue deseas gestionar?"

def _kbd_main(tid):
    return _kbd([
        [_btn("👥 Usuarios",        f"{PFX}nav|usuarios"),
         _btn("🍹 Productos",       f"{PFX}nav|productos")],
        [_btn("⏰ Horarios",        f"{PFX}nav|horarios"),
         _btn("📋 Pedidos activos", f"{PFX}nav|pedidos")],
        [_btn("📊 Reportes",        f"{PFX}nav|reportes"),
         _btn("⭐ Sugerencias",     f"{PFX}nav|sugerencias")],
        [_btn("📢 Marketing",        f"{PFX}nav|marketing"),
         _btn("🛵 Delivery",        f"{PFX}nav|delivery")],
        [_btn("🤖 Copiloto IA",     f"{PFX}nav|copiloto")],
        [_btn("🔧 Sistema",         f"{PFX}nav|sistema")],
    ])

# ─────────────────────────────────────────────
# CALLBACK ROUTER
# ─────────────────────────────────────────────
async def handle_admin_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    tid = str(query.from_user.id)
    if not _es_admin(tid):
        await query.answer("Sin permiso.", show_alert=True)
        return

    # ── Callbacks de marketing (prefijo mkt_) — interceptar antes del parseo adm_ ──
    if query.data.startswith("mkt_"):
        await _handle_marketing_callback_fn(update, context, tid)
        return

    # ── Callbacks del copiloto (prefijo cop_) ────────────────────────────
    if query.data.startswith("cop_"):
        await handle_copilot_callback(update, context, tid)
        return

    data   = query.data[len(PFX):]
    partes = data.split("|")
    accion = partes[0]
    p1     = partes[1] if len(partes) > 1 else ""
    p2     = partes[2] if len(partes) > 2 else ""

    # ── NAV ──────────────────────────────────────────────────────────────
    if accion == "nav":
        d = p1
        if d == "main":
            context.user_data.pop("admin_estado", None)
            context.user_data.pop("_cop_pending", None)
            await _resp(query, _txt_main(), _kbd_main(tid))
        elif d == "usuarios":    await _pant_usuarios(query, tid)
        elif d == "productos":   await _pant_productos(query, tid)
        elif d == "horarios":    await _pant_horarios(query, tid)
        elif d == "pedidos":     await _pant_pedidos(query, tid)
        elif d == "reportes":    await _pant_reportes(query, tid)
        elif d == "sugerencias": await _pant_sugerencias(query, tid)
        elif d == "marketing":   await _pant_marketing_admin_fn(query, tid)
        elif d == "delivery":    await _pant_delivery(query, tid)
        elif d == "sistema":     await _pant_sistema(query, tid)
        elif d == "copiloto":    await pant_copiloto(query, tid, context)
        elif d == "usr_list":
            await _list_usuarios(query, tid, int(p2) if p2.isdigit() else 0)
        elif d == "usr_det":     await _det_usuario(query, tid, p2)
        elif d == "prod_ver":    await _pant_prod_ver(query, tid)
        elif d == "prod_cat":    await _list_prod_cat(query, tid, p2)
        elif d == "prod_det":    await _det_producto(query, tid, p2)
        elif d == "sab_cats":    await _pant_sab_cats(query, tid)
        elif d == "sab_list":    await _list_sabores(query, tid, p2)
        elif d == "deliv_det":   await _det_repartidor(query, tid, p2)

    # ── USUARIOS ─────────────────────────────────────────────────────────
    elif accion == "usr_list":
        await _list_usuarios(query, tid, int(p1) if p1.isdigit() else 0)
    elif accion == "usr_det":    await _det_usuario(query, tid, p1)
    elif accion == "usr_ver":    await _list_usuarios(query, tid, 0)
    elif accion == "usr_inact":  await _list_usuarios_inact(query, tid)
    elif accion == "usr_itog":   await _toggle_usuario_rapido(query, tid, p1)
    elif accion == "usr_ingr":
        _limpiar_tmp(context)
        context.user_data["admin_estado"] = "usr_esp_tid"
        await _resp(query,
            "*INGRESAR USUARIO*\n\nPaso 1/5 — Telegram ID\n\n"
            "Escribe el ID de Telegram del nuevo usuario.\n"
            "_(El usuario puede obtenerlo escribiendole a @userinfobot)_\n\n"
            "_Escribe /cancelar para salir._")
    elif accion == "usr_nuevo":
        _limpiar_tmp(context)
        context.user_data["admin_estado"] = "usr_esp_tid"
        await _resp(query,
            "*INGRESAR USUARIO*\n\nPaso 1/5 — Telegram ID\n\n"
            "Escribe el ID de Telegram del nuevo usuario.\n\n"
            "_Escribe /cancelar para salir._")
    elif accion == "usr_crear":
        if p2 == ROL_DELIVERY:
            # Delivery necesita datos extra: vehículo y placa antes de crear
            context.user_data["_nu_target_id"] = p1
            context.user_data["_nu_rol"]        = p2
            context.user_data["admin_estado"]   = "usr_del_vehiculo"
            nombre_tmp = context.user_data.get("_nu_nombre", "")
            await _resp(query,
                f"*INGRESAR DELIVERY*\n\nNombre: *{nombre_tmp}*\n\n"
                f"Paso adicional — Tipo de vehículo\n"
                f"Escribe: Moto, Auto, Bicicleta, etc.\n\n"
                "_Escribe /cancelar para salir._")
        else:
            await _crear_usuario(query, context, tid, p1, p2)
    elif accion == "usr_rol":    await _sel_rol(query, tid, p1)
    elif accion == "usr_setrole":await _aplicar_rol(query, tid, p1, p2)
    elif accion == "usr_toggle": await _toggle_usuario(query, tid, p1, p2 == "1")
    elif accion == "usr_edit":   await _ini_edit_usuario(query, context, tid, p1, p2)

    # ── PRODUCTOS ────────────────────────────────────────────────────────
    elif accion == "prod_ver":   await _pant_prod_ver(query, tid)
    elif accion == "prod_inact": await _pant_prod_inact(query, tid)
    elif accion == "prod_ptog":  await _toggle_prod_rapido(query, tid, p1)
    elif accion == "prod_cat":   await _list_prod_cat(query, tid, p1)
    elif accion == "prod_det":   await _det_producto(query, tid, p1)
    elif accion == "prod_ingr":
        _limpiar_tmp(context)
        context.user_data["admin_estado"] = "prod_esp_nombre"
        await _resp(query,
            "*INGRESAR PRODUCTO*\n\nPaso 1/7 — Nombre\n\n"
            "Escribe el nombre del producto:\n\n"
            "_Escribe /cancelar para salir._")
    elif accion == "prod_ingr_cat":
        grupo    = p1
        categoria = GRUPO_A_CATEGORIA.get(grupo, grupo)
        context.user_data["_np_grupo"]    = grupo
        context.user_data["_np_cat"]      = categoria
        context.user_data["admin_estado"] = "prod_esp_precio"
        # Nombre del grupo para mostrar en el resumen
        grupo_n = next((n for g, n in GRUPOS_MENU_ORDEN if g == grupo), grupo)
        nombre  = context.user_data.get("_np_nombre", "")
        await _resp(query,
            f"*INGRESAR PRODUCTO*\n\nNombre: *{nombre}*\nSeccion: *{grupo_n}*\n\n"
            f"Paso 3/7 — Precio de venta\n\nEscribe el precio (ej: 3.50):\n\n"
            "_Escribe /cancelar para salir._")
    elif accion == "prod_ingr_est":
        context.user_data["_np_activo"] = (p1 == "1")
        await _guardar_prod_nuevo(query, context, tid)
    elif accion == "prod_precio":
        prod = get_producto_config(p1)
        context.user_data["admin_estado"] = "esperando_precio"
        context.user_data["admin_param"]  = p1
        await _resp(query,
            f"*Cambiar precio: {prod['nombre'] if prod else p1}*\n"
            f"Precio actual: *${prod['precio']:.2f}*\n\n"
            "Escribe el nuevo precio (ej: 3.50)\n\n_Escribe /cancelar para salir._")
    elif accion == "prod_desc":
        prod = get_producto_config(p1)
        desc = (prod.get("descripcion") or "Sin descripcion") if prod else ""
        context.user_data["admin_estado"] = "esperando_descripcion"
        context.user_data["admin_param"]  = p1
        await _resp(query,
            f"*Editar caracteristicas: {prod['nombre'] if prod else p1}*\n"
            f"Actual: _{desc}_\n\nEscribe las nuevas caracteristicas:\n\n"
            "_Escribe /cancelar para salir._")
    elif accion == "prod_edit":  await _ini_edit_prod(query, context, tid, p1, p2)
    elif accion == "prod_toggle":await _toggle_prod(query, tid, p1)

    # ── SABORES ──────────────────────────────────────────────────────────
    elif accion == "sab_cats":
        await _pant_sab_cats(query, tid)
    elif accion == "sab_list":
        await _list_sabores(query, tid, p1)
    elif accion == "sab_ingr":
        context.user_data["admin_estado"] = "sab_esp_nombre"
        context.user_data["admin_param"]  = p1
        cat_label = _label_cat_sabor(p1)
        await _resp(query,
            f"*AGREGAR SABOR — {cat_label}*\n\n"
            "Escribe el nombre del nuevo sabor:\n\n"
            "_Escribe /cancelar para salir._")
    elif accion == "sab_tog":
        await _toggle_sabor_rapido(query, tid, p1, _sabor_decode(p2))
    elif accion == "sab_ren":
        sabor = _sabor_decode(p2)
        context.user_data["admin_estado"] = "sab_esp_nuevo_nombre"
        context.user_data["admin_param"]  = p1
        context.user_data["_sab_actual"]  = sabor
        cat_label = _label_cat_sabor(p1)
        await _resp(query,
            f"*RENOMBRAR SABOR — {cat_label}*\n\n"
            f"Sabor actual: *{sabor}*\n\n"
            "Escribe el nuevo nombre:\n\n"
            "_Escribe /cancelar para salir._")

    # ── HORARIOS ─────────────────────────────────────────────────────────
    elif accion == "hora_edit":
        h = get_horario_dia(p1)
        actual = f"{h['hora_apertura']} - {h['hora_cierre']}" if h else "No definido"
        context.user_data["admin_estado"] = "esperando_horario"
        context.user_data["admin_param"]  = p1
        await _resp(query,
            f"*Editar horario: {DIAS_SEMANA.get(p1, p1)}*\n"
            f"Actual: `{actual}`\n\nFormato exacto: `14:00-22:00`\n\n"
            "_Escribe /cancelar para salir._")

    # ── PEDIDOS ──────────────────────────────────────────────────────────
    elif accion == "ped_det":    await _det_pedido(query, tid, p1)

    # ── SISTEMA ──────────────────────────────────────────────────────────
    elif accion == "sist_audit": await _ver_auditoria(query, tid)
    elif accion == "sist_spam":  await _ver_bloqueados(query, tid)
    elif accion == "sist_stats": await _ver_stats(query, tid)

    # ── SUGERENCIAS ──────────────────────────────────────────────────────
    elif accion == "sug_pag":
        await _list_sugerencias(query, tid, int(p1) if p1.isdigit() else 0)
    elif accion == "sug_det":    await _det_sugerencia(query, tid, p1)

    # ── DELIVERY ─────────────────────────────────────────────────────────
    elif accion == "deliv_list": await _list_repartidores(query, tid)
    elif accion == "deliv_det":  await _det_repartidor(query, tid, p1)
    elif accion == "deliv_nuevo":
        # El registro de delivery se hace desde Usuarios → Ingresar usuario → Rol: Delivery
        await _resp(query,
            "Para registrar un repartidor:\n\n"
            "*Usuarios → Ingresar usuario → Rol: Delivery*\n\n"
            "El sistema pedirá automáticamente el vehículo y la placa al elegir ese rol.",
            _kbd([[_btn("👥 Ir a Usuarios", f"{PFX}nav|usuarios")],
                  [_btn_v("delivery")]]))
    elif accion == "deliv_toggle":
        await _toggle_repartidor(query, tid, p1, p2 == "1")

    # ── RESPONDER A CLIENTE POR EL BOT ───────────────────────────────────
    # Generado desde la notificación de "Solicitud de contacto" en handler_texto.py.
    # p1 = telegram_id del cliente al que hay que responder.
    elif accion == "msg":
        if not p1:
            await query.answer("ID de cliente no encontrado.", show_alert=True)
            return
        _limpiar_tmp(context)
        context.user_data["admin_estado"] = "msg_esp_texto"
        context.user_data["admin_param"]  = p1
        # Obtener nombre del cliente para personalizar el prompt
        try:
            from modules.module_users import get_or_create_user as _gou_msg
            _cli_msg = _gou_msg(p1)
            _cli_nombre_msg = _cli_msg.get("nombre") or "el cliente"
        except Exception:
            _cli_nombre_msg = "el cliente"
        # Quitar el botón de la notificación original para indicar que se está procesando
        try:
            await query.edit_message_reply_markup(reply_markup=None)
        except Exception:
            pass
        await context.bot.send_message(
            chat_id=int(tid),
            text=(
                f"✍️ *Responder a {_cli_nombre_msg}*\n\n"
                f"Escribe el mensaje que quieres enviarle.\n"
                f"El cliente lo recibirá como un mensaje del bot de RODAVI BAR.\n\n"
                f"_Escribe /cancelar para salir sin enviar._"
            ),
            parse_mode="Markdown"
        )


# ─────────────────────────────────────────────
# HANDLER DE TEXTO
# ─────────────────────────────────────────────
async def handle_admin_mensaje(update: Update, context: ContextTypes.DEFAULT_TYPE) -> bool:
    estado = context.user_data.get("admin_estado")
    if not estado:
        return False
    tid = str(update.effective_user.id)
    if not _es_admin(tid):
        context.user_data.pop("admin_estado", None)
        return False

    texto = (
        context.user_data.pop('_voz_para_admin', None)
        or (update.message.text or "")
    ).strip()
    param = context.user_data.get("admin_param", "")

    if texto.lower() in ["/cancelar", "cancelar"]:
        context.user_data.pop("admin_estado", None)
        context.user_data.pop("admin_param",  None)
        _limpiar_tmp(context)
        await update.message.reply_text("Operacion cancelada. Usa /admin para volver al panel.")
        return True

    # ── MARKETING: delegar estados mkt_ a module_marketing.py ────────────
    if estado.startswith("mkt_"):
        return await _handle_marketing_texto_fn(update, context)

    # ── COPILOTO: delegar a module_copilot.py ─────────────────────────────
    if estado == "copiloto_activo":
        await procesar_mensaje_copiloto(tid, texto, update, context)
        return True

    # ── RESPONDER A CLIENTE POR EL BOT ───────────────────────────────────
    if estado == "msg_esp_texto":
        target_id = param  # telegram_id del cliente
        context.user_data.pop("admin_estado", None)
        context.user_data.pop("admin_param",  None)
        if not texto:
            await update.message.reply_text(
                "El mensaje estaba vacío. Operación cancelada.\n_Usa /admin para continuar._",
                parse_mode="Markdown"
            )
            return True
        try:
            await context.bot.send_message(
                chat_id=int(target_id),
                text=f"📩 *Mensaje de RODAVI BAR:*\n\n{texto}",
                parse_mode="Markdown"
            )
            await update.message.reply_text(
                f"✅ *Mensaje enviado correctamente.*\n\n"
                f"El cliente con ID `{target_id}` ya lo recibió.\n\n"
                f"_Usa /admin para continuar._",
                parse_mode="Markdown"
            )
            log_accion(tid, "mensaje_enviado_a_cliente", {"target": target_id, "preview": texto[:60]})
        except Exception as _e_msg:
            await update.message.reply_text(
                f"❌ *No se pudo enviar el mensaje.*\n\n"
                f"Error: `{_e_msg}`\n\n"
                f"Esto ocurre si el cliente nunca inició el bot o lo bloqueó.\n"
                f"_Usa /admin para continuar._",
                parse_mode="Markdown"
            )
        return True

    # ── USUARIO NUEVO ────────────────────────────────────────────────────
    if estado == "usr_esp_tid":
        if not texto.isdigit():
            await update.message.reply_text(
                "El Telegram ID debe ser solo numeros (ej: 123456789)\n_/cancelar para salir._",
                parse_mode="Markdown")
            return True
        context.user_data["_nu_tid"]      = texto
        context.user_data["admin_estado"] = "usr_esp_nombre"
        await update.message.reply_text(
            f"*Paso 2/5 — Nombre*\nID: `{texto}`\n\nEscribe el nombre completo:\n\n_/cancelar para salir._",
            parse_mode="Markdown")
        return True

    if estado == "usr_esp_nombre":
        if len(texto) < 2:
            await update.message.reply_text("Nombre muy corto.\n_/cancelar para salir._", parse_mode="Markdown")
            return True
        context.user_data["_nu_nombre"]   = texto
        context.user_data["admin_estado"] = "usr_esp_dir"
        await update.message.reply_text(
            f"*Paso 3/5 — Direccion*\nNombre: *{texto}*\n\nEscribe la direccion _(o 'saltar')_:",
            parse_mode="Markdown")
        return True

    if estado == "usr_esp_dir":
        context.user_data["_nu_dir"]      = None if texto.lower() == "saltar" else texto
        context.user_data["admin_estado"] = "usr_esp_tel"
        await update.message.reply_text(
            "*Paso 4/5 — Telefono*\n\nEscribe el telefono _(o 'saltar')_:",
            parse_mode="Markdown")
        return True

    if estado == "usr_esp_tel":
        context.user_data["_nu_tel"] = None if texto.lower() == "saltar" else texto
        tid_nuevo = context.user_data.get("_nu_tid", "")
        nombre    = context.user_data.get("_nu_nombre", "")
        roles     = [ROL_CLIENTE, ROL_EMPLEADO, ROL_DELIVERY, ROL_ADMIN_NEGOCIO]
        filas     = [[_btn(ETIQUETAS_ROL[r], f"{PFX}usr_crear|{tid_nuevo}|{r}")] for r in roles]
        context.user_data.pop("admin_estado", None)
        await update.message.reply_text(
            f"*Paso 5/5 — Rol*\n\nID: `{tid_nuevo}`\nNombre: *{nombre}*\n\nSelecciona el rol:",
            reply_markup=_kbd(filas), parse_mode="Markdown")
        return True

    # ── DELIVERY — vehículo y placa (pasos extra al elegir rol Delivery) ──
    if estado == "usr_del_vehiculo":
        if len(texto.strip()) < 2:
            await update.message.reply_text(
                "Por favor escribe el tipo de vehículo (ej: Moto, Auto).\n_/cancelar_",
                parse_mode="Markdown")
            return True
        context.user_data["_nu_vehiculo"] = texto.strip()
        context.user_data["admin_estado"] = "usr_del_placa"
        nombre_tmp = context.user_data.get("_nu_nombre", "")
        await update.message.reply_text(
            f"Nombre: *{nombre_tmp}*\nVehículo: *{texto.strip()}*\n\n"
            f"Placa del vehículo _(o 'ninguna' si no tiene)_:",
            parse_mode="Markdown")
        return True

    if estado == "usr_del_placa":
        vehiculo   = context.user_data.pop("_nu_vehiculo",  "")
        target_id  = context.user_data.pop("_nu_target_id", "")
        rol_del    = context.user_data.pop("_nu_rol",        ROL_DELIVERY)
        nombre_del = context.user_data.pop("_nu_nombre",    "Repartidor")
        direccion  = context.user_data.pop("_nu_dir",        None)
        telefono   = context.user_data.pop("_nu_tel",        None)
        context.user_data.pop("_nu_tid",      None)
        context.user_data.pop("admin_estado", None)
        context.user_data.pop("admin_param",  None)
        placa = None if texto.strip().lower() == "ninguna" else texto.strip()
        # ── Crear/actualizar en tabla usuarios ──────────────────────────────
        conn = get_connection()
        c    = conn.cursor()
        c.execute("SELECT id FROM usuarios WHERE telegram_id=?", (target_id,))
        existe = c.fetchone()
        if existe:
            conn.execute(
                "UPDATE usuarios SET nombre=?, rol=?, telefono=? WHERE telegram_id=?",
                (nombre_del, rol_del, telefono, target_id))
            accion_txt = "actualizado"
        else:
            conn.execute(
                "INSERT INTO usuarios (telegram_id, nombre, rol, direccion, telefono) "
                "VALUES (?,?,?,?,?)",
                (target_id, nombre_del, rol_del, direccion, telefono))
            accion_txt = "registrado"
        conn.commit(); conn.close()
        # ── Crear/actualizar en tabla repartidores ──────────────────────────
        registrar_repartidor(target_id, nombre_del, vehiculo, placa)
        log_accion(tid, "delivery_registrado",
                   {"target": target_id, "vehiculo": vehiculo, "placa": placa})
        await update.message.reply_text(
            f"✅ *Delivery {accion_txt}*\n"
            f"━━━━━━━━━━━━━━━━━━━━━\n"
            f"🆔 ID: `{target_id}`\n"
            f"👤 Nombre: *{nombre_del}*\n"
            f"🚗 Vehículo: {vehiculo}\n"
            f"🔢 Placa: {placa or 'No registrada'}\n\n"
            f"Aparece como disponible en el panel Delivery.\n"
            f"Usa /admin para continuar.",
            parse_mode="Markdown")
        return True

    # ── EDITAR USUARIO ────────────────────────────────────────────────────
    if estado == "usr_edit_nombre":
        if len(texto) < 2:
            await update.message.reply_text("Nombre muy corto.\n_/cancelar_", parse_mode="Markdown")
            return True
        from modules.module_database import actualizar_campo_usuario
        exito = actualizar_campo_usuario(param, "nombre", texto, tid)
        context.user_data.pop("admin_estado", None); context.user_data.pop("admin_param", None)
        await update.message.reply_text(
            (f"Nombre actualizado: *{texto}*" if exito else "No se pudo actualizar.") + "\n\nUsa /admin para continuar.",
            parse_mode="Markdown")
        if exito: log_accion(tid, "usuario_nombre_actualizado", {"target": param, "nuevo": texto})
        return True

    if estado == "esperando_nuevo_nombre_usuario":   # legacy
        if len(texto) < 2:
            await update.message.reply_text("Nombre muy corto.\n_/cancelar_", parse_mode="Markdown")
            return True
        from modules.module_database import actualizar_campo_usuario
        exito = actualizar_campo_usuario(param, "nombre", texto, tid)
        context.user_data.pop("admin_estado", None); context.user_data.pop("admin_param", None)
        await update.message.reply_text(
            (f"Nombre actualizado: *{texto}*" if exito else "No se pudo actualizar.") + "\n\nUsa /admin.",
            parse_mode="Markdown")
        return True

    if estado == "usr_edit_dir":
        v = None if texto.lower() in ["ninguna","saltar","-"] else texto
        from modules.module_database import actualizar_campo_usuario
        exito = actualizar_campo_usuario(param, "direccion", v, tid)
        context.user_data.pop("admin_estado", None); context.user_data.pop("admin_param", None)
        await update.message.reply_text(
            (f"Direccion actualizada: *{v}*" if v and exito else ("Direccion eliminada." if exito else "No se pudo actualizar.")) + "\n\nUsa /admin.",
            parse_mode="Markdown")
        return True

    if estado == "usr_edit_tel":
        v = None if texto.lower() in ["ninguno","saltar","-"] else texto
        from modules.module_database import actualizar_campo_usuario
        exito = actualizar_campo_usuario(param, "telefono", v, tid)
        context.user_data.pop("admin_estado", None); context.user_data.pop("admin_param", None)
        await update.message.reply_text(
            (f"Telefono actualizado: *{v}*" if v and exito else ("Telefono eliminado." if exito else "No se pudo actualizar.")) + "\n\nUsa /admin.",
            parse_mode="Markdown")
        return True

    # ── PRODUCTO NUEVO ────────────────────────────────────────────────────
    if estado == "prod_esp_nombre":
        if len(texto) < 2:
            await update.message.reply_text("Nombre muy corto.\n_/cancelar_", parse_mode="Markdown")
            return True
        context.user_data["_np_nombre"] = texto
        filas = [[_btn(grupo_n, f"{PFX}prod_ingr_cat|{grupo_id}")] for grupo_id, grupo_n in GRUPOS_MENU_ORDEN]
        filas.append([_btn("Cancelar", f"{PFX}nav|productos")])
        context.user_data.pop("admin_estado", None)
        await update.message.reply_text(
            f"*Paso 2/7 — Seccion del menu*\nNombre: *{texto}*\n\nElige la seccion donde aparecera:",
            reply_markup=_kbd(filas), parse_mode="Markdown")
        return True

    if estado == "prod_esp_precio":
        try:
            precio = float(texto.replace(",", "."))
            if precio <= 0: raise ValueError
        except ValueError:
            await update.message.reply_text("Precio invalido. Escribe un numero mayor a 0 (ej: 3.50)\n_/cancelar_", parse_mode="Markdown")
            return True
        context.user_data["_np_precio"]   = precio
        context.user_data["admin_estado"] = "prod_esp_desc"
        await update.message.reply_text(
            f"*Paso 4/7 — Caracteristicas*\nPrecio: *${precio:.2f}*\n\nEscribe ingredientes o caracteristicas _(o 'saltar')_:",
            parse_mode="Markdown")
        return True

    if estado == "prod_esp_desc":
        context.user_data["_np_desc"]     = "" if texto.lower() == "saltar" else texto
        context.user_data["admin_estado"] = "prod_esp_costo"
        await update.message.reply_text(
            "*Paso 5/7 — Costo de produccion*\n\nEscribe el costo (ej: 1.20) _(o 'saltar')_:",
            parse_mode="Markdown")
        return True

    if estado == "prod_esp_costo":
        if texto.lower() == "saltar":
            costo = 0.0
        else:
            try:
                costo = float(texto.replace(",", "."))
                if costo < 0: raise ValueError
            except ValueError:
                await update.message.reply_text("Costo invalido. Escribe un numero o 'saltar'.\n_/cancelar_", parse_mode="Markdown")
                return True
        context.user_data["_np_costo"]    = costo
        context.user_data["admin_estado"] = "prod_esp_tiempo"
        await update.message.reply_text(
            "*Paso 6/7 — Tiempo de preparacion*\n\nEscribe minutos (ej: 5) _(o 'saltar')_:",
            parse_mode="Markdown")
        return True

    if estado == "prod_esp_tiempo":
        if texto.lower() == "saltar":
            tiempo = 0
        else:
            try:
                tiempo = int(float(texto))
                if tiempo < 0: raise ValueError
            except ValueError:
                await update.message.reply_text("Tiempo invalido. Escribe entero (ej: 5) o 'saltar'.\n_/cancelar_", parse_mode="Markdown")
                return True
        context.user_data["_np_tiempo"]   = tiempo
        context.user_data["admin_estado"] = "prod_esp_imagen"
        await update.message.reply_text(
            "*Paso 7/7 — Imagen*\n\n"
            "Escribe el nombre del archivo (ej: granizado_coco.jpg)\n"
            "El archivo debe estar en la carpeta media/menu_images/\n\n"
            "_(o 'saltar' para omitir)_\n\n_/cancelar_",
            parse_mode="Markdown")
        return True

    if estado == "prod_esp_imagen":
        context.user_data["_np_imagen"] = None if texto.lower() == "saltar" else texto
        nombre  = context.user_data.get("_np_nombre", "")
        grupo   = context.user_data.get("_np_grupo", "")
        grupo_n = next((n for g, n in GRUPOS_MENU_ORDEN if g == grupo), grupo)
        precio  = context.user_data.get("_np_precio", 0)
        await update.message.reply_text(
            f"*Ultimo paso — Estado inicial*\n\nNombre: *{nombre}*\nSeccion: *{grupo_n}*\nPrecio: *${precio:.2f}*\n\nEstar disponible desde el inicio?",
            reply_markup=_kbd([
                [_btn("Disponible",    f"{PFX}prod_ingr_est|1")],
                [_btn("No disponible", f"{PFX}prod_ingr_est|0")],
                [_btn("Cancelar",      f"{PFX}nav|productos")],
            ]),
            parse_mode="Markdown")
        return True

    # ── EDITAR PRODUCTO ────────────────────────────────────────────────────
    if estado == "esperando_precio":
        try:
            v = float(texto.replace(",", "."))
            if v <= 0: raise ValueError
        except ValueError:
            await update.message.reply_text("Precio invalido (ej: 3.50)\n_/cancelar_", parse_mode="Markdown")
            return True
        exito = actualizar_campo_producto(param, "precio", v, tid)
        context.user_data.pop("admin_estado", None); context.user_data.pop("admin_param", None)
        if exito:
            log_accion(tid, "precio_actualizado", {"codigo": param, "precio": v})
            _invalidar_menu()
        await update.message.reply_text(
            (f"Precio actualizado: *${v:.2f}*" if exito else "No se pudo actualizar.") + "\n\nUsa /admin.",
            parse_mode="Markdown")
        return True

    if estado == "esperando_descripcion":
        exito = actualizar_campo_producto(param, "descripcion", texto, tid)
        context.user_data.pop("admin_estado", None); context.user_data.pop("admin_param", None)
        if exito:
            log_accion(tid, "descripcion_actualizada", {"codigo": param})
            _invalidar_menu()
        await update.message.reply_text(
            ("Caracteristicas actualizadas." if exito else "No se pudo actualizar.") + "\n\nUsa /admin.",
            parse_mode="Markdown")
        return True

    if estado == "prod_edit_nombre":
        if len(texto) < 2:
            await update.message.reply_text("Nombre muy corto.\n_/cancelar_", parse_mode="Markdown")
            return True
        exito = actualizar_campo_producto(param, "nombre", texto, tid)
        context.user_data.pop("admin_estado", None); context.user_data.pop("admin_param", None)
        if exito:
            log_accion(tid, "producto_nombre_actualizado", {"codigo": param, "nuevo": texto})
            _invalidar_menu()
        await update.message.reply_text(
            (f"Nombre actualizado: *{texto}*" if exito else "No se pudo actualizar.") + "\n\nUsa /admin.",
            parse_mode="Markdown")
        return True

    if estado == "prod_edit_costo":
        v = 0.0 if texto.lower() in ["saltar","-"] else None
        if v is None:
            try:
                v = float(texto.replace(",", "."))
                if v < 0: raise ValueError
            except ValueError:
                await update.message.reply_text("Costo invalido.\n_/cancelar_", parse_mode="Markdown")
                return True
        exito = actualizar_campo_producto(param, "costo_produccion", v, tid)
        context.user_data.pop("admin_estado", None); context.user_data.pop("admin_param", None)
        await update.message.reply_text(
            (f"Costo actualizado: *${v:.2f}*" if exito else "No se pudo actualizar.") + "\n\nUsa /admin.",
            parse_mode="Markdown")
        return True

    if estado == "prod_edit_tiempo":
        v = 0 if texto.lower() in ["saltar","-"] else None
        if v is None:
            try:
                v = int(float(texto))
                if v < 0: raise ValueError
            except ValueError:
                await update.message.reply_text("Tiempo invalido (ej: 5).\n_/cancelar_", parse_mode="Markdown")
                return True
        exito = actualizar_campo_producto(param, "tiempo_preparacion", v, tid)
        context.user_data.pop("admin_estado", None); context.user_data.pop("admin_param", None)
        await update.message.reply_text(
            (f"Tiempo actualizado: *{v} min*" if exito else "No se pudo actualizar.") + "\n\nUsa /admin.",
            parse_mode="Markdown")
        return True

    if estado == "prod_edit_imagen":
        v = None if texto.lower() in ["saltar","-","ninguna"] else texto
        exito = actualizar_campo_producto(param, "imagen_path", v, tid)
        context.user_data.pop("admin_estado", None); context.user_data.pop("admin_param", None)
        msg = (f"Imagen actualizada: *{v}*" if v and exito else ("Imagen eliminada." if exito else "No se pudo actualizar."))
        await update.message.reply_text(msg + "\n\nUsa /admin.", parse_mode="Markdown")
        return True

    # ── SABORES ────────────────────────────────────────────────────────────
    if estado == "sab_esp_nombre":
        if len(texto) < 2:
            await update.message.reply_text("Nombre muy corto.\n_/cancelar_", parse_mode="Markdown")
            return True
        cat_label = _label_cat_sabor(param)
        exito = insertar_sabor(param, texto, tid)
        context.user_data.pop("admin_estado", None); context.user_data.pop("admin_param", None)
        if exito:
            log_accion(tid, "sabor_nuevo", {"categoria": param, "sabor": texto})
            await update.message.reply_text(
                f"Sabor *{texto}* agregado en {cat_label}.\n\nUsa /admin para continuar.",
                parse_mode="Markdown")
        else:
            await update.message.reply_text(
                f"El sabor *{texto}* ya existe en {cat_label}.\n\nUsa /admin.",
                parse_mode="Markdown")
        return True

    if estado == "sab_esp_nuevo_nombre":
        sabor_actual = context.user_data.pop("_sab_actual", "")
        if len(texto) < 2:
            context.user_data["_sab_actual"] = sabor_actual
            await update.message.reply_text("Nombre muy corto.\n_/cancelar_", parse_mode="Markdown")
            return True
        cat_label = _label_cat_sabor(param)
        exito = actualizar_sabor_nombre(param, sabor_actual, texto, tid)
        context.user_data.pop("admin_estado", None); context.user_data.pop("admin_param", None)
        if exito:
            log_accion(tid, "sabor_renombrado", {"categoria": param, "anterior": sabor_actual, "nuevo": texto})
            await update.message.reply_text(
                f"Sabor renombrado en {cat_label}:\n_{sabor_actual}_ → *{texto}*\n\nUsa /admin.",
                parse_mode="Markdown")
        else:
            await update.message.reply_text(
                f"No se pudo renombrar. *{texto}* ya existe o el sabor original no se encontro.\nUsa /admin.",
                parse_mode="Markdown")
        return True

    # ── HORARIO ────────────────────────────────────────────────────────────
    if estado == "esperando_horario":
        import re as _re
        partes = texto.replace(" ", "").split("-")
        if len(partes) != 2 or not all(_re.match(r"^\d{1,2}:\d{2}$", p) for p in partes):
            await update.message.reply_text("Formato incorrecto. Ejemplo: `14:00-22:00`\n_/cancelar_", parse_mode="Markdown")
            return True
        apertura, cierre = partes
        exito = actualizar_horario(param, apertura, cierre, tid)
        context.user_data.pop("admin_estado", None); context.user_data.pop("admin_param", None)
        if exito:
            log_accion(tid, "horario_actualizado", {"dia": param})
            await update.message.reply_text(
                f"Horario actualizado:\n*{DIAS_SEMANA.get(param, param)}*: {apertura} - {cierre}\n\nUsa /admin.",
                parse_mode="Markdown")
        else:
            await update.message.reply_text("No se pudo actualizar. Usa /admin.")
        return True

    # ── REPARTIDOR NUEVO ───────────────────────────────────────────────────
    if estado == "deliv_esperando_id":
        if not texto.isdigit():
            await update.message.reply_text("Solo numeros (ej: 123456789)\n_/cancelar_", parse_mode="Markdown")
            return True
        context.user_data["admin_estado"] = "deliv_esperando_nombre"
        context.user_data["admin_param"]  = texto
        await update.message.reply_text(f"ID: `{texto}`\n\nNombre completo del repartidor:", parse_mode="Markdown")
        return True

    if estado == "deliv_esperando_nombre":
        if len(texto) < 2:
            await update.message.reply_text("Nombre muy corto.\n_/cancelar_", parse_mode="Markdown")
            return True
        context.user_data["admin_estado"]  = "deliv_esperando_vehiculo"
        context.user_data["_deliv_id"]     = param
        context.user_data["_deliv_nombre"] = texto
        await update.message.reply_text(f"Nombre: *{texto}*\n\nTipo de vehiculo (ej: Moto, Auto):", parse_mode="Markdown")
        return True

    if estado == "deliv_esperando_vehiculo":
        context.user_data["admin_estado"]    = "deliv_esperando_placa"
        context.user_data["_deliv_vehiculo"] = texto
        await update.message.reply_text(f"Vehiculo: *{texto}*\n\nPlaca (o 'ninguna'):", parse_mode="Markdown")
        return True

    if estado == "deliv_esperando_placa":
        tid_d    = context.user_data.pop("_deliv_id",      param)
        nombre_d = context.user_data.pop("_deliv_nombre",  "")
        vehiculo = context.user_data.pop("_deliv_vehiculo","")
        placa    = None if texto.lower() == "ninguna" else texto
        context.user_data.pop("admin_estado", None); context.user_data.pop("admin_param", None)
        exito = registrar_repartidor(tid_d, nombre_d, vehiculo, placa)
        if exito:
            # Asegurar que también exista en la tabla usuarios con rol='delivery'
            # para que el bot gestione correctamente sus mensajes de texto.
            conn_del = get_connection()
            c_del    = conn_del.cursor()
            c_del.execute("SELECT id, rol FROM usuarios WHERE telegram_id=?", (tid_d,))
            usr_del = c_del.fetchone()
            if not usr_del:
                conn_del.execute(
                    "INSERT INTO usuarios (telegram_id, nombre, rol) VALUES (?,?,'delivery')",
                    (tid_d, nombre_d)
                )
                logger.info(f"[ADMIN] Usuario delivery creado en tabla usuarios: {tid_d} ({nombre_d})")
            elif usr_del["rol"] != ROL_DELIVERY:
                conn_del.execute(
                    "UPDATE usuarios SET nombre=?, rol='delivery' WHERE telegram_id=?",
                    (nombre_d, tid_d)
                )
            conn_del.commit()
            conn_del.close()
            log_accion(tid, "repartidor_registrado", {"target": tid_d, "nombre": nombre_d})
            await update.message.reply_text(
                f"*Repartidor registrado*\nID: `{tid_d}`\nNombre: {nombre_d}\nVehiculo: {vehiculo}\nPlaca: {placa or 'No registrada'}\n\nUsa /admin.",
                parse_mode="Markdown")
        else:
            await update.message.reply_text("Error al registrar. Usa /admin.")
        return True

    return False


# ══════════════════════════════════════════════════════════════════════════════
# SECCIÓN: USUARIOS
# ══════════════════════════════════════════════════════════════════════════════

async def _pant_usuarios(query, tid):
    conn = get_connection()
    c    = conn.cursor()
    c.execute("SELECT COUNT(*) as t FROM usuarios")
    total = c.fetchone()["t"]
    c.execute("SELECT COUNT(*) as t FROM usuarios WHERE activo=1")
    activos = c.fetchone()["t"]
    conn.close()
    await _resp(query,
        f"*GESTION DE USUARIOS*\n━━━━━━━━━━━━━━━━━━━━━\n"
        f"Registrados: *{total}*  |  Activos: *{activos}*\n\nQue deseas hacer?",
        _kbd([
            [_btn("➕ Ingresar usuario",      f"{PFX}usr_ingr|")],
            [_btn("✏️ Ver y Actualizar",       f"{PFX}usr_ver|")],
            [_btn("🔴 Inactivar / Reactivar",  f"{PFX}usr_inact|")],
            [_btn_v("main")],
        ]))

async def _list_usuarios(query, tid, pagina=0):
    N = 8
    conn = get_connection()
    c    = conn.cursor()
    c.execute("SELECT COUNT(*) as t FROM usuarios"); total = c.fetchone()["t"]
    off = pagina * N
    c.execute("SELECT telegram_id, nombre, rol, activo FROM usuarios ORDER BY activo DESC, fecha_registro DESC LIMIT ? OFFSET ?", (N, off))
    usuarios = [dict(r) for r in c.fetchall()]
    conn.close()
    if not usuarios:
        await _resp(query, "No hay usuarios.", _kbd([[_btn_v("usuarios")]]))
        return
    pags = -(-total // N)
    texto = f"*USUARIOS* — Pag {pagina+1}/{pags}  Total: {total}\nOK = activo  |  XX = inactivo\n"
    filas = []
    for u in usuarios:
        ic  = "OK" if u["activo"] else "XX"
        rol = ETIQUETAS_ROL.get(u["rol"], u["rol"])
        filas.append([_btn(f"[{ic}] {(u['nombre'] or 'Sin nombre')[:15]} — {rol}", f"{PFX}usr_det|{u['telegram_id']}")])
    nav = []
    if pagina > 0:           nav.append(_btn("<< Anterior", f"{PFX}usr_list|{pagina-1}"))
    if off + N < total:      nav.append(_btn("Siguiente >>", f"{PFX}usr_list|{pagina+1}"))
    if nav: filas.append(nav)
    filas.append([_btn_v("usuarios")])
    await _resp(query, texto, _kbd(filas))

async def _list_usuarios_inact(query, tid):
    conn = get_connection()
    c    = conn.cursor()
    c.execute("SELECT telegram_id, nombre, rol, activo FROM usuarios WHERE rol != ? ORDER BY activo DESC, nombre", (ROL_CLIENTE,))
    usuarios = [dict(r) for r in c.fetchall()]
    conn.close()
    if not usuarios:
        await _resp(query, "No hay empleados/delivery/admins registrados.", _kbd([[_btn_v("usuarios")]]))
        return
    filas = []
    for u in usuarios:
        ic  = "🟢" if u["activo"] else "🔴"
        rol = ETIQUETAS_ROL.get(u["rol"], u["rol"])
        filas.append([_btn(f"{ic} {(u['nombre'] or 'Sin nombre')[:18]} — {rol}", f"{PFX}usr_itog|{u['telegram_id']}")])
    filas.append([_btn_v("usuarios")])
    await _resp(query,
        "*INACTIVAR / REACTIVAR*\n🟢 = activo  |  🔴 = inactivo\nToca para cambiar:\n_(Clientes se gestionan automaticamente)_",
        _kbd(filas))

async def _toggle_usuario_rapido(query, tid, target_id):
    conn = get_connection()
    c    = conn.cursor()
    c.execute("SELECT nombre, activo FROM usuarios WHERE telegram_id=?", (target_id,))
    u = c.fetchone()
    if not u: conn.close(); await query.answer("No encontrado.", show_alert=True); return
    nuevo = 0 if u["activo"] else 1
    conn.execute("UPDATE usuarios SET activo=? WHERE telegram_id=?", (nuevo, target_id))
    conn.commit(); conn.close()
    log_accion(tid, "usuario_activado" if nuevo else "usuario_inactivado", {"target": target_id})
    await query.answer(f"{u['nombre'] or target_id} → {'ACTIVADO' if nuevo else 'INACTIVADO'}", show_alert=True)
    await _list_usuarios_inact(query, tid)

async def _det_usuario(query, tid, target_id):
    conn = get_connection()
    c    = conn.cursor()
    c.execute("SELECT * FROM usuarios WHERE telegram_id=?", (target_id,))
    u = c.fetchone()
    c.execute("SELECT COUNT(*) as t FROM pedidos WHERE telegram_cliente=?", (target_id,))
    pedidos = c.fetchone()["t"]
    conn.close()
    if not u:
        await _resp(query, "Usuario no encontrado.", _kbd([[_btn_v("usr_list|0")]])); return
    u = dict(u)
    texto = (
        f"*USUARIO*\n━━━━━━━━━━━━━━━━━━━━━\n"
        f"ID: `{u['telegram_id']}`\nNombre: *{u['nombre'] or 'Sin nombre'}*\n"
        f"Rol: {ETIQUETAS_ROL.get(u['rol'], u['rol'])}\n"
        f"Estado: {'🟢 Activo' if u['activo'] else '🔴 Inactivo'}\n"
        f"Telefono: {u.get('telefono') or 'No registrado'}\n"
        f"Direccion: _{(u.get('direccion') or 'No registrada')[:50]}_\n"
        f"Registro: {(u.get('fecha_registro') or '')[:10]}\nPedidos: {pedidos}")
    tog_lbl = "🔴 Inactivar" if u["activo"] else "🟢 Reactivar"
    tog_val = "0" if u["activo"] else "1"
    filas = [
        [_btn("✏️ Nombre",   f"{PFX}usr_edit|{target_id}|n"),
         _btn("📞 Telefono", f"{PFX}usr_edit|{target_id}|t")],
        [_btn("📍 Direccion",f"{PFX}usr_edit|{target_id}|d"),
         _btn("🔑 Rol",      f"{PFX}usr_rol|{target_id}")],
        [_btn(tog_lbl,       f"{PFX}usr_toggle|{target_id}|{tog_val}")],
        [_btn_v("usr_list|0")],
    ]
    await _resp(query, texto, _kbd(filas))

async def _ini_edit_usuario(query, context, tid, target_id, campo):
    conn = get_connection()
    c    = conn.cursor()
    c.execute("SELECT nombre, telefono, direccion FROM usuarios WHERE telegram_id=?", (target_id,))
    u = c.fetchone()
    conn.close()
    nombre = (u["nombre"] if u else target_id) or target_id
    if campo == "n":
        context.user_data["admin_estado"] = "usr_edit_nombre"
        context.user_data["admin_param"]  = target_id
        actual = (u["nombre"] if u else "") or "Sin nombre"
        await _resp(query, f"*Editar nombre de {nombre}*\nActual: _{actual}_\n\nEscribe el nuevo nombre:\n\n_/cancelar_")
    elif campo == "t":
        context.user_data["admin_estado"] = "usr_edit_tel"
        context.user_data["admin_param"]  = target_id
        actual = (u["telefono"] if u else "") or "No registrado"
        await _resp(query, f"*Editar telefono de {nombre}*\nActual: _{actual}_\n\nEscribe el nuevo telefono _(o 'ninguno')_:\n\n_/cancelar_")
    elif campo == "d":
        context.user_data["admin_estado"] = "usr_edit_dir"
        context.user_data["admin_param"]  = target_id
        actual = (u["direccion"] if u else "") or "No registrada"
        await _resp(query, f"*Editar direccion de {nombre}*\nActual: _{actual}_\n\nEscribe la nueva direccion _(o 'ninguna')_:\n\n_/cancelar_")
    else:
        await query.answer("Campo no reconocido.", show_alert=True)

async def _crear_usuario(query, context, tid, target_id, rol):
    if rol not in {ROL_CLIENTE, ROL_EMPLEADO, ROL_DELIVERY, ROL_ADMIN_NEGOCIO}:
        await query.answer("Rol no valido.", show_alert=True); return
    nombre    = context.user_data.pop("_nu_nombre", "Nuevo Usuario")
    direccion = context.user_data.pop("_nu_dir",    None)
    telefono  = context.user_data.pop("_nu_tel",    None)
    context.user_data.pop("_nu_tid", None)
    conn = get_connection()
    c    = conn.cursor()
    c.execute("SELECT id FROM usuarios WHERE telegram_id=?", (target_id,))
    existe = c.fetchone()
    if existe:
        conn.execute("UPDATE usuarios SET nombre=?, rol=?, direccion=?, telefono=? WHERE telegram_id=?",
                     (nombre, rol, direccion, telefono, target_id))
        msg = f"*Usuario actualizado*\nID: `{target_id}`\nNombre: {nombre}\nRol: {ETIQUETAS_ROL.get(rol, rol)}\n_(Ya existia — datos actualizados)_"
    else:
        conn.execute("INSERT INTO usuarios (telegram_id, nombre, rol, direccion, telefono) VALUES (?,?,?,?,?)",
                     (target_id, nombre, rol, direccion, telefono))
        msg = (f"*Usuario registrado*\nID: `{target_id}`\nNombre: *{nombre}*\n"
               f"Rol: *{ETIQUETAS_ROL.get(rol, rol)}*\n"
               f"Telefono: {telefono or 'No registrado'}\nDireccion: {direccion or 'No registrada'}")
    conn.commit(); conn.close()
    # Si el nuevo usuario es delivery, asegurar que también exista en repartidores
    # para que el bot pueda asignarle entregas automáticamente.
    if rol == ROL_DELIVERY:
        registrar_repartidor(target_id, nombre)
        msg += "\n\n🛵 _Registrado también en el panel de Delivery._"
    log_accion(tid, "usuario_creado", {"target": target_id, "rol": rol})
    await _resp(query, msg, _kbd([[_btn_v("usuarios")]]))

async def _sel_rol(query, tid, target_id):
    conn = get_connection()
    c    = conn.cursor()
    c.execute("SELECT nombre FROM usuarios WHERE telegram_id=?", (target_id,))
    u = c.fetchone(); conn.close()
    nombre = (u["nombre"] or target_id) if u else target_id
    roles  = [ROL_CLIENTE, ROL_EMPLEADO, ROL_DELIVERY, ROL_ADMIN_NEGOCIO]
    filas  = [[_btn(ETIQUETAS_ROL[r], f"{PFX}usr_setrole|{target_id}|{r}")] for r in roles]
    filas.append([_btn_v(f"usr_det|{target_id}")])
    await _resp(query, f"*Cambiar rol de {nombre}*\nA que rol deseas asignarlo?", _kbd(filas))

async def _aplicar_rol(query, tid, target_id, nuevo_rol):
    if nuevo_rol not in {ROL_CLIENTE, ROL_EMPLEADO, ROL_DELIVERY, ROL_ADMIN_NEGOCIO}:
        await query.answer("Rol no valido.", show_alert=True); return
    conn = get_connection()
    c    = conn.cursor()
    c.execute("SELECT nombre, rol FROM usuarios WHERE telegram_id=?", (target_id,))
    u = c.fetchone()
    if not u: conn.close(); await query.answer("No encontrado.", show_alert=True); return
    conn.execute("UPDATE usuarios SET rol=? WHERE telegram_id=?", (nuevo_rol, target_id))
    conn.commit(); conn.close()
    # Si el nuevo rol es delivery, asegurar que también tenga registro en repartidores
    if nuevo_rol == ROL_DELIVERY:
        registrar_repartidor(target_id, u["nombre"])
    log_accion(tid, "rol_cambiado", {"target": target_id, "anterior": u["rol"], "nuevo": nuevo_rol})
    await _resp(query,
        f"Rol actualizado:\n*{u['nombre'] or target_id}*\n"
        f"Anterior: {ETIQUETAS_ROL.get(u['rol'], u['rol'])}\n"
        f"Nuevo: *{ETIQUETAS_ROL.get(nuevo_rol, nuevo_rol)}*",
        _kbd([[_btn_v("usuarios")]]))

async def _toggle_usuario(query, tid, target_id, activo):
    conn = get_connection()
    c    = conn.cursor()
    c.execute("SELECT nombre FROM usuarios WHERE telegram_id=?", (target_id,))
    u = c.fetchone()
    if not u: conn.close(); await query.answer("No encontrado.", show_alert=True); return
    nombre = u["nombre"] or target_id
    conn.execute("UPDATE usuarios SET activo=? WHERE telegram_id=?", (1 if activo else 0, target_id))
    conn.commit(); conn.close()
    log_accion(tid, "usuario_activado" if activo else "usuario_inactivado", {"target": target_id})
    await _resp(query,
        f"Usuario *{nombre}* {'reactivado' if activo else 'inactivado'}.\n_(El historial se conserva.)_",
        _kbd([[_btn_v("usuarios")]]))


# ══════════════════════════════════════════════════════════════════════════════
# SECCIÓN: PRODUCTOS
# ══════════════════════════════════════════════════════════════════════════════

async def _pant_productos(query, tid):
    productos = get_productos_config(solo_activos=False)
    total    = len(productos)
    activos  = sum(1 for p in productos if p.get("activo"))
    await _resp(query,
        f"*GESTION DE PRODUCTOS*\n━━━━━━━━━━━━━━━━━━━━━\n"
        f"Total: *{total}*  |  Activos: *{activos}*  |  Inactivos: *{total-activos}*\n\nQue deseas hacer?",
        _kbd([
            [_btn("➕ Ingresar producto",      f"{PFX}prod_ingr|")],
            [_btn("✏️ Ver y Actualizar",        f"{PFX}prod_ver|")],
            [_btn("🔴 Activar / Inactivar",     f"{PFX}prod_inact|")],
            [_btn("🍓 Gestionar Sabores",       f"{PFX}sab_cats|")],
            [_btn_v("main")],
        ]))

async def _pant_prod_ver(query, tid):
    productos = get_productos_config(solo_activos=False)
    if not productos:
        await _resp(query, "No hay productos registrados.",
                    _kbd([[_btn_v("productos")]])); return
    filas = []
    for grupo_id, grupo_n in GRUPOS_MENU_ORDEN:
        prods = [p for p in productos if (p.get("grupo") or p.get("categoria")) == grupo_id]
        if prods:
            act = sum(1 for p in prods if p.get("activo"))
            filas.append([_btn(f"{grupo_n} ({act}/{len(prods)})", f"{PFX}prod_cat|{grupo_id}")])
    filas.append([_btn_v("productos")])
    await _resp(query, "*VER Y ACTUALIZAR PRODUCTOS*\nElige una seccion:", _kbd(filas))

async def _pant_prod_inact(query, tid):
    productos = get_productos_config(solo_activos=False)
    if not productos:
        await _resp(query, "No hay productos.", _kbd([[_btn_v("productos")]])); return
    filas = []
    for grupo_id, _ in GRUPOS_MENU_ORDEN:
        for p in [x for x in productos if (x.get("grupo") or x.get("categoria")) == grupo_id]:
            ic = "🟢" if p.get("activo") else "🔴"
            filas.append([_btn(f"{ic} {p['nombre'][:22]} ${p['precio']:.2f}", f"{PFX}prod_ptog|{p['codigo']}")])
    filas.append([_btn_v("productos")])
    await _resp(query, "*ACTIVAR / INACTIVAR PRODUCTOS*\n🟢 disponible  |  🔴 inactivo\nToca para cambiar:", _kbd(filas))

async def _toggle_prod_rapido(query, tid, codigo):
    p = get_producto_config(codigo)
    if not p: await query.answer("No encontrado.", show_alert=True); return
    nuevo = not bool(p["activo"])
    activar_desactivar_producto(codigo, nuevo, tid)
    log_accion(tid, "producto_toggle", {"codigo": codigo, "activo": nuevo})
    _invalidar_menu()
    await query.answer(f"{p['nombre']} → {'ACTIVADO' if nuevo else 'INACTIVADO'}", show_alert=True)
    await _pant_prod_inact(query, tid)

async def _list_prod_cat(query, tid, grupo):
    productos = [p for p in get_productos_config(solo_activos=False)
                 if (p.get("grupo") or p.get("categoria")) == grupo]
    grupo_n   = next((n for g, n in GRUPOS_MENU_ORDEN if g == grupo), grupo)
    if not productos:
        await _resp(query, f"No hay productos en {grupo_n}.", _kbd([[_btn_v("prod_ver")]])); return
    filas = [[_btn(f"{'🟢' if p['activo'] else '🔴'} {p['nombre'][:22]} — ${p['precio']:.2f}", f"{PFX}prod_det|{p['codigo']}")]
             for p in productos]
    filas.append([_btn_v("prod_ver")])
    await _resp(query, f"*{grupo_n}*\nToca un producto para editar:", _kbd(filas))

async def _det_producto(query, tid, codigo):
    p = get_producto_config(codigo)
    if not p:
        await _resp(query, "No encontrado.", _kbd([[_btn_v("productos")]])); return
    grupo    = p.get("grupo") or p.get("categoria", "")
    grupo_n  = next((n for g, n in GRUPOS_MENU_ORDEN if g == grupo), grupo)
    costo    = p.get("costo_produccion") or 0
    tiempo   = p.get("tiempo_preparacion") or 0
    imagen   = p.get("imagen_path") or "Sin imagen"
    margen   = f"  |  Margen: {(p['precio']-costo)/p['precio']*100:.0f}%" if costo > 0 else ""
    texto = (
        f"*{p['nombre']}*\n━━━━━━━━━━━━━━━━━━━━━\n"
        f"Seccion: {grupo_n}\nPrecio: *${p['precio']:.2f}*\n"
        f"Costo: ${costo:.2f}{margen}\nTiempo prep.: {tiempo} min\n"
        f"Estado: {'🟢 Activo' if p['activo'] else '🔴 Inactivo'}\n"
        f"Imagen: `{imagen}`\n"
        f"Caracteristicas: _{(p.get('descripcion') or 'Sin descripcion')[:80]}_\n"
        f"Ultima mod.: {(p.get('fecha_modificacion') or '')[:10] or 'Sin cambios'}")
    tog = "🔴 Desactivar" if p["activo"] else "🟢 Activar"
    filas = [
        [_btn("✏️ Nombre",          f"{PFX}prod_edit|{codigo}|n"),
         _btn("💲 Precio",          f"{PFX}prod_precio|{codigo}")],
        [_btn("📝 Caracteristicas", f"{PFX}prod_desc|{codigo}"),
         _btn("💰 Costo",           f"{PFX}prod_edit|{codigo}|c")],
        [_btn("⏱ Tiempo",          f"{PFX}prod_edit|{codigo}|t"),
         _btn("🖼 Imagen",          f"{PFX}prod_edit|{codigo}|i")],
        [_btn(tog,                   f"{PFX}prod_toggle|{codigo}")],
        [_btn_v(f"prod_cat|{grupo}")],
    ]
    await _resp(query, texto, _kbd(filas))

async def _ini_edit_prod(query, context, tid, codigo, campo):
    p = get_producto_config(codigo)
    if not p: await query.answer("No encontrado.", show_alert=True); return
    if campo == "n":
        context.user_data["admin_estado"] = "prod_edit_nombre"
        context.user_data["admin_param"]  = codigo
        await _resp(query, f"*Editar nombre*\nActual: _{p['nombre']}_\n\nEscribe el nuevo nombre:\n\n_/cancelar_")
    elif campo == "c":
        context.user_data["admin_estado"] = "prod_edit_costo"
        context.user_data["admin_param"]  = codigo
        await _resp(query, f"*Editar costo: {p['nombre']}*\nActual: *${p.get('costo_produccion') or 0:.2f}*\n\nEscribe el nuevo costo (ej: 1.20):\n\n_/cancelar_")
    elif campo == "t":
        context.user_data["admin_estado"] = "prod_edit_tiempo"
        context.user_data["admin_param"]  = codigo
        await _resp(query, f"*Editar tiempo: {p['nombre']}*\nActual: *{p.get('tiempo_preparacion') or 0} min*\n\nEscribe el nuevo tiempo en minutos:\n\n_/cancelar_")
    elif campo == "i":
        context.user_data["admin_estado"] = "prod_edit_imagen"
        context.user_data["admin_param"]  = codigo
        await _resp(query, f"*Editar imagen: {p['nombre']}*\nActual: `{p.get('imagen_path') or 'Sin imagen'}`\n\nEscribe el nombre del archivo (ej: granizado_coco.jpg)\nCarpeta: media/menu_images/\n\n_(o 'ninguna' para eliminar)_\n\n_/cancelar_")
    else:
        await query.answer("Campo no reconocido.", show_alert=True)

async def _toggle_prod(query, tid, codigo):
    p = get_producto_config(codigo)
    if not p: await query.answer("No encontrado.", show_alert=True); return
    nuevo = not bool(p["activo"])
    activar_desactivar_producto(codigo, nuevo, tid)
    log_accion(tid, "producto_toggle", {"codigo": codigo, "activo": nuevo})
    _invalidar_menu()
    await _resp(query, f"Producto *{p['nombre']}* {'activado' if nuevo else 'desactivado'}.",
                _kbd([[_btn_v(f"prod_cat|{p.get('grupo') or p.get('categoria', '')}")]]))

async def _guardar_prod_nuevo(query, context, tid):
    nombre   = context.user_data.pop("_np_nombre",  "")
    grupo    = context.user_data.pop("_np_grupo",   "")
    categoria= context.user_data.pop("_np_cat",     GRUPO_A_CATEGORIA.get(grupo, grupo))
    precio   = context.user_data.pop("_np_precio",  0.0)
    desc     = context.user_data.pop("_np_desc",    "")
    costo    = context.user_data.pop("_np_costo",   0.0)
    tiempo   = context.user_data.pop("_np_tiempo",  0)
    imagen   = context.user_data.pop("_np_imagen",  None)
    activo   = context.user_data.pop("_np_activo",  True)
    grupo_n  = next((n for g, n in GRUPOS_MENU_ORDEN if g == grupo), grupo)
    codigo = insertar_producto_nuevo(nombre, categoria, precio, desc, costo, tiempo, imagen, activo, tid, grupo)
    if codigo:
        log_accion(tid, "producto_nuevo", {"codigo": codigo, "nombre": nombre})
        _invalidar_menu()
        await _resp(query,
            f"*Producto registrado*\n━━━━━━━━━━━━━━━━━━━━━\n"
            f"Nombre: *{nombre}*\nSeccion: {grupo_n}\nPrecio: *${precio:.2f}*\n"
            f"Costo: ${costo:.2f}\nTiempo: {tiempo} min\n"
            f"Estado: {'Disponible' if activo else 'No disponible'}\nCodigo: `{codigo}`",
            _kbd([[_btn("✏️ Ver producto", f"{PFX}prod_det|{codigo}")],[_btn_v("productos")]]))
    else:
        await _resp(query, "No se pudo guardar el producto. Intenta de nuevo.", _kbd([[_btn_v("productos")]]))


# ══════════════════════════════════════════════════════════════════════════════
# SECCIÓN: SABORES
# Cada categoría (granizado, jugo, batido) tiene su lista independiente.
# Inactivar un sabor lo oculta del menú al cliente; la IA lo sabe para
# mencionarlo solo si preguntan, aclarando que no está disponible hoy.
# ══════════════════════════════════════════════════════════════════════════════

async def _pant_sab_cats(query, tid):
    """Muestra las 3 categorías con sabores y el resumen activos/total."""
    filas = []
    for cat in ["granizado", "jugo", "batido"]:
        todos   = get_sabores(cat, solo_activos=False)
        total   = len(todos)
        activos = sum(1 for s in todos if s["activo"])
        filas.append([_btn(f"🍓 {_label_cat_sabor(cat)} ({activos}/{total} activos)", f"{PFX}sab_list|{cat}")])
    filas.append([_btn_v("productos")])
    await _resp(query, "*GESTION DE SABORES*\nElige la categoria:", _kbd(filas))

async def _list_sabores(query, tid, categoria):
    """
    Lista todos los sabores de una categoría.
    Cada fila tiene el nombre del sabor y dos acciones:
      - Toca el nombre → renombrar
      - Toca el icono  → activar/inactivar
    """
    sabores   = get_sabores(categoria, solo_activos=False)  # lista de dicts
    cat_label = _label_cat_sabor(categoria)

    if not sabores:
        await _resp(query,
            f"*{cat_label}*\nNo hay sabores registrados.",
            _kbd([[_btn("➕ Agregar sabor", f"{PFX}sab_ingr|{categoria}")],
                  [_btn_v("sab_cats")]])); return

    filas = []
    for s in sabores:
        ic   = "🟢" if s["activo"] else "🔴"
        key  = _sabor_key(s["sabor"])
        tog_ic = "🔴" if s["activo"] else "🟢"   # botón muestra a dónde va
        filas.append([
            _btn(f"{ic} {s['sabor']}", f"{PFX}sab_ren|{categoria}|{key}"),
            _btn(tog_ic,              f"{PFX}sab_tog|{categoria}|{key}"),
        ])
    filas.append([_btn("➕ Agregar sabor", f"{PFX}sab_ingr|{categoria}")])
    filas.append([_btn_v("sab_cats")])
    await _resp(query,
        f"*SABORES — {cat_label}*\n"
        f"🟢 disponible  |  🔴 inactivo\n"
        f"[Nombre] = renombrar  |  [🟢/🔴] = activar/inactivar\n\n"
        f"Total: {len(sabores)}",
        _kbd(filas))

async def _toggle_sabor_rapido(query, tid, categoria, sabor):
    todos   = get_sabores(categoria, solo_activos=False)
    actual  = next((s for s in todos if s["sabor"] == sabor), None)
    if not actual:
        await query.answer("Sabor no encontrado.", show_alert=True); return
    nuevo = not bool(actual["activo"])
    toggle_sabor(categoria, sabor, nuevo, tid)
    log_accion(tid, "sabor_toggle", {"categoria": categoria, "sabor": sabor, "activo": nuevo})
    await query.answer(f"{sabor} → {'ACTIVADO' if nuevo else 'INACTIVADO'}", show_alert=True)
    await _list_sabores(query, tid, categoria)


# ══════════════════════════════════════════════════════════════════════════════
# SECCIÓN: HORARIOS
# ══════════════════════════════════════════════════════════════════════════════

async def _pant_horarios(query, tid):
    horarios = get_horarios()
    filas    = [[_btn(f"{'✅' if h['activo'] else '❌'} {DIAS_SEMANA.get(h['dia'],h['dia'])}: {h['hora_apertura']} - {h['hora_cierre']}",
                      f"{PFX}hora_edit|{h['dia']}")]
                for h in horarios]
    filas.append([_btn_v("main")])
    await _resp(query, "*HORARIOS DEL LOCAL*\nToca un dia para editarlo:", _kbd(filas))


# ══════════════════════════════════════════════════════════════════════════════
# SECCIÓN: PEDIDOS
# ══════════════════════════════════════════════════════════════════════════════

async def _pant_pedidos(query, tid):
    conn = get_connection()
    c    = conn.cursor()
    c.execute("SELECT numero_orden, telegram_cliente, total, tipo, estado, fecha_creacion FROM pedidos WHERE estado NOT IN ('completado','cancelado','entregado') ORDER BY fecha_creacion DESC LIMIT 15")
    pedidos = [dict(r) for r in c.fetchall()]
    conn.close()
    if not pedidos:
        await _resp(query, "*PEDIDOS ACTIVOS*\nNo hay pedidos activos.", _kbd([[_btn_v("main")]])); return
    filas = [[_btn(f"{(p['tipo'] or '').upper()} | {p['numero_orden'][-8:]} | ${p['total']:.2f} | {(p['fecha_creacion'] or '')[11:16]}",
                   f"{PFX}ped_det|{p['numero_orden']}")]
             for p in pedidos]
    filas.append([_btn_v("main")])
    await _resp(query, f"*PEDIDOS ACTIVOS* ({len(pedidos)})", _kbd(filas))

async def _det_pedido(query, tid, numero_orden):
    conn = get_connection()
    c    = conn.cursor()
    c.execute("SELECT * FROM pedidos WHERE numero_orden=?", (numero_orden,))
    p = c.fetchone(); conn.close()
    if not p:
        await _resp(query, "Pedido no encontrado.", _kbd([[_btn_v("pedidos")]])); return
    p = dict(p)
    try: items = json.loads(p["items"]) if p["items"] else []
    except: items = []
    texto = (f"*{p['numero_orden']}*\nTipo: {(p['tipo'] or '').upper()}\nEstado: {p['estado']}\n"
             f"Total: ${p['total']:.2f}\nPago: {p.get('metodo_pago') or 'No definido'}\n"
             f"Cliente: `{p['telegram_cliente']}`\nCreado: {(p['fecha_creacion'] or '')[:16]}\n")
    for item in items:
        sb = f" ({item['sabor']})" if item.get("sabor") else ""
        texto += f"- {item.get('cantidad',1)}x {item.get('nombre','?')}{sb} ${item.get('precio',0)*item.get('cantidad',1):.2f}\n"
    await _resp(query, texto, _kbd([[_btn_v("pedidos")]]))


# ══════════════════════════════════════════════════════════════════════════════
# SECCIÓN: REPORTES / SUGERENCIAS / DELIVERY / SISTEMA  (sin cambios funcionales)
# ══════════════════════════════════════════════════════════════════════════════

async def _pant_reportes(query, tid):
    try:
        from modules.module_reports import _teclado_reportes
        await _resp(query, "*REPORTES E INFORMES*\nElige el tipo:", _teclado_reportes())
    except ImportError:
        await _resp(query, "*REPORTES*\nModulo en construccion.", _kbd([[_btn_v("main")]]))

async def _pant_sugerencias(query, tid):
    conn = get_connection()
    c    = conn.cursor()
    c.execute("SELECT COUNT(*) as t FROM evaluaciones WHERE resena IS NOT NULL"); total = c.fetchone()["t"]
    c.execute("SELECT AVG(puntuacion_producto) as pp, AVG(puntuacion_servicio) as ps FROM evaluaciones WHERE puntuacion_producto IS NOT NULL")
    prom = c.fetchone(); conn.close()
    pp = f"{prom['pp']:.1f}" if prom and prom["pp"] else "N/D"
    ps = f"{prom['ps']:.1f}" if prom and prom["ps"] else "N/D"
    await _resp(query,
        f"*SUGERENCIAS Y EVALUACIONES*\n━━━━━━━━━━━━━━━━━━━━━\n"
        f"Total resenas: *{total}*\nProducto: *{pp}/5*  Servicio: *{ps}/5*",
        _kbd([[_btn("Ver resenas", f"{PFX}sug_pag|0")],[_btn_v("main")]]))

async def _list_sugerencias(query, tid, pagina=0):
    N = 5; conn = get_connection(); c = conn.cursor()
    c.execute("SELECT COUNT(*) as t FROM evaluaciones WHERE resena IS NOT NULL"); total = c.fetchone()["t"]
    off = pagina * N
    c.execute("SELECT id, numero_orden, puntuacion_producto, resena, timestamp FROM evaluaciones WHERE resena IS NOT NULL ORDER BY timestamp DESC LIMIT ? OFFSET ?", (N, off))
    evals = [dict(r) for r in c.fetchall()]; conn.close()
    if not evals:
        await _resp(query, "No hay resenas aun.", _kbd([[_btn_v("sugerencias")]])); return
    pags = -(-total // N)
    filas = [[_btn(f"{'⭐'*(e['puntuacion_producto'] or 0) or '-'} | {(e['timestamp'] or '')[:10]} | {(e['resena'] or '')[:25]}...", f"{PFX}sug_det|{e['id']}")]
             for e in evals]
    nav = []
    if pagina > 0:           nav.append(_btn("<< Ant", f"{PFX}sug_pag|{pagina-1}"))
    if off + N < total:      nav.append(_btn("Sig >>", f"{PFX}sug_pag|{pagina+1}"))
    if nav: filas.append(nav)
    filas.append([_btn_v("sugerencias")])
    await _resp(query, f"*RESENAS* (pag {pagina+1}/{pags})", _kbd(filas))

async def _det_sugerencia(query, tid, eval_id):
    conn = get_connection(); c = conn.cursor()
    c.execute("SELECT * FROM evaluaciones WHERE id=?", (eval_id,)); e = c.fetchone(); conn.close()
    if not e:
        await _resp(query, "Resena no encontrada.", _kbd([[_btn_v("sugerencias")]])); return
    e = dict(e)
    def est(n): return ("⭐"*n) if n else "N/D"
    await _resp(query,
        f"*RESENA #{e['id']}*\nOrden: {e['numero_orden']}\nFecha: {(e['timestamp'] or '')[:16]}\n"
        f"Producto: {est(e.get('puntuacion_producto'))}\nServicio: {est(e.get('puntuacion_servicio'))}\n"
        f"Delivery: {est(e.get('puntuacion_delivery'))}\nComentario:\n_{e.get('resena') or 'Sin comentario'}_",
        _kbd([[_btn_v("sugerencias")]]))

async def _pant_delivery(query, tid):
    conn = get_connection(); c = conn.cursor()
    c.execute("SELECT COUNT(*) as t FROM repartidores"); total = c.fetchone()["t"]
    c.execute("SELECT COUNT(*) as t FROM repartidores WHERE disponible=1"); act = c.fetchone()["t"]
    c.execute("SELECT COUNT(*) as t FROM entregas WHERE estado NOT IN ('entregado','cancelado')"); cur = c.fetchone()["t"]
    conn.close()
    await _resp(query,
        f"*GESTION DE DELIVERY*\n━━━━━━━━━━━━━━━━━━━━━\n"
        f"Registrados: *{total}*  Disponibles: *{act}*  En curso: *{cur}*\n\n"
        f"_Para registrar un nuevo repartidor: Usuarios → Ingresar usuario → Rol: Delivery_",
        _kbd([[_btn("Ver repartidores",  f"{PFX}deliv_list|")],
              [_btn("👥 Ir a Usuarios",  f"{PFX}nav|usuarios")],
              [_btn_v("main")]]))

async def _list_repartidores(query, tid):
    conn = get_connection(); c = conn.cursor()
    c.execute("SELECT * FROM repartidores ORDER BY disponible DESC, nombre"); lista = [dict(r) for r in c.fetchall()]; conn.close()
    if not lista:
        await _resp(query,
            "No hay repartidores registrados.\n\n"
            "_Para agregar uno: Usuarios → Ingresar usuario → Rol: Delivery_",
            _kbd([[_btn("👥 Ir a Usuarios", f"{PFX}nav|usuarios")],
                  [_btn_v("delivery")]])); return
    filas = [[_btn(f"{'🟢' if r['disponible'] else '🔴'} {(r.get('nombre') or r['telegram_id'])[:16]} | {r.get('vehiculo') or '?'} | {r.get('entregas_activas') or 0} activas",
                   f"{PFX}deliv_det|{r['telegram_id']}")]
             for r in lista]
    filas.append([_btn_v("delivery")])
    await _resp(query, f"*REPARTIDORES* ({len(lista)})\n🟢 disponible  |  🔴 no disponible", _kbd(filas))

async def _det_repartidor(query, tid, target_id):
    r = get_repartidor(target_id)
    if not r:
        await _resp(query, "No encontrado.", _kbd([[_btn_v("delivery")]])); return
    conn = get_connection(); c = conn.cursor()
    c.execute("SELECT COUNT(*) as t FROM entregas WHERE telegram_delivery=?", (target_id,)); te = c.fetchone()["t"]
    conn.close()
    tog_lbl = "Poner no disponible" if r["disponible"] else "Poner disponible"
    tog_val = "0" if r["disponible"] else "1"
    await _resp(query,
        f"*REPARTIDOR*\nID: `{r['telegram_id']}`\nNombre: {r.get('nombre') or 'Sin nombre'}\n"
        f"Vehiculo: {r.get('vehiculo') or 'No registrado'}\nPlaca: {r.get('placa') or 'No registrada'}\n"
        f"Estado: {'🟢 Disponible' if r['disponible'] else '🔴 No disponible'}\n"
        f"Entregas activas: {r.get('entregas_activas') or 0}  Total: {te}\nRegistro: {(r.get('fecha_registro') or '')[:10]}",
        _kbd([[_btn(tog_lbl, f"{PFX}deliv_toggle|{target_id}|{tog_val}")],[_btn_v("deliv_list|")]]))

async def _toggle_repartidor(query, tid, target_id, disponible):
    r = get_repartidor(target_id)
    if not r: await query.answer("No encontrado.", show_alert=True); return
    actualizar_disponibilidad_repartidor(target_id, disponible)
    log_accion(tid, "repartidor_toggle", {"target": target_id, "disponible": disponible})
    await _resp(query, f"Repartidor *{r.get('nombre') or target_id}* marcado como *{'disponible' if disponible else 'no disponible'}*.",
                _kbd([[_btn_v(f"deliv_det|{target_id}")]]))

async def _pant_sistema(query, tid):
    await _resp(query, "*SISTEMA*\nHerramientas tecnicas:",
        _kbd([[_btn("Auditoria",    f"{PFX}sist_audit|")],
              [_btn("Bloqueados",   f"{PFX}sist_spam|")],
              [_btn("Estadisticas", f"{PFX}sist_stats|")],
              [_btn_v("main")]]))

async def _ver_auditoria(query, tid):
    registros = get_auditoria(limite=15)
    if not registros:
        await _resp(query, "No hay registros.", _kbd([[_btn_v("sistema")]])); return
    texto = "*AUDITORIA* (ultimas 15)\n"
    for r in registros:
        texto += f"`{(r.get('timestamp') or '')[:16]}` | {r.get('rol','')} | {r.get('accion','')}\n"
    await _resp(query, texto, _kbd([[_btn_v("sistema")]]))

async def _ver_bloqueados(query, tid):
    conn = get_connection(); c = conn.cursor()
    c.execute("SELECT r.telegram_id, u.nombre, r.bloqueado_hasta FROM rate_limit r LEFT JOIN usuarios u ON r.telegram_id=u.telegram_id WHERE r.bloqueado_hasta > ? ORDER BY r.bloqueado_hasta DESC",
              (datetime.now().isoformat(),))
    bl = [dict(r) for r in c.fetchall()]; conn.close()
    if not bl:
        texto = "*BLOQUEADOS*\nNingun usuario bloqueado."
    else:
        texto = f"*BLOQUEADOS* ({len(bl)})\n"
        for b in bl:
            texto += f"- {b.get('nombre') or b['telegram_id']} hasta {(b['bloqueado_hasta'] or '')[:16]}\n"
    await _resp(query, texto, _kbd([[_btn_v("sistema")]]))

async def _ver_stats(query, tid):
    conn = get_connection(); c = conn.cursor()
    def cnt(sql): c.execute(sql); return c.fetchone()[0]
    total_u = cnt("SELECT COUNT(*) FROM usuarios")
    act_u   = cnt("SELECT COUNT(*) FROM usuarios WHERE activo=1")
    total_p = cnt("SELECT COUNT(*) FROM productos_config")
    act_p   = cnt("SELECT COUNT(*) FROM productos_config WHERE activo=1")
    total_o = cnt("SELECT COUNT(*) FROM pedidos")
    cur_o   = cnt("SELECT COUNT(*) FROM pedidos WHERE estado NOT IN ('completado','entregado','cancelado')")
    msgs    = cnt("SELECT COUNT(*) FROM conversaciones")
    audit   = cnt("SELECT COUNT(*) FROM auditoria")
    c.execute("SELECT SUM(total) FROM pedidos WHERE estado IN ('completado','entregado')")
    ventas  = c.fetchone()[0] or 0.0
    conn.close()
    await _resp(query,
        f"*ESTADISTICAS*\nUsuarios: {total_u} ({act_u} activos)\n"
        f"Productos: {total_p} ({act_p} activos)\nPedidos: {total_o} ({cur_o} en curso)\n"
        f"Mensajes: {msgs}  Auditoria: {audit}\nVentas confirmadas: *${ventas:.2f}*",
        _kbd([[_btn_v("sistema")]]))


# ══════════════════════════════════════════════════════════════════════════════
# COMANDO /cancelar
# ══════════════════════════════════════════════════════════════════════════════

async def handle_cancelar_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """
    Cancela cualquier flujo admin activo y regresa al menú principal.
    Registrar en main_bot.py:
        app.add_handler(CommandHandler("cancelar", handle_cancelar_command))
    """
    tid = str(update.effective_user.id)
    if not _es_admin(tid):
        return
    estado_activo = context.user_data.get("admin_estado")
    context.user_data.pop("admin_estado", None)
    context.user_data.pop("admin_param",  None)
    _limpiar_tmp(context)
    if estado_activo:
        log_accion(tid, "flujo_cancelado", {"estado": estado_activo})
        msg = "Operacion cancelada.\n\n"
    else:
        msg = "No hay ninguna operacion activa.\n\n"
    await update.message.reply_text(
        msg + _txt_main(),
        reply_markup=_kbd_main(tid),
        parse_mode="Markdown")
