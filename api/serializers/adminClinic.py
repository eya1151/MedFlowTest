from django.contrib.auth.hashers import make_password
from rest_framework import serializers
from drf_spectacular.utils import extend_schema_field
from mongoengine.errors import NotUniqueError
from api.models import (
    UserAccount, AdminClinic,
    ROLE_ADMIN_CLINIC, ROLE_SUPER_ADMIN,  # ⚠️ assure-toi que ces constantes existent
)
import re
OBJECT_ID_RE = re.compile(r"[0-9a-f]{24}", re.IGNORECASE)
from api.utils.storage import delete_file_if_exists, save_uploaded_file
from api.serializers.userAccount import UserMiniSerializer, UserAccountReadSerializer
from api.serializers.clinic import ClinicMiniSerializer, ClinicIdRequiredMixin

# ---------- READ ----------
class AdminClinicReadSerializer(serializers.Serializer):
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


# ---------- CREATE / UPDATE ----------
class AdminClinicCreateUpdateSerializer(ClinicIdRequiredMixin, serializers.Serializer):
    # Données de compte liées à UserAccount
    email = serializers.EmailField(required=True)
    password = serializers.CharField(write_only=True, min_length=6, required=True)
    full_name = serializers.CharField(max_length=160, required=True)
    phone = serializers.CharField(max_length=30, allow_blank=True, required=False)
    photo = serializers.ImageField(required=False, allow_null=True)
    # Helper internes
    def _is_super_admin(self):
        req = self.context.get("request")
        user = getattr(req, "user", None)
        return bool(user and getattr(user, "role", None) == ROLE_SUPER_ADMIN)

    def _is_self_admin(self, instance: AdminClinic) -> bool:
        req = self.context.get("request")
        user = getattr(req, "user", None)
        return bool(user and instance and instance.user and str(user.id) == str(instance.user.id))

    def validate(self, attrs):
        """
        Règles:
        - CREATE: réservé au SUPER_ADMIN
        - UPDATE: SUPER_ADMIN OU l'admin lui-même.
          - Changement de clinique (clinic_id) uniquement par SUPER_ADMIN.
        """
        request = self.context.get("request")
        assert request is not None, "request manquant dans le context du serializer"

        creating = self.instance is None

        # Résoudre la clinique demandée
        clinic = self._resolve_clinic(attrs)  # lève si invalide ou introuvable
        attrs["clinic"] = clinic
        attrs.pop("clinic_id", None)

        if creating:
            # CREATE -> uniquement SUPER_ADMIN
            if not self._is_super_admin():
                raise serializers.ValidationError("Seul le SUPER_ADMIN peut créer un admin de clinique.")
        else:
            # UPDATE -> SUPER_ADMIN ou l'admin lui-même
            if not (self._is_super_admin() or self._is_self_admin(self.instance)):
                raise serializers.ValidationError("Vous ne pouvez modifier que votre propre compte.")

            # Si ce n'est pas SUPER_ADMIN, interdire de changer de clinique
            if not self._is_super_admin():
                # Forcer la clinique à rester celle de l'instance
                attrs["clinic"] = self.instance.clinic

        return attrs

    # ---------- CREATE ----------
    def create(self, validated_data):
        request = self.context.get("request")
        clinic = validated_data.pop("clinic")
        email_norm = validated_data["email"].strip().lower()

        if UserAccount.objects(email=email_norm, clinic=clinic).first():
            raise serializers.ValidationError({"email": "Un utilisateur avec cet email existe déjà pour cette clinique."})

        password = validated_data.pop("password")
        photo_file = request.FILES.get("photo") if request else None

        user = None
        admin_profile = None
        photo_path_tmp = None

        try:
            # 1) Écritures
            user = UserAccount(
                email=email_norm,
                password_hash=make_password(password),
                full_name=validated_data["full_name"].strip(),
                phone=validated_data.get("phone", "").strip(),
                role=ROLE_ADMIN_CLINIC,
                clinic=clinic,
            ).save()

            admin_profile = AdminClinic(user=user, clinic=clinic).save()

            # 2) Effets externes
            if photo_file:
                photo_path_tmp = save_uploaded_file(
                    photo_file, entity="Users", clinic_slug=str(clinic.id), name=str(user.id)
                )
                user.photo_path = photo_path_tmp
                user.save()

            return {"user": user, "admin": admin_profile}

        except Exception as e:
            # 3) Compensation
            if photo_path_tmp:
                delete_file_if_exists(photo_path_tmp)
            if admin_profile:
                try:
                    admin_profile.delete()
                except Exception:
                    pass
            if user:
                try:
                    user.delete()
                except Exception:
                    pass
            raise serializers.ValidationError({"detail": f"Echec de création de l'admin: {str(e)}"})

    # ---------- UPDATE ----------
    def update(self, instance: AdminClinic, validated_data):
        request = self.context.get("request")
        photo_file = request.FILES.get("photo") if request else None

        # clinic décidée dans validate(); si non superadmin, elle aura été figée
        if "clinic" in validated_data and validated_data["clinic"] is not None:
            instance.clinic = validated_data["clinic"]
            if instance.user:
                instance.user.clinic = validated_data["clinic"]

        user = instance.user

        # email (seulement si fourni ET non vide)
        if "email" in validated_data:
            email_val = validated_data.get("email")
            if email_val:
                email = email_val.strip().lower()
                if email != user.email:
                    if UserAccount.objects(email=email, id__ne=user.id, clinic=instance.clinic).first():
                        raise serializers.ValidationError({"email": "Cet email est déjà utilisé dans cette clinique."})
                    user.email = email

        # full_name (si fourni même vide -> autorise clear)
        if "full_name" in validated_data:
            full_name_val = validated_data.get("full_name")
            user.full_name = (full_name_val or "").strip()

        # phone
        if "phone" in validated_data:
            phone_val = validated_data.get("phone")
            user.phone = (phone_val or "").strip()

        # password (seulement si non vide)
        if validated_data.get("password"):
            user.password_hash = make_password(validated_data["password"])

        # photo (si fichier uploadé)
        if photo_file:
            if user.photo_path:
                delete_file_if_exists(user.photo_path)
            user.photo_path = save_uploaded_file(
                photo_file, entity="Users", clinic_slug=str(instance.clinic.id), name=str(user.id)
            )

        user.save()
        instance.save()
        return {"user": user, "admin": instance}
class AdminClinicCreateUpdateResponseSerializer(serializers.Serializer):
    user = UserAccountReadSerializer()
    admin = AdminClinicReadSerializer()
