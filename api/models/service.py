# api/models/service.py
from mongoengine import Document, ReferenceField, StringField
from django.conf import settings
from .clinic import Clinic
from .base import Timestamped

class Service(Timestamped):
    clinic = ReferenceField(Clinic, required=True)   # liaison clinique
    name = StringField(required=True, max_length=150)
    code = StringField(required=True, max_length=80) # unique par clinique (on indice)
    description = StringField(required=False)
    photo_path = StringField(required=False, default="")  # chemin relatif

    meta = {
        "collection": "services",
        "indexes": [
            "clinic",
            {"fields": ["clinic", "code"], "unique": True},  # code unique dans une clinique
            {"fields": ["name"]},
        ],
        "ordering": ["-created_at"],
    }

    @property
    def photo_url(self):
        if not self.photo_path:
            return None
        return f"{settings.MEDIA_URL}{self.photo_path}"

    def __str__(self):
        return f"{self.clinic.id}::{self.code} - {self.name}"
