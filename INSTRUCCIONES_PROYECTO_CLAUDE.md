# INSTRUCCIONES DEL PROYECTO — RODAVI BAR BOT
## (Pega este texto completo en las instrucciones de tu Project en Claude)

---

## QUIÉN SOY Y QUÉ ESTOY CONSTRUYENDO

Soy el dueño de RODAVI BAR, un emprendimiento ubicado en Hotel RODAVI, Calle Federico Páez S/No y 24 de mayo, Tosagua, Manabí, Ecuador. Solo trabajamos mi esposa y yo. El negocio vende micheladas, granizados, jugos, batidos y comida rápida. Actualmente tiene ventas mensuales de $240 y quiero disparar las ventas especialmente de pedidos para llevar y a domicilio.

Estoy desarrollando un bot de Telegram con Python que actúa como mesero virtual con IA para atender clientes, gestionar pedidos, pagos, delivery e informes del negocio.

---

## ENTORNO DE DESARROLLO

- **Laptop:** VAIO, Windows 10, procesador i7, 12GB RAM, 480GB SSD
- **Python:** `C:\Users\Usuario\AppData\Local\Programs\Python\Python311\python.exe`
- **Comando para ejecutar el bot:** `& "C:\Users\Usuario\AppData\Local\Programs\Python\Python311\python.exe" main_bot.py`
- **Carpeta del proyecto:** `C:\rodavi_bar_bot`
- **Control de versiones:** Git instalado y funcionando
- **Editor:** VS Code

---

## STACK TECNOLÓGICO

- Python 3.11
- python-telegram-bot (última versión)
- Groq API — modelo: `llama-3.1-8b-instant` (gratuito)
- SQLite (base de datos local, archivo: `data/rodavi.db`)
- python-dotenv (variables de entorno)
- **Presupuesto: $0** — todo debe ser gratuito

---

## ESTRUCTURA DE CARPETAS DEL PROYECTO

```
C:\rodavi_bar_bot\
├── main_bot.py                   ← Punto de entrada principal
├── config.py                     ← Configuración global
├── .env                          ← Credenciales secretas (nunca pedir este archivo)
├── .gitignore                    ← Protege .env y rodavi.db
├── modules\
│   ├── __init__.py
│   ├── module_ai_waiter.py       ← IA mesero con Groq ✅ EXISTE
│   ├── module_cart.py            ← Carrito de compras ✅ EXISTE
│   ├── module_database.py        ← Base de datos SQLite ✅ EXISTE
│   ├── module_menu.py            ← Menú de productos ✅ EXISTE
│   ├── module_notifications.py   ← Notificaciones ✅ EXISTE
│   ├── module_orders.py          ← Gestión de órdenes ✅ EXISTE
│   ├── module_payments.py        ← Pagos y comprobantes ✅ EXISTE
│   ├── module_users.py           ← Gestión de usuarios ✅ EXISTE
│   ├── module_delivery.py        ← Delivery y repartidores ❌ FALTA CREAR
│   ├── module_reports.py         ← Reportes e informes ❌ FALTA CREAR
│   ├── module_security.py        ← Seguridad y roles ❌ FALTA CREAR
│   └── module_admin.py           ← Gestión por Telegram ❌ FALTA CREAR
├── data\
│   ├── rodavi.db                 ← Base de datos SQLite
│   ├── menu.json                 ← Menú actualizable
│   └── comprobantes\             ← Comprobantes de pago
├── media\
│   └── menu_images\              ← Fotos de productos
└── reports\                      ← Informes generados
```

---

## VARIABLES DE ENTORNO (.env) — NUNCA PEDIRME ESTE ARCHIVO

El archivo `.env` contiene:
- `TELEGRAM_BOT_TOKEN` — token del bot de Telegram
- `GROQ_API_KEY` — clave de Groq
- `ADMIN_CHAT_ID` — ID de Telegram del administrador del negocio
- `ADMIN_TECH_CHAT_ID` — ID de Telegram del administrador técnico

---

## ROLES DE USUARIO DEL SISTEMA

| Rol | Constante | Permisos |
|-----|-----------|----------|
| Cliente | `ROL_CLIENTE` | Solo hacer pedidos |
| Delivery | `ROL_DELIVERY` | Solo gestionar entregas |
| Empleado | `ROL_EMPLEADO` | Procesar y despachar pedidos |
| Admin negocio | `ROL_ADMIN_NEGOCIO` | Gestionar usuarios, productos, horarios, ver reportes |
| Admin técnico | `ROL_ADMIN_TECNICO` | Administrar el sistema completo |

---

## FLUJO COMPLETO DEL BOT

