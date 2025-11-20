from django.apps import AppConfig


class ApiConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'api'
    
    def ready(self):
        # On importe l'extension pour que drf-spectacular l'enregistre
        from .import spectacular_ext # noqa: F401
