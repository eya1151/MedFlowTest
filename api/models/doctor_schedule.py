from mongoengine import Document, EmbeddedDocument, EmbeddedDocumentField, ListField, ReferenceField, StringField, BooleanField, IntField

from api.models.time_range import TimeRange
from .base import Timestamped


class DoctorSchedule(Timestamped):
    # IMPORTANT: on référence le médecin par nom de classe (string) pour éviter l'import circulaire
    doctor   = ReferenceField('Doctor', required=True)
    weekday  = IntField(required=True, min_value=0, max_value=6)  # 0 = Lundi ... 6 = Dimanche (ou adapte ta convention)
    slots    = ListField(EmbeddedDocumentField(TimeRange), default=list)

    meta = {
        "collection": "doctor_schedules",
        "indexes": [
            "doctor",
            {"fields": ["doctor", "weekday"], "unique": True},  # Un seul doc/jour par médecin
        ],
        "ordering": ["doctor", "weekday", "-created_at"],
    }

    def __str__(self):
        return f"{getattr(self.doctor, 'slug', '?')} - weekday={self.weekday}"
