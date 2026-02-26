content = open("C:/rodavi_bar_bot/modules/module_cart.py","r",encoding="utf-8").read()
content = content.replace(
    '{"nombres": ["un te", "una te", "te caliente"]',
    '{"nombres": ["te caliente", "un te", "una te", "quiero un te", "tomar un te"]'
)
content = content.replace(
    '{"nombres": ["un cafe", "una cafe", "cafe caliente", "cafe"]',
    '{"nombres": ["cafe caliente", "un cafe", "quiero un cafe", "cafe"]'
)
# Normalizar nombre al guardar: quitar prefijo "un/una"
import re
old = "            nombre_display = producto[\"nombres\"][0].title()"
new = """            nombre_raw = producto["nombres"][0]
            import re as _re
            nombre_display = _re.sub(r'^(un|una)\\\\s+', '', nombre_raw, flags=_re.IGNORECASE).strip().title()"""
content = content.replace(old, new)
open("C:/rodavi_bar_bot/modules/module_cart.py","w",encoding="utf-8").write(content)
print("Fix 1 OK")
