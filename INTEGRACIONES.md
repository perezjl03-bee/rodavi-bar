# INTEGRACIONES.md — Mapa de integraciones entre módulos
# RODAVI BAR Bot — Última actualización: 2026-07-11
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
    pant_marketing_admin        as _pant_marketing_admin_fn,
    handle_marketing_callback   as _handle_marketing_callback_fn,
    handle_marketing_texto      as _handle_marketing_texto_fn,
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

**Caso "deliv_list" en el router nav (obligatorio desde 2026-07-09 — ver
sección "Fix: botón Volver roto en Delivery" más abajo):**

```python
elif d == "deliv_list": await _list_repartidores(query, tid)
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

### Reconstrucción del RESUMEN desde el carrito real ante fallo de parseo
### (obligatorio desde 2026-07-09 — ver sección propia más abajo)

En el bloque de RESUMEN FINAL y en el SAFETY NET, `parsear_resumen_y_construir_carrito()`
SIEMPRE debe capturarse su valor de retorno (`parseo_ok`). Si es `False` y el carrito
no está vacío, `respuesta` se reemplaza por `get_resumen_carrito(...)` antes de
`_forzar_formato_promo_en_resumen()`. Ver detalle completo en la sección
"Fix: RESUMEN de la IA incompleto y línea de Total rota" al final de este documento.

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

## module_delivery.py — envíos a repartidores SIEMPRE vía helper seguro
### (obligatorio desde 2026-07-09 — ver sección propia más abajo)

NINGÚN envío a un `delivery_id` (`context.bot.send_message(chat_id=int(delivery_id), ...)`)
debe hacerse directo. Todos deben pasar por `_notificar_repartidor_seguro(context,
delivery_id, texto, reply_markup=None)`, que devuelve `True`/`False` y nunca propaga
la excepción. Ver detalle completo en la sección "Fix: bot colgado tras asignar
delivery a repartidor inalcanzable" más abajo.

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
iniciar_scheduler_marketing(app)   # promo viernes 16:00, recovery carrito 15min,
                                    # broadcast semanal aleatorio de promo del día,
                                    # sorteo automático de fin de mes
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
|---------------------|-----------------------|--------------------------------------------|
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
|---------------------|-----------------------|--------------------------------------------|
| Imports             | module_admin.py      | _pant_marketing_admin_fn, etc.             |
| Routing mkt_        | handler_botones.py   | antes del parser genérico                  |
| Routing mkt_        | module_admin.py      | handle_admin_callback antes de data split  |
| Nav marketing       | module_admin.py      | handle_admin_callback nav "marketing"      |
| Estado texto mkt_   | module_admin.py      | handle_admin_mensaje startswith("mkt_")    |
| Botón menú          | module_admin.py      | _kbd_main fila 4                           |
| Scheduler viernes/semanal/sorteo | main_bot.py | iniciar_scheduler_marketing(app)     |
| nueva_sesion        | flow_manager.py      | _limpiar_estado_marketing(telegram_id)     |
| Upsell directo      | handler_texto.py     | get_sugerencia_directa() post-sync carrito |
| Promo del día       | handler_texto.py     | get_mensaje_promo_dia() / marcar_promo_mostrada() |
| Recovery carrito    | handler_texto.py     | iniciar/cancelar_recuperacion_carrito()    |
| Puntos + tickets sorteo al despachar | handler_botones.py | registrar_pedido_completado() en "despachado" |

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

**IMPORTANTE (2026-07-09):** un repartidor registrado en `repartidores`
con un `telegram_id` que nunca inició el bot con `/start` (dato de prueba,
número inventado, o delivery que bloqueó el bot) es una situación válida
que el sistema debe tolerar sin colgarse — ver sección "Fix: bot colgado
tras asignar delivery a repartidor inalcanzable" más abajo. No depender de
que todo repartidor en BD sea necesariamente alcanzable por Telegram.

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

---

## Carrusel de imágenes por categoría — handler_texto.py (v3.0)

### Arquitectura

El carrusel reemplaza la función `detectar_imagen_categoria` (que era de flow_manager.py).
Todo es **autocontenido en handler_texto.py** — no requiere cambios en otros módulos.

```
Cliente: "micheladas"
    → IA genera menú de micheladas (respuesta con ≥2 precios)
    → _detectar_categoria_carrusel(texto, respuesta_ia) → "michelada"
    → _enviar_carrusel(update, context, "michelada") → media_group deslizable
```

### Estructura interna

```python
# handler_texto.py — constantes globales
_CARRUSEL_CONFIG  → dict { categoria: [(imagen.jpg, caption), ...] }
_PALABRAS_CARRUSEL → list[ (keywords, categoria) ]

# handler_texto.py — funciones
_detectar_categoria_carrusel(texto, respuesta_ia) → str | None
    # Retorna categoría si respuesta tiene ≥2 precios Y texto menciona esa categoría
_enviar_carrusel(update, context, categoria) → None
    # 1 imagen → reply_photo | 2-10 imágenes → send_media_group
```

### Categorías con carrusel configurado

| Clave | Fotos | Notas |
|---|---|---|
| `coctel` | 7 | Una por coctel, con ingredientes en caption |
| `michelada` | 6 | Una por tipo, precios actualizados $4.00/$5.00 |
| `granizado` | 10 | Una por sabor, precio pequeño $1.75 |
| `jugo` | 1 | Imagen representativa con todos los sabores |
| `batido` | 1 | Solo con leche; sabores incluyen Guineo y Melón |
| `empanada` | 1 | Precios actualizados; sin emp_pollo |
| `tostada` | 1 | Mixta $1.00 |
| `bebida_caliente` | 3 | Una por tipo |

### Imágenes de cócteles requeridas (en `media/menu_images/`)

```
coctel_margarita.jpg   coctel_mojito.jpg      coctel_daiquiri.jpg
coctel_laguna_azul.jpg coctel_pina_colada.jpg coctel_orgasmo.jpg
coctel_saltamontes.jpg
```

### CRÍTICO — qué NO importar

```python
# handler_texto.py — CORRECTO
from flow_manager import detectar_imagen, _send_safe, ...
# NO importar detectar_imagen_categoria — ya no existe este uso
```

### Trigger de envío (en handle_texto)

```python
ruta_imagen = detectar_imagen(texto)       # pregunta por producto específico
if ruta_imagen:
    await update.message.reply_photo(photo=open(ruta_imagen,'rb'))
