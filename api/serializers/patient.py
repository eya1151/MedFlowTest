from django.contrib.auth.hashers import make_password
from rest_framework import serializers
from rest_framework_mongoengine.serializers import DocumentSerializer
from drf_spectacular.utils import extend_schema_field
from api.models import (
    UserAccount,Patient,ROLE_PATIENT, Clinic
)
import re
OBJECT_ID_RE = re.compile(r"[0-9a-f]{24}", re.IGNORECASE)
from drf_spectacular.types import OpenApiTypes
import datetime
from mongoengine.errors import NotUniqueError
from api.serializers.userAccount import UserMiniSerializer, UserAccountReadSerializer
from api.serializers.clinic import ClinicMiniSerializer, ClinicIdRequiredMixin
from api.utils.storage import delete_file_if_exists, save_uploaded_file 
from api.utils.mailer import send_patient_welcome_email
from api.utils.crypto import gen_password
class PatientReadSerializer(serializers.Serializer):
    id = serializers.CharField(read_only=True)
    user = serializers.SerializerMethodField()
    date_naissance = serializers.SerializerMethodField() 
    adresse = serializers.CharField(allow_blank=True)
    genre = serializers.CharField(allow_blank=True)
    blood_type = serializers.CharField(allow_blank=True)
    allergies = serializers.ListField(child=serializers.CharField(allow_blank=True))
    chronic_diseases = serializers.ListField(child=serializers.CharField(allow_blank=True))
    height_cm = serializers.IntegerField(allow_null=True)
    weight_kg = serializers.IntegerField(allow_null=True)
    clinic = serializers.SerializerMethodField()
    
    @extend_schema_field(OpenApiTypes.DATE)  # ✅ indique au schéma qu’on renvoie une date
    def get_date_naissance(self, obj):
        v = getattr(obj, "date_naissance", None)
        if v is None:
            return None
        if isinstance(v, datetime.datetime):
            # on jette l’info TZ et l’heure, on renvoie juste la date ISO
            return v.date().isoformat()
        if isinstance(v, datetime.date):
            return v.isoformat()
        # fallback si type exotique
        try:
            return datetime.date.fromisoformat(str(v)).isoformat()
        except Exception:
            return str(v)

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

    @extend_schema_field(UserMiniSerializer)
    def get_user(self, obj):
        u = getattr(obj, "user", None)
        if not u:
            return None
        # IMPORTANT: passer le context pour que get_photo_url puisse construire l’URL absolue
        return UserMiniSerializer(u, context=self.context).data
    
