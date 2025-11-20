# api/models/models_password.py
import datetime
import hashlib
from mongoengine import Document, StringField, DateTimeField, BooleanField, ReferenceField, IntField
from api.models import UserAccount  # adapte l'import selon ton projet

class PasswordReset(Document):
    meta = {
        "collection": "password_resets",
        # index sur expires_at pour cleanup si tu veux TTL index côté mongo:
        "indexes": [
            {"fields": ["expires_at"], "expireAfterSeconds": 0},  # supprime doc après expires_at (Mongo >=3.2)
            {"fields": ["email", "used"]},
        ]
    }

    # on stocke email + optional user ref (plus robuste)
    email = StringField(required=True)
    user = ReferenceField(UserAccount, required=False, null=True)
    code_hash = StringField(required=True)   # hash du code (sha256)
    code_len = IntField(default=6)
    created_at = DateTimeField(default=datetime.datetime.utcnow)
    expires_at = DateTimeField(required=True)
    used = BooleanField(default=False)
    attempts = IntField(default=0)  # tentatives de vérif pour détecter brute-force
    ip = StringField(default="")
