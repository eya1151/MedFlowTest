from mongoengine import Document, ReferenceField, StringField, DateField, DateTimeField
from datetime import datetime
import re

# Modèles du projet
from api.models import Doctor, Patient, Clinic

CONSULTATION_STATUS = ("attente", "confirme", "annule","termine","encours")
HH_MM_REGEX = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")

class Consultation(Document):
    # Jour de consultation (sans heure)
    date = DateField(required=True)

    # Heures (HH:mm)
    heure_debut = StringField(required=True, regex=HH_MM_REGEX)
    heure_fin   = StringField(required=True, regex=HH_MM_REGEX)

    diagnostique = StringField(default="")
    ordonnance   = StringField(default="")
    statusConsultation = StringField(choices=CONSULTATION_STATUS, default="attente")

    doctor  = ReferenceField(Doctor, required=True)
    patient = ReferenceField(Patient, required=True)
    clinic = ReferenceField(Clinic, required=True)

    created_at = DateTimeField(default=datetime.utcnow)
    updated_at = DateTimeField(default=datetime.utcnow)

    meta = {
            "collection": "consultations",
            "indexes": [
                "date", "statusConsultation", "doctor", "patient"
            ]
        }
    def _to_minutes(self, hhmm: str) -> int:
        h, m = hhmm.split(":")
        return int(h)*60 + int(m)

    def clean(self):
        # 1) Ordre horaire
        if self._to_minutes(self.heure_fin) <= self._to_minutes(self.heure_debut):
            raise ValueError("heure_fin doit être strictement > heure_debut.")

        # 2) Chevauchement pour le même docteur, même jour
        # overlapping = Consultation.objects(
        #    doctor=self.doctor,
        #    date=self.date,
        #    id__ne=self.id
        #).filter(
        #    heure_debut__lt=self.heure_fin,
        #    heure_fin__gt=self.heure_debut
        #)
        #if overlapping.first():
        #    raise ValueError("Ce créneau chevauche une autre consultation du même docteur.")

    def save(self, *args, **kwargs):
        self.updated_at = datetime.utcnow()
        return super().save(*args, **kwargs)