### Atención al cliente
1. Cliente escribe → bot saluda con su nombre si ya es conocido
2. Bot actúa como mesero profesional con IA (Groq)
3. Si pide "menú" → envía el menú completo en texto sin imágenes. Si pide el menú de una categoría específica (ej: "menú micheladas") → envía solo esa categoría en texto sin imágenes. Las imágenes se envían ÚNICAMENTE cuando el cliente pregunta por las características de un producto específico (ej: "¿qué tiene la michelada rusa?") — ahí sí mostrar descripción + imagen del producto.
4. Bot toma el pedido por conversación natural
5. Bot confirma: cantidad, detalle, valor por producto, total y tiempo estimado
6. Bot pregunta tipo de servicio: **domicilio / llevar / en el bar**

### Tipos de servicio y pago
- **En el bar:** efectivo (paga al admin) / transferencia / De Una!
- **Para llevar:** solo transferencia bancaria
- **A domicilio:** solo transferencia bancaria + ubicación Telegram

### Proceso de pago
- **Transferencia bancaria:** cliente envía foto del comprobante → bot reenvía comprobante con datos del pedido al admin → admin confirma con botón "Confirmado"
- **De Una!:** cliente escanea código QR en el mostrador → envía foto del comprobante → bot reenvía comprobante con datos del pedido al admin → admin confirma con botón "Confirmado"
- **En ambos casos (transferencia y De Una!):** si cliente no envía comprobante → recordatorio a los 5 min, luego cada 3 min, máximo 3 intentos → bot notifica al cliente que su pedido queda pendiente
- **Efectivo:** bot notifica al admin con datos del pedido para recibir el pago → admin confirma con botón "Confirmado"
- **En las tres formas de pago:** si hay error → admin presiona "Error en pago" → bot notifica al cliente para que corrija

### Datos bancarios
- Banco Pichincha — Cuenta ahorro: 2209790808 — Titular: Francia Ávila
- Bancos aceptados: Produbanco, Banco Guayaquil, Banco Pichincha
- Solo si transfiere desde Guayaquil o Produbanco: enviar cédula 0906462627

### Proceso de despacho
- Admin confirma pago → bot envía Orden de Despacho al empleado disponible
- Bot insiste al empleado cada 5 min hasta confirmar despacho
- Empleado confirma → bot avisa al cliente

### Proceso de delivery (módulo pendiente)
- Solo después de confirmar pago
- Primera vez: bot pide al cliente que envíe nombre, datos de facturación, dirección física con referencia y ubicación de Telegram
- Bot envía datos del pedido a delivery disponible → delivery acepta con botón y envía precio
- Bot envía al cliente los datos del delivery (tipo de vehículo, placa, nombre, ubicación Telegram) y el precio a pagar
- Pago del delivery: al contado o transferencia al recibir el pedido

### Post-pedido
- Cliente confirma recepción conforme
- Cliente evalúa: delivery, empleado, producto (preguntas cerradas)
- Cliente puede hacer reseñas y sugerencias
- Bot guarda todo para sugerencias futuras

---

## MENÚ COMPLETO DE PRODUCTOS

### MICHELADAS CLÁSICAS
- Tradicional Pequeña: cerveza + mango + grosella + ciruela + maracuyá — $3.00
- Tradicional Grande — $4.50

### MICHELADAS ESPECIALES ($3.50 c/u)
- Rusa: cerveza + mango + grosella + ciruela + naranja + vodka
- Glacial: cerveza + mango + grosella + ciruela + naranja + menta
- Luna Azul: cerveza + mango + grosella + ciruela + maracuyá + curaçao azul
- Luna Morada: cerveza + mango + grosella + ciruela + maracuyá + uva + tequila

### MICHELADA SIN ALCOHOL — $2.50

### GRANIZADOS NATURALES
- Pequeño 10oz — $1.50 | Mediano 12oz — $2.00 | Grande 14oz — $2.50
- Sabores: Coco, Fresa, Mango, Piña, Maracuyá, Mora, Guanábana, Café, Chocolate, Tamarindo

### JUGOS NATURALES (14oz) — $1.25
- Sabores: Fresa, Mango, Piña, Maracuyá, Mora, Guanábana

### BATIDOS CON LECHE (14oz) — $1.50
- Sabores: Fresa, Mango, Piña, Mora, Guanábana, Mamey, Aguacate, Oreo

### BATIDOS CON YOGURT (14oz) — $1.50
- Sabores: Fresa, Mango, Piña, Mora, Guanábana, Mamey, Aguacate, Oreo

### BEBIDAS CALIENTES ($0.75 c/u)
- Café, Chocolate, Té

### EMPANADAS
- Hawaiana $1.00 | Pollo $1.00 | Carne $1.00 | Queso $0.75

