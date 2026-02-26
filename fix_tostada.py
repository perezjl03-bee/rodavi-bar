content = open("C:/rodavi_bar_bot/modules/module_cart.py","r",encoding="utf-8").read()
content = content.replace(
    '{"nombres": ["tostada mixta"], "precio": 1.25, "categoria": "tostada", "sabor": False},',
    '{"nombres": ["tostada mixta", "mixta"], "precio": 1.25, "categoria": "tostada", "sabor": False},'
)
content = content.replace(
    '{"nombres": ["tostada de jamon", "tostada jamon"], "precio": 0.75, "categoria": "tostada", "sabor": False},',
    '{"nombres": ["tostada de jamon", "tostada jamon", "jamon"], "precio": 0.75, "categoria": "tostada", "sabor": False},'
)
content = content.replace(
    '{"nombres": ["tostada de queso", "tostada queso"], "precio": 0.75, "categoria": "tostada", "sabor": False},',
    '{"nombres": ["tostada de queso", "tostada queso"], "precio": 0.75, "categoria": "tostada", "sabor": False},'
)
open("C:/rodavi_bar_bot/modules/module_cart.py","w",encoding="utf-8").write(content)
print("OK")
