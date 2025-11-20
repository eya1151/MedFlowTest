from mongoengine import (
    Document, EmbeddedDocument, StringField, EmailField, BooleanField, DateTimeField,
    ListField, IntField, ReferenceField, URLField
)
from .base import Timestamped, ROLE_CHOICES
from .userAccount import UserAccount
from .clinic import Clinic


class Patient(Timestamped):
    user = ReferenceField(UserAccount, required=True, unique=True)  # role=PATIENT
    date_naissance = DateTimeField(required=False)
    adresse = StringField(max_length=300, default="")
    genre = StringField(max_length=20, choices=("HOMME", "FEMME", "AUTRE"), default="AUTRE")
    blood_type = StringField(max_length=3, choices=("A+", "A-", "B+", "B-", "AB+", "AB-", "O+", "O-"), default="O+")
    allergies = ListField(StringField(max_length=100), default=[])
    chronic_diseases = ListField(StringField(max_length=100), default=[])
    height_cm = IntField(required=False)
    weight_kg = IntField(required=False)

    clinic = ReferenceField(Clinic, required=True)

    meta = {"collection": "patients", "indexes": ["clinic"]}
    
    def delete(self, *args, **kwargs):
        # Supprimer le compte utilisateur associé lors de la suppression du patient
        if self.user:
            self.user.delete()
        return super().delete(*args, **kwargs)
  