### TOSTADAS
- Jamón $0.75 | Queso $0.75 | Mixta $1.25

### TIEMPOS DE PREPARACIÓN (procesos en paralelo)
- Granizado, jugo, batido: 3 min
- Primera michelada: 4 min, siguientes: 3 min
- Primera bebida caliente: 4 min, siguientes: 3 min
- Primera empanada: 5 min, siguientes: 2 min
- Primera tostada: 5 min, siguientes: 3 min
- Los procesos son en paralelo — calcular tiempo total considerando esto

---

## HORARIOS DEL LOCAL
- Lunes a Jueves: 14:00 - 22:00
- Viernes, Sábado y Feriados: 14:00 - 24:00
- Domingos: 14:00 - 22:00

---

## REGLAS DE SEGURIDAD DEL BOT
- El bot NO puede borrar ningún dato, todo queda grabado para auditoría
- Se guardan todas las conversaciones de todos los usuarios
- El bot NO da consejos ni órdenes a clientes, solo atiende pedidos
- El bot puede dar consejos técnicos SOLO a administradores
- El bot NO puede hacer mejoras sin autorización del admin técnico
- El bot puede transferir control al admin si el cliente lo pide

---

## MÓDULOS DESARROLLADOS

### 1. module_delivery.py
- Registro de repartidores disponibles
- Asignación automática al que tenga menos entregas pendientes
- Botón "Acepto" para que delivery confirme y envíe precio
- Seguimiento de entrega en tiempo real
- Evaluación del delivery por el cliente

### 2. module_reports.py
- Informes ejecutivos con dashboard (solo para admin negocio)
- KPIs: ventas por producto, por tipo de servicio, por empleado
- Análisis semanal y mensual de evaluaciones y sugerencias
- Costo de producción vs ventas
- Generación de archivos con fecha
- Envío por Telegram al admin

### 3. module_security.py
- Validación de roles en cada acción
- Anti-spam
- Gestión de sesiones
- Registro de auditoría

### 4. module_admin.py
- Gestión completa por chat de Telegram (sin panel web)
- CRUD de usuarios (clientes, delivery, empleados)
- CRUD de productos, precios, características
- Gestión de horarios
- Solo accesible para ROL_ADMIN_NEGOCIO y ROL_ADMIN_TECNICO

---

## REGLAS DE TRABAJO — MUY IMPORTANTE

### Lo que SIEMPRE debes hacer:
1. **Edita siempre el archivo existente** — nunca crees fix1.py, instalar_v2.py ni nada similar
2. **Dame el archivo completo** cuando modifiques código, listo para reemplazar
3. **Un problema = una sesión** — mantén el foco en un módulo a la vez
4. **Explica brevemente** qué cambiaste y por qué antes de dar el código
5. **Avisa si un cambio afecta otros módulos** para que yo los actualice también
6. tienes que tener claro que de cualquier problema específico que encuentro en las pruebas, siempre tienes que darme la corrección de tipo general, la IA debe considerar todos los posibles casos parecidos, no debe ser la corrección especifica solo para ese caso solamente, porque sino tendríamos que probar todos los posibles casos y poner respuestas para cada caso, eso ya no seria usar IA, eso seria como volver a hacerlo de la forma antigua con respuestas programadas. La IA debe estar atenta en todo momento de la conversación para responder todas las preguntas que se salgan del flujo y tener la capacidad de redirigir al cliente al flujo.

### Lo que NUNCA debes hacer:
1. ❌ Crear archivos nuevos tipo fix_algo.py o module_v2.py
2. ❌ Pedirme el archivo .env
3. ❌ Sugerir tecnología de pago (el presupuesto es $0)
4. ❌ Cambiar la arquitectura modular sin consultarme
5. ❌ Asumir que tienes el código actualizado — siempre pídeme el archivo si lo necesitas

### Cómo inicio cada sesión contigo:
- Te digo en qué módulo voy a trabajar
- Te describo el problema o lo que quiero mejorar
- Tú me das el archivo completo corregido/mejorado

---

## ESTADO ACTUAL DEL PROYECTO

- ✅ Bot funciona en Telegram
- ✅ IA mesero con Groq respondiendo
- ✅ Carrito de compras funcionando
- ✅ 3 tipos de servicio: bar / llevar / domicilio
- ✅ 3 métodos de pago: efectivo / transferencia / De Una!
- ✅ Sistema de recordatorios de comprobante
- ✅ Panel admin con botones en Telegram
- ✅ Base de datos de clientes
- ✅ Git configurado con historial de versiones
- ⚠️ Pedidos necesita ajustes menores
- ❌ module_delivery.py — falta crear
- ❌ module_reports.py — falta crear
- ✅ module_security.py
- ❌ module_admin.py — falta crear
