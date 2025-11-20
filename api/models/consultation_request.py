# api/models/consultation_request.py
from mongoengine import (
    Document, EmbeddedDocument, EmbeddedDocumentField, ListField,
    ReferenceField, StringField, IntField, DateTimeField, BooleanField
)
from datetime import datetime
from .base import Timestamped

# Un créneau proposé par le patient pour UN jour donné (date "YYYY-MM-DD")
class PatientTimeOption(EmbeddedDocument):
    date  = StringField(required=True)          # ex: "2025-11-15"
    start = StringField(required=True)          # "HH:MM"
    end   = StringField(required=True)          # "HH:MM"

class ConsultationRequest(Timestamped):
    STATUS_PENDING  = "pending"
    STATUS_APPROVED = "approved"
    STATUS_REJECTED = "rejected"
    STATUS_CANCELED = "canceled"
    STATUSES = (STATUS_PENDING, STATUS_APPROVED, STATUS_REJECTED, STATUS_CANCELED)

    # Références
    doctor   = ReferenceField('Doctor', required=True)
    patient  = ReferenceField('Patient', required=True)
    clinic  = ReferenceField('Clinic', required=True)

    # Données
    patient_options = ListField(EmbeddedDocumentField(PatientTimeOption), default=list)
    statusDemandeConsultation = StringField(choices=STATUSES, default=STATUS_PENDING)
    receptionist_note = StringField(required=False)      # motif de rejet/notes internes

    # Lors de l'approbation, on “fige” le créneau retenu
    chosen_date  = StringField(required=False)           # "YYYY-MM-DD"
    chosen_start = StringField(required=False)           # "HH:MM"
    chosen_end   = StringField(required=False)           # "HH:MM"

    # Meta
    meta = {
        "collection": "consultation_requests",
        "indexes": [
            {"fields": ["doctor", "patient", "statusDemandeConsultation"]},
            {"fields": ["created_at"]},
        ],
        "ordering": ["-created_at"],
    }

    def __str__(self):
        return f"Req[{self.statusDemandeConsultation}] doctor={getattr(self.doctor,'id',None)} patient={getattr(self.patient,'id',None)}"
