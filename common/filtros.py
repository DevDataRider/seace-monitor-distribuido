# Criterios de filtrado (copia de FILTROS de referencia/config.py, sin el correo personal).
# Viven en common/ porque los usan dos servicios: el filtro para descartar y el resumen
# para listar "Filtros aplicados" en el correo; asi nunca pueden quedar desincronizados.
PALABRAS_CLAVE = [
    "metalic", "estructura", "acero", "mantenimiento", "consultoria", "consultoría",
    "contratista", "obra", "instalacion", "instalación", "techado", "cobertura",
    "soldadura", "fierro", "construccion", "construcción", "refaccion", "refacción",
    "remodelacion", "remodelación",
]
TIPOS = []  # vacio = todos los tipos de objeto
ESTADOS = ["Vigente"]
SOLO_COTIZABLES = True
