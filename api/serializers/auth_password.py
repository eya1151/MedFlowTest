# api/serializers/auth_password.py
from rest_framework import serializers
from api.models import  Clinic
import  re
OBJECT_ID_RE = re.compile(r"[0-9a-f]{24}", re.IGNORECASE)
from rest_framework import serializers


class PasswordResetRequestSerializer(serializers.Serializer):
    email = serializers.EmailField()
    clinic_id = serializers.CharField(required=False, allow_blank=True)

    def validate(self, attrs):
        email = attrs["email"].strip().lower()
        clinic = None
        cid = attrs.get("clinic_id")
        if cid:
            if not OBJECT_ID_RE.fullmatch(str(cid)):
                raise serializers.ValidationError({"clinic_id": "clinic_id invalide."})
            clinic = Clinic.objects(id=cid).first()
            if not clinic:
                raise serializers.ValidationError({"clinic_id": "Clinique introuvable."})
        attrs["email"] = email
        attrs["clinic"] = clinic
        return attrs

class PasswordResetConfirmSerializer(serializers.Serializer):
    email = serializers.EmailField()
    code = serializers.CharField()  # code à 6 chiffres
    new_password = serializers.CharField(min_length=6, write_only=True)

    def validate(self, attrs):
        attrs["email"] = attrs["email"].strip().lower()
        return attrs
    
class ChangePasswordSerializer(serializers.Serializer):
    current_password = serializers.CharField(write_only=True)
    new_password = serializers.CharField(min_length=6, write_only=True)
    

class AdminForcePasswordChangeSerializer(serializers.Serializer):
    user_id = serializers.CharField(help_text="ObjectId du user à mettre à jour")
    new_password = serializers.CharField(min_length=6, write_only=True)

    def validate_user_id(self, v: str) -> str:
        v = (v or "").strip()
        if not OBJECT_ID_RE.fullmatch(v):
            raise serializers.ValidationError("user_id invalide (ObjectId 24 hex attendu).")
        return v
