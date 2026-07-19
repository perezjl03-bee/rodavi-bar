# config.py — Configuración central del sistema RODAVI BAR
import os
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()

# ─────────────────────────────────────────────
# Directorio raíz del proyecto (donde vive este config.py)
# Esto garantiza que todas las rutas funcionen sin importar
# desde qué directorio se ejecute el bot.
# ─────────────────────────────────────────────
BASE_DIR = Path(__file__).resolve().parent

# Tokens y credenciales
TELEGRAM_TOKEN      = os.getenv('TELEGRAM_BOT_TOKEN')
GROQ_API_KEY        = os.getenv('GROQ_API_KEY')          # Sigue en uso para Whisper (voz)
ADMIN_CHAT_ID       = int(os.getenv('ADMIN_CHAT_ID'))     # Admin del negocio (acceso total)

# Datos bancarios
BANCO_PICHINCHA_CUENTA    = os.getenv('BANCO_CUENTA',  '2209790808')
BANCO_TITULAR             = os.getenv('BANCO_TITULAR', 'Francia Ávila')
CEDULA_PARA_OTROS_BANCOS  = os.getenv('BANCO_CEDULA',  '0906462627')
BANCOS_ACEPTADOS          = ['Produbanco', 'Banco Guayaquil', 'Banco Pichincha']

# ─────────────────────────────────────────────
# Rutas del sistema — todas ABSOLUTAS
# ─────────────────────────────────────────────
DB_PATH           = str(BASE_DIR / 'data'  / 'rodavi.db')
# MENU_PATH eliminado — el menú se gestiona 100% desde la BD (productos_config).
COMPROBANTES_PATH = str(BASE_DIR / 'data'  / 'comprobantes')
REPORTS_PATH      = str(BASE_DIR / 'reports')
MEDIA_PATH        = str(BASE_DIR / 'media' / 'menu_images') + os.sep

# ─────────────────────────────────────────────
# PROVEEDOR DE IA — CHAT DEL MESERO
#
# AI_PROVIDER = 'groq'
#   → usa el SDK nativo de Groq (api.groq.com). Cuotas gratuitas más
#     limitadas en tokens/día para llama-3.3-70b-versatile.
#
# AI_PROVIDER = cualquier otro valor (ej: 'gemini', 'deepseek', 'openrouter')
#   → usa un cliente GENÉRICO compatible con la librería `openai`, apuntando
#     a AI_BASE_URL con la clave AI_API_KEY y el modelo AI_MODEL.
#     El código en module_ai_waiter.py NO está acoplado a ningún proveedor
#     específico — funciona con cualquiera que exponga un endpoint
#     /chat/completions compatible (DeepSeek, Google Gemini, OpenRouter, etc).
#     Para cambiar de proveedor en el futuro: solo se editan estas 3
#     variables en el .env, sin tocar código.
#
# PROVEEDOR ACTIVO (desde julio 2026): Google Gemini — gemini-2.5-flash,
# vía su endpoint OpenAI-compatible. Free tier: ~1500 solicitudes/día,
# sin tarjeta de crédito. Motivo del cambio: Groq (llama-3.3-70b-versatile)
# agotaba su cupo de 100,000 tokens/día en 2-3 pedidos; OpenRouter con
# modelo gratuito compartido (Gemma) sufría rate-limits constantes.
# Ver INTEGRACIONES.md para el historial de proveedores.
#
# NOTA IMPORTANTE: La transcripción de VOZ (Whisper) SIEMPRE usa Groq —
#       tiene cuota de audio separada (100 min/día gratis) que NO comparte
#       tokens con el chat. GROQ_API_KEY sigue siendo necesaria para la
#       voz sin importar qué proveedor de chat esté activo en AI_PROVIDER.
# ─────────────────────────────────────────────
AI_PROVIDER  = os.getenv('AI_PROVIDER', 'gemini')

# Cliente genérico compatible con OpenAI — usado cuando AI_PROVIDER != 'groq'
AI_API_KEY   = os.getenv('AI_API_KEY')
AI_BASE_URL  = os.getenv('AI_BASE_URL', "https://generativelanguage.googleapis.com/v1beta/openai/")
AI_MODEL     = os.getenv('AI_MODEL', 'gemini-2.5-flash')

# Groq — modelo de fallback opcional para chat, y modelo fijo para Whisper (voz)
GROQ_MODEL = os.getenv('GROQ_MODEL', 'llama-3.3-70b-versatile')

# Tiempos de espera (en segundos)
PAGO_ESPERA_INICIAL   = 300   # 5 min antes del primer recordatorio de comprobante
PAGO_RECORDATORIO     = 180   # 3 min entre recordatorios
PAGO_MAX_INTENTOS     = 3     # Máximo de recordatorios antes de dejar el pedido pendiente
DESPACHO_RECORDATORIO = 300   # 5 min para recordarle al empleado que despache

# Roles de usuario
ROL_CLIENTE       = 'cliente'
ROL_DELIVERY      = 'delivery'
ROL_EMPLEADO      = 'empleado'
ROL_ADMIN_NEGOCIO = 'admin_negocio'   # Acceso total: pagos, pedidos, reportes, sistema
