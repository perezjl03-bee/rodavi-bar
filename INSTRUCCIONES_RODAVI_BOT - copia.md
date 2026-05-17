# INSTRUCCIONES DEL PROYECTO — RODAVI BAR BOT

---

## 1. CONTEXTO DEL NEGOCIO

**RODAVI BAR** — Hotel RODAVI, Calle Federico Páez S/No y 24 de mayo, Tosagua, Manabí, Ecuador.
- Operado solo por dueño y esposa
- Productos: micheladas, granizados, jugos, batidos, empanadas y tostadas
- Ventas actuales: ~$240/mes. Meta: crecer pedidos para llevar y a domicilio
- **Presupuesto tecnológico: $0** — todo debe ser gratuito

---

## 2. ENTORNO DE DESARROLLO

| Componente | Valor |
|---|---|
| Laptop | VAIO, Windows 10, i7, 12GB RAM, 480GB SSD |
| Python | `C:\Users\Usuario\AppData\Local\Programs\Python\Python311\python.exe` |
| Comando ejecución | `python main_bot.py` |
| Carpeta del proyecto | `C:\rodavi_bar_bot` |
| Editor | VS Code |
| Control de versiones | Git (instalado y funcionando) |

---

## 3. STACK TECNOLÓGICO

| Componente | Tecnología |
|---|---|
| Lenguaje | Python 3.11 |
| Bot de Telegram | python-telegram-bot (última versión) |
| IA / LLM | Groq API — modelo: `llama-3.3-70b-versatile` (gratuito) |
| Base de datos | SQLite — archivo: `data/rodavi.db` |
| Variables de entorno | python-dotenv |

---

## 4. ESTRUCTURA DE CARPETAS

```
C:\rodavi_bar_bot\
├── main_bot.py                     ← Punto de entrada principal
├── ai_prompt.py                    ← cambios de comportamiento
├── flow_manager.py            ← dicts mutables de sesión en memoria
├── handler_botones.py      ← botones inline
├── handler_media.py           ← imágenes y ubicaciones
├── handler_texto.py             ← mensajes de texto
├── config.py                         ← Configuración global
├── loger_config            ← sistema de logs del bot
├── .env                           ← Credenciales (NUNCA pedirlo)
├── .gitignore                     ← Excluye .env y rodavi.db
├── modules\
│   ├── __init__.py
│   ├── module_ai_waiter.py        ✅ Existe — necesita mejoras de conversación
│   ├── module_cart.py             ✅ Existe — funcionando
│   ├── module_database.py         ✅ Existe — funcionando
│   ├── module_menu.py             ✅ Existe — funcionando
│   ├── module_notifications.py    ✅ Existe — funcionando
│   ├── module_orders.py           ✅ Existe — necesita ajustes menores
│   ├── module_payments.py         ✅ Existe — funcionando
│   ├── module_users.py            ✅ Existe — funcionando
│   ├── module_security.py         ✅ Existe — necesita ajustes menores
│   ├── module_admin.py            ✅ Existe — necesita ajustes menores
│   ├── module_delivery.py         ⚠️ Existe — necesita ajustes menores
│   └── module_reports.py          ⚠️ Existe — necesita ajustes menores
│   └── module_marketing.py     ⚠️ Existe — necesita ajustes menores
├── data\
│   ├── rodavi.db               ← Base de datos
├── logs\
│   ├── rodavi_bot
│   ├── rodavi_bot_errors
├── media\
│   └── menu_images\               ← Fotos de productos
└── reports\                       ← Informes generados
```

---

## 5. VARIABLES DE ENTORNO — NUNCA PEDIRME EL ARCHIVO .env

El archivo `.env` contiene:
- `TELEGRAM_BOT_TOKEN`
- `GROQ_API_KEY`
- `ADMIN_CHAT_ID`

---

## 6. ROLES DE USUARIO

| Rol | Constante | Acceso |
|---|---|---|
| Cliente | `ROL_CLIENTE` | Solo hacer pedidos |
| Delivery | `ROL_DELIVERY` | Solo gestionar sus entregas, no puede pedir numero de telefono de clientes |
| Empleado | `ROL_EMPLEADO` | Procesar y despachar pedidos |
| Admin | `ROL_ADMIN_NEGOCIO` | Control total del sistema |

---

## 7. MENÚ COMPLETO DE PRODUCTOS

### MICHELADAS TRADICIONALES
| Producto | Precio | Ingredientes |
|---|---|---|
| Pequeña | $3.00 | Cerveza + mango + grosella + ciruela + maracuyá |
| Grande | $4.50 | Cerveza + mango + grosella + ciruela + maracuyá |

