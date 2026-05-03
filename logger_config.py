# logger_config.py — Configuración central de logging — RODAVI BAR
#
# PROPÓSITO: único lugar donde se configura el sistema de logs del bot.
# Todos los módulos hacen:
#     import logging
#     logger = logging.getLogger(__name__)
# Y este archivo garantiza que todos los loggers compartan la misma
# configuración sin que nadie tenga que llamar a basicConfig().
#
# USO:
#     # En main_bot.py, UNA VEZ al inicio:
#     from logger_config import setup_logging
#     setup_logging()
#
# NIVELES:
#     DEBUG   → detalles de carrito, sincronización, caché  (solo en archivo)
#     INFO    → flujo normal del bot, pedidos, pagos         (consola + archivo)
#     WARNING → situaciones recuperables, fallbacks, typos   (consola + archivo)
#     ERROR   → errores de BD, Groq, Telegram                (consola + archivo)
#
# ARCHIVOS:
#     logs/rodavi_bot.log         → log completo rotatorio (DEBUG+)
#     logs/rodavi_bot_errors.log  → solo errores (ERROR+)

import logging
import logging.handlers
import os
from pathlib import Path

# ─────────────────────────────────────────────
# CONSTANTES
# ─────────────────────────────────────────────

LOG_DIR        = Path(__file__).resolve().parent / "logs"
LOG_FILE       = LOG_DIR / "rodavi_bot.log"
LOG_FILE_ERR   = LOG_DIR / "rodavi_bot_errors.log"

# Rotación: 5 MB por archivo, máximo 5 archivos de respaldo
MAX_BYTES      = 5 * 1024 * 1024   # 5 MB
BACKUP_COUNT   = 5

# Formato completo para archivo: timestamp + nivel + módulo + mensaje
FMT_FILE = "%(asctime)s [%(levelname)-8s] %(name)s: %(message)s"
DATEFMT  = "%Y-%m-%d %H:%M:%S"

# Formato compacto para consola: solo nivel + módulo corto + mensaje
FMT_CONSOLE = "[%(levelname)s] %(name)s: %(message)s"

# Módulos de terceros cuyo nivel se eleva para reducir ruido
_MODULOS_SILENCIAR = [
    "httpx",
    "telegram",
    "telegram.ext",
    "telegram.bot",
    "apscheduler",
    "groq",
    "httpcore",
]


def setup_logging(nivel_consola: str = "INFO",
                  nivel_archivo:  str = "DEBUG") -> None:
    """
    Configura el sistema de logging del bot.

    Parámetros:
        nivel_consola : nivel mínimo para mostrar en pantalla (default INFO)
        nivel_archivo : nivel mínimo para guardar en archivo (default DEBUG)

    Crea dos handlers:
        1. ConsoleHandler  — INFO+  — muestra en pantalla durante ejecución
        2. RotatingFile    — DEBUG+ — guarda todo en logs/rodavi_bot.log
        3. RotatingFile    — ERROR+ — guarda errores en logs/rodavi_bot_errors.log

    Se puede llamar múltiples veces; la segunda llamada es un no-op gracias
    al check de handlers en el root logger.
    """
    root = logging.getLogger()

    # Evitar configurar dos veces (doble llamada en tests o reloads)
    if root.handlers:
        return

    root.setLevel(logging.DEBUG)   # el filtro real lo pone cada handler

    # Crear carpeta de logs si no existe
    LOG_DIR.mkdir(parents=True, exist_ok=True)

    # ── 1. Handler de consola ─────────────────────────────────────────────
    console = logging.StreamHandler()
    console.setLevel(getattr(logging, nivel_consola.upper(), logging.INFO))
    console.setFormatter(logging.Formatter(FMT_CONSOLE))
    root.addHandler(console)

    # ── 2. Handler de archivo rotatorio — todos los niveles ───────────────
    archivo = logging.handlers.RotatingFileHandler(
        LOG_FILE,
        maxBytes=MAX_BYTES,
        backupCount=BACKUP_COUNT,
        encoding="utf-8",
    )
    archivo.setLevel(getattr(logging, nivel_archivo.upper(), logging.DEBUG))
    archivo.setFormatter(logging.Formatter(FMT_FILE, datefmt=DATEFMT))
    root.addHandler(archivo)

    # ── 3. Handler de archivo solo errores ────────────────────────────────
    errores = logging.handlers.RotatingFileHandler(
        LOG_FILE_ERR,
        maxBytes=MAX_BYTES,
        backupCount=BACKUP_COUNT,
        encoding="utf-8",
    )
    errores.setLevel(logging.ERROR)
    errores.setFormatter(logging.Formatter(FMT_FILE, datefmt=DATEFMT))
    root.addHandler(errores)

    # ── Silenciar librerías de terceros ruidosas ──────────────────────────
    for modulo in _MODULOS_SILENCIAR:
        logging.getLogger(modulo).setLevel(logging.WARNING)

    logging.info("Sistema de logging inicializado — "
                 f"consola={nivel_consola} archivo={nivel_archivo} "
                 f"logs={LOG_DIR}")


def get_logger(nombre: str) -> logging.Logger:
    """
    Atajo para obtener un logger con nombre.
    Equivalente a logging.getLogger(nombre), pero más explícito.

    Uso en módulos:
        from logger_config import get_logger
        logger = get_logger(__name__)
    """
    return logging.getLogger(nombre)