elif estado_actual not in _ESTADOS_SIN_SYNC and estado_actual != "despedida":
    categoria = _detectar_categoria_carrusel(texto, respuesta)
    if categoria:
        await _enviar_carrusel(update, context, categoria)
```

---

## Menú genérico como resumen de grupos + fix "cocteles" en GRUPOS_MENU_ORDEN (2026-07-05)

### Bug corregido

Al pedir "menú" a secas, el bot mostraba el listado exhaustivo de productos y
sabores (formato viejo) en vez de un resumen corto. Causa raíz: el texto que
`_construir_menu_inteligente()` inyectaba para "menú"/"carta" era el menú
COMPACTO (con todos los sabores por categoría), y el modelo terminaba
reformateándolo como si fuera el detalle completo.

Además, `"cocteles"` faltaba en `GRUPOS_MENU_ORDEN` (module_database.py).
Esto no solo afectaba el menú — también hacía invisibles los cócteles en:
- `module_admin.py` → Productos → Ver y Actualizar (`_pant_prod_ver` itera GRUPOS_MENU_ORDEN)
- `module_admin.py` → Productos → Activar/Inactivar (`_pant_prod_inact` ídem)
- `module_admin.py` → Ingresar producto → selector de sección (mismo patrón)

### Solución

| Punto | Archivo | Detalle |
|---|---|---|
| `GRUPOS_MENU_ORDEN` | module_database.py | Agregado `("cocteles", "CÓCTELES")` — primera posición |
| `_EMOJI_GRUPO` | module_menu.py | Mapa emoji por grupo, usado solo por el resumen |
| `get_menu_grupos_para_ia()` | module_menu.py | Nueva función: 1 línea por grupo — emoji + nombre + rango de precio. Lee 100% BD (solo activos) |
| `_FRASES_MENU_GENERICO` | module_ai_waiter.py | `_FRASES_MENU_COMPLETO` + ["menu","menú","carta"] |
| `_EXCEPCIONES_MENU_GENERICO` | module_ai_waiter.py | ["comida","bebida","caliente","fria"...] — evita romper los combos especiales |
| `_detectar_seccion_relevante()` | module_ai_waiter.py | Orden: 1) categoría específica (`_KEYWORDS_SECCION`) 2) menú genérico → `"grupos"` 3) fallback historial |
| `_construir_menu_inteligente()` | module_ai_waiter.py | `seccion == "grupos"` → `get_menu_grupos_para_ia()` (reemplaza el antiguo caso `"completo"` que usaba `_get_menu_cacheado()`) |
| PASO 1 — MENÚ | ai_prompt.py | Instruye a la IA a reproducir el resumen de grupos TAL CUAL sin expandirlo a lista de productos/sabores |

### Regla de mantenimiento

Si se agrega un grupo nuevo al menú (como Cócteles), verificar SIEMPRE:
1. `GRUPOS_MENU_ORDEN` en module_database.py (si falta, el grupo queda invisible en 3 pantallas del admin y desordenado en el menú).
2. `_EMOJI_GRUPO` en module_menu.py (opcional — sin entrada usa emoji genérico `🔸`).
3. `_KEYWORDS_SECCION` en module_ai_waiter.py (para que "menú <categoría>" muestre el detalle).
4. `_CARRUSEL_CONFIG` y `_PALABRAS_CARRUSEL` en handler_texto.py (para el carrusel de fotos).
5. `GRUPO_A_CATEGORIA` en module_admin.py (para que el admin pueda crear productos nuevos en esa sección).

### Comportamiento esperado por tipo de mensaje

| Mensaje del cliente | Qué se muestra |
|---|---|
| "menú", "carta", "menú completo", "qué tienen" | Resumen de grupos (solo emoji + nombre, sin precios, ~9 líneas) |
| "menú granizados", "menú cócteles", "micheladas" | Detalle completo de esa sección (tamaños, precios, sabores, agotados) + carrusel de fotos |
| "menú comida" | Solo EMPANADAS + TOSTADAS (vía menú compacto completo, sin cambios) |
| "menú bebidas" / "menú caliente" | Solo bebidas frías / solo bebidas calientes (sin cambios) |

---

## Fix: carrusel se repetía durante el pedido (2026-07-05)

### Bug corregido

`_detectar_categoria_carrusel()` en handler_texto.py se disparaba con
CUALQUIER mensaje que mencionara una categoría, sin importar si el cliente
ya estaba ordenando. Caso real: cliente escribe "Dame 2 granizados de
mango" → la IA responde preguntando el tamaño con 3 precios → como el
texto del cliente contiene "granizados" y la respuesta tiene ≥2 precios,
el carrusel se reenviaba de nuevo en medio del pedido.

### Solución

`_detectar_categoria_carrusel()` ahora descarta el disparo si el texto del
cliente contiene algún dígito (`re.search(r'\d', texto_norm)`), ya que un
pedido real casi siempre especifica cantidad ("2 granizados", "3
empanadas"), mientras que pedir ver el menú de una categoría normalmente
no lleva números ("menú granizados", "quiero ver los granizados").

Si en el futuro se reporta un caso de pedido SIN número que igual dispare
el carrusel (ej: "dame una michelada rusa" con respuesta que traiga ≥2
precios), evaluar agregar una lista de verbos de pedido — pero con
cuidado: verbos como "quiero" también se usan para pedir ver el menú
("quiero ver el menú"), así que no basta con excluir por verbo solo.

---

## Nota operativa: sabores se gestionan por categoría, no de forma global (2026-07-05)

No es un bug, pero genera confusión recurrente: un sabor con el mismo
nombre (ej. "Mango") existe como registros INDEPENDIENTES en
`sabores_config` para `granizado`, `jugo` y `batido`. Desactivar "Mango"
en Jugos o Batidos NO lo desactiva en Granizados — hay que hacerlo en las
3 categorías por separado desde `/admin → Productos → Gestionar Sabores`.

Esto ya estaba documentado en la memoria del proyecto ("Flavor/availability
management is per-category") pero se repite como reporte de bug porque no
es intuitivo para el admin. Si se vuelve a reportar, la respuesta es
recordar este comportamiento, NO buscar un bug en el código.

---

## Ronda 2 (2026-07-05): resumen sin precios, carrusel tolerante a extensión, upsell de cócteles y corrección de datos

### 1. Resumen de grupos — sin precios

`get_menu_grupos_para_ia()` (module_menu.py) ya no muestra rango de precios,
solo emoji + nombre del grupo. `ai_prompt.py` PASO 1 actualizado para
reflejarlo. Los precios siguen apareciendo cuando el cliente pide el
detalle de una categoría específica (ej: "menú granizados").

### 2. Carrusel no encontraba las fotos de cócteles

**Causa:** los archivos subidos por José eran `.jpeg`, pero `_CARRUSEL_CONFIG`
en handler_texto.py y `IMAGENES` en flow_manager.py están configurados con
`.jpg`. `os.path.exists()` fallaba silenciosamente (solo quedaba un log
de advertencia) y no se enviaba ninguna imagen.

**Solución — corrección general:** nueva función `resolver_ruta_imagen()`
en flow_manager.py, que prueba variantes de extensión (`.jpg`, `.jpeg`,
`.png`, mayúsculas) antes de dar el archivo por no encontrado. Se usa en:
- `detectar_imagen()` (flow_manager.py) — foto de producto específico
- `_enviar_carrusel()` (handler_texto.py) — carrusel por categoría

**Importante para José:** esto es un parche de tolerancia, no una solución
definitiva. Lo ideal sigue siendo subir los archivos con la extensión
exacta que aparece en `_CARRUSEL_CONFIG`/`IMAGENES`, pero ahora el bot no
se rompe si no coincide exactamente.

### 3. Faltaba upsell de cócteles

`_REGLAS_UPSELL` en module_marketing.py no tenía ninguna regla con
`trigger_cat: {"coctel"}` — por eso nunca se sugería nada al pedir
cócteles. Se agregó la regla `coctel_sin_comida` (sugiere empanada o
tostada), prioridad 5 (la más baja, no compite con las reglas existentes).

### 4. Corrección de precios y sabores (confirmado por José)

| Producto/Sabor | Valor incorrecto (sesión anterior) | Valor correcto |
|---|---|---|
| Empanada Hawaiana | $0.75 | **$1.00** |
| Tostada Mixta | $1.00 | **$1.25** |
| Empanada de Carne | activa | **ELIMINADA** (`activo=0`) |
| Sabores de Jugos | incluían Guineo, Melón | **Naranjilla** (Guineo/Melón solo en Batidos) |
| Tiempo cócteles | 4 min + 3 min c/u | **5 min + 4 min c/u** |

Migraciones nuevas en module_database.py (todas idempotentes, corren en
cada arranque, `_migrar_columnas()`):
- `_migrar_desactivar_emp_carne()` — desactiva `emp_carne`
- `_migrar_sabores_jugo_naranjilla()` — desactiva Guineo/Melón SOLO en
  categoría `jugo` (Batidos no se toca) y activa/inserta Naranjilla en `jugo`
- `_migrar_precios_actualizados()` — valores de `emp_hawaiana` y
  `tos_mixta` corregidos a $1.00 y $1.25

Archivos con precios/sabores hardcodeados que también se corrigieron para
mantener consistencia: `module_cart.py` (CATALOGO — precio y quitar
"empanada de carne"), `handler_texto.py` (captions del carrusel de
empanadas/tostadas/jugos), `module_orders.py` (`calcular_tiempo_estimado`
cóctel: ahora 5+4 min), `module_copilot.py` (lista de sabores de
referencia del prompt).

### 5. Fix latente: orden de inicialización de sabores en BD nueva

`_inicializar_sabores()` corría DESPUÉS de `_migrar_columnas()` (que ya
inserta filas en `sabores_config` vía `_migrar_nuevos_sabores` y la nueva
`_migrar_sabores_jugo_naranjilla`). En una instalación completamente
nueva (sin BD previa), el check `COUNT(*) > 0` de `_inicializar_sabores()`
ya sería verdadero y se saltaría — dejando la BD sin los 10 sabores base
de granizado. No afecta la BD actual de RODAVI BAR (ya tiene datos), pero
sí sería crítico para un futuro cliente SaaS (Fase 2). Se invirtió el
orden en `init_database()`: ahora `_inicializar_sabores()` corre primero.

### Checklist agregado

- [ ] **module_menu.py**: ¿`get_menu_grupos_para_ia()` NO incluye precios, solo emoji + nombre?
- [ ] **flow_manager.py / handler_texto.py**: ¿las búsquedas de imagen usan `resolver_ruta_imagen()` (tolerante a extensión) en vez de concatenar `MEDIA_PATH + nombre` directo?
- [ ] **module_marketing.py**: ¿`_REGLAS_UPSELL` tiene una regla para cada categoría vendible, incluyendo `coctel`?
- [ ] **module_database.py**: ¿`_inicializar_sabores()` corre ANTES de `_migrar_columnas()` en `init_database()`?
- [ ] **Precios**: ¿Empanada Hawaiana $1.00, Tostada Mixta $1.25, Empanada de Carne inactiva, Jugos con Naranjilla (no Guineo/Melón)? Verificar en module_database.py (`_PRODUCTOS_DEFAULT` + migraciones) Y module_cart.py (CATALOGO) Y handler_texto.py (captions carrusel).


Cuando se agregan nuevos productos de tipo coctel, verificar TODOS estos puntos:

| Archivo | Dónde | Qué hacer |
|---|---|---|
| `module_database.py` | `_PRODUCTOS_DEFAULT` | Agregar tuple con categoria="coctel", grupo="cocteles" |
| `module_database.py` | `_backfill_grupos` | Agregar codigo → "cocteles" en el mapa |
| `module_database.py` | `_migrar_nuevos_productos` | Agregar INSERT OR IGNORE |
| `module_cart.py` | `CATALOGO` | Agregar dict con sabor=False |
| `module_orders.py` | `calcular_tiempo_estimado` | 5 min primero + 4 min c/u adicional (corregido 2026-07-05) |
| `module_ai_waiter.py` | `_KEYWORDS_SECCION` | Ya incluye "cocteles" keywords |
| `module_admin.py` | `GRUPO_A_CATEGORIA` | Ya tiene `"cocteles": "coctel"` |
| `handler_texto.py` | `_CARRUSEL_CONFIG["coctel"]` | Agregar imagen + caption |
| `ai_prompt.py` | `INGREDIENTES_MICHELADAS` | Agregar ingredientes |

### Nota sobre Laguna Azul vs Luna Azul

`Laguna Azul` es un **coctel** (vodka + naranja azul). `Luna Azul` es una **michelada** (cerveza + curaçao). El prompt de IA incluye esta distinción explícitamente para evitar confusión.

---

## Fix: carrusel de empanadas usaba 1 sola imagen genérica (2026-07-06)

### Bug corregido

Al pedir "menú empanadas" el texto se mostraba correctamente pero el carrusel
de fotos nunca aparecía. Causa raíz: `_CARRUSEL_CONFIG["empanada"]` en
handler_texto.py tenía una sola entrada apuntando a `empanada.jpg` (imagen
genérica de las 4 empanadas juntas), pero José había subido 4 fotos
individuales por producto que nunca se referenciaron en el código.

### Solución

`_CARRUSEL_CONFIG["empanada"]` ahora tiene 4 entradas, una por producto:

| Archivo | Producto |
|---|---|
| `empanada_hawaiana.jpg` | Empanada Hawaiana $1.00 |
| `empanada_queso.jpg` | Empanada de Queso $0.75 |
| `empanada_verde_guariche.jpg` | Empanada de Verde de Guariche $0.75 |
| `empanada_verde_pollo.jpg` | Empanada de Verde de Pollo $0.75 |

También se actualizó el mapa `IMAGENES` en flow_manager.py (usado por
`detectar_imagen()` cuando el cliente pregunta por UN producto específico,
ej: "qué tiene la empanada de queso") con las mismas 4 variantes específicas,
más una clave genérica `"empanada"` como fallback que ahora apunta a
`empanada_hawaiana.jpg` en vez del archivo `empanada.jpg` que ya no se usa.

### Regla de mantenimiento

Si un grupo de productos tiene fotos individuales por variante (como ya
ocurre con micheladas/granizados/cócteles), verificar que:
1. `_CARRUSEL_CONFIG[categoria]` en handler_texto.py tenga una entrada por
   variante, no una sola imagen genérica.
2. `IMAGENES` en flow_manager.py tenga las claves específicas de cada
   variante para que `detectar_imagen()` también acierte en preguntas
   puntuales del cliente.

Verificado (2026-07-06): micheladas, granizados y cócteles YA tienen fotos
individuales correctas en ambos archivos — no tienen este problema. Jugos,
batidos y tostadas usan 1 sola foto representativa a propósito (solo existe
1 archivo subido por categoría); si en el futuro se suben fotos por sabor,
aplicar el mismo fix.

---

## Corrección de precio: Empanada de Queso $0.50 → $0.75 (2026-07-06)

### Motivo

José revisó `Costo_de_Produccion.md` y confirmó que $0.50 dejaba muy poco
margen. Subió el precio a $0.75 para financiar mejor la operación (y
confirmó explícitamente mantener Granizado Pequeño en $1.75, no bajarlo).

### Archivos actualizados

| Archivo | Qué cambió |
|---|---|
| `module_database.py` | `_PRODUCTOS_DEFAULT` (catálogo por defecto de BD nueva) actualizado a $0.75 e imagen a `empanada_queso.jpg`. La migración idempotente `_migrar_precios_actualizados()` — que ANTES bajaba el precio a $0.50 — ahora lo sube a $0.75, aplicándose automáticamente en el próximo arranque del bot sin tocar la BD a mano. |
| `module_cart.py` | CATALOGO — precio real usado en el carrito en memoria, actualizado a $0.75. |
| `handler_texto.py` | Caption del carrusel de fotos actualizado a $0.75. |
| `ai_prompt.py` | De paso se corrigió la línea de referencia de empanadas, que aún mencionaba "Pollo $1.00 / Carne $1.00" — dos productos ELIMINADOS y reemplazados por Verde de Guariche/Verde de Pollo. Ahora dice: "Hawaiana $1.00 / Queso $0.75 / Verde de Guariche $0.75 / Verde de Pollo $0.75". |

### Regla de mantenimiento

Recordatorio de la regla ya documentada: un cambio de precio SIEMPRE toca
mínimo estos 4 lugares (migraciones + default BD, CATALOGO en module_cart.py,
captions de carrusel, y cualquier referencia hardcodeada en ai_prompt.py).
Nunca cambiar solo uno.

---

## Batidos — regla arquitectónica (v3.0)

**Batido con Yogurt está ELIMINADO** (`activo=0` en BD). El sistema solo tiene `batido_leche`.

```python
# module_cart.py — CORRECTO (una sola entrada para batidos)
{"nombres": ["batido con leche", "batido leche", "batido"], "precio": 1.50, ...}

