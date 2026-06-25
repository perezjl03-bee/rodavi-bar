# INTEGRACIONES.md — Mapa de integraciones entre módulos
# RODAVI BAR Bot — Última actualización: 2026-06-24
#
# PROPÓSITO: Guía de referencia para Claude en CADA sesión.
# ANTES de modificar cualquier archivo, verificar que todos los puntos
# de integración de ese archivo estén presentes. Si falta alguno,
# restaurarlo PRIMERO usando str_replace, antes del cambio solicitado.
#
# REGLA DE ORO: usar SIEMPRE str_replace para cambios puntuales.
# Solo entregar archivo completo para módulos NUEVOS desde cero.

---

## handler_botones.py — handle_botones()

Router principal de callbacks. Al inicio de la función, ANTES del parser
genérico (que usa partes[1] y causaría IndexError si no hay "|"):

```python
# [1] Panel admin
if query.data.startswith("adm_"):
    await handle_admin_callback(update, context)
    return

# [2] Marketing (mkt_)
if query.data.startswith("mkt_"):
    await handle_admin_callback(update, context)
    return

# [3] Copiloto (cop_ok, cop_cancel) — SIN "|", IndexError si no se intercepta
if query.data.startswith("cop_"):
    await handle_admin_callback(update, context)
    return

# [4] Reportes (rpt_)
if query.data.startswith("rpt_"):
    await handle_reportes_callback(update, context)
    return
```

---

## module_admin.py

### Imports al inicio del archivo

```python
# Marketing
from modules.module_marketing import (
    pant_marketing_admin      as _pant_marketing_admin_fn,
    handle_marketing_callback as _handle_marketing_callback_fn,
    handle_marketing_texto    as _handle_marketing_texto_fn,
)
# Copiloto
from modules.module_copilot import (
    pant_copiloto,
    procesar_mensaje_copiloto,
    handle_copilot_callback,
)
```

### _limpiar_tmp(ctx)

La lista de claves DEBE incluir `"_cop_pending"`:

```python
def _limpiar_tmp(ctx):
    for k in ["_nu_tid","_nu_nombre","_nu_dir","_nu_tel",
              "_np_nombre","_np_cat","_np_grupo","_np_precio","_np_desc",
              "_np_costo","_np_tiempo","_np_imagen","_np_activo",
              "_nombre_nuevo","_deliv_id","_deliv_nombre","_deliv_vehiculo",
              "_sab_actual","_cop_pending"]:           # ← _cop_pending obligatorio
        ctx.user_data.pop(k, None)
```

### _kbd_main(tid)

Botones presentes (en orden):

```
Fila 1: Usuarios | Productos
Fila 2: Horarios | Pedidos activos
Fila 3: Reportes | Sugerencias
Fila 4: Marketing | Delivery
Fila 5: 🤖 Copiloto IA  (fila propia, ancho completo)
Fila 6: Sistema          (fila propia)
```

```python
[_btn("🤖 Copiloto IA", f"{PFX}nav|copiloto")],   # ← línea 5
[_btn("🔧 Sistema",     f"{PFX}nav|sistema")],
```

### handle_admin_callback() — al inicio, antes de parsear data

```python
# [1] Marketing
if query.data.startswith("mkt_"):
    await _handle_marketing_callback_fn(update, context, tid)
    return

# [2] Copiloto — ANTES del split por "|" (cop_ok/cop_cancel no tienen "|")
if query.data.startswith("cop_"):
    await handle_copilot_callback(update, context, tid)
    return
```

### handle_admin_callback() — sección nav

Caso "main" limpia admin_estado Y _cop_pending:

```python
if d == "main":
    context.user_data.pop("admin_estado", None)
    context.user_data.pop("_cop_pending", None)
    await _resp(query, _txt_main(), _kbd_main(tid))
```

Caso "copiloto" en el router nav:

```python
elif d == "copiloto": await pant_copiloto(query, tid, context)
```

Caso "marketing" en el router nav:

```python
elif d == "marketing": await _pant_marketing_admin_fn(query, tid)
```

### handle_admin_mensaje() — después del bloque /cancelar

```python
# Marketing
if estado.startswith("mkt_"):
    return await _handle_marketing_texto_fn(update, context)

# Copiloto
if estado == "copiloto_activo":
    await procesar_mensaje_copiloto(tid, texto, update, context)
    return True
```

### handle_admin_mensaje() — estado msg_esp_texto

Permite que el admin responda al cliente directamente por el bot.
Buscar el bloque `if estado == "msg_esp_texto":` — debe estar presente.

---

## handler_texto.py — handle_texto()

