1. Promociones por día de la semana (esquema v3, vigente desde 2026-07-07)

Día|Promo|Precio|
Lunes|Empanada de Queso + Café|$1.25|
Martes|Empanada de Verde de Pollo + Batido con leche|$2.00
Miércoles|3 Granizados Pequeños (sabor libre)|$4.50|
Jueves|Tostada Mixta + Jugo Natural|$2.25|
Viernes y Sábado|Combo Rodavi: 1 Michelada Tradicional + 3 Empanadas de Verde de Guariche|$4.75|
Domingo|Happy Hour 14:00-16:00: 2 Granizados + Galleta|$3.00|

El descuento se calcula automáticamente comparando precio normal vs. precio combo, y se muestra en el resumen final del pedido como línea separada ("Descuento Promo del día"). La IA menciona la promo activa al mostrar el menú o al confirmar el primer ítem del pedido — una sola vez por sesión.

2. Promociones de fecha especial (agregadas 2026-07-08)
Fecha|Promo|Detalle|
10-14 feb💘 |Combo Enamorados2 cócteles (Margarita/Mojito/Daiquiri) + 1 Empanada Guariche — |$7.50|Vie-Dom, 
2do domingo de mayo👩‍👧 |Detalle para Mamá|Granizado o Michelada Sin Alcohol gratis en pedidos $6+|Vie-Dom, 
3er domingo de junio👨 |Combo Papá Campeón|Michelada Tradicional Grande + Empanada Guariche — $5.25
20-31 dic🎉 |Brindis RODAVI20% OFF en Micheladas Especiales, Piña Colada y Laguna Azul

Las fechas de Día de la Madre/Padre se calculan dinámicamente cada año (no están fijas en la BD), así que no necesitan mantenimiento anual. Si coinciden con una promo semanal normal, la de fecha especial tiene prioridad.

3. Upselling directo (venta cruzada)
Reglas automáticas que sugieren un producto complementario después de que el cliente confirma un ítem — máximo 1 sugerencia por turno, cada regla se muestra una sola vez por sesión:

Empanada/tostada sin bebida → sugiere jugo natural
Michelada o granizado sin comida → sugiere Empanada de Verde de Guariche (producto que José quiere posicionar como el más vendido)
Bebida caliente sin tostada → sugiere empanada
Cóctel sin comida → sugiere empanada/tostada
Michelada Tradicional Pequeña → sugiere upgrade a Grande
Respaldo genérico: si nada más aplica, empuja la Empanada de Guariche

4. Recuperación de carrito abandonado
Si el cliente confirma ítems pero no completa el pedido en 15 minutos, recibe un mensaje con una Tostada de Queso gratis de incentivo — máximo 1 por cliente por día.
5. Programa de fidelidad (puntos y niveles)

1 punto por cada $1 gastado, más bonus según nivel al confirmar el despacho.
Niveles por número de pedidos: 🌱 Nuevo (0-4) · ⭐ Regular (5-14, +5 pts) · 🌟 Frecuente (15-29, +10 pts, 5% descuento próximo pedido) · 👑 VIP (30+, +15 pts, 10% descuento permanente + regalo mensual).
Recompensas por hitos: pedido #10, #20, #30, #50 (granizado gratis, michelada gratis, 15% descuento, pedido gratis hasta $10).
Notificación automática al subir de nivel, al cliente y al admin.

6. Sorteo mensual (agregado 2026-07-08)

Cada pedido completado suma tickets según el nivel del cliente en ese momento: Nuevo=1, Regular=2, Frecuente=3, VIP=5.
Sorteo ponderado (más tickets = más chance, pero cualquiera puede ganar) — automático el último día del mes a las 21:00, o manual desde el panel.
Premio: pedido gratis hasta $5.00, con código de canje (RODAVI-YYYYMM-XXXXX) que el admin valida manualmente.
Panel: /admin → 📢 Marketing → 🎟️ Sorteo del mes muestra ranking, participantes, y botón para sortear o marcar canjeado.

7. Broadcast (mensajes masivos)

Manual: desde el panel, elige segmento (todos / frecuentes / nuevos / inactivos / VIP) y escribe el mensaje.
Automático — promo de viernes: cada viernes 16:00, envía la promo del fin de semana a clientes frecuentes.
Automático — promo semanal aleatoria (agregado 2026-07-08): cada domingo a las 20:00 se sortean 2 días de la semana siguiente (entre martes y sábado) y a las 15:30 de esos días se envía la promo del día al segmento "frecuentes" — para que no se sienta mecánico ni repetitivo.

8. Panel de administración de marketing
/admin → 📢 Marketing centraliza todo: activar/desactivar promociones, gestionar el sorteo, enviar broadcasts, ver historial de broadcasts, top 10 clientes, y estadísticas generales (niveles, puntos en circulación, ventas, recuperaciones enviadas).
