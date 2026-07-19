El nombre del negocio es RODAVI BAR
El negocio es un emprendimiento nuevo que se quiere impulsar diferenciándolo con el buen
sabor de los productos y tecnología informática en atención al cliente.
Actualmente tiene ventas mensuales brutas de $240, se quiere que las ventas se disparen
especialmente las que son para llevar y a domicilio en un tiempo estimado de 6 meses.
Solo trabajan la esposa y el dueño, si hace falta en el futuro tendrían que contratar personal considerando el sueldo básico en Ecuador y los beneficios de ley.


El usuario cliente envía un mensaje de texto o voz al número Telegram del bar.
El bot tiene que tener guardado el número y nombre del cliente, y responder siempre al inicio de la conversacion con un saludo de bien venida con el nombre del cliente, si no sabe el nombre entonces preguntarle la primera vez, y preguntar al cliente si desea ver el menú de productos, si dice sí, entonces le envía el menú con nombre del producto y precios.
El bot tiene que mantener la conversacion con frases cortas y tener actitud cordial, jovial y juvenil, y usar emoticones.
El bot atiende al cliente con IA generativa mediante conversación normal como un mesero profesional, resuelve todas las inquietudes respecto a los productos especialmente cuando el cliente pida informacion sobre un producto específico debe mostrarle: imagen, nombre, precio y características de ese producto específico. Si ya es cliente le puede hacer sugerencias según
sus preferencias o los más vendidos, productos nuevos, promociones o sugerencias de combinaciones, el cliente puede escoger uno o varios productos y hacer su pedido con mensaje de texto o voz.
El bot le pide confirmación enviándole en mensaje de texto: cantidad, detalle, valor total por producto, valor total del pedido y tiempo estimado de despacho, pregunta si es correcto o si desea hacer algún cambio o agregar algo más y continúa atendiendo hasta que confirme.
Después de que el cliente confirma que no va a añadir mas productos a su pedido el bot pregunta amablemente si quiere que se le despache a domicilio, para llevar o, en el bar, dependiendo de esto le informa al cliente la forma de pago:

Si es para servirse en el bar el pago puede ser: en efectivo, por transferencia, o pago “De Una!” (del Banco Pichincha).
Si es para llevar o a domicilio el pago es solo por transferencia bancaria.

En el pago en efectivo el bot le pide amablemente al cliente que pague al administrador del negocio. 
En el pago por transferencia y "De Una!", en ambos casos, el bot le pide amablemente al cliente que tiene que enviar el comprobante de pago.

El bot envia un mensaje al cliente que recibio el comprobante y que se esta verificando el pago.

En el pago en efectivo el bot envía un mensaje al administrador del negocio con el número de orden, detalle, forma de pago, y valor del pedido pidiéndole que confirme que ha recibido el pago, presionando un boton “Confirmado”.
En el pago por transferencia o “De Una!” el bot recibe el comprobante de pago y lo re envía al administrador del negocio con el número de orden, detalle, forma de pago, y valor del pedido, para que confirme que el valor del pedido está correctamente cancelado presionando un boton “Confirmado”.
Después de 5 minutos de que el cliente haya confirmado el pedido y no haya enviado el comprobante de transferencia, el bot debe insistir cada 3 minutos pidiendo amablemente que le envíe el comprobante de transferencia. Si después de 3 intentos no recibe el comprobante de transferencia el bot le informa amablemente al cliente que su pedido está pendiente y no seguir insistiendo. Si hay un error en el pago el administrador del negocio presiona el boton “Error en el pago” el bot informa al cliente para que corrija o se comunique con el administrador del negocio.

Una vez que el admin confirma que el pago es correcto presiionando un boton, el bot informa al cliente que el pago ha sido verificado y se le informará cuando el pedido va en camino.

Solo si está verificado que el pago es correcto el bot pide los datos para el delivery.
La primera vez que el cliente pide a domicilio debe enviar en el chat de Telegram su nombre, datos para facturación, su dirección física con alguna referencia y la ubicación de Telegram para enviarle su pedido. Si es la segunda o mas que hace un pedido el bot debe tener guardada esa informacion, y solo preguntar al cliente si le envia el pedido a la misma direccion o a otro domicilio, debe guardar todos los domicilios del cliente como domicilio 1, domicilio 2, etc. 