class PatientCreateUpdateSerializer(ClinicIdRequiredMixin, serializers.Serializer):
    email = serializers.EmailField(required=True)
    full_name = serializers.CharField(max_length=160, required=True)
    phone = serializers.CharField(max_length=30, allow_blank=True, required=False)

    date_naissance = serializers.DateField(required=True)
    adresse = serializers.CharField(allow_blank=True, required=False)
    genre = serializers.CharField(allow_blank=True, required=False)
    blood_type = serializers.CharField(allow_blank=True, required=False)
    allergies = serializers.ListField(child=serializers.CharField(allow_blank=True), required=False)
    chronic_diseases = serializers.ListField(child=serializers.CharField(allow_blank=True), required=False)
    height_cm = serializers.IntegerField(allow_null=True, required=False)
    weight_kg = serializers.IntegerField(allow_null=True, required=False)
    photo = serializers.ImageField(required=False, allow_null=True)
    def validate(self, attrs):
        attrs["clinic"] = self._resolve_clinic(attrs)
        return attrs

    def create(self, validated_data):
        request = self.context.get("request")
        clinic = validated_data.pop("clinic")
        validated_data.pop("clinic_id", None)
        email_norm = validated_data["email"].strip().lower()

        # 1) VALIDATIONS AVANT ÉCRITURE
        if UserAccount.objects(email=email_norm, clinic=clinic).first():
            raise serializers.ValidationError({"email": "Un user existe déjà avec cet email dans cette clinique."})

        # Préparer données
        temp_password = gen_password()
        photo_file = request.FILES.get("photo") if request else None

        user = None
        patient = None
        photo_path_tmp = None

        try:
            # 2) ÉCRITURES
            user = UserAccount(
                email=email_norm,
                password_hash=make_password(temp_password),
                full_name=validated_data["full_name"],
                phone=validated_data.get("phone", ""),
                role=ROLE_PATIENT,
                clinic=clinic,
            ).save()

            patient = Patient(
                user=user,
                date_naissance=validated_data["date_naissance"],
                adresse=validated_data.get("adresse", ""),
                genre=validated_data.get("genre", "AUTRE"),
                blood_type=validated_data.get("blood_type", "O+"),
                allergies=validated_data.get("allergies", []),
                chronic_diseases=validated_data.get("chronic_diseases", []),
                height_cm=validated_data.get("height_cm"),
                weight_kg=validated_data.get("weight_kg"),
                clinic=clinic,
            ).save()

            # 3) SIDE-EFFECTS APRÈS SUCCÈS (upload, email)
            if photo_file:
                photo_path_tmp = save_uploaded_file(photo_file, entity="Users", clinic_slug=str(clinic.id), name=str(user.id))
                user.photo_path = photo_path_tmp
                user.save()

            login_url = "http://" +clinic.slug +".medflow.localhost:5173/login"

            email_sent = send_patient_welcome_email(
                email=user.email,
                name=user.full_name,
                clinic_name=clinic.name,
                login_url=login_url,
                temp_password=temp_password,
            )

            return {"user": user, "patient": patient, "email_sent": email_sent}

        except Exception as e:
            # 4) COMPENSATION EN CAS D’ÉCHEC
            # Supprimer la photo si on l’a écrite
            if photo_path_tmp:
                delete_file_if_exists(photo_path_tmp)
            # Supprimer le patient si créé
            if patient:
                try:
                    patient.delete()
                except Exception:
                    pass
            # Supprimer le user si créé
            if user:
                try:
                    user.delete()
                except Exception:
                    pass
            # Propager une erreur DRF propre
            raise serializers.ValidationError({"detail": f"Echec de création du patient: {str(e)}"})

    def update(self, instance: Patient, validated_data):
        request = self.context.get("request")
        photo_file = request.FILES.get("photo") if request else None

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

        # profil patient
        for f in ["date_naissance", "adresse", "genre", "blood_type",
                  "allergies", "chronic_diseases", "height_cm", "weight_kg"]:
            if f in validated_data:
                setattr(instance, f, validated_data.get(f))

        if photo_file:
            if user.photo_path:
                delete_file_if_exists(user.photo_path)
            user.photo_path = save_uploaded_file(
                photo_file, entity="Users", clinic_slug=str(instance.clinic.id), name=str(user.id)
            )

        user.save()
        instance.save()
        return {"user": user, "patient": instance}
class PatientCreateUpdateResponseSerializer(serializers.Serializer):
    user = UserAccountReadSerializer()
    patient = PatientReadSerializer()

class PatientMiniSerializer(serializers.Serializer):
    id = serializers.CharField(read_only=True)
    full_name = serializers.CharField(source="user.full_name", read_only=True)
    email = serializers.EmailField(source="user.email", read_only=True)
    phone = serializers.CharField(source="user.phone", read_only=True)
    photo_url = serializers.CharField(source="user.photo_url", read_only=True)
    
