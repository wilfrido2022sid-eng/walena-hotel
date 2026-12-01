from django.apps import AppConfig


class HotelWebConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'hotel_web'

    # Se conserva la etiqueta histórica para que Django reconozca las
    # migraciones y tablas que ya existen en la base de datos.
    label = 'marketweb'
