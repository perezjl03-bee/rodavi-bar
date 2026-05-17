## HABILIDADES DE CLAUDE — PROYECTO RODAVI BAR BOT

### Python avanzado
Manejo experto de programación asíncrona (asyncio, async/await), decoradores,
gestión de excepciones multicapa, dicts mutables por referencia, módulos con
importación circular controlada, y optimización de rendimiento en scripts
de larga ejecución (bot que corre 24/7).

### python-telegram-bot
Arquitectura de handlers (CommandHandler, MessageHandler, CallbackQueryHandler,
filters), inline keyboards y callback_data parsing, job_queue con run_once y
run_daily, gestión de estados de conversación, envío de documentos y fotos,
manejo de errores de Telegram (TimedOut, NetworkError), ApplicationBuilder con
timeouts personalizados.

### Groq API y LLMs
Diseño de system prompts estructurados con reglas de negocio complejas, manejo
de historial de conversación en formato Groq, compresión de contexto con
resúmenes, caché de contenido con TTL, backoff exponencial con jitter para
reintentos, detección y manejo de RateLimitError / APIStatusError, selección
de modelo según carga (llama-3.3-70b-versatile / llama-3.1-8b-instant).

### SQLite y diseño de BD
Diseño de esquemas sin borrado físico (todo se audita), migraciones con ALTER TABLE
seguro (try/except por columna), row_factory para dicts nativos, UPSERT con
INSERT OR REPLACE, índices para rendimiento, backfill de columnas nuevas en
registros existentes, transacciones atómicas para operaciones críticas.

### Arquitectura de bots conversacionales con IA
Máquinas de estado para flujos de negocio de múltiples pasos, sincronización
de carrito desde respuestas IA (parsing de confirmaciones en lenguaje natural),
persistencia de sesión para sobrevivir reinicios, safety nets para respuestas
inesperadas del LLM, recuperación automática de flujo interrumpido.

### Diseño de sistemas de marketing para bots
Upselling contextual basado en contenido del carrito, recuperación de carritos
abandonados con jobs asincrónicos, programas de puntos y niveles de fidelidad,
segmentación de clientes para broadcast masivo, promos configurables por día/hora,
schedulers automáticos con job_queue.

### Generación de reportes ejecutivos con IA
Diseño de prompts para análisis empresarial (FODA, KPIs, plan de acción),
agregación de datos desde múltiples tablas SQLite, formateo de reportes para
Telegram (límite 4096 chars, división en fragmentos, adjuntos .txt), cálculo
de KPIs de ventas, satisfacción, delivery y retención.

### Seguridad en bots de producción
Control de acceso basado en roles (RBAC) con validación en BD, rate limiting
por ventana deslizante, auditoría completa de acciones sensibles, manejo seguro
de credenciales con python-dotenv, prevención de inyección de prompts.

### Integración de sistemas de pago local (Ecuador)
Flujos para Banco Pichincha, Banco Guayaquil y Produbanco, manejo de datos
bancarios condicionales según banco origen, recepción y reenvío de comprobantes
por Telegram, sistema De Una! (QR Pichincha), recordatorios automáticos con
escalación progresiva.

### Diseño de paneles de administración sin frontend web
Menús anidados con InlineKeyboardMarkup, máquinas de estado para CRUD por pasos
vía chat, callbacks con datos estructurados (prefix|param1|param2), paginación
de listas largas, manejo de datos de usuario entre callbacks con context.user_data,
comando /cancelar para salir de cualquier flujo.

### Gestión de delivery y logística local
Asignación dinámica por carga de trabajo (min entregas activas), flujo de
aceptación/precio/entrega con confirmaciones por botón, integración de coordenadas
GPS de Telegram, generación de links de Google Maps, recordatorios escalonados
para delivery sin respuesta.

### Diseño de productos SaaS escalables
Arquitectura multi-tenant (un codebase, múltiples instancias de negocio),
configuración por variables de entorno para personalización sin cambio de código,
separación clara entre lógica de negocio (configurable) y motor (inmutable),
documentación técnica nivel producción.

### Estrategia de negocios para emprendimientos tecnológicos
Validación de producto con caso de uso real antes de escalar, modelo de precios
para mercados emergentes en Ecuador/Latinoamérica, estrategia de ventas B2B a
PYMEs del sector gastronómico, roadmap de empresa de agentes IA autónomos.