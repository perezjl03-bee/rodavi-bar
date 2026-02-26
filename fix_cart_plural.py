
import sys
sys.path.insert(0, "C:/rodavi_bar_bot")

content = open("C:/rodavi_bar_bot/modules/module_cart.py","r",encoding="utf-8").read()

# Mejorar deteccion de cantidades y plurales en detectar_items_en_mensaje
old = """            if nombre_norm in texto_norm:
                patron_cantidad = r"(\\d+|un|una|uno|dos|tres|cuatro|cinco)\\s+" + re.escape(nombre_norm)
                m = re.search(patron_cantidad, texto_norm)
                cantidad = 1
                if m:
                    cant_txt = m.group(1)
                    try:
                        cantidad = int(cant_txt)
                    except:
                        cantidad = NUMEROS.get(cant_txt, 1)"""

new = """            # Tambien buscar con plural (tostada mixta -> tostadas mixtas)
            nombre_plural = nombre_norm + "s"
            nombre_plural2 = nombre_norm[:-1] + "as" if nombre_norm.endswith("a") else nombre_norm + "s"
            coincide = (nombre_norm in texto_norm or
                        nombre_plural in texto_norm or
                        nombre_plural2 in texto_norm)
            if coincide:
                patron_cantidad = r"(\\d+|un|una|uno|dos|tres|cuatro|cinco)\\s+(?:" + re.escape(nombre_norm) + r"|" + re.escape(nombre_plural) + r")"
                m = re.search(patron_cantidad, texto_norm)
                cantidad = 1
                if m:
                    cant_txt = m.group(1)
                    try:
                        cantidad = int(cant_txt)
                    except:
                        cantidad = NUMEROS.get(cant_txt, 1)"""

if old in content:
    content = content.replace(old, new)
    print("Deteccion plural/cantidad actualizada OK")
else:
    print("AVISO: texto no encontrado, revisando...")
    # Buscar patron alternativo
    idx = content.find("if nombre_norm in texto_norm:")
    if idx >= 0:
        print("Encontrado en linea alternativa - revision manual necesaria")
    else:
        print("No encontrado")

open("C:/rodavi_bar_bot/modules/module_cart.py","w",encoding="utf-8").write(content)
print("module_cart.py guardado")