# ai_prompt.py — CORRECTO (no pregunta base)
# Cuando cliente pide "un batido" → mostrar sabores → confirmar "Batido con Leche (Sabor)"
# NUNCA preguntar "¿con leche o con yogurt?"
```

Si en el futuro se reintroduce el yogurt: activar `batido_yogurt` en BD Y agregar
de nuevo la entrada al CATALOGO Y actualizar la regla de batidos en ai_prompt.py.

---

## Precios actualizados — referencia v3.0 (2025)

| Producto | Precio anterior | Precio actual |
|---|---|---|
| Micheladas especiales (Rusa, Glacial, Luna Azul, Luna Morada) | $3.50 | $4.00 |
| Michelada Tradicional Grande | $4.50 | $5.00 |
| Granizado Pequeño 10oz | $1.50 | $1.75 (confirmado 2026-07-06 — se mantiene, NO bajar) |
| Empanada Hawaiana | $0.75 | $1.00 (corregido 2026-07-05) |
| Tostada Mixta | $1.00 | $1.25 (corregido 2026-07-05) |
| Empanada de Queso | $0.75 → $0.50 (2026-07-05) | $0.75 (revertido 2026-07-06 — ver sección propia arriba) |

> **Nota:** las filas de Hawaiana y Mixta estaban invertidas en una versión
> anterior de esta tabla (documentación desactualizada, no un bug de código).
> Los valores correctos ya estaban aplicados en `module_database.py` desde
> el 2026-07-05 — esta tabla solo se corrigió para reflejarlo con precisión.

La migración `_migrar_precios_actualizados()` en `module_database.py` aplica estas
actualizaciones en BDs existentes al arrancar el bot (idempotente).

**IMPORTANTE:** Los precios en `module_cart.py` (CATALOGO) DEBEN coincidir con la BD.
El CATALOGO determina el precio que queda en el carrito en memoria.

---

## Sorteo mensual + Broadcast semanal aleatorio de promo + Promos de fecha especial (2026-07-08)

Sesión completa de expansión de `module_marketing.py`. Tres features nuevas,
todas auto-contenidas en ese archivo — no requirieron tocar `main_bot.py`,
`module_admin.py` ni `handler_botones.py` porque ya enrutaban todo `mkt_*`
y ya llamaban `iniciar_scheduler_marketing(app)` y `registrar_pedido_completado()`.

### 1. Sorteo mensual (Sección 4B de module_marketing.py)

**Mecánica acordada con José:**
- Cada pedido COMPLETADO suma tickets al mes en curso, según nivel de
  fidelidad del cliente al momento del pedido:
  `RAFFLE_TICKETS_POR_NIVEL = {"nuevo":1, "regular":2, "frecuente":3, "vip":5}`.
- Más pedidos en el mes = más tickets. Nivel más alto = más tickets por pedido.
- Sorteo PONDERADO (`random.choices` con `weights=tickets`): cada ticket es
  una papeleta, no un sorteo por cliente único.
- Premio: pedido gratis hasta `RAFFLE_VALOR_PREMIO = 5.00` — **fijo todo el
  año**, José decidió NO variarlo por fecha especial (ver punto 3).
- Automático el último día de cada mes a las 21:00 (`_job_sorteo_automatico_fin_mes`),
  o manual desde el panel en cualquier momento.
- Redención manual: se genera un código (`RODAVI-YYYYMM-XXXXX`), el admin lo
  valida cuando el ganador hace su pedido y lo marca "canjeado" desde el panel
  (mismo patrón que confirmar pagos — no hay automatización de aplicar el
  descuento en el carrito).

**Tablas nuevas** (creadas en `init_marketing_db()`):
```
sorteo_entradas   → 1 fila por cliente por mes, UNIQUE(telegram_id, mes)
sorteo_historial  → nunca se borra, registra cada sorteo realizado
```

**Punto de integración crítico:** `agregar_tickets_sorteo(telegram_id, nivel)`
se llama DENTRO de `registrar_pedido_completado()` (module_marketing.py),
después del bloque INSERT/UPDATE de `puntos_fidelidad` y ANTES del envío
del resumen de puntos. No requiere ningún cambio en `handler_botones.py` —
ya llama `registrar_pedido_completado()` en la acción "despachado".

**Panel admin** (`/admin → 📢 Marketing → 🎟️ Sorteo del mes`):
- Ranking top 10 del mes en curso, participantes y tickets totales.
- Botón "🎲 Realizar sorteo ahora" (con confirmación) — solo visible si aún
  no se ha sorteado este mes y hay al menos 1 participante.
- Historial de sorteos con botón "Marcar canjeado" por cada premio pendiente.

### 2. Broadcast semanal aleatorio de la promo del día

**Decisión de frecuencia (recomendación de marketing, no José):** 2 envíos
por semana en DÍAS ALEATORIOS — nunca fijos, para no sentirse mecánico.
Se excluye lunes (bajo tráfico) y domingo (ya cubierto por su propio happy
hour). Segmento: `frecuentes` (5+ pedidos) — mayor conversión, menor riesgo
de fatiga en clientes ocasionales. Hora: 15:30.

```python
BROADCAST_PROMO_ENVIOS_SEMANA = 2
BROADCAST_PROMO_DIAS_VALIDOS  = [1, 2, 3, 4, 5]   # martes(1)…sábado(5)
BROADCAST_PROMO_HORA          = "15:30"
BROADCAST_PROMO_SEGMENTO      = "frecuentes"
```

**Mecanismo:** cada domingo a las 20:00, `_job_planificar_semana_promos`
elige `random.sample(BROADCAST_PROMO_DIAS_VALIDOS, k=2)` y programa un
`run_once` por cada día elegido a las 15:30, que ejecuta
`_job_enviar_promo_broadcast` → reutiliza `get_mensaje_promo_dia()` +
`ejecutar_broadcast()` (ya existentes, sin cambios).

**Si no hay promo activa ese día** (poco probable, hay promo todos los días
de la semana definida, pero por robustez): el job se omite silenciosamente,
solo deja un log — no envía un broadcast vacío.

**Ajustar frecuencia/días/hora/segmento en el futuro:** editar SOLO las 4
constantes `BROADCAST_PROMO_*` al inicio de module_marketing.py. No hay
lógica de frecuencia en ningún otro lugar.

### 3. Promos de fecha especial (San Valentín, Día Madre, Día Padre, Fin de año)

**Precios acordados con José, verificados contra `Costo_de_Produccion.md`:**

| Promo | Ventana | Precio/Descuento | Margen verificado |
|---|---|---|---|
| 💘 Combo Enamorados | 10-14 feb | 2 cócteles (Margarita/Mojito/Daiquiri) + 1 Empanada Guariche por $7.50 | ~66% (peor caso: 2 Mojitos) |
| 👩‍👧 Detalle para Mamá | Vie-Dom del 2do domingo de mayo | Granizado Pequeño o Michelada Sin Alcohol GRATIS en pedidos $6+ | Gift-with-purchase |
| 👨 Combo Papá Campeón | Vie-Dom del 3er domingo de junio | 1 Michelada Tradicional Grande + 1 Empanada Guariche por $5.25 | ~43% |
| 🎉 Brindis RODAVI | 20-31 dic | 20% OFF en Micheladas Especiales + Piña Colada + Laguna Azul | 48-70% según producto |

**Decisión de diseño importante:** el 2x1 original propuesto para fin de año
se descartó — dejaba solo 17.5% de margen en el peor caso. Se reemplazó por
20% OFF, que mantiene margen sano en los 3 productos.

**Extensión del motor de promos (`module_marketing.py`) para soportar esto:**

1. **Nueva clave de condición `"ventana_especial"`** (en vez de `dia_semana`/
   `dias_semana`): activa la promo por RANGO DE FECHA calculado dinámicamente
   cada año, no por día de la semana. Valores válidos:
   `"san_valentin"`, `"dia_madre"`, `"dia_padre"`, `"fin_de_anio"`.
   Cálculo en `_fecha_ventana_especial(clave)`:
   - `san_valentin` / `fin_de_anio` → fechas fijas (10-14 feb / 20-31 dic).
   - `dia_madre` → viernes a domingo de la semana del **2do domingo de mayo**
     (Ecuador). Calculado con `_nth_weekday_date(anio, 5, 6, 2)`.
   - `dia_padre` → viernes a domingo de la semana del **3er domingo de junio**.
     Calculado con `_nth_weekday_date(anio, 6, 6, 3)`.
   - Estas fechas NO se guardan fijas en la BD — se recalculan cada año al
     vuelo, así el bot no necesita mantenimiento anual para que caigan en
     el domingo correcto.

2. **`_get_promo_dia_actual()` ahora hace DOS PASES:** primero evalúa promos
   con `ventana_especial` (prioridad — son eventos puntuales más relevantes
   que el combo semanal normal), luego las promos por día de semana de
   siempre. Si ambas podrían aplicar el mismo día, gana la de fecha especial.

3. **Nuevo tipo de promo `"descuento_porcentaje"`** (usado por Brindis
   RODAVI): aplica un % sobre productos específicos listados por nombre
   (normalizado), sin cantidad mínima — a diferencia de `combo_cantidad`/`nxm`
   que sí la requieren.

4. **`combo_mixto` ahora soporta filtro por PRODUCTO específico** (no solo
   categoría) vía las claves opcionales `productos_principal` /
   `productos_secundaria` (listas de substrings normalizados). Necesario
   porque "Combo Enamorados" NO debe aplicar a cualquier cóctel (excluye
   Orgasmo/Saltamontes/Laguna Azul/Piña Colada, solo Margarita/Mojito/
   Daiquiri) y "Combo Papá Campeón" NO debe aplicar a cualquier michelada
   (solo Tradicional Grande). Sin estas claves, el comportamiento es idéntico
   al anterior (toda la categoría califica) — retrocompatible con Combo
   Rodavi (Vie/Sáb) y Happy Hour domingo, que no las usan.

**Inserción en BD:** `_PROMOS_ESPECIALES_DEFS` + `_migrar_promos_especiales()`,
idempotente por nombre (igual patrón que `_migrar_promos_v3()`), llamada
desde `init_marketing_db()`. El admin puede desactivar cualquiera desde
`/admin → Marketing → 🎉 Promociones` sin que se reactive sola.

**Propagación automática — nada más que tocar:** estas promos activan
`get_mensaje_promo_dia()` / `get_contexto_promo_para_ia()` (la IA las
menciona sola) y el broadcast semanal del punto 2 las recoge automáticamente
si caen en un día programado. Cero cambios en `ai_prompt.py`,
`handler_texto.py` ni `handler_media.py`.

### Checklist agregado — module_marketing.py

- [ ] `RAFFLE_VALOR_PREMIO` sigue en `5.00` (fijo, no variar por fecha especial).
- [ ] `agregar_tickets_sorteo()` se llama DENTRO de `registrar_pedido_completado()`, no en otro lugar.
- [ ] `iniciar_scheduler_marketing()` registra los 4 jobs: promo viernes 16:00, planificación semanal domingo 20:00, sorteo fin de mes 21:00, y los `run_once` dinámicos del broadcast semanal.
- [ ] Si se agrega una nueva promo de fecha especial: usar `"ventana_especial"` con una clave nueva en `_fecha_ventana_especial()`, NO fechas fijas hardcodeadas en la condición (para que no haya que tocar la BD cada año).
- [ ] Si un combo debe restringirse a productos específicos (no toda la categoría): usar `productos_principal`/`productos_secundaria` en `combo_mixto`, con substrings normalizados (sin tildes/ñ — usar `_normalizar_simple()` como referencia, ej. "piña colada" → "pina colada").
- [ ] Verificar que ninguna promo de fecha especial tenga un keyword de producto que haga match accidental con otro producto no deseado (ej: "luna azul" vs "laguna azul" — ya verificado que no colisionan como substrings).

---

## Fix: bot colgado tras asignar delivery a repartidor inalcanzable (2026-07-09)

### Síntoma reportado

En prueba real, después de que el cliente confirmó su dirección de domicilio
el bot respondió "¡Perfecto! Coordinando tu delivery ahora..." y **nunca más
respondió**. El log mostraba:

```
[DELIVERY] Asignando orden RDB-... → delivery 1234567899 (Pedro Páez)
[ERROR] Timeout de red (no critico): Chat not found
```

### Causa raíz

El repartidor "Pedro Páez" estaba registrado en la tabla `repartidores` con
un `telegram_id` (`1234567899`) que no corresponde a ningún chat real de
Telegram (dato de prueba / delivery que nunca inició el bot con `/start`).

`asignar_delivery()` en `module_delivery.py` llamaba a
`context.bot.send_message(chat_id=int(delivery_id), ...)` **sin try/except**.
Cuando Telegram devolvió "Chat not found", la excepción se propagó hacia
arriba y **interrumpió el procesamiento del update del cliente** (el mensaje
de ubicación GPS que acababa de enviar) — el error terminó silenciosamente
en el `error_handler` global de `main_bot.py` (que solo loggea, no reintenta
nada). Ninguna línea posterior de `asignar_delivery()` se ejecutó: ni el job
de recordatorio, ni ningún aviso adicional al cliente o al admin. El cliente
quedó sin respuesta indefinidamente.

`recordatorio_aceptacion_delivery()` (el job que reintenta cada 5 min) y
`notificar_delivery_pedido_listo()` (aviso de "pedido listo para recoger")
tenían el mismo problema latente.

### Corrección aplicada — general, cubre cualquier repartidor inalcanzable

**Nuevo helper en `module_delivery.py`:**

```python
async def _notificar_repartidor_seguro(context, delivery_id, texto, reply_markup=None) -> bool:
    """Nunca propaga la excepción. Devuelve True/False."""
    try:
        await context.bot.send_message(chat_id=int(delivery_id), text=texto, reply_markup=reply_markup)
        return True
    except Exception as e:
        logger.warning(f"[DELIVERY] No se pudo notificar al repartidor {delivery_id}: {e}")
        return False
