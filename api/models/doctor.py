from mongoengine import (
    Document, EmbeddedDocument, StringField, EmailField, BooleanField, DateTimeField,
    ListField, IntField, ReferenceField, URLField
)
from .base import Timestamped
from .userAccount import UserAccount
from .clinic import Clinic


class Doctor(Timestamped):
    user = ReferenceField(UserAccount, required=True, unique=True)  # role=MEDECIN
    clinic = ReferenceField(Clinic, required=True)
    specialite = StringField(max_length=120, required=True)
    bio = StringField(default="")
    numero_salle = StringField(max_length=20, default="")
   # photo_path = StringField()  # chemin relatif vers le fichier photo
    duree_consultation = IntField(default=20)  # minutes
    tarif_consultation = IntField(default=0)  # en centimes d'euros

    meta = {"collection": "doctors", "indexes": ["clinic", "specialite"]}

    # URL de la photo du médecin
    """ @property
        def photo_url(self):
            # Retourne l'URL complète de la photo du médecin
            if not self.photo_path:
                return None
            from django.conf import settings
            return f"{settings.MEDIA_URL}{self.photo_path}"
        """
    def delete(self, *args, **kwargs):
        # Supprimer le compte utilisateur associé lors de la suppression du médecin
        if self.user:
            self.user.delete()
        return super().delete(*args, **kwargs)