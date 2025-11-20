import datetime
from rest_framework import serializers
from api.models import ClinicRequest, Clinic, UserAccount, AdminClinic, ROLE_ADMIN_CLINIC
from mongoengine.errors import NotUniqueError
from django.contrib.auth.hashers import make_password
from api.utils.storage import save_uploaded_file, delete_file_if_exists
from api.utils.authz import is_superadmin
import re, secrets, string
from api.utils.mailer import send_admin_welcome_email, send_admin_existing_account_email

import shutil
from pathlib import Path

from django.conf import settings

from api.utils.authz import is_superadmin



_slug_re = re.compile(r"[^a-z0-9-]+")

def slugify_loose(s: str) -> str:
    s = (s or "").strip().lower().replace(" ", "-")
    s = _slug_re.sub("-", s)
    return s.strip("-")

def gen_password(n=12):
    alphabet = string.ascii_letters + string.digits
    return "".join(secrets.choice(alphabet) for _ in range(n))

class ClinicRequestPublicCreateSerializer(serializers.Serializer):
    # champs “visiteur”
    clinic_name = serializers.CharField(max_length=200)
    clinic_slug = serializers.CharField(max_length=60)
    admin_name  = serializers.CharField(max_length=160)
    admin_email = serializers.EmailField()
    admin_phone = serializers.CharField(max_length=30)
    address     = serializers.CharField(max_length=300)
    country     = serializers.CharField(max_length=100)
    city        = serializers.CharField(max_length=100)

    logo = serializers.ImageField(required=False, allow_null=True)

    def validate_clinic_slug(self, value):
        s = slugify_loose(value)
        if not s:
            raise serializers.ValidationError("Slug invalide.")
        if ClinicRequest.objects(clinic_slug=s).first() or Clinic.objects(slug=s).first():
            raise serializers.ValidationError("Ce slug est déjà utilisé.")
        return s

    def create(self, validated):
        request = self.context.get("request")
        # normaliser le slug
        slug = self.validate_clinic_slug(validated["clinic_slug"])

        cr = ClinicRequest(
            clinic_name=validated["clinic_name"].strip(),
            clinic_slug=slug,
            admin_name=validated["admin_name"].strip(),
            admin_email=validated["admin_email"].strip().lower(),
            admin_phone=validated["admin_phone"].strip(),
            address=validated["address"].strip(),
            country=validated["country"].strip(),
            city=validated["city"].strip()
        ).save()

        logo_file = request.FILES.get("logo") if request else None
        if logo_file:
            # on stocke en attente sous: images/clinic-requests/<slug>/logo/<fichier>
            cr.logo_path = save_uploaded_file(
                logo_file, entity=f"clinic-requests/{slug}/logo", clinic_slug="global", name=cr.clinic_name
            )
            cr.save()
        return cr


class ClinicRequestReadSerializer(serializers.Serializer):
    id          = serializers.CharField(read_only=True)
    clinic_name = serializers.CharField()
    clinic_slug = serializers.CharField()
    admin_name  = serializers.CharField()
    admin_email = serializers.EmailField()
    admin_phone = serializers.CharField()
    address     = serializers.CharField()
    country     = serializers.CharField()
    city        = serializers.CharField()
    logo_url    = serializers.CharField(allow_null=True, read_only=True)
    created_at  = serializers.DateTimeField()
    updated_at  = serializers.DateTimeField()
 
    def to_representation(self, obj: ClinicRequest):
        from django.conf import settings
        return {
            "id": str(obj.id),
            "clinic_name": obj.clinic_name,
            "clinic_slug": obj.clinic_slug,
            "admin_name": obj.admin_name,
            "admin_email": obj.admin_email,
            "admin_phone": obj.admin_phone,
            "address": obj.address,
            "country": obj.country,
            "city": obj.city,
            "logo_url": f"{settings.MEDIA_URL}{obj.logo_path}" if obj.logo_path else None,
            "created_at": obj.created_at,
            "updated_at": obj.updated_at,
   
        }



# ---------- utils internes ----------

def _safe_copy(src_abs: str, dest_abs: str) -> str:
    """
    Copie src_abs -> dest_abs ; s'il existe déjà, ajoute un suffixe _1, _2, ...
    Retourne le chemin absolu final écrit.
    """
    dest_path = Path(dest_abs)
    dest_dir = dest_path.parent
    dest_dir.mkdir(parents=True, exist_ok=True)

    base = dest_path.stem
    ext = dest_path.suffix
    candidate = dest_path
    i = 1
    while candidate.exists():
        candidate = dest_dir / f"{base}_{i}{ext}"
        i += 1

    shutil.copy2(src_abs, candidate)
    return str(candidate)


