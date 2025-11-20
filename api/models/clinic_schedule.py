from mongoengine import Document, EmbeddedDocument, EmbeddedDocumentField, ListField, ReferenceField, StringField, BooleanField, IntField

from api.models.time_range import TimeRange
from .base import Timestamped


class ClinicSchedule(Timestamped):
    # IMPORTANT: on référence la clinique par nom de classe (string) pour éviter l'import circulaire
    clinic   = ReferenceField('Clinic', required=True)
    weekday  = IntField(required=True, min_value=0, max_value=6)  # 0 = Lundi ... 6 = Dimanche (ou adapte ta convention)
    open     = BooleanField(default=True)
    emergency= BooleanField(default=False)
    slots    = ListField(EmbeddedDocumentField(TimeRange), default=list)

    meta = {
        "collection": "clinic_schedules",
        "indexes": [
            "clinic",
            {"fields": ["clinic", "weekday"], "unique": True},  # Un seul doc/jour par clinique
        ],
        "ordering": ["clinic", "weekday", "-created_at"],
    }

    def __str__(self):
        return f"{getattr(self.clinic, 'slug', '?')} - weekday={self.weekday}"
