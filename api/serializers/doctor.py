from django.contrib.auth.hashers import make_password
from rest_framework import serializers
from rest_framework_mongoengine.serializers import DocumentSerializer
from drf_spectacular.utils import extend_schema_field
from api.models import (
    UserAccount, Doctor,  ROLE_DOCTOR
)
import re
OBJECT_ID_RE = re.compile(r"[0-9a-f]{24}", re.IGNORECASE)

from api.serializers.userAccount import UserMiniSerializer, UserAccountReadSerializer
from api.serializers.clinic import ClinicMiniSerializer, ClinicIdRequiredMixin

from api.utils.authz import is_superadmin, same_clinic
from api.utils.mailer import send_doctor_welcome_email
from api.utils.crypto import gen_password
class DoctorReadSerializer(serializers.Serializer):
    id = serializers.CharField(read_only=True)
    user = serializers.SerializerMethodField()
    clinic = serializers.SerializerMethodField()
    specialite = serializers.CharField()
    bio = serializers.CharField(allow_blank=True)
    numero_salle = serializers.CharField(allow_blank=True)
   # photo_url = serializers.CharField(allow_blank=True)
    duree_consultation = serializers.IntegerField()
    tarif_consultation = serializers.IntegerField()

    @extend_schema_field(UserMiniSerializer)
    def get_user(self, obj):
        u = getattr(obj, "user", None)
        if not u:
            return None
        # IMPORTANT: passer le context pour que get_photo_url puisse construire l’URL absolue
        return UserMiniSerializer(u, context=self.context).data
    @extend_schema_field(ClinicMiniSerializer)
    def get_clinic(self, obj):
        c = getattr(obj, "clinic", None)
        if not c:
            return None
        return {
            "id": str(c.id),
            "slug": c.slug,
            "name": c.name,
        }

# ⬇️ utilise TON utilitaire
from api.utils.storage import save_uploaded_file, delete_file_if_exists

