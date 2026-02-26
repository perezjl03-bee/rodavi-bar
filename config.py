# config.py — Configuración central del sistema RODAVI BAR
import os
from dotenv import load_dotenv

load_dotenv()

# Tokens y credenciales
TELEGRAM_TOKEN = os.getenv('TELEGRAM_BOT_TOKEN')
GROQ_API_KEY = os.getenv('GROQ_API_KEY')
ADMIN_CHAT_ID = int(os.getenv('ADMIN_CHAT_ID'))
ADMIN_TECH_CHAT_ID = int(os.getenv('ADMIN_TECH_CHAT_ID'))

# Datos bancarios
BANCO_PICHINCHA_CUENTA = os.getenv('BANCO_CUENTA', '2209790808')
BANCO_TITULAR = os.getenv('BANCO_TITULAR', 'Francia Ávila')
CEDULA_PARA_OTROS_BANCOS = os.getenv('BANCO_CEDULA', '0906462627')
BANCOS_ACEPTADOS = ['Produbanco', 'Banco Guayaquil', 'Banco Pichincha']

# Rutas del sistema
DB_PATH = 'data/rodavi.db'
MENU_PATH = 'data/menu.json'
COMPROBANTES_PATH = 'data/comprobantes/'
REPORTS_PATH = 'reports/'
MEDIA_PATH = 'media/menu_images/'

# Modelo IA
GROQ_MODEL = 'llama-3.1-8b-instant'

# Tiempos de espera (en segundos)
PAGO_ESPERA_INICIAL = 300     # 5 min antes del primer recordatorio
PAGO_RECORDATORIO = 180       # 3 min entre recordatorios
PAGO_MAX_INTENTOS = 3         # Máximo de recordatorios de pago
DESPACHO_RECORDATORIO = 300   # 5 min para recordar al despachador

# Roles de usuario
ROL_CLIENTE = 'cliente'
ROL_DELIVERY = 'delivery'
ROL_EMPLEADO = 'empleado'
ROL_ADMIN_NEGOCIO = 'admin_negocio'
ROL_ADMIN_TECNICO = 'admin_tecnico'