```

**REGLA OBLIGATORIA:** ningún envío a un `delivery_id` debe hacerse con
`context.bot.send_message()` directo — SIEMPRE vía `_notificar_repartidor_seguro()`.

Cambios por función:

| Función | Comportamiento nuevo |
|---|---|
| `asignar_delivery()` | Ya NO asume que el repartidor de menor carga es alcanzable. RECORRE todos los repartidores disponibles e intenta notificar a cada uno hasta lograr un envío exitoso. Si ninguno responde, cae en `_escalar_sin_delivery_disponible()` (mismo flujo que "sin repartidores disponibles": avisa al admin y al cliente que se está coordinando manualmente — el cliente NUNCA se queda sin respuesta). |
| `recordatorio_aceptacion_delivery()` | Al buscar "siguientes" repartidores, también recorre la lista probando cada uno. Si ninguno responde, reintenta con el mismo repartidor original (vía el helper seguro) en vez de fallar. |
| `notificar_delivery_pedido_listo()` | Si el delivery ya asignado dejó de ser alcanzable (bloqueó el bot, etc.), escala al admin en vez de interrumpir el callback de "despachado" del empleado. |

### Regla de mantenimiento

Cualquier función nueva en `module_delivery.py` que envíe un mensaje a un
repartidor DEBE usar `_notificar_repartidor_seguro()`, nunca
`context.bot.send_message()` directo con un `delivery_id` que provenga de
la tabla `repartidores` (dato potencialmente no verificado — el admin puede
registrar un repartidor con cualquier ID sin que el bot valide que ese chat
existe hasta el primer intento de envío).

---

## Fix: botón "Volver" roto en panel Delivery → detalle de repartidor (2026-07-09)

### Síntoma reportado

Desde `/admin → 🛵 Delivery → [repartidor]`, el botón "<< Volver" no
regresaba a la lista de repartidores — el mensaje simplemente no cambiaba.

### Causa raíz

`_det_repartidor()` en `module_admin.py` genera su botón de retroceso con
`_btn_v("deliv_list|")`, que produce el callback `adm_nav|deliv_list|`
(formato de navegación, prefijo `nav|`). El router `nav` dentro de
`handle_admin_callback()` tenía un `elif` para cada destino de navegación
(`usuarios`, `productos`, `deliv_det`, etc.) pero **le faltaba el caso
`"deliv_list"`** — solo existía como acción directa
(`elif accion == "deliv_list":`, usada por el botón "Ver repartidores" de
`_pant_delivery()`, que genera el callback SIN el prefijo `nav|`). El
callback de "Volver" llegaba, no coincidía con ningún caso del router
`nav`, y no pasaba nada visible (ni error, ni cambio de pantalla).

### Corrección aplicada

Agregado el caso faltante en el router `nav` de `handle_admin_callback()`:

```python
elif d == "deliv_list":  await _list_repartidores(query, tid)
```

### Regla de mantenimiento — verificar SIEMPRE que cada `_btn_v(dest)` tenga su caso en `nav`

`_btn_v(dest)` genera `callback_data=f"{PFX}nav|{dest}"`. Cada vez que se
agregue una pantalla nueva con un botón "<< Volver" apuntando a un destino
nuevo (ej: `_btn_v("mi_pantalla_nueva")`), verificar que el router `nav` en
`handle_admin_callback()` tenga `elif d == "mi_pantalla_nueva": await ...`.
Es un patrón fácil de romper porque el mismo destino (ej. `deliv_list`)
suele existir YA como acción directa (`elif accion == "deliv_list":`) — pero
eso NO cubre el caso de navegación (`elif d == "deliv_list":` dentro del
bloque `if accion == "nav":`), son rutas de código distintas.

Verificado (2026-07-09) el resto de usos de `_btn_v(...)` en el archivo —
todos los demás destinos (`usuarios`, `productos`, `usr_list|0`, `prod_ver`,
`prod_cat|<grupo>`, `sab_cats`, `sugerencias`, `pedidos`, `sistema`,
`delivery`, `deliv_det|<id>`, `main`) SÍ tenían su caso correspondiente en
`nav` — `deliv_list` era el único faltante.

---

## Fix: RESUMEN de la IA incompleto y línea de Total rota (2026-07-09)

### Síntoma reportado

Cliente pidió el combo del jueves + jugo + 2 empanadas (3 ítems distintos,
confirmados uno a uno durante la conversación). Al decir "nada más", el
primer RESUMEN mostrado solo listaba **1 de los 3 ítems** ("Tostada Mixta"),
sin precio individual, aunque el total ($4.00) sí era correcto. El cliente
tuvo que reclamar ("No veo todo lo que pedí") para que el bot regenerara el
resumen. El segundo resumen sí listó los 3 ítems, pero mostró una línea de
total rota:

```
Total: $
Total del Pedido: $4.00
Descuento Promo del día: -$0.25
Total con descuento: $3.75
```

### Causa raíz — dos problemas encadenados, ambos por formato inconsistente del proveedor de IA (Gemini)

**1. RESUMEN incompleto ignorado silenciosamente.** La IA generó un texto
con solo 1 de 3 ítems y sin el sufijo `— $X.XX` requerido por el parser.
`parsear_resumen_y_construir_carrito()` (module_cart.py) no encontró nada
parseable y devolvió `False` — pero `handler_texto.py` **no comprobaba ese
valor de retorno**, así que mostró igual el texto incompleto de la IA al
cliente. El carrito real (ya sincronizado turno a turno vía
`sincronizar_carrito_desde_ia()` durante la conversación) sí tenía los 3
ítems correctos — por eso el TOTAL mostrado era correcto ($4.00, calculado
por `_forzar_formato_promo_en_resumen()` desde `get_total()`) aunque la
LISTA de ítems mostrada (texto crudo de la IA) no lo fuera.

**2. Línea de Total sin emoji/monto no se limpiaba.** En el segundo intento
la IA escribió la línea de total como `Total: $` — sin el emoji 💰 y sin el
monto — en vez de `💰 Total: $4.00 | ⏱ Tiempo: ~10 min` (formato exacto del
template en `ai_prompt.py`). `_forzar_formato_promo_en_resumen()` solo sabía
reemplazar la línea si encontraba el patrón exacto `💰...$...`; al no
encontrarlo, el bloque de descuento se **agregó** al final sin eliminar la
línea rota de la IA, dejando `"Total: $"` huérfano seguido de
`"Total del Pedido: $4.00"` duplicado.

### Corrección aplicada — general, no depende de que la IA acierte el formato exacto

**En `handler_texto.py`:**

1. **Reconstrucción desde el carrito real cuando el parseo de la IA falla.**
   Se captura el valor de retorno de `parsear_resumen_y_construir_carrito()`
   (`parseo_ok`). Si es `False` y el carrito NO está vacío, `respuesta` se
   reemplaza por `get_resumen_carrito(telegram_id, numero_orden) +
   "\n\n¿Todo correcto? Confirma tu pedido con el botón de abajo. 👇"` —
   fuente de verdad garantizada, en vez del texto potencialmente incompleto
   de la IA. Aplicado en el bloque de RESUMEN FINAL normal Y en el SAFETY
   NET (regeneración cuando la IA se despide sin resumen).

2. **Limpieza robusta de la línea de Total — nueva función
   `_insertar_bloque_total(respuesta, bloque)`.** `_forzar_formato_promo_en_resumen()`
   ahora detecta y elimina CUALQUIER variante de línea de total que la IA
   haya escrito, vía un único patrón regex tolerante:
   ```python
   patron_total = re.compile(
       r'\n?(?:💰\s*)?Total(?:\s+del\s+[Pp]edido)?\s*:\s*\$\s*[\d.,]*\s*(\|[^\n]*)?',
       re.IGNORECASE
   )
   ```
   Cubre: `"💰 Total: $4.00 | ⏱ Tiempo: ~10 min"`, `"Total: $4.00"`,
   `"Total del Pedido: $4.00"`, y la variante rota `"Total: $"` (sin monto).
   El total (con o sin descuento) SIEMPRE se recalcula desde
   `get_total(telegram_id)` — nunca se confía en el número que escribió la
   IA — y se reinserta con `_insertar_bloque_total()`, que elige el punto de
   inserción correcto: después del último `"---"` (si hay ≥2 separadores en
   el texto), si no antes de `"¿Todo correcto?"`, si no al final.

### Regla de mantenimiento

Cualquier ajuste futuro al formato del bloque de RESUMEN en `ai_prompt.py`
(el template `💰 Total: $[total] | ⏱ Tiempo: ~[X] min`) sigue siendo la
guía que se le da a la IA, pero **el código nunca debe asumir que la IA lo
siguió al pie de la letra** — Gemini (y cualquier proveedor futuro) puede
variar el formato entre turnos. La estrategia correcta ante cualquier nuevo
síntoma de "el resumen se ve mal" es:
1. Verificar si `parsear_resumen_y_construir_carrito()` está devolviendo
   `False` para ese turno (log: `[RESUMEN] No se encontraron ítems
   parseables`) — si es así, el fallback a `get_resumen_carrito()` ya debería
   cubrirlo; si no lo cubre, ampliar la condición de activación del fallback.
2. Verificar si la línea de Total tiene un formato que `patron_total` no
   reconoce — si aparece una variante nueva no cubierta, ampliar el regex
   en `_forzar_formato_promo_en_resumen()`, nunca parchear el síntoma
   puntual con un reemplazo de texto ad-hoc.

---

## Fix: respuesta de la IA cortada a media palabra sin lanzar error (2026-07-11)

### Síntoma reportado

En prueba real, José pidió cambiar una Michelada Grande por Pequeña para
activar el Combo Rodavi. El bot respondió:

```
¡Claro, José Luis! Entendido.