class PatientPublicSignupSerializer(serializers.Serializer):
    # Identité + compte
    email = serializers.EmailField(required=True)
    password = serializers.CharField(write_only=True, min_length=6, required=True)
    full_name = serializers.CharField(max_length=160, required=True)
    phone = serializers.CharField(max_length=30, allow_blank=True, required=False)

    # Profil patient (adapte selon ton modèle)
    date_naissance = serializers.DateField(required=False, allow_null=True)
    adresse = serializers.CharField(required=False, allow_blank=True)
    genre = serializers.ChoiceField(choices=["HOMME","FEMME"], required=False)
    blood_type = serializers.CharField(required=False, allow_blank=True)
    allergies = serializers.ListField(child=serializers.CharField(), required=False)
    chronic_diseases = serializers.ListField(child=serializers.CharField(), required=False)
    height_cm = serializers.IntegerField(required=False, allow_null=True)
    weight_kg = serializers.IntegerField(required=False, allow_null=True)
    
    

    # Optionnel : rattacher à une clinique dès l’inscription
    clinic_id = serializers.CharField(required=False, allow_blank=True)

    def validate_email(self, v):
        email_norm = v.strip().lower()
        clinic = None
        cid = self.initial_data.get("clinic_id")
        if cid:
            # Si clinic_id fourni et valide, on veut l’unicité (email, clinic)
            if OBJECT_ID_RE.fullmatch(str(cid)):
                clinic = Clinic.objects(id=cid).first()
        if UserAccount.objects(email=email_norm, clinic=clinic).first():
            raise serializers.ValidationError("Un compte existe déjà avec cet email pour cette clinique.")
        return email_norm


    def validate_clinic_id(self, v):
        if not v:
            return None
        if not OBJECT_ID_RE.fullmatch(str(v)):
            raise serializers.ValidationError("clinic_id invalide.")
        clinic = Clinic.objects(id=v).first()
        if not clinic:
            raise serializers.ValidationError("Clinique introuvable.")
        # Option: interdire l’inscription si clinique en pause
        if getattr(clinic, "status", "ACTIVE") != "ACTIVE":
            raise serializers.ValidationError("Cette clinique n'accepte pas d'inscriptions pour le moment.")
        return str(clinic.id)

    def create(self, validated):
        # 0) Résolution éventuelle de la clinique
        clinic = None
        if validated.get("clinic_id"):
            clinic = Clinic.objects(id=validated["clinic_id"]).first()

        # 1) Normaliser / vérifier l'unicité applicative (défense en profondeur)
        email_norm = validated["email"].strip().lower()
        if UserAccount.objects(email=email_norm, clinic=clinic).first():
            raise serializers.ValidationError(
                {"email": "Un compte existe déjà avec cet email pour cette clinique."}
            )

        user = None
        patient = None

        try:
            # 2) Écritures DB (UserAccount puis Patient)
            user = UserAccount(
                email=email_norm,
                password_hash=make_password(validated["password"]),
                full_name=validated["full_name"].strip(),
                phone=(validated.get("phone") or "").strip(),
                role=ROLE_PATIENT,
                clinic=clinic,
                is_active=True,  # ou False si tu veux activer après vérif email
            )
            try:
                user.save()  # peut lever NotUniqueError si index unique en base
            except NotUniqueError as e:
                # Conflit niveau index unique (course condition)
                raise serializers.ValidationError(
                    {"email": "Un compte existe déjà avec cet email pour cette clinique.", "detail": str(e)}
                )

            patient = Patient(
                user=user,
                clinic=clinic,
                date_naissance=validated.get("date_naissance"),
                adresse=validated.get("adresse", "") or "",
                genre=validated.get("genre"),
                blood_type=validated.get("blood_type", "") or "",
                allergies=validated.get("allergies") or [],
                chronic_diseases=validated.get("chronic_diseases") or [],
                height_cm=validated.get("height_cm"),
                weight_kg=validated.get("weight_kg"),
            )
            patient.save()

            # 3) Effets externes éventuels (ex: email de bienvenue) — FACULTATIF
            # login_url = "https://app.medflow.tn/auth/login"
            # send_patient_welcome_email(email=user.email, name=user.full_name,
            #     clinic_name=clinic.name if clinic else "MedFlow",
            #     login_url=login_url, temp_password="(déjà choisi par l’utilisateur)")

            return {"user": user, "patient": patient}

        except Exception as e:
            # 4) Compensation : supprimer ce qui a été créé si quelque chose casse
            if patient:
                try:
                    patient.delete()
                except Exception:
                    pass
            if user:
                try:
                    user.delete()
                except Exception:
                    pass
            raise serializers.ValidationError({"detail": f"Echec d'inscription du patient: {str(e)}"})