### MICHELADAS ESPECIALES — $3.50 c/u
| Nombre | Ingredientes extra |
|---|---|
| Rusa | + naranja + vodka |
| Glacial | + naranja + menta |
| Luna Azul | + curaçao azul |
| Luna Morada | + uva + tequila |
> Base de todas las especiales: cerveza + mango + grosella + ciruela + maracuyá

### MICHELADA SIN ALCOHOL — $2.50
>NO lleva cerveza. Base de power + cola + limón

### GRANIZADOS NATURALES
| Tamaño | Precio |
|---|---|
| Pequeño 10 oz | $1.50 |
| Mediano 12 oz | $2.00 |
| Grande 14 oz | $2.50 |
**Sabores:** Coco, Fresa, Mango, Piña, Maracuyá, Mora, Guanábana, Café, Chocolate, Tamarindo

### JUGOS NATURALES (14 oz) — $1.25
**Sabores:** Fresa, Mango, Piña, Maracuyá, Mora, Guanábana

### BATIDOS (14 oz) — $1.50
**Con leche o con yogurt** 
**Sabores:** Fresa, Mango, Piña, Mora, Guanábana, Mamey, Aguacate, Oreo

### BEBIDAS CALIENTES — $0.75 c/u
Café | Chocolate | Té

### EMPANADAS
Hawaiana $1.00 | Pollo $1.00 | Carne $1.00 | Queso $0.75

### TOSTADAS
Jamón $0.75 | Queso $0.75 | Mixta $1.25

---

## 8. TIEMPOS DE PREPARACIÓN (PARALELOS)

| Producto | Primera unidad | Unidades adicionales |
|---|---|---|
| Granizado / Jugo / Batido | 3 min | 3 min |
| Michelada | 4 min | 3 min |
| Bebida caliente | 4 min | 3 min |
| Empanada | 5 min | 2 min |
| Tostada | 5 min | 3 min |

> **Importante:** los procesos corren en paralelo. El tiempo total del pedido es el del producto más lento, no la suma de todos.

**Ejemplo de cálculo:**
- 2 micheladas + 1 granizado + 2 empanadas
- Micheladas: 4 + 3 = 7 min | Granizado: 3 min | Empanadas: 5 + 2 = 7 min
- **Tiempo total: 7 min** (el mayor, corriendo en paralelo)

---

## 9. HORARIOS DEL LOCAL

| Día | Horario |
|---|---|
| Lunes a Jueves | 14:00 – 22:00 |
| Viernes, Sábado y Feriados | 14:00 – 24:00 |
| Domingos | 14:00 – 22:00 |

---

## 10. FLUJO COMPLETO DEL BOT

### PASO 1 — BIENVENIDA Y CONVERSACIÓN CON IA
- Si el cliente es conocido → saludar por su nombre
- La IA actúa como mesero profesional, cálido y eficiente
- Toma el pedido por conversación natural (no menús de botones para los productos)
- **Manejo del menú:**
  - Cliente pide "el menú" → enviar menú completo en texto (sin imágenes, sin características)
  - Cliente pide menú de categoría específica → enviar solo esa categoría en texto
  - Cliente pregunta por un producto específico → enviar descripción completa + imagen del producto
- La IA debe manejar preguntas fuera del flujo y redirigir al cliente naturalmente al proceso de pedido
- La IA no da consejos ni opiniones que no sean sobre los productos, solo atiende pedidos a clientes

### PASO 2 — CONFIRMACIÓN DEL PEDIDO
El bot confirma:
- Código de Orden
- Lista de productos con cantidad y precio unitario
- Total del pedido
- Tiempo estimado de preparación (calculado en paralelo)

### PASO 3 — TIPO DE SERVICIO
El bot pregunta al cliente:
1. 🍺 En el bar
2. 🛍️ Para llevar
3. 🛵 A domicilio

### PASO 4 — FORMA DE PAGO

| Tipo de servicio | Formas de pago disponibles |
|---|---|
| En el bar | Efectivo / Transferencia bancaria / De Una! |
| Para llevar | Solo transferencia bancaria |
| A domicilio | Solo transferencia bancaria |

#### Datos bancarios (para transferencias)
- **Banco Pichincha** — Cuenta de ahorros: 2209790808 — Titular: Francia Ávila
- Bancos aceptados: Pichincha, Produbanco, Banco Guayaquil
- **Solo si transfiere desde Produbanco o Banco Guayaquil:** enviar también cédula

---

## 11. PROCESOS DE PAGO DETALLADOS