### Orden de checks al inicio (CRÍTICO)

El orden exacto importa. Cualquier cambio en este bloque puede romper flujos:

```python
# 1. Loggear y actualizar username
log_mensaje(...)
update_user_field(... "username" ...)

# 2. Rate limit
check_rate_limit(...)

# 3. Admin panel
if await handle_admin_mensaje(...): return

# 4. Restaurar sesión desde BD si bot reinició
_restaurar_sesion_si_necesario(telegram_id)

# 5. ← DELIVERY PRICE ANTES de nueva_sesion (Bug fix 2026-06-19)
#    Sin este orden, nueva_sesion() resetea el estado del delivery
#    y handle_precio_delivery ve "conversando" en vez de "esperando_precio_delivery"
manejado = await handle_precio_delivery(update, context, estados, pedidos_tmp,
                                        enviar_orden_admin_despacho)
if manejado: return

# 6. Inicializar sesión si no existe historial
if telegram_id not in historiales:
    nueva_sesion(telegram_id)

# 7. Estado y marketing
estado_actual = estados.get(telegram_id, "conversando")
texto_norm    = texto.lower().strip()
cancelar_recuperacion_carrito(telegram_id, context)
```

### Intercept PRE-IA — esperando_datos_domicilio (confirmar dirección)

Cuando lat+lon ya están guardados y el cliente confirma ("SI", "sí", etc.):

```python
if lat_pre and lon_pre:
    # Bug fix 2026-06-19: AVISAR AL CLIENTE antes de asignar delivery
    await update.message.reply_text(
        "¡Perfecto! Coordinando tu delivery ahora. En breve te informamos. 😊"
    )
    await asignar_delivery(...)
```

Sin el `reply_text`, el cliente queda sin respuesta aunque el delivery SÍ
recibe la notificación.

### Intercept POST-IA — esperando_datos_domicilio

Mismo fix: `await update.message.reply_text("¡Perfecto!...")` antes de
`asignar_delivery`. Aplica cuando la confirmación pasa por la IA en vez del intercept PRE-IA.

### Flujo de facturación domicilio paso a paso

Estados manejados en `_handle_estado_domicilio_facturacion()`:

```
domicilio_fact_nombre  → domicilio_fact_cedula
domicilio_fact_cedula  → domicilio_fact_dir_fact   (valida cédula ecuatoriana)
domicilio_fact_dir_fact → domicilio_fact_telefono
domicilio_fact_telefono → domicilio_fact_correo
domicilio_fact_correo  → domicilio_confirmar_fact  (muestra resumen + botones)
domicilio_confirmar_fact → espera botón fact_ok/fact_editar en handler_botones
domicilio_dir_entrega  → esperando_ubicacion
```

Todos estos estados están en `_ESTADOS_SIN_SYNC` y `_ESTADOS_PERSISTIBLES`.

### Guardia de saludos en estados críticos

`FRASES_SALUDO` en `flow_manager.py` dispara `nueva_sesion()` cuando el cliente escribe
"hola", "buenas", "oe", etc. Si el cliente está esperando verificación de pago o tiene
el pedido en preparación, un reset silencioso borraría el estado sin que el admin lo sepa.

**Comportamiento implementado en el bloque `if any(... FRASES_SALUDO ...)`:**

| `estado_actual` | Acción |
|---|---|
| `esperando_comprobante` | Recuerda enviar la foto del comprobante. NO resetea. |
| `pago_verificando` | Informa que el admin está revisando el pago. NO resetea. |
| `pedido_completo` | Informa que el pedido está en preparación. NO resetea. |
| `esperando_ubicacion` | Recuerda compartir la ubicación GPS. NO resetea. |
| Cualquier otro estado | `nueva_sesion()` normalmente. |

```python
# En handle_texto(), bloque FRASES_SALUDO:
_AVISOS_CRITICOS = {
    "esperando_comprobante": "Estoy esperando la foto de tu comprobante...",
    "pago_verificando":      "Tu pago está siendo verificado...",
    "pedido_completo":       "Tu pedido está siendo preparado...",
    "esperando_ubicacion":   "Necesito tu ubicación GPS...",
}
if estado_actual in _AVISOS_CRITICOS:
    # devolver aviso y return — NO llamar nueva_sesion()
    ...
```

Ampliar `_AVISOS_CRITICOS` si se añaden nuevos estados donde un reset sería destructivo.

### Relay de voz del admin → handle_admin_mensaje()

`handle_voz()` usa `_voz_transcripcion`; `handle_admin_mensaje()` lee `_voz_para_admin`.
Sin el relay, la transcripción se pierde y el admin no puede usar voz en ningún estado del panel.

