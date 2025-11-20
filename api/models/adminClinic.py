from mongoengine import (
    Document, EmbeddedDocument, StringField, EmailField, BooleanField, DateTimeField,
    ListField, IntField, ReferenceField, URLField
)

from .base import Timestamped, ROLE_CHOICES
from .userAccount import UserAccount
from .clinic import Clinic


class AdminClinic(Timestamped):
    user = ReferenceField(UserAccount, required=True, unique=True)  # role=ADMIN
    clinic = ReferenceField(Clinic, required=True)

    meta = {
        "collection": "admin_clinics",
        "indexes": [
            {"fields": ["user", "clinic"], "unique": True},  # <-- unicité composée
            {"fields": ["clinic"]},
            {"fields": ["user"]}, 
        ],
        "ordering": ["-created_at"],
    }
    
    def delete(self, *args, **kwargs):
        # Supprimer le compte utilisateur associé lors de la suppression de l'admin de clinique
        if self.user:
            self.user.delete()
        return super().delete(*args, **kwargs)