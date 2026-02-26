
import sys
sys.path.insert(0, "C:/rodavi_bar_bot")

content = open("C:/rodavi_bar_bot/modules/module_cart.py", "r", encoding="utf-8").read()

# Fix 1: "te" solo debe coincidir como palabra completa precedida de "un/una"
old = '    {"nombres": ["te"], "precio": 0.75, "categoria": "bebida_caliente", "sabor": False},'
new = '    {"nombres": ["un te", "una te", "te caliente"], "precio": 0.75, "categoria": "bebida_caliente", "sabor": False},'
content = content.replace(old, new)

# Fix 2: "cafe" solo como palabra completa con contexto
old = '    {"nombres": ["cafe"], "precio": 0.75, "categoria": "bebida_caliente", "sabor": False},'
new = '    {"nombres": ["un cafe", "una cafe", "cafe caliente", "cafe"], "precio": 0.75, "categoria": "bebida_caliente", "sabor": False},'
content = content.replace(old, new)

open("C:/rodavi_bar_bot/modules/module_cart.py", "w", encoding="utf-8").write(content)
print("module_cart.py actualizado OK")