¡Listo! 1x Michel
```

El mensaje quedó cortado a mitad de la palabra "Michelada" — sin ningún
error visible en consola ni excepción capturada por el `error_handler`
global. El bot no se colgó (siguió respondiendo con normalidad a mensajes
posteriores), pero el cliente vio un mensaje roto y el cambio de ítem
nunca se completó.

### Causa raíz

`_llamar_ai_con_backoff()` en `module_ai_waiter.py` solo verificaba si la
llamada HTTP lanzaba una excepción (`RateLimitError`, `APIConnectionError`,
etc.). Un HTTP 200 exitoso **no garantiza que el contenido esté completo**:
el proveedor (Google Gemini, vía endpoint OpenAI-compatible) puede cortar
la generación antes de terminarla — por límite de longitud, un filtro de
seguridad, u otra causa interna — sin que el cliente HTTP lo reporte como
error. Esa información SÍ está disponible en `choice.finish_reason`
(`'stop'` = generación completa; cualquier otro valor = cortada), pero el
código nunca la leía. Cualquier contenido no vacío se devolvía como válido,
mostrando texto roto al cliente.

### Corrección aplicada — general, no depende de detectar el síntoma por regex

En `_llamar_ai_con_backoff()` (`module_ai_waiter.py`), después de cada
llamada exitosa se lee `finish_reason`:

```python
choice        = response.choices[0]
contenido     = choice.message.content or ""
finish_reason = getattr(choice, "finish_reason", None)

