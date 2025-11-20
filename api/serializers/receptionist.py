from django.contrib.auth.hashers import make_password
from rest_framework import serializers
from rest_framework_mongoengine.serializers import DocumentSerializer
from drf_spectacular.utils import extend_schema_field
from api.models import (
     UserAccount,Receptionist,ROLE_RECEPTIONISTE
)
import re
OBJECT_ID_RE = re.compile(r"[0-9a-f]{24}", re.IGNORECASE)

from api.serializers.userAccount import UserMiniSerializer, UserAccountReadSerializer
from api.serializers.clinic import ClinicMiniSerializer, ClinicIdRequiredMixin

from api.utils.authz import is_superadmin, same_clinic
from api.utils.storage import save_uploaded_file, delete_file_if_exists
from api.utils.mailer import send_receptionist_welcome_email
from api.utils.crypto import gen_password
class ReceptionistReadSerializer(serializers.Serializer):
    id = serializers.CharField(read_only=True)
    user = serializers.SerializerMethodField()
    clinic = serializers.SerializerMethodField()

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


class ReceptionistCreateUpdateSerializer(ClinicIdRequiredMixin, serializers.Serializer):
    email = serializers.EmailField(required=True)
    full_name = serializers.CharField(max_length=160, required=True)
    phone = serializers.CharField(max_length=30, allow_blank=True, required=False)
    photo = serializers.ImageField(required=False, allow_null=True)
    def validate(self, attrs):
        clinic = self._resolve_clinic(attrs)
        user = self.context.get("request").user
        if not is_superadmin(user) and not same_clinic(user, clinic):
            raise serializers.ValidationError({"clinic_id": "Accès interdit à cette clinique."})
        attrs["clinic"] = clinic
        attrs.pop("clinic_id", None)
        return attrs

    def create(self, validated_data):
        request = self.context.get("request")
        clinic = validated_data.pop("clinic")
        validated_data.pop("clinic_id", None)

        email_norm = validated_data["email"].strip().lower()
        if UserAccount.objects(email=email_norm, clinic=clinic).first():
            raise serializers.ValidationError({"email": "Un user existe déjà avec cet email dans cette clinique."})

        temp_password = gen_password()
        photo_file = request.FILES.get("photo") if request else None

        user = None
        recep = None
        photo_path_tmp = None

        try:
            # 1) Écritures
            user = UserAccount(
                email=email_norm,
                password_hash=make_password(temp_password),
                full_name=validated_data["full_name"],
                phone=validated_data.get("phone", ""),
                role=ROLE_RECEPTIONISTE,
                clinic=clinic,
            ).save()

            recep = Receptionist(user=user, clinic=clinic).save()

            # 2) Effets externes (upload + email) après succès BDD
            if photo_file:
                photo_path_tmp = save_uploaded_file(
                    photo_file, entity="Users", clinic_slug=str(clinic.id), name=str(user.id)
                )
                user.photo_path = photo_path_tmp
                user.save()

            login_url = "http://" +clinic.slug +".medflow.localhost:5173/login"

            email_sent = send_receptionist_welcome_email(
                email=user.email,
                name=user.full_name,
                clinic_name=clinic.name,
                login_url=login_url,
                temp_password=temp_password,
            )

            return {"user": user, "receptionist": recep, "email_sent": email_sent}

        except Exception as e:
            # 3) Compensation en cas d’échec
            if photo_path_tmp:
                delete_file_if_exists(photo_path_tmp)
            if recep:
                try:
                    recep.delete()
                except Exception:
                    pass
            if user:
                try:
                    user.delete()
                except Exception:
                    pass
            raise serializers.ValidationError({"detail": f"Echec de création du réceptionniste: {str(e)}"})

    def update(self, instance: Receptionist, validated_data):
        request = self.context.get("request")
        photo_file = request.FILES.get("photo") if request else None

        if "clinic" in validated_data and validated_data["clinic"] is not None:
            instance.clinic = validated_data["clinic"]
            if instance.user:
                instance.user.clinic = validated_data["clinic"]

        user = instance.user

        if "email" in validated_data:
            email_val = validated_data.get("email")
            if email_val:
                email = email_val.strip().lower()
                if email != user.email:
                    if UserAccount.objects(email=email, id__ne=user.id, clinic=instance.clinic).first():
                        raise serializers.ValidationError({"email": "Cet email est déjà utilisé dans cette clinique."})
                    user.email = email

        if "full_name" in validated_data:
            user.full_name = (validated_data.get("full_name") or "").strip()
        if "phone" in validated_data:
            user.phone = (validated_data.get("phone") or "").strip()
        if validated_data.get("password"):
            user.password_hash = make_password(validated_data["password"])

        if photo_file:
            if user.photo_path:
                delete_file_if_exists(user.photo_path)
            user.photo_path = save_uploaded_file(
                photo_file, entity="Users", clinic_slug=str(instance.clinic.id), name=str(user.id)
            )

        user.save()
        instance.save()
        return {"user": user, "receptionist": instance}
class ReceptionistCreateUpdateResponseSerializer(serializers.Serializer):
    user = UserAccountReadSerializer()
    receptionist = ReceptionistReadSerializer()
    