def _rehome_logo_from_request(cr: ClinicRequest, clinic: Clinic) -> None:
    """
    Déplace/recopie le logo de la ClinicRequest dans le dossier définitif de la clinic :
    images/clinics/<clinic_id>/logo/<file>
    Met à jour clinic.logo_path et supprime l'ancien fichier s'il existait.
    """
    rel_src = (cr.logo_path or "").strip()
    if not rel_src:
        return  # pas de logo sur la demande

    # chemins absolus
    media_root = Path(settings.MEDIA_ROOT)
    src_abs = media_root / rel_src.lstrip("/")

    if not src_abs.exists() or not src_abs.is_file():
        # pas de fichier en disque : on ne fait rien
        return

    # dossier/cible
    filename = src_abs.name
    dest_rel_dir = f"images/clinics/{str(clinic.id)}/logo"
    dest_abs_dir = media_root / dest_rel_dir
    dest_abs = dest_abs_dir / filename

    # copie avec gestion de collisions
    written_abs = _safe_copy(str(src_abs), str(dest_abs))

    # chemin relatif (depuis MEDIA_ROOT) à stocker en DB
    written_rel = str(Path(written_abs).relative_to(media_root)).replace("\\", "/")
    clinic.logo_path = written_rel
    clinic.save()

    # on peut supprimer l’original (optionnel)
    try:
        src_abs.unlink(missing_ok=True)  # py3.8+: si <3.8, faire un os.remove dans un try
    except Exception:
        pass


# ---------- serializers ----------

class ClinicRequestApproveSerializer(serializers.Serializer):
    """
    Action SUPER_ADMIN: approuver -> crée Clinic + UserAccount(ADMIN_CLINIC) + AdminClinic
    Option: définir un password (sinon auto-généré).
    Déplace aussi le logo de la demande vers le dossier définitif de la clinique.
    """
    admin_password = serializers.CharField(required=False, allow_blank=True, min_length=6)

    def validate(self, attrs):
        user = self.context["request"].user
        if not is_superadmin(user):
            raise serializers.ValidationError({"_error": "Accès réservé au SUPER_ADMIN."})
        return attrs

    def save(self, **kwargs):
        cr: ClinicRequest = self.context["clinic_request"]

        # 1) Slug collision
        if Clinic.objects(slug=cr.clinic_slug).first():
            raise serializers.ValidationError({
                "clinic_slug": "Ce slug est déjà utilisé par une clinique existante."
            })

        # 2) Créer la clinique
        clinic = Clinic(
            slug=cr.clinic_slug,
            name=cr.clinic_name,
            address=cr.address,
            country=cr.country,
            city=cr.city,
            phone=cr.admin_phone,
            email=cr.admin_email,
            website=None,
            is_active=True,
            services=[],
            specialites=[],
            date_demande_creation=cr.created_at,
            date_approbation=datetime.datetime.utcnow(),
            # IMPORTANT : on NE fixe pas logo_path ici, on le ré-hébergera juste après
            # depuis cr.logo_path -> images/clinics/<clinic_id>/logo/<file>
        ).save()

        # 3) Récupérer/créer le compte admin
        user = UserAccount.objects(email=cr.admin_email, clinic=clinic).first()
        if not user:
            pwd = self.validated_data.get("admin_password") or gen_password()
            user = UserAccount(
                email=cr.admin_email,
                password_hash=make_password(pwd),
                full_name=cr.admin_name,
                phone=cr.admin_phone,
                role=ROLE_ADMIN_CLINIC,
                clinic=clinic,
            ).save()
            generated_password = pwd
        else:
            generated_password = None
            if user.role != ROLE_ADMIN_CLINIC:
                user.role = ROLE_ADMIN_CLINIC
                user.save()

        # 4) Lier AdminClinic
        existing_link = AdminClinic.objects(user=user, clinic=clinic).first()
        if not existing_link:
            try:
                AdminClinic(user=user, clinic=clinic).save()
            except NotUniqueError:
                existing_link = AdminClinic.objects(user=user, clinic=clinic).first()
                if not existing_link:
                    raise

        # 5) Ré-héberger le logo de la demande vers la clinique
        _rehome_logo_from_request(cr, clinic)

        # 6) Supprimer la demande
        cr.delete()

        # 7) Email
        login_url = "http://" + clinic.slug + ".medflow.localhost:5173/login"
        if generated_password:
            email_sent = send_admin_welcome_email(
                admin_email=user.email,
                admin_name=user.full_name,
                clinic_name=clinic.name,
                login_url=login_url,
                temp_password=generated_password,
            )
        else:
            email_sent = send_admin_existing_account_email(
                admin_email=user.email,
                admin_name=user.full_name,
                clinic_name=clinic.name,
                login_url=login_url,
            )

        return {
            "clinic": clinic,
            "admin_user": user,
            "generated_password": generated_password,
            "email_sent": email_sent,
        }


class ClinicRequestRejectSerializer(serializers.Serializer):
    reason = serializers.CharField(allow_blank=True, required=False)

    def validate(self, attrs):
        user = self.context["request"].user
        if not is_superadmin(user):
            raise serializers.ValidationError({"_error": "Accès réservé au SUPER_ADMIN."})
        return attrs

    def save(self, **kwargs):
        cr: ClinicRequest = self.context["clinic_request"]
        # (optionnel) supprimer le fichier logo de la demande
        try:
            if cr.logo_path:
                abs_path = Path(settings.MEDIA_ROOT) / cr.logo_path.lstrip("/")
                abs_path.unlink(missing_ok=True)
        except Exception:
            pass

        cr.delete()
        return cr