**Flujo completo (voz del admin):**
1. `handle_voz()` transcribe → muestra `🎙️ "_texto_"` → inyecta `_voz_transcripcion` → llama `handle_texto()`
2. `handle_texto()` extrae `_voz_transcripcion` en `_voz_transcripcion` (variable local)
3. Si `admin_estado` activo → copia a `_voz_para_admin` en `context.user_data`
4. `handle_admin_mensaje()` lee `_voz_para_admin` y procesa como si fuera texto escrito

Aplica a TODOS los estados admin: Copiloto IA, ingresar precio, nombre de producto, etc.

```python
# En handle_texto(), inmediatamente antes de log_mensaje():
_voz_transcripcion = context.user_data.pop('_voz_transcripcion', None)
texto = _voz_transcripcion or (update.message.text or "")

if _voz_transcripcion and context.user_data.get("admin_estado"):
    context.user_data['_voz_para_admin'] = _voz_transcripcion
```

---

## handler_media.py — handle_foto()

4 casos manejados (en orden):

```
Caso 2: esperando_banco_transferencia → guarda comprobante_anticipado en pedidos_tmp
Caso 3: pago_verificando              → reemplaza comprobante, re-notifica admin
Caso 4: cualquier otro estado         → ignora con mensaje genérico
Caso 1: esperando_comprobante         → flujo normal → _procesar_comprobante_con_file_id()
```

`_procesar_comprobante_con_file_id()` es helper reutilizable (también llamado
desde handler_texto.py para el comprobante anticipado).

`notificar_foto_admin()` (multi-admin): admin principal recibe foto + botones;
admins secundarios reciben copia sin botones.

---

## main_bot.py — función main()

Handlers registrados (en orden):

```python
CommandHandler("start",    cmd_start)
CommandHandler("hola",     cmd_start)   # alias amigable — misma acción que /start
CommandHandler("admin",    handle_admin_command)
CommandHandler("cancelar", handle_cancelar_command)
CommandHandler("reportes", handle_reportes_command)
CommandHandler("estado",   cmd_estado)

# Live location del delivery (mensajes editados automáticamente por Telegram)
MessageHandler(filters.UpdateType.EDITED_MESSAGE & filters.LOCATION,
               handle_ubicacion_editada)

MessageHandler(filters.TEXT & ~filters.COMMAND, handle_texto)
MessageHandler(filters.PHOTO,    handle_foto)
MessageHandler(filters.VOICE,    handle_voz)       # ← Groq Whisper
MessageHandler(filters.LOCATION, handle_ubicacion)
CallbackQueryHandler(handle_botones)
```

Schedulers al final (antes de run_polling):

```python
iniciar_scheduler_marketing(app)   # promo viernes 16:00, recovery carrito 15min
iniciar_scheduler_copiloto(app)    # alertas cada 30min en horario 14-00h
```

---

## flow_manager.py — nueva_sesion()

Al iniciar nueva sesión llama a dos helpers lazy (evitan importación circular):

```python
_limpiar_cache_ia()             # limpia caché de compresión de historial (module_ai_waiter)
_limpiar_estado_marketing(telegram_id)   # resetea promo y upsell (module_marketing)
```

Sin `_limpiar_estado_marketing`, la promo no se muestra en la 2da sesión del mismo cliente.

### _ESTADOS_PERSISTIBLES

Incluye estados de delivery y facturación domicilio:

```python
"esperando_precio_delivery",
"domicilio_fact_nombre", "domicilio_fact_cedula",
"domicilio_fact_dir_fact", "domicilio_fact_telefono",
"domicilio_fact_correo", "domicilio_confirmar_fact",
"domicilio_dir_entrega",
```

---

## module_notifications.py — sistema multi-admin

- `notificar_admin(msg, reply_markup)`: admin principal recibe con botones; secundarios sin botones.
- `notificar_foto_admin(photo, caption, reply_markup)`: ídem para fotos de comprobantes.
- Admins secundarios = rol `admin_negocio` en BD con `telegram_id != ADMIN_CHAT_ID`.
- Solo admin principal puede presionar botones de acción (evita confirmaciones dobles).

---

## module_copilot.py — integración completa

