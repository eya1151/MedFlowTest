# api/models/clinic_request.py
from mongoengine import Document, StringField, EmailField, DateTimeField
from datetime import datetime

class ClinicRequest(Document):
    """
    Demande de création de clinique par un visiteur.
    Les demandes restent seulement en 'attente' dans la base.
    En cas d'approbation ou rejet : on supprime le document.
    """
    clinic_name = StringField(required=True, max_length=200)
    clinic_slug = StringField(required=True, unique=True, max_length=60)
    admin_name  = StringField(required=True, max_length=160)
    admin_email = EmailField(required=True)
    admin_phone = StringField(required=True, max_length=30)
    address     = StringField(required=True, max_length=300)
    country     = StringField(required=True, max_length=100)
    city        = StringField(required=True, max_length=100)
    logo_path   = StringField()  # chemin relatif MEDIA_ROOT

    created_at  = DateTimeField(default=datetime.utcnow)
    updated_at  = DateTimeField(default=datetime.utcnow)

    meta = {
        "collection": "clinic_requests",
        "indexes": [
            {"fields": ["clinic_slug"], "unique": True},
        ],
        "ordering": ["-created_at"]
    }

    def save(self, *args, **kwargs):
        self.updated_at = datetime.utcnow()
        return super().save(*args, **kwargs)