### EFECTIVO (solo en el bar)
```
Bot → informa al cliente que debe pagar al admin
Cliente → presiona botón "Pagado"
Bot → notifica al admin con datos completos del pedido
Admin → confirma con botón "Confirmado"
```
**Si el cliente no confirma el pago:**
→ Recordatorio a los 5 min → luego cada 3 min → máximo 3 intentos
→ Tras 3 intentos sin respuesta: bot notifica al cliente que el pedido queda **pendiente**

### TRANSFERENCIA BANCARIA / DE UNA!
```
Bot → informa al cliente que debe hacer la transferencia y enviar el comprobante
Bot → pregunta al cliente: De qué banco va a hacer la transferencia?
         Si es Banco Pichincha le envía datos sin número cedula
         Si es Banco Guayaquil o Produbanco le envía datos con número de cedula
Cliente → envía foto del comprobante
Bot → reenvía comprobante + datos del pedido al admin
Admin → confirma con botón "Confirmado"
         O presiona "Error en pago" si hay problema
```
**Si el cliente no envía el comprobante:**
→ Recordatorio a los 5 min → luego cada 3 min → máximo 3 intentos
→ Tras 3 intentos sin respuesta: bot notifica al cliente que el pedido queda **pendiente**

**Si admin presiona "Error en pago":**
→ Bot notifica al cliente para que corrija o solicite hablar con el admin

---

## 12. PROCESO DE DESPACHO

```
Admin confirma pago
    ↓
Bot confirma al cliente: "Pago verificado ✅"
    ↓
Bot envía Orden de Despacho al empleado disponible
    ↓
Bot insiste al empleado cada 5 min hasta confirmar
    ↓
Empleado presiona "Confirmado" (pedido listo para retirar)
    ↓
Bot avisa al cliente que su pedido está listo
    ↓
Bot avisa al delivery que el pedido está listo para retirar
```

---

## 13. PROCESO DE DELIVERY

> **Módulo:** `module_delivery.py` — existe, necesita ajustes

```
[Solo activa después de confirmar pago]

Primera vez del cliente:
    Bot solicita: nombre, datos de facturación, dirección física con referencia, ubicación por Telegram
    Bot guarda como "Dirección 1"

Siguientes pedidos:
    Bot muestra dirección guardada y pregunta si confirma o envía a otra dirección
    Bot guarda múltiples direcciones: Dirección 1, Dirección 2, etc.

Asignación de delivery:
    Bot envía datos del pedido + ubicación al delivery disponible (menor carga de entregas)
    Delivery presiona "Acepto" y envía precio a cobrar por el transporte

Bot informa al cliente:
    - Nombre del delivery
    - Tipo de vehículo y placa
    - Ubicación en tiempo real de Google Maps
    - Precio a pagar al delivery por transporte, al recibir el pedido

Pago del delivery:
    Cliente paga directamente al delivery (efectivo o transferencia) al recibir

Delivery confirma:
    Delivery presiona "Pedido entregado"
```

---

## 14. POST-PEDIDO Y EVALUACIONES

```
Bot pregunta al cliente si recibió el pedido
    ↓
Cliente responde: Conforme / Inconforme / No recibí
    ↓
Si recibió → cliente evalúa (preguntas cerradas):
    - Calidad del producto (1-5 ⭐)
    - Atención del empleado (1-5 ⭐)
    - Servicio del delivery si aplicó (1-5 ⭐)
    ↓
Cliente puede dejar reseña libre y sugerencias
    ↓
Bot guarda todo para reportes y análisis administrativo
```

---

## 15. ESPECIFICACIONES DE MÓDULOS

### module_ai_waiter.py
- Llamar a la API de Groq y devolver la respuesta.
- Conversación natural con Groq (`llama-3.3-70b-versatile`)

### ai_prompt.py
- Manejo de contexto completo de la conversación
- Capacidad de responder preguntas fuera del flujo y redirigir al cliente
- Nunca da consejos ni opiniones a clientes
- Puede dar consejos técnicos solo a administradores
- Puede transferir control al admin si el cliente lo solicita

### module_orders.py ⚠️ Necesita ajustes menores
- Creación y seguimiento de órdenes
- Cálculo de tiempos de preparación en paralelo
- Estados: pendiente → confirmado → en preparación → listo → entregado

### module_delivery.py
- Registro de repartidores y disponibilidad
- Asignación automática al que tenga menos entregas pendientes
- Seguimiento en tiempo real
- Evaluación post-entrega