| Punto               | Archivo              | Línea/sección                              |
|---------------------|----------------------|--------------------------------------------|
| Imports             | module_admin.py      | después de imports de marketing            |
| _limpiar_tmp        | module_admin.py      | "_cop_pending" en la lista                 |
| Botón menú          | module_admin.py      | _kbd_main fila 5                           |
| Routing cop_        | handler_botones.py   | antes del parser genérico                  |
| Routing cop_        | module_admin.py      | handle_admin_callback antes de data split  |
| Nav copiloto        | module_admin.py      | handle_admin_callback nav "copiloto"       |
| Nav main limpia     | module_admin.py      | pop("admin_estado") + pop("_cop_pending")  |
| Estado texto        | module_admin.py      | handle_admin_mensaje "copiloto_activo"     |
| Scheduler alertas   | main_bot.py          | iniciar_scheduler_copiloto(app)            |

---

## module_marketing.py — integración completa

| Punto               | Archivo              | Línea/sección                              |
|---------------------|----------------------|--------------------------------------------|
| Imports             | module_admin.py      | _pant_marketing_admin_fn, etc.             |
| Routing mkt_        | handler_botones.py   | antes del parser genérico                  |
| Routing mkt_        | module_admin.py      | handle_admin_callback antes de data split  |
| Nav marketing       | module_admin.py      | handle_admin_callback nav "marketing"      |
| Estado texto mkt_   | module_admin.py      | handle_admin_mensaje startswith("mkt_")    |
| Botón menú          | module_admin.py      | _kbd_main fila 4                           |
| Scheduler viernes   | main_bot.py          | iniciar_scheduler_marketing(app)           |
| nueva_sesion        | flow_manager.py      | _limpiar_estado_marketing(telegram_id)     |
| Upsell directo      | handler_texto.py     | get_sugerencia_directa() post-sync carrito |
| Promo del día       | handler_texto.py     | get_mensaje_promo_dia() / marcar_promo_mostrada() |
| Recovery carrito    | handler_texto.py     | iniciar/cancelar_recuperacion_carrito()    |
| Puntos al despachar | handler_botones.py   | registrar_pedido_completado() en "despachado" |

---

## Verificación de zona y horario de delivery (2026-06-24)

### Flujo

Justo después de que el cliente presiona **"🛵 A domicilio"**, antes de mostrar
las opciones de pago, el bot pregunta la parroquia con 4 botones. Según la zona
y la hora actual, decide si hay servicio disponible.

```
tipo_servicio|domicilio
    → _procesar_tipo_servicio()  [flow_manager.py]
        → estado: esperando_zona_delivery
        → teclado_zonas_delivery()

zona_delivery|<zona>
    → _handle_zona_delivery()    [handler_botones.py]
        → dentro de horario  → esperando_banco_transferencia
        → fuera de horario   → mensaje + botones bar/llevar
                               → esperando_tipo_servicio
```

### Horarios por zona

| Zona | Horario de delivery |
|---|---|
| `tosagua` | 14:00 – 22:00 |
| `la_estancilla` | 14:00 – 19:00 |
| `bachillero` | 14:00 – 19:00 |
| `otros` | 14:00 – 19:00 |

### Puntos de integración

| Elemento | Archivo | Detalle |
|---|---|---|
| `teclado_zonas_delivery()` | flow_manager.py | Exportado e importado en handler_botones.py |
| `_procesar_tipo_servicio()` | flow_manager.py | Rama `domicilio` → muestra zona en lugar de ir al pago |
| `"esperando_zona_delivery"` | flow_manager.py | En `_ESTADOS_PERSISTIBLES` |
| `"esperando_zona_delivery"` | handler_texto.py | En `_ESTADOS_SIN_CARRITO` y `_ESTADOS_SIN_SYNC` |
| `zona_delivery|*` | handler_botones.py | Interceptado antes del parseo estándar (antes de `fact_ok`) |
| `_handle_zona_delivery()` | handler_botones.py | Definida antes de `handle_botones()` |
| `zona_delivery` | pedidos_tmp | Zona elegida guardada para reportes futuros |

### Regla de mantenimiento

Si se agregan nuevas parroquias o se cambian horarios, editar **únicamente**
`_handle_zona_delivery()` en `handler_botones.py` (constantes `fin` y
`horario_txt` según la zona) y actualizar los labels en `teclado_zonas_delivery()`
en `flow_manager.py`. No hay lógica de zonas en ningún otro lugar.

---

## Registro de delivery — regla de arquitectura (2026-06-23)

### Un solo camino de registro

El único camino para registrar un delivery es:
**Usuarios → Ingresar usuario → Rol: Delivery**

Al elegir ese rol el flujo agrega automáticamente dos pasos extra
(`usr_del_vehiculo` → `usr_del_placa`) antes de guardar. El panel
Delivery es solo de consulta y gestión de disponibilidad — NO registra.

El botón `deliv_nuevo` en `handle_admin_callback` ya no inicia flujo
propio; redirige a Usuarios con un mensaje informativo.