Luego el bot selecciona un delivery que esté en estado disponible. Le envía los datos del pedido a entregar: detalles del pedido, direccion con referencias y ubicacion de google,
El delivery tiene que responder el mensaje presionando un boton “Acepto” la entrega y qué precio que va a cobrar.

El bot envía la Orden de Despacho (OD) con los datos del pedido y el número de orden al Telegram de un empleado de despacho que esté con menos órdenes pendientes de procesar en ese momento para que la procese y despache.
El bot debe insistirle al empleado de despacho cada 5 minutos con un mensaje diciendo que está esperando la confirmación de despacho con el número de la orden que está en espera.
Cuando la orden está lista el despachador informa al bot para que éste informe al cliente que se acerque a la barra a retirar su pedido si se va a servir en el bar, o al delivery que lo va a llevar. 

Si es a domicilio el bot envía al cliente en mensaje de texto que su orden está lista con el número de orden, detalles de la orden y los datos del delivery (tipo de vehículo, placa, nombre de la persona) y el valor que tiene que pagar al delivery cuando reciba el pedido, tiene que ser en efectivo o por transferencia bancaria, para que esté pendiente de la llegada de su pedido.
Una vez entregado el pedido el delivery tiene que confirmar que ya entregó el pedido presionando un boton.

En todos los casos el cliente debe confirmar que recibió conforme, recibió inconforme, o no recibió su pedido y evaluar al delivery, al empleado que lo atendió (si es en el bar) y al producto, de acuerdo a los kpi de eficiencia y productividad con preguntas cerradas concretas, también puede hacer reseñas y/o sugerencias.
El bot se despide amablemente del cliente esperando que vuelva pronto, dejandole la instruccion de como iniciar un nuevo pedido y termina la conversacion.

El administrador tiene que recibir cada lunes una lista semanal de tareas diarias con un check de realizado y un campo de texto para que el administrador describa lo que sucedio al realizar la tarea que sean recomendadas en base al analisis de los reportes del bot, para que despues sirvan como parte de la evaluación de la gestion del negocio. Por ejemplo: Reponer los productos que se agotaron: granizado de mango y coco. Haz el cierre de caja diario. Con el presupuesto que tenemos pon anuncios en redes sociales. haz un anuncio para mejorar las ventas de tal producto. necesitammos otro despachador, necesitamos otro delivery, Cambiar o implementar alguna función en el sistema para mejorar la eficiencia del servicio. etc.

El bot debe guardar toda la información que el cliente genera para sugerir productos en cada nuevo pedido, tambien la información del negocio para hacer segguimiento y evaluacion del crecimiento del negocio
El bot debe analizar las evaluaciones y sugerencias por semana y por mes e informar con recomendaciones y plan de acción para mejorar el bot y el servicio al administrador del negocio en archivo con fecha.
En cualquier momento o por periodos El bot entregará informes ejecutivos con dashboard en archivo con fecha, sólo al usuario administrador del negocio mediante mensajes en el chat de Telegram de: costo de producción, ventas por producto, ventas en el bar, ventas para
llevar, ventas a domicilio, ventas por empleado y otros informes importantes para la gestión del negocio, y los kpi importantes en función de eficiencia y productividad.

El bot a través del chat de Telegram tiene que permitir el ingreso de datos, actualización y eliminación  de los siguientes usuarios:
Clientes del bar sin permisos de administrador, solo hacen compras.
Delivery sin permisos de administrador, solo hacen entregas.
Administrador del negocio con permiso para gestionar lo concerniente al negocio: horarios, productos(precios, caracteristicas), usuarios, reportes. Todo a través del chat de Telegram.
Empleado que procesa, atiende al cliente y despacha productos, no tiene permiso de administrador.

Todos los usuarios interactúan con el bot sólo en el chat de su Telegram personal.
El bot no puede borrar nada, y debe quedar grabado todas las conversaciones de todos los usuarios para auditoría. El bot no puede dar consejos ni órdenes de ningún tipo a ningun usuario, sólo lo que respecta a su función de atención al cliente, y sugerir los productos del bar de acuerdo a las preferencias del usuario cliente.
El bot si puede dar consejos técnicos únicamente al usuario administrador del negocio de acuerdo al rol que desempeña y los informes enviados.
El bot puede hacer recomendaciones de mejoras de acuerdo a las nuevas tendencias tecnológicas, pero no puede hacer mejoras sin autorización del administrador del negocio.
Solo el administrador del negocio puede gestionar usuarios, empleados, horarios, productos, por mensaje de texto (ingresar, eliminar, actualizar).
El bot debe tener todas las seguridades necesarias recomendadas por los expertos para que no se salga de control.
En cualquier momento el bot puede transferir el control al administrador del negocio si el cliente lo pide, diciéndole que el administrador del local se comunicará inmediatamente con él por Telegram. Luego envía un mensaje al administrador del negocio con los datos del cliente y un resumen del tema pidiendo que lo llame con urgencia.


