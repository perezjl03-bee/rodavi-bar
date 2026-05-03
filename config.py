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
GROQ_API_KEY        = os.getenv('GROQ_API_KEY')
ADMIN_CHAT_ID       = int(os.getenv('ADMIN_CHAT_ID'))       # Admin del negocio (acceso total)

# Datos bancarios
BANCO_PICHINCHA_CUENTA    = os.getenv('BANCO_CUENTA',  '2209790808')
BANCO_TITULAR             = os.getenv('BANCO_TITULAR', 'Francia Ávila')
CEDULA_PARA_OTROS_BANCOS  = os.getenv('BANCO_CEDULA',  '0906462627')
BANCOS_ACEPTADOS          = ['Produbanco', 'Banco Guayaquil', 'Banco Pichincha']

# ─────────────────────────────────────────────
# Rutas del sistema — todas ABSOLUTAS
# FIX: antes eran relativas y fallaban si el bot se ejecutaba
# desde una carpeta distinta a C:\rodavi_bar_bot\
# ─────────────────────────────────────────────
DB_PATH           = str(BASE_DIR / 'data'  / 'rodavi.db')
# MENU_PATH eliminado — el menú se gestiona 100% desde la BD (productos_config).
# El archivo data/menu.json se conserva como respaldo histórico pero ya no se lee.
COMPROBANTES_PATH = str(BASE_DIR / 'data'  / 'comprobantes')
REPORTS_PATH      = str(BASE_DIR / 'reports')
MEDIA_PATH        = str(BASE_DIR / 'media' / 'menu_images') + os.sep

# Modelo IA
# GROQ_MODEL = 'llama-3.1-8b-instant'
GROQ_MODEL = 'llama-3.3-70b-versatile'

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