### Consistencia usuarios ↔ repartidores

El sistema usa DOS tablas para el delivery:
- `usuarios` (rol='delivery') → permisos, auditoría, mensajes de texto
- `repartidores` → asignación automática de entregas

**Regla:** todo delivery debe existir en AMBAS tablas.
La función `_sincronizar_roles_delivery()` en `module_database.py`
garantiza esto en cada arranque del bot. Si se agregan nuevas rutas de
registro en el futuro, deben llamar a `registrar_repartidor()` además
de insertar en `usuarios`.

### Puntos donde se mantiene la consistencia

| Punto | Archivo | Qué hace |
|---|---|---|
| `_crear_usuario()` | module_admin.py | si rol=delivery → llama `registrar_repartidor()` |
| `_aplicar_rol()` | module_admin.py | si nuevo_rol=delivery → llama `registrar_repartidor()` |
| Estado `usr_del_placa` | module_admin.py | crea usuario Y repartidor al confirmar placa |
| `_sincronizar_roles_delivery()` | module_database.py | sincronización bidireccional al arrancar |
| `init_database()` | module_database.py | llama `_sincronizar_roles_delivery()` al final |

### Nuevos estados en handle_admin_mensaje

```
usr_del_vehiculo  → pide tipo de vehículo (Moto, Auto…)
usr_del_placa     → pide placa, luego crea en usuarios + repartidores
```

### Claves temporales en _limpiar_tmp

Las siguientes claves deben estar en `_limpiar_tmp()`:
```python
"_nu_vehiculo", "_nu_target_id", "_nu_rol"
```

---

## Checklist antes de entregar cualquier cambio

Cuando se modifique alguno de estos archivos, verificar:

- [ ] **handler_botones.py**: ¿están los 4 prefijos (adm_, mkt_, cop_, rpt_) Y el intercept zona_delivery|?
- [ ] **handler_botones.py**: ¿`teclado_zonas_delivery` está en los imports de flow_manager?
- [ ] **handler_botones.py**: ¿`_handle_zona_delivery()` está definida antes de `handle_botones()`?
- [ ] **flow_manager.py**: ¿`_ESTADOS_PERSISTIBLES` incluye `"esperando_zona_delivery"`?
- [ ] **flow_manager.py**: ¿`_procesar_tipo_servicio()` rama domicilio muestra `teclado_zonas_delivery()` en lugar de ir al pago?
- [ ] **handler_texto.py**: ¿`_ESTADOS_SIN_CARRITO` y `_ESTADOS_SIN_SYNC` incluyen `"esperando_zona_delivery"`?
- [ ] **module_admin.py**: ¿están los imports de marketing Y copiloto?
- [ ] **module_admin.py**: ¿_limpiar_tmp incluye _cop_pending, _nu_vehiculo, _nu_target_id, _nu_rol?
- [ ] **module_admin.py**: ¿_kbd_main tiene Marketing, Copiloto y Sistema?
- [ ] **module_admin.py**: ¿handle_admin_callback tiene routing mkt_ Y cop_?
- [ ] **module_admin.py**: ¿nav "main" limpia admin_estado Y _cop_pending?
- [ ] **module_admin.py**: ¿handle_admin_mensaje tiene mkt_ Y copiloto_activo Y usr_del_vehiculo Y usr_del_placa?
- [ ] **module_admin.py**: ¿usr_crear intercepta ROL_DELIVERY para pedir vehículo/placa antes de crear?
- [ ] **module_admin.py**: ¿_crear_usuario() llama registrar_repartidor() cuando rol=delivery?
- [ ] **module_admin.py**: ¿_aplicar_rol() llama registrar_repartidor() cuando nuevo_rol=delivery?
- [ ] **module_database.py**: ¿init_database() llama _sincronizar_roles_delivery() al final?
- [ ] **handler_texto.py**: ¿si voz de admin con `admin_estado` activo, se copia `_voz_transcripcion` → `_voz_para_admin`?
- [ ] **handler_texto.py**: ¿bloque FRASES_SALUDO tiene guardia `_AVISOS_CRITICOS` para no resetear en pago/pedido activo?
- [ ] **handler_texto.py**: ¿handle_precio_delivery está ANTES de nueva_sesion?
- [ ] **handler_texto.py**: ¿esperando_datos_domicilio envía mensaje al cliente antes de asignar_delivery?
- [ ] **main_bot.py**: ¿están los dos schedulers (marketing Y copiloto)?
- [ ] **flow_manager.py**: ¿nueva_sesion llama _limpiar_estado_marketing?
