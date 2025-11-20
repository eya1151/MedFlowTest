# api/models/common/time_range.py
from mongoengine import EmbeddedDocument, StringField

class TimeRange(EmbeddedDocument):
    """Plage horaire simple au format 24h 'HH:MM'."""
    start = StringField(required=True)  # "08:00"
    end   = StringField(required=True)  # "18:00"