### module_reports.py ⚠️ Necesita ajustes menores
- Solo accesible para `ROL_ADMIN_NEGOCIO`
- **KPIs:** ventas por producto, categoría, tipo de servicio, empleado, horario
- **Análisis de costos:** producción vs ventas, margen por producto
- **Análisis de clientes:** evaluaciones, sugerencias, frecuencia de compra
- **Analisis de la gestión:** conclusiones y recomendaciones
- **Informes automáticos:** semanal y mensual con conclusiones y recomendaciones
- **Formato:** archivo con fecha → enviado por Telegram al admin
- **Dashboard resumen** en el chat de Telegram

### module_security.py
- Validación de rol en cada acción crítica
- Anti-spam
- Gestión de sesiones
- Registro de auditoría completo (ningún dato se borra)

### module_admin.py ⚠️ Necesita ajustes menores
- Gestión completa vía Telegram (sin panel web)
- CRUD: usuarios, productos, precios, características del menú
- Gestión de horarios del local
- Acceso restringido a `ROL_ADMIN_NEGOCIO`

---

## 16. REGLAS DE SEGURIDAD DEL BOT

- ❌ El bot NUNCA borra datos — todo queda en auditoría
- ✅ Se guardan todas las conversaciones de todos los usuarios
- ❌ El bot NO da consejos a clientes sobre temas que no son del negocio, solo atiende pedidos
- ✅ El bot SÍ puede dar consejos técnicos al admin
- ❌ El bot NO hace mejoras sin autorización del admin
- ✅ El bot puede transferir el control al admin en cualquier momento que la conversación se alargue o se vuelva repetitiva o si el cliente lo solicita

---

## 17. ESTADO ACTUAL DEL PROYECTO

| Módulo / Función | Estado |
|---|---|
| Bot funcionando en Telegram | ✅ |
| IA mesero con Groq | ⚠️ Responde, necesita mejorar conversación |
| Carrito de compras | ✅ Funciona, necesita ajustes |
| 3 tipos de servicio (bar/llevar/domicilio) | ✅ |
| 3 métodos de pago | ✅ |
| Sistema de recordatorios de comprobante | ✅ |
| Panel admin con botones en Telegram | ✅ |
| Base de datos de clientes | ✅ |
| Git con historial de versiones | ✅ |
| module_orders.py | ⚠️ Ajustes menores |
| module_delivery.py | ⚠️ Ajustes menores |
| module_security.py | ⚠️ Ajustes menores |
| module_admin.py | ⚠️ Ajustes menores |
| module_reports.py | ⚠️ Ajustes menores |
│module_ai_waiter.py  |      ✅  necesita mejoras de conversación |
│module_cart.py   |          ✅  funcionando |
│module_database.py  |       ✅  funcionando |
│module_menu.py      |       ✅  funcionando |
│module_notifications.py  |  ✅  funcionando |
│module_payments.py    |     ✅  funcionando |
│module_users.py      |      ✅  funcionando |
│module_marketing.py   |  ⚠️  necesita ajustes menores |

---

## 18. PROTOCOLO DE TRABAJO CON CLAUDE IA

### Cómo iniciar cada sesión
1. Sube los archivos actualizados del módulo en el que vas a trabajar
2. Indica claramente el módulo objetivo de la sesión
3. Describe el problema o mejora específica
4. Claude entrega el archivo completo corregido/mejorado

### Lo que Claude SIEMPRE debe hacer
1. **Editar el archivo existente** — nunca crear fix1.py, v2.py ni similares
2. **Entregar el archivo completo** listo para reemplazar
3. **Un módulo por sesión** — mantener el foco
4. **Explicar brevemente** qué cambió y por qué, antes del código
5. **Avisar si un cambio afecta otros módulos**
6. **Correcciones generales, no específicas** — si hay un bug, la corrección debe cubrir todos los casos similares posibles; la IA debe anticipar variantes del problema, no parchear solo el caso reportado
7. **Hacer recomendaciones** para mejorar el desarrollo del proyecto y ejecutarlas solo si son aprobadas.

### Lo que Claude NUNCA debe hacer
1. ❌ Crear archivos tipo fix_algo.py o module_v2.py
2. ❌ Pedir el archivo .env
3. ❌ Sugerir tecnologías de pago con costo
4. ❌ Cambiar la arquitectura modular sin consultar
5. ❌ Asumir que tiene el código actualizado — siempre pedir el archivo si lo necesita

### Principio de corrección con IA
> Cuando se reporta un problema específico encontrado en pruebas, la corrección debe ser **de tipo general**: la IA debe identificar todos los casos similares posibles y resolverlos a la vez. No se corrige solo el caso puntual reportado. El objetivo es que la IA maneje inteligentemente cualquier variación del problema, sin requerir respuestas programadas para cada caso individual. La IA debe mantener el contexto completo de la conversación en todo momento y tener la capacidad de redirigir al cliente al flujo correcto ante cualquier desviación.