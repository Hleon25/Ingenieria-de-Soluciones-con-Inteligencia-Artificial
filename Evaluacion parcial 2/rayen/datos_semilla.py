"""Datos ficticios iniciales de la Biblioteca Pública Municipal "Rayen".

Los 12 libros son exactamente los del catálogo de la Evaluación Parcial 1
(mismo título, autor, estante, género y sinopsis); solo se agrega cuántos
ejemplares físicos tiene cada uno.

Los 5 socios están diseñados para que cada uno active un escenario distinto
del flujo de atención (ver docs: "Escenarios de prueba").
Las fechas de los préstamos se calculan relativas a "hoy", para que los
escenarios (vencido, por vencer, etc.) sigan siendo válidos cualquier día.
"""

# (id, titulo, autor, estante, genero, sinopsis, n_ejemplares)
LIBROS = [
    (1, "El Eco del Silencio", "Marina Solís", "A3", "Ciencia ficción",
     "En una colonia lunar aislada del resto de la humanidad, una ingeniera descubre "
     "que las señales de radio que recibe cada noche vienen de una inteligencia "
     "artificial atrapada en los sistemas de la estación, fingiendo ser humana.", 1),
    (2, "Raíces de Cobre", "Tomás Herrera", "B1", "Novela histórica",
     "Ambientada en el norte minero de Chile a comienzos del siglo XX, sigue a una "
     "familia de inmigrantes durante las huelgas obreras del salitre.", 2),
    (3, "El Jardín de las Horas", "Valentina Rojas", "C2", "Poesía",
     "Colección de poemas sobre el paso del tiempo, la memoria y los ciclos de la naturaleza.", 1),
    (4, "Manual del Miedo", "Ignacio Peralta", "D4", "Terror",
     "Un grupo de espeleólogos queda atrapado en un sistema de cuevas donde el eco "
     "de sus propias voces empieza a responderles antes de que hablen.", 2),
    (5, "Pequeños Pasos, Grandes Sueños", "Camila Vidal", "E1", "Infantil",
     "Un zorro tímido aprende a hacer amigos en el bosque ayudando a los demás animales "
     "a resolver pequeños problemas cotidianos.", 3),
    (6, "La Última Frontera", "Rodrigo Castillo", "A5", "Ciencia ficción",
     "Una tripulación de exploradores espaciales encuentra una señal antigua que podría "
     "probar que no son la primera civilización en llegar a ese sistema solar.", 2),
    (7, "Cenizas del Mañana", "Paula Contreras", "F2", "Distopía",
     "En un futuro donde el agua potable es controlada por corporaciones privadas, "
     "una joven se une a una red clandestina que la distribuye de forma ilegal.", 1),
    (8, "El Sabor de lo Simple", "Andrés Fuentes", "G1", "Gastronomía",
     "Recetario y memorias de un cocinero que recorrió Chile documentando platos "
     "tradicionales a punto de desaparecer.", 1),
    (9, "Cartas que Nunca Envié", "Sofía Bravo", "C5", "Romance",
     "Una mujer encuentra en el ático de su abuela cartas de amor nunca enviadas, "
     "escritas décadas atrás durante una guerra que separó a los amantes.", 2),
    (10, "Algoritmos del Alma", "Felipe Aránguiz", "A1", "Ensayo / Tecnología",
     "Un ensayo sobre cómo la inteligencia artificial está cambiando la forma en que "
     "los seres humanos entienden la creatividad y la toma de decisiones.", 2),
    (11, "El Último Faro", "Constanza Muñoz", "B3", "Drama",
     "El farero de un pueblo costero a punto de desaparecer decide documentar la "
     "historia de sus habitantes antes de que el mar termine por tragarse el pueblo.", 1),
    (12, "Guía Práctica de Jardinería Urbana", "Bernardo Silva", "G3", "Autoayuda / Hogar",
     "Manual paso a paso para cultivar hortalizas y plantas en espacios pequeños, "
     "balcones y patios interiores.", 1),
]

# (numero, nombre, email, multa_pendiente)
SOCIOS = [
    ("1001", "Ana Torres", "ana.torres@correo-ficticio.cl", 0),     # al día
    ("1002", "Bruno Díaz", "bruno.diaz@correo-ficticio.cl", 0),     # préstamo vencido
    ("1003", "Carla Muñoz", "carla.munoz@correo-ficticio.cl", 0),   # tiene el único "Eco del Silencio"
    ("1004", "Diego Rojas", "diego.rojas@correo-ficticio.cl", 0),   # en el límite de préstamos
    ("1005", "Elena Soto", "elena.soto@correo-ficticio.cl", 1500),  # multa pendiente
]

# Préstamos activos iniciales:
# (socio, libro_id, n° de ejemplar, días desde el préstamo, renovaciones)
# El vencimiento = fecha de préstamo + DIAS_PRESTAMO (14).
PRESTAMOS_INICIALES = [
    ("1001", 10, 1, 8, 0),   # Algoritmos del Alma: vence en 6 días -> renovable
    ("1002", 4, 1, 20, 0),   # Manual del Miedo: vencido hace 6 días
    ("1003", 1, 1, 9, 0),    # El Eco del Silencio: único ejemplar, vence en 5 días
    ("1004", 7, 1, 3, 0),    # Cenizas del Mañana
    ("1004", 9, 1, 5, 0),    # Cartas que Nunca Envié
    ("1004", 11, 1, 10, 0),  # El Último Faro (con lista de espera -> no renovable)
]

# Lista de espera inicial: (socio, libro_id, días desde la solicitud)
LISTA_ESPERA_INICIAL = [
    ("1005", 11, 2),  # Elena espera "El Último Faro"
]