class DoctorCreateUpdateSerializer(ClinicIdRequiredMixin, serializers.Serializer):
    email = serializers.EmailField(required=True)
    full_name = serializers.CharField(max_length=160, required=True)
    phone = serializers.CharField(max_length=30, allow_blank=True, required=False)

    specialite = serializers.CharField(max_length=120, required=True)
    bio = serializers.CharField(allow_blank=True, required=False)
    numero_salle = serializers.CharField(allow_blank=True, required=False, max_length=20)
    duree_consultation = serializers.IntegerField(min_value=5, default=20, required=False)
    tarif_consultation = serializers.IntegerField(min_value=0, default=0, required=False)

    # ⬇️ on accepte l’upload ici (multipart/form-data)
    photo = serializers.ImageField(required=False, allow_null=True)

    def validate(self, attrs):
        clinc = self._resolve_clinic(attrs)
        user = self.context.get("request").user
        if not is_superadmin(user) and not same_clinic(user, clinc):
            raise serializers.ValidationError("Vous n'avez pas la permission d'ajouter/modifier un médecin pour cette clinique.")
        attrs["clinic"] = clinc
        return attrs

    def create(self, validated_data):
        request = self.context.get("request")
        clinic = validated_data.pop("clinic")
        validated_data.pop("clinic_id", None)

        email_norm = validated_data["email"].strip().lower()
        if UserAccount.objects(email=email_norm, clinic=clinic).first():
            raise serializers.ValidationError({"email": "Un user existe déjà avec cet email dans cette clinique."})

        photo_file = request.FILES.get("photo") if request else None
        temp_password = gen_password()

        user = None
        doctor = None
        photo_path_tmp = None

        try:
            # 1) Écritures
            user = UserAccount(
                email=email_norm,
                password_hash=make_password(temp_password),
                full_name=validated_data["full_name"],
                phone=validated_data.get("phone", ""),
                role=ROLE_DOCTOR,
                clinic=clinic,
            ).save()

            doctor = Doctor(
                user=user,
                clinic=clinic,
                specialite=validated_data["specialite"],
                bio=validated_data.get("bio", ""),
                numero_salle=validated_data.get("numero_salle", ""),
                duree_consultation=validated_data.get("duree_consultation", 20),
                tarif_consultation=validated_data.get("tarif_consultation", 0),
            ).save()

            # 2) Effets externes
            if photo_file:
                photo_path_tmp = save_uploaded_file(
                    photo_file, entity="Users", clinic_slug=str(clinic.id), name=str(user.id)
                )
                user.photo_path = photo_path_tmp
                user.save()

            login_url = "http://" +clinic.slug +".medflow.localhost:5173/login"
            email_sent = send_doctor_welcome_email(
                email=user.email,
                name=user.full_name,
                clinic_name=clinic.name,
                login_url=login_url,
                temp_password=temp_password,
            )

            return {"user": user, "doctor": doctor, "email_sent": email_sent}

        except Exception as e:
            # 3) Compensation
            if photo_path_tmp:
                delete_file_if_exists(photo_path_tmp)
            if doctor:
                try:
                    doctor.delete()
                except Exception:
                    pass
            if user:
                try:
                    user.delete()
                except Exception:
                    pass
            raise serializers.ValidationError({"detail": f"Echec de création du médecin: {str(e)}"})

    def update(self, instance: Doctor, validated_data):
        request = self.context.get("request")
        photo_file = request.FILES.get("photo") if request else None

        # clinic (si fournie)
        if "clinic" in validated_data and validated_data["clinic"] is not None:
            instance.clinic = validated_data["clinic"]
            if instance.user:
                instance.user.clinic = validated_data["clinic"]

        user = instance.user

        # email
        if "email" in validated_data:
            email_val = validated_data.get("email")
            if email_val:
                email = email_val.strip().lower()
                if email != user.email:
                    if UserAccount.objects(email=email, id__ne=user.id, clinic=instance.clinic).first():
                        raise serializers.ValidationError({"email": "Cet email est déjà utilisé dans cette clinique."})
                    user.email = email

        # identité
        if "full_name" in validated_data:
            user.full_name = (validated_data.get("full_name") or "").strip()
        if "phone" in validated_data:
            user.phone = (validated_data.get("phone") or "").strip()

        if validated_data.get("password"):
            user.password_hash = make_password(validated_data["password"])

        # champs métier doctor
        if "specialite" in validated_data:
            instance.specialite = (validated_data.get("specialite") or "").strip()
        if "bio" in validated_data:
            instance.bio = (validated_data.get("bio") or "").strip()
        if "numero_salle" in validated_data:
            instance.numero_salle = (validated_data.get("numero_salle") or "").strip()

        if "duree_consultation" in validated_data and validated_data.get("duree_consultation") is not None:
            instance.duree_consultation = int(validated_data["duree_consultation"])
        if "tarif_consultation" in validated_data and validated_data.get("tarif_consultation") is not None:
            instance.tarif_consultation = int(validated_data["tarif_consultation"])

        # photo
        if photo_file:
            if user.photo_path:
                delete_file_if_exists(user.photo_path)
            user.photo_path = save_uploaded_file(
                photo_file, entity="Users", clinic_slug=str(instance.clinic.id), name=str(user.id)
            )

        user.save()
        instance.save()
        return {"user": user, "doctor": instance}

# ---------- CREATE / UPDATE ----------
class DoctorCreateUpdateResponseSerializer(serializers.Serializer):
    user = UserAccountReadSerializer()
    doctor = DoctorReadSerializer()

class DoctorMiniSerializer(serializers.Serializer):
    id = serializers.CharField(read_only=True)
    full_name = serializers.CharField(source="user.full_name")
    email = serializers.EmailField(source="user.email")
    specialite = serializers.CharField()
    phone = serializers.CharField(source="user.phone", read_only=True)
    photo_url = serializers.CharField(source="user.photo_url", read_only=True)
    
    def to_representation(self, obj: Doctor):
        return {
            "id": str(obj.id),
            "full_name": getattr(obj.user, "full_name", ""),
            "email": getattr(obj.user, "email", ""),
            "specialite": obj.specialite,
        }