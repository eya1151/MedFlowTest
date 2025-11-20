from mongoengine import Document, DateTimeField
from datetime import datetime


#Roles
ROLE_ADMIN_CLINIC = "ADMIN"
ROLE_DOCTOR = "MEDECIN"
ROLE_RECEPTIONISTE = "RECEPTIONNISTE"
ROLE_PATIENT = "PATIENT"
ROLE_SUPER_ADMIN = "SUPER_ADMIN"

ROLE_CHOICES = (ROLE_ADMIN_CLINIC, ROLE_DOCTOR, ROLE_RECEPTIONISTE, ROLE_PATIENT, ROLE_SUPER_ADMIN)

class Timestamped(Document):
    meta = {"abstract": True} # Indique que c'est une classe abstraite
    created_at = DateTimeField(default=datetime.utcnow)
    updated_at = DateTimeField(default=datetime.utcnow)


    def save(self, *args, **kwargs):
        self.updated_at = datetime.utcnow()
        return super().save(*args, **kwargs)