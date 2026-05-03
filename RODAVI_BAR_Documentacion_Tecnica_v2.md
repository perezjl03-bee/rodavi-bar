# 🍺 RODAVI BAR — Bot de Atención al Cliente con IA
## Documentación Técnica Completa v2.0

> **Stack:** Python 3.11 · python-telegram-bot · Groq API (llama-3.3-70b-versatile) · SQLite · $0 costo  
> **Ubicación:** Hotel RODAVI, Calle Federico Páez S/No y 24 de mayo, Tosagua, Manabí, Ecuador

---

## Tabla de Contenidos

1. [Visión General](#1-visión-general)
2. [Estructura de Carpetas y Archivos](#2-estructura-de-carpetas-y-archivos)
3. [Arquitectura de Módulos](#3-arquitectura-de-módulos)
4. [Flujo de Conversación — Lógica de Negocio](#4-flujo-de-conversación--lógica-de-negocio)
5. [Estructura de Datos](#5-estructura-de-datos)
6. [Menú de Productos](#6-menú-de-productos)
7. [Roles de Usuario y Permisos](#7-roles-de-usuario-y-permisos)
8. [Panel de Administración](#8-panel-de-administración)
9. [Módulo de Inteligencia Artificial](#9-módulo-de-inteligencia-artificial)
10. [Módulo de Marketing](#10-módulo-de-marketing)
11. [Módulo de Reportes](#11-módulo-de-reportes)
12. [Instalación y Configuración](#12-instalación-y-configuración)
13. [Solución de Problemas Frecuentes](#13-solución-de-problemas-frecuentes)
14. [Estado Actual y Lista de Pendientes](#14-estado-actual-y-lista-de-pendientes)
15. [Protocolo de Trabajo con IA (Claude)](#15-protocolo-de-trabajo-con-ia-claude)
16. [Referencia de Comandos](#16-referencia-de-comandos)
17. [Historial de Versiones](#17-historial-de-versiones)

---

## 1. Visión General

RODAVI BAR es un emprendimiento familiar. Solo trabajan el dueño y su esposa. El bot de Telegram con IA gestiona toda la operación de atención al cliente: toma pedidos por conversación natural, gestiona pagos, coordina delivery, envía notificaciones internas y genera informes ejecutivos, todo sin costo tecnológico.

| Dato | Valor |
|---|---|
| Nombre del negocio | RODAVI BAR |
| Ubicación | Hotel RODAVI, Tosagua, Manabí, Ecuador |
| Operadores | Dueño + esposa (2 personas) |
| Ventas actuales | ~$240/mes — meta: crecer en domicilio y para llevar |
| Presupuesto tecnológico | $0 — todo gratuito |
| Canal de atención | Telegram (clientes, admin, empleados, delivery) |
| Entorno de ejecución | Laptop VAIO, Windows 10, i7, 12 GB RAM, 480 GB SSD |
| Carpeta del proyecto | `C:\rodavi_bar_bot\` |

### 1.1 Tecnologías Utilizadas

| Componente | Tecnología | Versión / Detalles | Costo |
|---|---|---|---|
| Lenguaje | Python | 3.11 | Gratuito |
| Bot Telegram | python-telegram-bot | Última estable | Gratuito |
| IA / LLM | Groq API | llama-3.3-70b-versatile | Gratuito |
| Base de datos | SQLite | Incluido en Python | Gratuito |
| Variables de entorno | python-dotenv | pip install | Gratuito |
| Logs rotativos | logging (stdlib) | Incluido en Python | Gratuito |

---

## 2. Estructura de Carpetas y Archivos

Todo el proyecto vive en `C:\rodavi_bar_bot\`. Los handlers y módulos clave están en la raíz; la lógica de negocio en la subcarpeta `modules\`.

```
C:\rodavi_bar_bot\
├── main_bot.py            # Punto de entrada — registra todos los handlers
├── ai_prompt.py           # ÚNICO archivo que define el comportamiento de la IA
├── flow_manager.py        # Estado compartido en memoria (dicts + teclados + jobs)
├── handler_texto.py       # Mensajes de texto del cliente
├── handler_botones.py     # Callbacks de botones inline
├── handler_media.py       # Fotos (comprobante) y ubicación GPS
├── config.py              # Variables globales cargadas desde .env
├── logger_config.py       # Configuración central de logging
├── .env                   # Credenciales secretas — NUNCA compartir
├── .gitignore
├── modules\
│   ├── __init__.py
│   ├── module_ai_waiter.py     # Llama a Groq API con backoff
│   ├── module_cart.py          # Carrito de compras en memoria
│   ├── module_database.py      # Toda la lógica SQLite
│   ├── module_menu.py          # Menú desde BD para cliente e IA
│   ├── module_notifications.py # Envío de mensajes a admin/usuarios
│   ├── module_orders.py        # Pedidos y tiempos de preparación
│   ├── module_payments.py      # Pagos y comprobantes
│   ├── module_users.py         # Clientes, roles, auditoría
│   ├── module_security.py      # Roles, rate limit, auditoría
│   ├── module_admin.py         # Panel admin por Telegram
│   ├── module_delivery.py      # Delivery: asignación y seguimiento
│   ├── module_reports.py       # Reportes ejecutivos con Groq
│   └── module_marketing.py     # Upselling, fidelidad, broadcast
├── data\
│   ├── rodavi.db               # Base de datos SQLite
│   └── comprobantes\           # Fotos de comprobantes (referencia)
├── logs\
│   ├── rodavi_bot.log          # Log completo (DEBUG+)
│   └── rodavi_bot_errors.log   # Solo errores (ERROR+)
├── media\
│   └── menu_images\            # Fotos JPG/PNG de los productos
└── reports\                    # Informes generados en .txt
```

---

## 3. Arquitectura de Módulos

### 3.1 Descripción de Cada Archivo

| Archivo | Responsabilidad única | Estado |
|---|---|---|
| `main_bot.py` | Inicializa el bot, registra handlers, arranca el scheduler de marketing. | ✅ Estable |
| `ai_prompt.py` | Fuente ÚNICA del system prompt y contextos por estado. Editar aquí para cambiar comportamiento de la IA. | ✅ Estable |
| `flow_manager.py` | Dicts mutables compartidos (`historiales`, `estados`, `pedidos_tmp`). Teclados inline. Jobs de recordatorio. Helpers async de flujo. | ✅ Estable |
| `handler_texto.py` | Procesa todo mensaje de texto: anti-spam, IA, sincronización de carrito, post-IA por estado. | ✅ Estable |
| `handler_botones.py` | Procesa todos los callbacks inline: pagos, tipo servicio, método pago, delivery, evaluaciones. | ✅ Estable |
| `handler_media.py` | Recibe fotos (comprobante de pago) y ubicación GPS para delivery. | ✅ Estable |
| `config.py` | Carga `.env` y expone constantes globales: tokens, rutas absolutas, tiempos, roles. | ✅ Estable |
| `logger_config.py` | Configura logging centralizado con 2 archivos rotativos (5 MB c/u). | ✅ Estable |
| `module_ai_waiter.py` | Llama a Groq API. Caché del menú (doble nivel). Compresión de historial. Backoff exponencial en reintentos. | ⚠️ Mejoras pendientes |
| `module_cart.py` | Carrito en memoria (`_carritos` dict). Sincronización desde IA. Reconstrucción desde resumen final. | ✅ Estable |
| `module_database.py` | Toda la lógica SQLite: init, migraciones, CRUD de todas las tablas. **NUNCA borra datos.** | ✅ Estable |
| `module_menu.py` | Genera el menú desde la BD para el cliente y para la IA (completo, compacto, por sección). | ✅ Estable |
| `module_orders.py` | Genera números de orden, calcula tiempos en paralelo, crea/consulta pedidos en BD. | ⚠️ Ajustes menores |
| `module_payments.py` | Instrucciones de pago por método/banco. Registra y confirma/rechaza pagos en BD. | ✅ Estable |
| `module_users.py` | `get_or_create_user`, cambio de rol, log de mensajes para auditoría. | ✅ Estable |
| `module_notifications.py` | Funciones async para enviar mensajes al admin, a usuarios específicos y notificaciones de pedido. | ✅ Estable |
| `module_security.py` | Validación de roles, rate limiting (30 msg/min), registro de auditoría en BD. | ⚠️ Ajustes menores |
| `module_admin.py` | Panel completo de administración vía Telegram: usuarios, productos, sabores, horarios, reportes, delivery, sistema. | ⚠️ Ajustes menores |
| `module_delivery.py` | Asignación de repartidores, callbacks del delivery, seguimiento de entregas, confirmación del cliente. | ⚠️ Ajustes menores |
| `module_reports.py` | KPIs de ventas, satisfacción, delivery, clientes. Análisis IA ejecutivo con Groq. Envío de archivos al admin. | ⚠️ Ajustes menores |
| `module_marketing.py` | Upselling directo, recuperación de carrito abandonado (15 min), programa de puntos, promos por día, broadcast masivo. | ⚠️ Ajustes menores |

### 3.2 Flujo de Datos entre Módulos

La arquitectura es estrictamente modular. El estado compartido vive en `flow_manager.py` y se pasa por referencia a todos los handlers:

```
Telegram → main_bot.py
    ↓ (texto)          handler_texto.py  → chat_with_ai() → Groq API
    ↓ (botones)        handler_botones.py
    ↓ (foto/ubicación) handler_media.py

Estado en memoria (flow_manager.py):
    historiales[tid]   = [{role, content}, ...]  # contexto para Groq
    estados[tid]       = 'conversando'           # estado del flujo
    pedidos_tmp[tid]   = {numero, tipo, total, ...}

BD (module_database.py) ← única fuente de verdad persistente
```

> **Principio clave:** Los dicts de `flow_manager.py` se importan por referencia. Las mutaciones (`estados[k] = v`) se propagan automáticamente a todos los módulos que los importan. Sin estado duplicado.

---

## 4. Flujo de Conversación — Lógica de Negocio

El flujo tiene 13 etapas que avanzan linealmente. El estado de cada cliente se guarda en `estados[telegram_id]` en memoria y se persiste en la tabla `sesiones_activas` de la BD para sobrevivir reinicios del bot.

### 4.1 Resumen del Flujo por Estados

| # | Estado | Descripción | Handler |
|---|---|---|---|
| 1 | `conversando` | Estado inicial. IA toma el pedido por texto libre. | `handler_texto.py` |
| 2 | `esperando_confirmacion_pedido` | IA generó el resumen. Cliente debe presionar "Confirmar pedido". | `handler_botones.py` |
| 3 | `esperando_tipo_servicio` | Cliente elige: 🍺 Bar / 🥡 Llevar / 🛵 Domicilio. | `handler_botones.py` |
| 4 | `esperando_metodo_pago_bar` | Solo bar: elige Efectivo / Transferencia / De Una! | `handler_botones.py` |
| 5 | `esperando_banco_transferencia` | Cliente indica desde qué banco transfiere. | `handler_texto.py` |
| 6 | `esperando_comprobante` | Cliente debe enviar foto del comprobante de pago. | `handler_media.py` |
| 7 | `pago_verificando` | Admin revisa el pago. El bot espera confirmación. | `handler_botones.py` |
| 8 | `domicilio_fact_nombre/cedula/...` | Solo domicilio: recolección de datos de facturación paso a paso. | `handler_texto.py` |
| 9 | `esperando_datos_domicilio` | Confirmar o ingresar nueva dirección de entrega. | `handler_texto.py` |
| 10 | `esperando_ubicacion` | Cliente comparte ubicación GPS por Telegram. | `handler_media.py` |
| 11 | `pedido_completo` | Pedido confirmado. Bot espera confirmación del empleado. | `handler_botones.py` |
| 12 | `evaluando` | Cliente evalúa: producto / servicio / delivery (1-5 ⭐). | `handler_botones.py` |
| 13 | `despedida` | Flujo terminado. Bot ignora mensajes hasta nuevo `/start`. | `handler_texto.py` |

### 4.2 Flujo Detallado — Paso a Paso

#### PASO 1 — Bienvenida y toma del pedido

1. El cliente escribe cualquier mensaje (o `/start`).
2. Si es conocido → el bot saluda por nombre. Si es nuevo → pregunta el nombre.
3. La IA actúa como mesero: responde preguntas, muestra menú, sugiere productos.
4. Cada ítem confirmado por la IA activa la sincronización del carrito (`module_cart.py`).
5. La IA detecta automáticamente frases de cierre (`"no"`, `"nada más"`, `"listo"`) y genera el PASO 2.

#### PASO 2 — Resumen y confirmación del pedido

1. La IA genera el `RESUMEN DE TU PEDIDO` con formato exacto (ítems, subtotales, total, tiempo).
2. `module_cart.py` reconstruye el carrito desde el resumen (fuente de verdad definitiva).
3. El bot envía el resumen con botón `✅ Confirmar pedido`.
4. Cliente presiona el botón → estado pasa a `esperando_tipo_servicio`.

#### PASO 3 — Tipo de servicio

1. Bot pregunta con botones: 🍺 En el bar / 🥡 Para llevar / 🛵 A domicilio.
2. La selección determina las opciones de pago disponibles:
   - **Bar** → puede pagar en efectivo, transferencia o De Una!
   - **Para llevar y domicilio** → solo transferencia bancaria.

#### PASO 4 — Proceso de pago

**EFECTIVO (solo bar):**
1. Bot notifica al admin con los datos del pedido y botón "Confirmado".
2. Bot le dice al cliente que se acerque a la barra.
3. Admin presiona "Confirmado" → flujo continúa al despacho.
4. Si el cliente no confirma en 5 min → recordatorio. Luego cada 3 min. Máximo 3 intentos.

**TRANSFERENCIA / DE UNA! (todos los canales):**
1. Bot entrega datos bancarios según el banco del cliente.
2. Cliente envía foto del comprobante (`handler_media.py`).
3. Bot reenvía el comprobante al admin con botón "Confirmado" / "Error en pago".
4. Si el cliente no envía comprobante en 5 min → recordatorio cada 3 min (máx 3 intentos).
5. Si admin presiona "Error en pago" → bot notifica al cliente para que corrija.

#### PASO 5 — Datos de domicilio *(solo si eligió domicilio)*

> Solo se activa **después** de que el admin confirma el pago.

1. Si el cliente **no tiene datos de facturación completos** → recolección paso a paso: nombre → cédula → dirección de facturación → teléfono → correo.
2. Si **ya tiene facturación** → pregunta si entrega a la misma dirección o a una nueva.
3. Bot solicita ubicación GPS por Telegram (`handler_media.py`).
4. Bot asigna el delivery disponible con menos carga (`get_repartidores_disponibles()`).

#### PASO 6 — Despacho

1. Bot envía Orden de Despacho al empleado disponible vía Telegram.
2. Bot insiste al empleado **cada 5 minutos** hasta que confirme el despacho.
3. Empleado presiona "Pedido despachado" → bot avisa al cliente.
4. Si es domicilio → bot notifica al delivery para que retire el pedido del bar.

#### PASO 7 — Evaluación post-pedido

1. Bot pregunta al cliente: ¿Recibiste conforme / inconforme / no recibiste?
2. Si conforme → preguntas de evaluación cerradas (1-5 ⭐): producto → servicio → delivery (si aplica).
3. Cliente puede dejar reseña libre en texto.
4. Bot registra todo en BD para reportes.
5. Bot se despide, invita a seguir en redes sociales y termina la sesión.

### 4.3 Manejo de Casos Especiales

| Situación | Comportamiento del bot |
|---|---|
| Cliente escribe mientras hay pedido completado | Auto-reset: `nueva_sesion()` → estado vuelve a `conversando` |
| Bot se reinicia en medio de un pedido | Restaura estado desde `sesiones_activas` en BD (`_restaurar_sesion_si_necesario`) |
| Cliente pide hablar con el admin | Bot notifica al admin con los datos del cliente y detiene la IA |
| IA genera despedida sin mostrar resumen | Safety net: fuerza el resumen desde el carrito actual |
| Cliente dice "No" después de "¿Deseas algo más?" | IA genera el resumen directamente (regla anti-bucle) |
| Cliente quiere cambiar método de pago | Bot cancela el job de recordatorio y vuelve a `esperando_metodo_pago_bar` |
| Carrito abandonado por 15 min | Job de recuperación: envía mensaje con incentivo (tostada gratis) |
| Rate limit superado (30 msg/min) | Bot bloquea al usuario 60 segundos y lo notifica |

---

## 5. Estructura de Datos

### 5.1 Almacenamiento en Memoria (`flow_manager.py`)

Estos dicts viven en RAM mientras el bot está corriendo. Se pierden si el bot se reinicia, pero el estado crítico se persiste en la BD.

| Dict | Clave | Valor | Propósito |
|---|---|---|---|
| `historiales` | `telegram_id` (str) | `[{role, content}, ...]` | Historial de conversación para la IA (Groq) |
| `estados` | `telegram_id` (str) | `str` (ej: `'conversando'`) | Estado actual del flujo del cliente |
| `pedidos_tmp` | `telegram_id` (str) | `{numero, tipo, total, metodo_pago, ...}` | Datos del pedido en curso |
| `_carritos` | `telegram_id` (str) | `[{nombre, precio, cantidad, categoria, sabor}, ...]` | Ítems del carrito (`module_cart.py`) |

### 5.2 Base de Datos SQLite — Tablas

**Archivo:** `data/rodavi.db`

> **REGLA ABSOLUTA:** Ningún dato se borra. Todo se desactiva con `activo=0` o `estado='cancelado'`. La BD se inicializa automáticamente al primer inicio con `init_database()`.

#### Tabla: `usuarios`

| Campo | Tipo | Descripción |
|---|---|---|
| `id` | INTEGER PK | Autoincremental |
| `telegram_id` | TEXT UNIQUE | ID de Telegram del usuario |
| `nombre` | TEXT | Nombre del cliente |
| `rol` | TEXT | `cliente / delivery / empleado / admin_negocio` |
| `activo` | INTEGER | `1`=activo, `0`=inactivo (NUNCA se borra) |
| `cedula` | TEXT | Cédula de identidad |
| `direccion` | TEXT | Dirección de entrega principal |
| `ubicacion_lat/lon` | REAL | Coordenadas GPS de la dirección |
| `preferencias` | TEXT | JSON con preferencias del cliente |
| `datos_facturacion` | TEXT | JSON con los 5 datos de facturación completos |
| `fecha_registro` | TEXT | Timestamp de creación |

#### Tabla: `pedidos`

| Campo | Tipo | Descripción |
|---|---|---|
| `id` | INTEGER PK | Autoincremental |
| `numero_orden` | TEXT UNIQUE | Ej: `RDB-20250115-AB12` |
| `telegram_cliente` | TEXT | ID del cliente |
| `items` | TEXT | JSON con la lista de ítems del pedido |
| `total` | REAL | Total en dólares |
| `tipo` | TEXT | `'bar' / 'llevar' / 'domicilio'` |
| `estado` | TEXT | `pendiente → pago_confirmado → despachado → entregado` |
| `metodo_pago` | TEXT | `'efectivo' / 'transferencia' / 'deuna'` |
| `comprobante_file_id` | TEXT | File ID de Telegram de la foto del comprobante |
| `tiempo_estimado` | INTEGER | Minutos calculados en paralelo |
| `telegram_delivery` | TEXT | ID del repartidor asignado |
| `telegram_empleado` | TEXT | ID del empleado que despachó |
| `fecha_creacion / despacho / entrega` | TEXT | Timestamps de cada etapa |

#### Tabla: `pagos`

| Campo | Tipo | Descripción |
|---|---|---|
| `numero_orden` | TEXT | Referencia al pedido |
| `metodo` | TEXT | `'efectivo' / 'transferencia' / 'deuna'` |
| `valor` | REAL | Monto pagado |
| `comprobante_id` | TEXT | File ID de la foto del comprobante |
| `estado` | TEXT | `'pendiente' / 'confirmado' / 'error'` |
| `confirmado_por` | TEXT | `telegram_id` del admin que confirmó |
| `timestamp` | TEXT | Momento del registro |

#### Tabla: `evaluaciones`

| Campo | Tipo | Descripción |
|---|---|---|
| `numero_orden` | TEXT | Referencia al pedido evaluado |
| `telegram_cliente` | TEXT | Quién evaluó |
| `puntuacion_producto` | INTEGER | 1 a 5 estrellas |
| `puntuacion_servicio` | INTEGER | 1 a 5 estrellas |
| `puntuacion_delivery` | INTEGER | 1 a 5 estrellas (`null` si no fue domicilio) |
| `resena` | TEXT | Texto libre del cliente |
| `timestamp` | TEXT | Momento de la evaluación |

#### Tabla: `conversaciones` (auditoría)

| Campo | Tipo | Descripción |
|---|---|---|
| `telegram_id` | TEXT | Quién envió el mensaje |
| `rol` | TEXT | Rol del usuario al momento del mensaje |
| `mensaje` | TEXT | Contenido completo del mensaje |
| `es_bot` | INTEGER | `0`=mensaje del cliente, `1`=respuesta del bot |
| `timestamp` | TEXT | Momento exacto |

#### Otras tablas importantes

| Tabla | Contenido |
|---|---|
| `productos_config` | Catálogo completo: código, nombre, precio, descripción, categoría, grupo, imagen, costo de producción, tiempo de preparación |
| `sabores_config` | Sabores activos/inactivos por categoría (granizado, jugo, batido). Gestionable por el admin. |
| `horarios` | Horarios de apertura/cierre por día de la semana. Editables desde el panel admin. |
| `repartidores` | Datos de los delivery: nombre, vehículo, placa, disponibilidad, entregas activas. |
| `entregas` | Registro de cada entrega a domicilio: delivery asignado, precio, dirección, coordenadas, estado. |
| `auditoria` | Log de todas las acciones sensibles: pagos, cambios de rol, spam detectado, acceso al panel admin. |
| `rate_limit` | Control anti-spam por usuario: contador de mensajes, ventana de 60s, bloqueo de 60s si supera 30/min. |
| `sesiones_activas` | Estado del flujo persistido en BD. Se restaura si el bot se reinicia en medio de un pedido. |
| `direcciones_clientes` | Múltiples direcciones de entrega por cliente (Dirección 1, Dirección 2, etc.) |
| `puntos_fidelidad` | Puntos acumulados, nivel (nuevo/regular/frecuente/VIP), total de pedidos y gasto. |
| `promociones` | Promos configurables: combos, cantidad, NxM, happy hour. Se activan/desactivan desde el admin. |
| `broadcasts` | Historial de mensajes masivos enviados: segmento, enviados, fallidos, fecha. |

---

## 6. Menú de Productos

El menú se gestiona **100% desde la BD** (tabla `productos_config`). El archivo `data/menu.json` ya no se lee. El admin puede actualizar precios, características y activar/desactivar productos desde el panel de Telegram **sin tocar código**.

### 6.1 Catálogo Completo

| Categoría | Producto | Precio | Detalle |
|---|---|---|---|
| Michelada clásica | Tradicional Pequeña | $3.00 | Cerveza + mango + grosella + ciruela + maracuyá |
| Michelada clásica | Tradicional Grande | $4.50 | Igual — tamaño grande |
| Michelada clásica | Sin Alcohol | $2.50 | Sin cerveza. Base power + cola + limón |
| Michelada especial | Rusa | $3.50 | Base + naranja + vodka |
| Michelada especial | Glacial | $3.50 | Base + naranja + menta |
| Michelada especial | Luna Azul | $3.50 | Base + maracuyá + curaçao azul |
| Michelada especial | Luna Morada | $3.50 | Base + maracuyá + uva + tequila |
| Granizado | Pequeño 10 oz | $1.50 | 10 sabores: Coco, Fresa, Mango, Piña, Maracuyá, Mora, Guanábana, Café, Chocolate, Tamarindo |
| Granizado | Mediano 12 oz | $2.00 | Mismos sabores |
| Granizado | Grande 14 oz | $2.50 | Mismos sabores |
| Jugo natural | 14 oz | $1.25 | 6 sabores: Fresa, Mango, Piña, Maracuyá, Mora, Guanábana |
| Batido | Con leche 14 oz | $1.50 | 8 sabores: Fresa, Mango, Piña, Mora, Guanábana, Mamey, Aguacate, Oreo |
| Batido | Con yogurt 14 oz | $1.50 | Mismos 8 sabores |
| Bebida caliente | Café / Chocolate / Té | $0.75 | — |
| Empanada | Hawaiana / Pollo / Carne | $1.00 | Artesanales |
| Empanada | Queso | $0.75 | Artesanal |
| Tostada | Jamón / Queso | $0.75 | — |
| Tostada | Mixta | $1.25 | Jamón + queso |

### 6.2 Tiempos de Preparación en Paralelo

> Los procesos corren simultáneamente. El tiempo total del pedido es el del producto más lento, **no la suma de todos**.

| Producto | Primera unidad | Unidades adicionales |
|---|---|---|
| Granizado / Jugo / Batido | 3 min | 3 min c/u |
| Michelada | 4 min | 3 min c/u |
| Bebida caliente | 4 min | 3 min c/u |
| Empanada | 5 min | 2 min c/u |
| Tostada | 5 min | 3 min c/u |

**Ejemplo:**
Pedido: 2 micheladas + 1 granizado + 2 empanadas  
→ Micheladas: 4+3 = **7 min** | Granizado: **3 min** | Empanadas: 5+2 = **7 min**  
→ **Tiempo total: 7 min** (el máximo, corren en paralelo)

---

## 7. Roles de Usuario y Permisos

Cada usuario tiene un rol asignado en la BD. El rol se verifica en cada acción crítica mediante `module_security.py`. El admin puede cambiar roles desde el panel de Telegram.

| Rol | Constante | Permisos |
|---|---|---|
| Cliente | `ROL_CLIENTE` | Hacer pedidos, ver menú, pagar, evaluar. Solo ve su propio historial. |
| Delivery | `ROL_DELIVERY` | Ver y aceptar entregas asignadas. Confirmar entrega. NO puede ver datos personales de clientes. |
| Empleado | `ROL_EMPLEADO` | Confirmar despacho de pedidos. Sin acceso a pagos ni datos de clientes. |
| Admin Negocio | `ROL_ADMIN_NEGOCIO` | Control total: productos, precios, usuarios, horarios, reportes, panel admin, confirmar pagos. |

### 7.1 Seguridad del Sistema

| Mecanismo | Implementación | Detalle |
|---|---|---|
| Tokens en `.env` | python-dotenv | NUNCA en el código fuente ni en Git |
| Validación de rol | `module_security.py` | Verifica en BD antes de cada acción crítica |
| Anti-spam | `rate_limit` en BD | 30 msg/min por usuario → bloqueo de 60s |
| Auditoría completa | tabla `auditoria` | Todo queda grabado. NUNCA se borra. |
| No borrar datos | REGLA global | Solo `activo=0` o `estado='cancelado'` |
| Separación de roles | `check_rol()` | Cliente no puede ver datos de otros usuarios |
| Sesiones seguras | `sesiones_activas` | Solo el estado del flujo, sin datos sensibles en texto plano |

---

## 8. Panel de Administración

El admin gestiona todo el sistema directamente desde su chat personal de Telegram. No existe interfaz web. **Acceso:** comando `/admin`.

| Sección | Funcionalidades |
|---|---|
| 👥 Usuarios | Registrar, actualizar nombre/teléfono/dirección, cambiar rol, activar/inactivar. CRUD completo por pasos guiados. |
| 🍹 Productos | Ver y editar catálogo completo: precio, descripción, costo de producción, tiempo de preparación, imagen. Activar/inactivar productos. Ingresar productos nuevos. |
| 🍓 Sabores | Gestionar sabores de granizados, jugos y batidos: agregar, renombrar, activar/inactivar por categoría. |
| ⏰ Horarios | Editar hora de apertura y cierre por día de la semana. Formato: `HH:MM-HH:MM`. |
| 📋 Pedidos | Ver pedidos activos en curso con detalle de ítems, total y cliente. |
| 📊 Reportes | Ventas de hoy / semanal / mensual. Top productos. Satisfacción. Informe IA ejecutivo (Groq). |
| ⭐ Sugerencias | Ver reseñas y evaluaciones de clientes con paginación. |
| 🛵 Delivery | Registrar repartidores (nombre, vehículo, placa). Cambiar disponibilidad. |
| 🔧 Sistema | Ver auditoría, usuarios bloqueados por spam, estadísticas generales. |
| 📢 Marketing | Gestionar promociones del día, broadcast masivo por segmento, historial de campañas, top clientes. |

---

## 9. Módulo de Inteligencia Artificial

### 9.1 Arquitectura IA

La IA tiene tres capas claramente separadas:

```
ai_prompt.py         → Define QUÉ hace la IA (system prompt + contextos por estado)
module_ai_waiter.py  → Define CÓMO llama a Groq (caché, historial, backoff)
Groq API             → Ejecuta el modelo llama-3.3-70b-versatile
```

> **Regla de oro:** Para cambiar el comportamiento del bot (cómo saluda, qué dice, cómo toma el pedido) → editar **SOLO** `ai_prompt.py`. Para cambiar parámetros técnicos (modelo, temperatura, tokens) → editar `module_ai_waiter.py` o `config.py`.

### 9.2 Sistema de Caché del Menú (Doble Nivel)

| Nivel | Función | Cuándo se usa | Tokens aprox. |
|---|---|---|---|
| 1 — Menú completo | `get_menu_texto_para_ia()` | Cliente pide "ver todo el menú" | ~800 |
| 2 — Menú compacto | `get_menu_compacto_para_ia()` | Conversación general (la mayoría) | ~150 |
| 2B — Detalle sección | `get_seccion_para_ia(grupo)` | Cliente pregunta por una categoría | ~300 total |

El caché expira a los **5 minutos** (TTL). Se invalida inmediatamente cuando el admin cambia un precio o desactiva un producto (`invalidar_cache_menu()`).

### 9.3 Gestión del Historial de Conversación

El historial de cada cliente vive en `historiales[telegram_id]` en memoria. Se limita a los últimos **6 mensajes** (ventana reciente). Si hay más de 8 mensajes anteriores, se comprimen en un resumen de 2 oraciones usando Groq, y ese resumen se inyecta como `system message`. Esto reduce el uso de tokens en conversaciones largas.

### 9.4 Backoff Exponencial en Groq

Si Groq devuelve un error (429 o 5xx), el sistema reintenta automáticamente:

| Intento | Espera | Tipo de error |
|---|---|---|
| 1 → 2 | 1s ± 0.5s jitter | RateLimitError, APIStatusError, Timeout |
| 2 → 3 | 2s ± 0.5s jitter | Ídem |
| 3 → 4 | 4s ± 0.5s jitter | Ídem |
| 4 (último) | Error fatal | Devuelve mensaje amigable al cliente |

### 9.5 Safety Net — Prevención de Despedidas Prematuras

Si la IA genera una despedida sin haber mostrado el `RESUMEN DE TU PEDIDO`:

1. Si el carrito tiene ítems → el bot **fuerza el resumen** automáticamente.
2. Si el carrito está vacío → el bot solicita a Groq que genere el resumen del historial.
3. Si Groq tampoco puede generar el resumen → el bot pide al cliente que repita su pedido.

Esto garantiza que **ningún pedido se pierda** por un error de la IA.

---

## 10. Módulo de Marketing

### 10.1 Funcionalidades

| Feature | Descripción | Activación |
|---|---|---|
| Upselling directo | Sugiere ítems complementarios (ej: empanada con el batido). Máx. 1 sugerencia por turno. Cada regla se muestra solo 1 vez por sesión. | Automático tras sincronizar carrito |
| Recuperación de carrito | Si el cliente tiene ítems en carrito y no hace nada por 15 min, recibe un mensaje con tostada gratis de incentivo. | Job automático (`job_queue`) |
| Programa de puntos | 1 punto por $1 gastado. Niveles: nuevo / regular / frecuente / VIP. Bonus de puntos por nivel. | Al confirmar despacho |
| Promos del día | 6 promos configuradas por día de semana: combos, cantidad, NxM, happy hour. Editables desde el admin. | Automático según día |
| Broadcast masivo | Mensajes a segmentos: todos / frecuentes / nuevos / inactivos / VIP. Con delay para respetar límites de Telegram. | Desde panel admin |
| Scheduler automático | Envía la promo del viernes a clientes frecuentes a las 16:00 cada viernes. | Automático (`run_daily`) |

### 10.2 Niveles de Fidelidad

| Nivel | Umbral | Bonus de puntos | Beneficios |
|---|---|---|---|
| 🌱 Nuevo | 0-4 pedidos | +0 pts | Acceso básico |
| ⭐ Regular | 5-14 pedidos | +5 pts | Ofertas de temporada |
| 🌟 Frecuente | 15-29 pedidos | +10 pts | 5% descuento próximo pedido |
| 👑 VIP | 30+ pedidos | +15 pts | 10% descuento permanente + regalo mensual |

### 10.3 Promos por Día de Semana

| Día | Promo |
|---|---|
| Lunes | Empanada + Batido por $2.00 |
| Martes | Empanada + Café por $1.00 |
| Miércoles | 3 Granizados pequeños por $4.00 |
| Jueves | 3 Batidos por $4.00 |
| Viernes y Sábado | Compra 3 Micheladas Especiales y la 4ta gratis (NxM) |
| Domingo | Tostada gratis en compras de $8+ entre 14:00-16:00 (Happy Hour) |

---

## 11. Módulo de Reportes

Acceso: solo `admin_negocio`. Comando: `/reportes`. Los reportes se envían como texto en el chat y como archivo `.txt` adjunto con fecha.

| Reporte | Período | KPIs incluidos |
|---|---|---|
| 📅 Hoy | Día actual | Pedidos, completados, ventas totales, ticket promedio, por canal, errores de pago |
| 📆 Semanal | Últimos 7 días | Ídem + clientes nuevos vs recurrentes, tasa retención, día pico |
| 📊 Mensual | Últimos 30 días | Ídem + comparativa contra período anterior |
| 🏆 Top productos | Últimos 30 días | Ranking por cantidad vendida e ingresos |
| ⭐ Satisfacción | Últimos 30 días | Promedio de evaluaciones, tasa de evaluación, incidencias de delivery, reseñas |
| 🧠 Informe IA semanal | Últimos 7 días | Análisis ejecutivo con Groq: resumen, fortalezas, problemas, recomendaciones y plan de acción a 7 días |
| 🧠 Informe IA mensual | Últimos 30 días | Ídem para el mes |

---

## 12. Instalación y Configuración

### 12.1 Requisitos Previos

- Python 3.11 instalado (`python --version` para verificar)
- Cuenta de Telegram
- Cuenta en Groq (gratuita): https://console.groq.com
- Cuenta en GitHub (para control de versiones)

### 12.2 Pasos de Instalación

**1.** Descomprimir o clonar el proyecto en `C:\rodavi_bar_bot\`

**2.** Abrir terminal (CMD o PowerShell) en esa carpeta e instalar dependencias:

```bash
pip install python-telegram-bot groq python-dotenv Pillow aiofiles
```

**3.** Crear el archivo `.env` en la raíz del proyecto:

```env
TELEGRAM_BOT_TOKEN=7123456789:AAF-tu-token-aqui
GROQ_API_KEY=gsk_tu-api-key-aqui
ADMIN_CHAT_ID=123456789
BANCO_CUENTA=2209790808
BANCO_TITULAR=Francia Avila
BANCO_CEDULA=0906462627
```

**4.** Iniciar el bot (la BD se crea automáticamente):

```bash
python main_bot.py
```

### 12.3 Cómo Obtener los Tokens

| Token | Cómo obtenerlo |
|---|---|
| `TELEGRAM_BOT_TOKEN` | Buscar `@BotFather` en Telegram → `/newbot` → te da el token |
| `GROQ_API_KEY` | https://console.groq.com → API Keys → Create API Key |
| `ADMIN_CHAT_ID` | Escribirle a `@userinfobot` en Telegram → te dice tu ID numérico |

### 12.4 Arranque Automático con Windows

1. Crear un archivo `iniciar_bot.bat` con el contenido:
```bat
@echo off
cd C:\rodavi_bar_bot
python main_bot.py
```
2. Presionar `Win + R` → escribir `shell:startup` → Enter
3. Copiar el archivo `.bat` a esa carpeta de Inicio

---

## 13. Solución de Problemas Frecuentes

| Error / Síntoma | Causa probable | Solución |
|---|---|---|
| `ModuleNotFoundError: No module named 'groq'` | Dependencia no instalada | `pip install groq` |
| `Unauthorized` (token inválido) | Token incorrecto en `.env` | Verificar `TELEGRAM_BOT_TOKEN` — copiar sin espacios |
| `database is locked` | Otra instancia del bot está corriendo | `tasklist \| findstr python` → cerrar la otra instancia |
| El bot no responde a mensajes | Token incorrecto o sin internet | Verificar `.env` y conexión de red |
| La IA responde cosas incorrectas sobre el menú | Caché del menú desactualizado | Reiniciar el bot; el caché se recarga automáticamente en 5 min |
| El admin no recibe notificaciones | `ADMIN_CHAT_ID` incorrecto o admin nunca escribió al bot | El admin debe escribir `/start` al bot primero |
| Pedido no llega al empleado | Empleado sin rol correcto o no ha iniciado el bot | Asignar `ROL_EMPLEADO` desde `/admin` → Usuarios |
| Error al enviar foto del comprobante | El cliente envió un archivo, no una foto | El cliente debe compartir como foto (no como documento) |
| `RateLimitError` de Groq frecuente | Límite del plan gratuito alcanzado | Usar modelo `llama-3.1-8b-instant` o esperar el reset diario |
| Bot no detecta precio del delivery | Estado `esperando_precio_delivery` no restaurado | El delivery debe reenviar el precio; el bot lo detecta por el estado en BD |

---

## 14. Estado Actual y Lista de Pendientes

### 14.1 Estado Actual de Módulos

| Módulo / Función | Estado | Notas |
|---|---|---|
| Bot funcionando en Telegram | ✅ Estable | — |
| IA mesero con Groq | ⚠️ Mejoras pendientes | Responde bien; falta mejorar inferencia en conversaciones muy largas |
| Carrito de compras | ✅ Estable | Sincronización desde IA funcionando correctamente |
| 3 tipos de servicio | ✅ Estable | Bar / Para llevar / Domicilio |
| 3 métodos de pago | ✅ Estable | Efectivo / Transferencia / De Una! |
| Recordatorios de comprobante | ✅ Estable | Cada 3 min, máx 3 intentos |
| Panel admin por Telegram | ✅ Estable | CRUD completo de usuarios, productos, sabores, horarios |
| Base de datos de clientes | ✅ Estable | Con historial de pedidos y evaluaciones |
| Git con historial de versiones | ✅ Estable | — |
| Persistencia de sesiones | ✅ Estable | Sobrevive reinicios del bot |
| Logging centralizado | ✅ Estable | Rotativo: 5 MB/archivo, 5 archivos de respaldo |
| `module_orders.py` | ⚠️ Ajustes | Cálculo de tiempos OK; falta integración con tiempo real de producción |
| `module_delivery.py` | ⚠️ Ajustes | Flujo completo implementado; falta prueba con delivery real |
| `module_security.py` | ⚠️ Ajustes | Rate limit y auditoría OK; tabla `rate_limit` falta índice de rendimiento |
| `module_admin.py` | ⚠️ Ajustes | Falta integrar módulo de marketing en el menú principal |
| `module_reports.py` | ⚠️ Ajustes | KPIs funcionales; falta exportar a Excel/PDF |
| `module_marketing.py` | ⚠️ Ajustes | Upselling y puntos OK; broadcast necesita prueba con muchos clientes |

### 14.2 Lista de Pendientes

#### 🔴 Prioridad Alta — Impacto directo en operación

1. Integrar módulo de marketing en el panel `/admin` (botón 📢 Marketing en el menú principal).
2. Agregar índice a la tabla `rate_limit` en la BD para evitar lentitud con muchos usuarios.
3. Probar el flujo completo de delivery con un repartidor real en producción.
4. Agregar handler para mensajes de audio (voz) — actualmente se ignoran. Transcribir con Groq Whisper o indicarle al cliente que use texto.

#### 🟡 Prioridad Media — Mejoras de calidad

5. Exportar reportes a Excel (`.xlsx`) además de `.txt` — librería `openpyxl` (gratuita).
6. Implementar múltiples administradores (actualmente solo hay 1 `ADMIN_CHAT_ID`).
7. Agregar comando `/estado` para que el cliente consulte el estado de su pedido activo.
8. Implementar cancelación de pedido por el cliente antes de que se confirme el pago.
9. Agregar foto de producto al mostrar una categoría completa del menú.
10. Validación de cédula ecuatoriana (algoritmo de verificación de 10 dígitos).

#### 🟢 Prioridad Baja — Mejoras futuras

11. Sistema de QR en cada mesa del bar para abrir el bot directamente con `/start`.
12. Integración con Google Maps para mostrar la ubicación del delivery en tiempo real.
13. Respaldo automático diario de `rodavi.db` a Google Drive o Dropbox.
14. Modo offline con Ollama como LLM local de respaldo si Groq falla.
15. Panel web básico (Flask) para ver pedidos desde una pantalla grande en el bar.
16. Sistema de combos y happy hour que el admin pueda activar por horario de forma automática.

---

## 15. Protocolo de Trabajo con IA (Claude)

Este protocolo garantiza que cualquier desarrollador nuevo pueda continuar el proyecto usando Claude como asistente.

### 15.1 Cómo Iniciar Cada Sesión

1. Subir el archivo actual del módulo en el que vas a trabajar.
2. Indicar claramente el módulo objetivo de la sesión.
3. Describir el problema o mejora específica.
4. Claude entregará el archivo completo corregido/mejorado listo para reemplazar.

### 15.2 Lo que Claude SIEMPRE hace

- ✅ Edita el archivo existente — nunca crea `fix1.py`, `v2.py` ni similares.
- ✅ Entrega el archivo **completo** listo para reemplazar.
- ✅ Trabaja un módulo por sesión para mantener el foco.
- ✅ Explica brevemente qué cambió y por qué, **antes** del código.
- ✅ Avisa si un cambio en un módulo afecta otros módulos.
- ✅ Las correcciones son **generales**: si hay un bug, cubre todos los casos similares posibles.

### 15.3 Lo que Claude NUNCA hace

- ❌ Crear archivos tipo `fix_algo.py` o `module_v2.py`
- ❌ Pedir el archivo `.env`
- ❌ Sugerir tecnologías de pago con costo
- ❌ Cambiar la arquitectura modular sin consultar
- ❌ Asumir que tiene el código actualizado sin pedir el archivo

### 15.4 Principio de Corrección General

> Cuando se reporta un problema específico encontrado en pruebas, la corrección debe ser de tipo **general**: Claude identifica todos los casos similares posibles y los resuelve a la vez. No se corrige solo el caso puntual reportado. El objetivo es que la IA maneje inteligentemente cualquier variación del problema, sin requerir respuestas programadas para cada caso individual.

---

## 16. Referencia de Comandos

### 16.1 Comandos del Bot por Rol

| Comando | Disponible para | Función |
|---|---|---|
| `/start` | Todos | Inicia o reinicia la sesión del cliente |
| `/admin` | Admin negocio | Abre el panel de administración completo |
| `/cancelar` | Admin negocio | Cancela cualquier flujo del panel admin activo |
| `/reportes` | Admin negocio | Acceso directo al menú de reportes |

### 16.2 Comandos de Terminal (Laptop)

| Comando | Función |
|---|---|
| `python main_bot.py` | Iniciar el bot en primer plano |
| `pythonw main_bot.py` | Iniciar el bot en segundo plano (sin ventana de consola) |
| `tasklist \| findstr python` | Verificar si el bot está corriendo |
| `taskkill /IM python.exe /F` | Detener todas las instancias de Python |

---

## 17. Historial de Versiones

| Versión | Fecha | Cambios principales |
|---|---|---|
| **2.0** | 2025 | Arquitectura modular completa. Caché doble del menú (ahorra 60-80% tokens). Compresión de historial con Groq. Backoff exponencial en reintentos. Panel admin con CRUD completo. `module_marketing.py`: upselling, recuperación de carrito, puntos de fidelidad, broadcast. |
| **1.5** | 2025 | Persistencia de sesiones (bot sobrevive reinicios). Múltiples direcciones de domicilio. Facturación paso a paso. Módulo de delivery completo con seguimiento. |
| **1.2** | 2025 | Corrección bug doble-sync en carrito. Corrección `UnboundLocalError` en `handler_botones`. Sistema de promos por día. Fix: IA negaba promos en estados intermedios. |
| **1.1** | 2025 | Panel admin completo por Telegram. Gestión de sabores por categoría. Módulo de reportes con análisis IA. |
| **1.0** | 2024 | Primera versión funcional: bot conversacional con IA, carrito, 3 tipos de servicio, 3 métodos de pago, notificaciones al admin. |

---

*🍺 RODAVI BAR — Toda la gestión del negocio, desde el pedido hasta el reporte, vive en Telegram.*  
*Hotel RODAVI · Calle Federico Páez S/No y 24 de mayo · Tosagua, Manabí, Ecuador*