if finish_reason not in (None, "stop"):
    # tratado igual que un error reintentable — mismo backoff exponencial
    ...
if not contenido.strip():
    # contenido vacío pese a finish_reason='stop' — mismo tratamiento
    ...
```

- Si `finish_reason` indica que la generación no terminó normalmente, se
  reintenta con el mismo backoff exponencial que ya existía para errores
  de red (`1s → 2s → 4s → 8s ± jitter`).
- Si se agotan los `_MAX_INTENTOS` (4), se devuelve un mensaje de error
  amigable (`"Disculpa, tuve un problema generando la respuesta completa.
  ¿Me repites tu mensaje? 😊"`) en vez de contenido incompleto.
- Mismo tratamiento si el contenido queda vacío tras `.strip()` aunque
  `finish_reason == 'stop'` (caso raro pero posible).
- Se agotan los reintentos → se loggea en `ERROR` el `finish_reason` real
  y los primeros 80 caracteres del contenido cortado, dando visibilidad
  exacta en consola para diagnósticos futuros.

### Aclaración — no fue un "colgón"

Se confirmó con la transcripción completa que el bot **no quedó congelado**:
respondió con normalidad a los mensajes siguientes ("Hola", "¿Hiciste el
cambio?"). Lo que ocurrió fue el reseteo esperado de sesión al escribir
"Hola" en estado `conversando` (ver sección "Guardia de saludos en estados
críticos" más arriba) — comportamiento documentado, no un bug. Coincidió
con que José usó "Hola" para verificar si el bot respondía, perdiendo el
cambio de ítem pendiente en el proceso.

### Regla de mantenimiento

Cualquier función que llame directamente a `_ai_client.chat.completions.create()`
(actualmente solo `_llamar_ai_con_backoff()` y `_comprimir_historial()`)
debería, en principio, verificar `finish_reason` antes de confiar en el
contenido devuelto. `_comprimir_historial()` no lo valida todavía porque su
fallo silencioso ya está cubierto (si retorna `None`, el caller usa
`historial[-6:]` sin resumen) — pero si en el futuro se reporta un resumen
de historial corrupto o cortado, aplicar el mismo patrón de validación ahí.
