from mongoengine import (
    Document, EmbeddedDocument, StringField, EmailField, BooleanField, DateTimeField,
    ListField, IntField, ReferenceField, URLField
)
from .base import Timestamped, ROLE_CHOICES
from .userAccount import UserAccount
from .clinic import Clinic


class Receptionist(Timestamped):
    user = ReferenceField(UserAccount, required=True, unique=True)  # role=RECEPTIONNISTE
    clinic = ReferenceField(Clinic, required=True)

    meta = {"collection": "receptionists", "indexes": ["clinic"]}
   
    def delete(self, *args, **kwargs):
        # Supprimer le compte utilisateur associé lors de la suppression du réceptionniste
        if self.user:
            self.user.delete()
        return super().delete(*args, **kwargs)