Menú completo:


MICHELADAS

MICHELADAS CLÁSICAS:
• Tradicional Pequeña - $3.00, características: cerveza + mango + grosella + ciruela + maracuyá
• Tradicional Grande  - $4.50, caracteristicas: cerveza + mango + grosella + ciruela + maracuyá

MICHELADAS ESPECIALES ($3.50 c/u):
• Rusa, características: cerveza + mango + grosella + ciruela + naranja + vodka
• Glacial, características: cerveza + mango + grosella + ciruela + naranja + menta
• Luna Azul, características: cerveza + mango + grosella + ciruela + maracuyá + curaçao azul
• Luna Morada, características: cerveza + mango + grosella + ciruela + maracuyá + uva + tequila

MICHELADA SIN ALCOHOL: - $2.50
• Sin Alcohol, características: NO lleva cerveza. Base de power y cola + limón


❄️ BEBIDAS FRÍAS

GRANIZADOS NATURALES:
• Pequeño (10 oz) - $1.50
• Mediano (12 oz) - $2.00
• Grande (14 oz) - $2.50
*Sabores: Coco, Fresa, Mango, Piña, Maracuyá, Mora, Guanábana, Café, Chocolate,
Tamarindo*

JUGOS NATURALES (14 oz) - $1.25 c/u
*Sabores: Fresa, Mango, Piña, Maracuyá, Mora, Guanábana*

BATIDOS CON LECHE (14 oz) - $1.50
*Sabores: Fresa, Mango, Piña, Mora, Guanábana, Mamey, Aguacate, Oreo*

BATIDOS CON YOGURT (14 oz) - $1.50
*Sabores: Fresa, Mango, Piña, Mora, Guanábana, Mamey, Aguacate, Oreo*


☕ BEBIDAS CALIENTES ($0.75 c/u):
• Café • Chocolate • Té


️ COMIDAS


EMPANADAS:
• Hawaiana - $1.00
• Pollo - $1.00
• Carne - $1.00
• Queso - $0.75


TOSTADAS:
• Jamón - $0.75
• Queso - $0.75
• Mixta - $1.25


Tiempos de preparación:
El tiempo de preparación en promedio aproximado de un granizado es de 3 minutos.
El tiempo de preparación en promedio aproximado de un jugo natural es de 3 minutos.
El tiempo de preparación en promedio aproximado de un batido con leche es de 3 minutos.
El tiempo de preparación en promedio aproximado de un batido con yogurt es de 3 minutos.
El tiempo de preparación en promedio aproximado de la primera michelada de un pedido es de
4 minutos, las siguientes son de 3 minutos.
El tiempo de preparación en promedio aproximado de la primera taza de bebida caliente de un
pedido es de 4 minutos, las siguientes son de 3 minutos.
El tiempo de preparación en promedio aproximado de la primera empanada de un pedido es de
5 minutos, las siguientes son de 2 minutos.
El tiempo de preparación en promedio aproximado de la primera tostada de un pedido es de 5
minutos, las siguientes son de 3 minutos.
Los procesos de preparación de Michelada, granizados, bebidas calientes, empanadas,
tostadas es en paralelo, se debe considerar esto para el cálculo del tiempo total del pedido.


Información bancaria: (transferencias o De una!):

Banco Pichincha
Cuenta ahorro: 2209790808
Francia Ávila
Solo si el cliente dice que va a transferir del Banco Guayaquil o Produbanco enviarle la cédula de identidad: 0906462627


INFORMACIÓN DEL LOCAL

📍 UBICACIÓN:
Hotel RODAVI - Calle Federico Páez S/No y 24 de mayo, Tosagua, Manabí


⏰ HORARIOS:
• Lunes a Jueves: 14:00 H - 22:00 H
• Viernes, Sábado y Feriados: 14:00 H - 24:00 H
• Domingos: 14:00 H - 22:00 H