from django.contrib.auth.hashers import make_password
from rest_framework import serializers
from rest_framework_mongoengine.serializers import DocumentSerializer
from drf_spectacular.utils import extend_schema_field, OpenApiTypes
import re
OBJECT_ID_RE = re.compile(r"[0-9a-f]{24}", re.IGNORECASE)
from api.serializers.clinic import ClinicMiniSerializer
from api.models import (
    UserAccount, Clinic,
    AdminClinic, Doctor, Patient, Receptionist,
    ROLE_ADMIN_CLINIC, ROLE_DOCTOR, ROLE_PATIENT, ROLE_RECEPTIONISTE
)


class UserAccountReadSerializer(serializers.Serializer):
    # Champs de base
    id = serializers.CharField(read_only=True)
    clinic = serializers.SerializerMethodField()
    email = serializers.EmailField()
    full_name = serializers.CharField()
    phone = serializers.CharField(allow_blank=True)
    role = serializers.CharField()
    is_active = serializers.BooleanField()
    photo_url = serializers.SerializerMethodField()
    created_at = serializers.DateTimeField()
    updated_at = serializers.DateTimeField()

    # Profils liés (détaillés)
    doctor = serializers.SerializerMethodField()
    patient = serializers.SerializerMethodField()
    receptionist = serializers.SerializerMethodField()
    admin_clinic = serializers.SerializerMethodField()

    # --------- helpers simples ---------
    @extend_schema_field(OpenApiTypes.STR) 
    def get_photo_url(self, obj: UserAccount):
        """
        Construit une URL absolue si possible, sinon retourne la relative.
        """
        if not getattr(obj, "photo_url", None):
            return None
        request = self.context.get("request")
        return request.build_absolute_uri(obj.photo_url) if request else obj.photo_url

    @extend_schema_field(ClinicMiniSerializer)
    def get_clinic(self, obj: UserAccount):
        if obj.clinic:
            return ClinicMiniSerializer(obj.clinic).data
        return None

    # --------- profils détaillés ---------
    @extend_schema_field(serializers.JSONField)
    def get_doctor(self, obj: UserAccount):
        if obj.role != ROLE_DOCTOR:
            return None

        from api.serializers.doctor import DoctorReadSerializer  # import LOCAL pour éviter le circular

        doc = Doctor.objects(user=obj).first()
        if not doc:
            return None
        return DoctorReadSerializer(doc, context=self.context).data

    @extend_schema_field(serializers.JSONField)
    def get_patient(self, obj: UserAccount):
        if obj.role != ROLE_PATIENT:
            return None

        from api.serializers.patient import PatientReadSerializer  # import LOCAL

        pat = Patient.objects(user=obj).first()
        if not pat:
            return None
        return PatientReadSerializer(pat, context=self.context).data

    @extend_schema_field(serializers.JSONField)
    def get_receptionist(self, obj: UserAccount):
        if obj.role != ROLE_RECEPTIONISTE:
            return None

        from api.serializers.receptionist import ReceptionistReadSerializer  # import LOCAL

        r = Receptionist.objects(user=obj).first()
        if not r:
            return None
        return ReceptionistReadSerializer(r, context=self.context).data

    @extend_schema_field(serializers.JSONField)
    def get_admin_clinic(self, obj: UserAccount):
        if obj.role != ROLE_ADMIN_CLINIC:
            return None

        from api.serializers.adminClinic import AdminClinicReadSerializer  # import LOCAL

        ac = AdminClinic.objects(user=obj).first()
        if not ac:
            return None
        return AdminClinicReadSerializer(ac, context=self.context).data

    # ❌ IMPORTANT : on NE surcharge plus to_representation
    # DRF va utiliser tous les champs + SerializerMethodField automatiquement.

# --- mini serializers déjà définis ---
class UserMiniSerializer(serializers.Serializer):
    id = serializers.CharField(read_only=True)
    email = serializers.EmailField()
    full_name = serializers.CharField()
    phone = serializers.CharField(allow_blank=True)
    role = serializers.CharField()
    photo_url = serializers.CharField(allow_null=True, required=False)
    
    def get_photo_url(self, obj):
        # obj.photo_url est relative: MEDIA_URL + photo_path
        if not getattr(obj, "photo_url", None):
            return None
        request = self.context.get("request")
        # si tu veux une URL absolue (recommandé pour le front)
        return request.build_absolute_uri(obj.photo_url) if request else obj.photo_url


# --- AUTH (Login/Refresh/Me) ---
from django.contrib.auth.hashers import check_password
from drf_spectacular.utils import extend_schema_serializer

class LoginSerializer(serializers.Serializer):
    email = serializers.EmailField()
    password = serializers.CharField(write_only=True)

class TokenPairSerializer(serializers.Serializer):
    access = serializers.CharField()
    refresh = serializers.CharField()
    token_type = serializers.CharField(default="Bearer")
    expires_in = serializers.IntegerField(help_text="Access token TTL in seconds")

class RefreshSerializer(serializers.Serializer):
    refresh = serializers.CharField()

