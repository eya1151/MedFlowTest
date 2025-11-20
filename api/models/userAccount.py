from mongoengine import (
     EmbeddedDocument, StringField, EmailField, BooleanField, DateTimeField,
    ListField, IntField, ReferenceField, URLField
)
from .base import Timestamped, ROLE_CHOICES
from .clinic import Clinic
from django.conf import settings



class UserAccount(Timestamped):
    clinic = ReferenceField(Clinic, required=False, null=True )  # liaison optionnelle à une clinique
    email = EmailField(required=True)
    password_hash = StringField(required=True)   # hashé via Django
    full_name = StringField(max_length=160, required=True)
    phone = StringField(max_length=30, default="")
    role = StringField(choices=ROLE_CHOICES, required=True)
    photo_path = StringField(max_length=300, default="")  # chemin relatif vers la photo de profil

    is_active = BooleanField(default=True)
  
    # Keep a non-unique index on email so multiple UserAccount docs can share the same email.
    # If a unique index exists in MongoDB, drop it manually (see instructions in the README).
    meta = {
        "collection": "user_accounts",
        "indexes": [
            {"fields": ["email","clinic"], "unique": True},
            {"fields": ["email"]},
            {"fields": ["role"]},
            ]
    }

    @property
    def photo_url(self):
        # Retourne l'URL complète de la photo de profil
        if not self.photo_path:
            return None
        return f"{settings.MEDIA_URL}{self.photo_path}"
