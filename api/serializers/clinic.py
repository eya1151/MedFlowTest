from django.contrib.auth.hashers import make_password
from rest_framework import serializers
from rest_framework_mongoengine.serializers import DocumentSerializer
from drf_spectacular.utils import extend_schema_field

from mongoengine.errors import NotUniqueError, ValidationError as MEValidationError
from api.models import Clinic
from api.models.clinic import Section, FaqEntry
from api.utils.authz import is_superadmin

from api.utils.storage import save_uploaded_file, delete_file_if_exists
import re
OBJECT_ID_RE = re.compile(r"[0-9a-f]{24}", re.IGNORECASE)


def _normalize_faq_dict(d):
    """Normalize various possible FAQ dict shapes into {'question', 'reponse'}.

    Accepts keys like 'question'/'reponse', 'q'/'a', or 'question'/'answer'.
    """
    if not isinstance(d, dict):
        raise TypeError("faq entry must be a dict")
    # prefer full names
    if "question" in d or "reponse" in d:
        return {"question": d.get("question", ""), "reponse": d.get("reponse", "")}
    # short keys
    if "q" in d or "a" in d:
        return {"question": d.get("q", ""), "reponse": d.get("a", "")}
    # english keys
    if "answer" in d and "question" in d:
        return {"question": d.get("question", ""), "reponse": d.get("answer", "")}
    # fallback: try to map first two values to question/reponse
    # not ideal but better than failing silently
    keys = list(d.keys())
    if len(keys) >= 1:
        q = d.get(keys[0], "")
    else:
        q = ""
    a = d.get(keys[1], "") if len(keys) >= 2 else ""
    return {"question": q, "reponse": a}


def _normalize_section_dict(d):
    """Normalize various possible Section dict shapes into keys the Section EmbeddedDocument accepts.

    Accepts shapes like {id,label,locked,visible} or legacy {ordre,titre,description}.
    """
    if not isinstance(d, dict):
        raise TypeError("section entry must be a dict")
    # modern shape
    if "id" in d or "label" in d or "visible" in d or "locked" in d:
        return {
            "id": d.get("id", None),
            "label": d.get("label", d.get("titre", None)),
            "locked": bool(d.get("locked", False)),
            "visible": bool(d.get("visible", True)),
            "ordre": d.get("ordre", None),
            "titre": d.get("titre", None),
            "description": d.get("description", None),
        }
    # legacy shape
    if "titre" in d or "ordre" in d:
        return {
            "ordre": d.get("ordre", None),
            "titre": d.get("titre", None),
            "description": d.get("description", None),
            "id": d.get("id", None),
            "label": d.get("titre", None),
            "locked": bool(d.get("locked", False)),
            "visible": bool(d.get("visible", True)),
        }
    # english keys fallback
    if "title" in d:
        return {
            "id": d.get("id", None),
            "label": d.get("label", d.get("title", None)),
            "locked": bool(d.get("locked", False)),
            "visible": bool(d.get("visible", True)),
            "ordre": d.get("ordre", None),
            "titre": d.get("title", None),
            "description": d.get("description", None),
        }
    # fallback: map first keys heuristically
    keys = list(d.keys())
    mapped = {"id": None, "label": None, "locked": False, "visible": True, "ordre": None, "titre": None, "description": None}
    if len(keys) >= 1:
        mapped["label"] = d.get(keys[0])
    if len(keys) >= 2:
        mapped["description"] = d.get(keys[1])
    return mapped

class ClinicReadSerializer(serializers.Serializer):
    id = serializers.CharField(read_only=True)
    slug = serializers.CharField()
    name = serializers.CharField()
    address = serializers.CharField()
    country = serializers.CharField()
    city = serializers.CharField()
    phone = serializers.CharField()
    urgency_phone = serializers.CharField(allow_blank=True, required=False)
    allwaysUrgency = serializers.BooleanField()
    email = serializers.EmailField()
    website = serializers.CharField(allow_blank=True, required=False)
    is_active = serializers.BooleanField()
    status = serializers.CharField()
    primary_color = serializers.CharField(allow_blank=True, required=False)
    secondary_color = serializers.CharField(allow_blank=True, required=False)
    accent_color = serializers.CharField(allow_blank=True, required=False)
    slogan = serializers.CharField(allow_blank=True, required=False)
    hero_image_url = serializers.CharField(read_only=True, allow_null=True)
    about_image_url = serializers.CharField(read_only=True, allow_null=True)
    about_text = serializers.CharField(required=False, allow_blank=True)
    horaires = serializers.CharField(required=False, allow_blank=True)
    specialites = serializers.ListField(child=serializers.CharField(), required=False)
    logo_url = serializers.CharField(read_only=True, allow_null=True)
    images_urls = serializers.ListField(child=serializers.CharField(), read_only=True)
    subtitle = serializers.CharField(allow_blank=True, required=False)
    sections = serializers.ListField(child=serializers.DictField(), required=False)
    faq = serializers.ListField(child=serializers.DictField(), required=False)
    date_demande_creation = serializers.DateTimeField(read_only=True, allow_null=True)
    date_approbation = serializers.DateTimeField(read_only=True, allow_null=True)

    def to_representation(self, obj: Clinic):
        return {
            "id": str(obj.id),
            "slug": obj.slug,
            "name": obj.name,
            "address": obj.address,
            "country": obj.country,
            "city": obj.city,
            "phone": obj.phone,
            "urgency_phone": obj.urgency_phone ,
            "alwaysUrgency": obj.alwaysUrgency,
            "email": obj.email,
            "website": obj.website or "",
            "status": getattr(obj, "status", Clinic.STATUS_ACTIVE),
            "is_active": bool(obj.is_active),
            "specialites": obj.specialites or [],
            "logo_url": obj.logo_url,
            "images_urls": obj.images_urls,
            "primary_color": obj.primary_color or "",
            "secondary_color": obj.secondary_color or "",
            "accent_color": obj.accent_color or "",
            "slogan": obj.slogan or "",
            "hero_image_url": obj.hero_image_url,
            "about_image_url": obj.about_image_url,
            "about_text": obj.about_text or "",
            "horaires": obj.horaires or "",
            "subtitle": obj.subtitle or "",
            "date_demande_creation": obj.date_demande_creation,
            "date_approbation": obj.date_approbation,
            # convert embedded documents to plain dicts for the API
            "sections": [
                {
                    "id": getattr(s, "id", None),
                    "label": getattr(s, "label", getattr(s, "titre", "")),
                    "locked": bool(getattr(s, "locked", False)),
                    "visible": bool(getattr(s, "visible", True)),
                    "ordre": getattr(s, "ordre", None),
                    "titre": getattr(s, "titre", None),
                    "description": getattr(s, "description", ""),
                }
                for s in (obj.sections or [])
            ],
            "faq": [
                {"question": getattr(f, "question", ""), "reponse": getattr(f, "reponse", "")} for f in (obj.faq or [])
            ],
           
        }

class ClinicCreateUpdateSerializer(serializers.Serializer):
    # Champs texte/booleans (JSON ou form-data)
    slug = serializers.CharField(max_length=50,allow_blank=True)
    name = serializers.CharField(max_length=200,allow_blank=True)
    address = serializers.CharField(max_length=300,allow_blank=True)
    country = serializers.CharField(max_length=100,allow_blank=True)
    city = serializers.CharField(max_length=100,allow_blank=True)
    phone = serializers.CharField(max_length=20,allow_blank=True)
    urgency_phone = serializers.CharField(max_length=20,allow_blank=True,required = False)
    alwaysUrgency = serializers.BooleanField(allow_null=True, required=False)
    email = serializers.EmailField(allow_blank=True)
    website = serializers.CharField(allow_blank=True, required=False)
    is_active = serializers.BooleanField(required=False)

    status = serializers.ChoiceField(choices=Clinic.STATUSES, required=False, allow_blank=True)
    specialites = serializers.ListField(child=serializers.CharField(), required=False)
    subtitle = serializers.CharField(required=False, allow_blank=True)
    sections = serializers.ListField(child=serializers.DictField(), required=False)
    faq = serializers.ListField(child=serializers.DictField(), required=False)
    
    primary_color   = serializers.CharField(required=False, allow_blank=True)
    secondary_color = serializers.CharField(required=False, allow_blank=True)
    accent_color    = serializers.CharField(required=False, allow_blank=True)
    slogan          = serializers.CharField(required=False, allow_blank=True)
    about_text      = serializers.CharField(required=False, allow_blank=True)
    horaires        = serializers.CharField(required=False, allow_blank=True)

    # FICHIERS (multipart)
    logo = serializers.ImageField(required=False, allow_null=True)
    images = serializers.ListField(child=serializers.ImageField(), required=False, write_only=True)
    hero_image  = serializers.ImageField(required=False, allow_null=True)
    about_image = serializers.ImageField(required=False, allow_null=True)
    
    

    # Flags optionnels
    clear_images = serializers.BooleanField(required=False, default=False)

    def _save_logo_if_any(self, clinic: Clinic, request):
        logo_file = request.FILES.get("logo") if request else None
        if logo_file:
            if clinic.logo_path:
                delete_file_if_exists(clinic.logo_path)
            clinic.logo_path = save_uploaded_file(
                logo_file,
                entity="logo",                # => images/clinics/<slug>/logo/<file>
                clinic_slug=str(clinic.id),
                name=clinic.name
            )
    def _save_hero_if_any(self, clinic, request):
        f = request.FILES.get("hero_image") if request else None
        if f:
            if clinic.hero_image_path:
                delete_file_if_exists(clinic.hero_image_path)
            clinic.hero_image_path = save_uploaded_file(
                f, entity="hero", clinic_slug=str(clinic.id), name="hero"
            )

    def _save_about_if_any(self, clinic, request):
        f = request.FILES.get("about_image") if request else None
        if f:
            if clinic.about_image_path:
                delete_file_if_exists(clinic.about_image_path)
            clinic.about_image_path = save_uploaded_file(
                f, entity="about", clinic_slug=str(clinic.id), name="about"
            )

    def _save_gallery_if_any(self, clinic: Clinic, request, clear: bool):
        files = request.FILES.getlist("images") if request else []
        if clear:
            # supprimer les anciennes
            for p in clinic.images_paths or []:
                delete_file_if_exists(p)
            clinic.images_paths = []
        for f in files:
            rel = save_uploaded_file(
                f,
                entity="gallery",             # => images/clinics/<slug>/gallery/<file>
                clinic_slug=str(clinic.id),
                name=clinic.name
            )
            clinic.images_paths = (clinic.images_paths or []) + [rel]
    def _apply_status_fields(self, clinic: Clinic, data: dict, *, user):
            # Seul le SUPER_ADMIN peut changer le statut
            want_status = data.get("status", None)
            if want_status is not None:
                if not is_superadmin(user):
                    raise serializers.ValidationError({"status": "Seul le SUPER_ADMIN peut changer le statut."})
                clinic.status = want_status
                clinic.is_active = (want_status == Clinic.STATUS_ACTIVE)
            else:
                # Compat: si l’UI legacy envoie is_active sans status
                if "is_active" in data:
                    clinic.is_active = bool(data["is_active"])
                    clinic.status = Clinic.STATUS_ACTIVE if clinic.is_active else Clinic.STATUS_PAUSED

    def create(self, validated):
        request = self.context.get("request")
        clear = bool(validated.pop("clear_images", False))
        user = request.user if request else None

        # convert incoming plain dicts to embedded documents
        _sections = validated.get("sections", []) or []
        _faq = validated.get("faq", []) or []
        try:
            sections_objs = []
            for s in _sections:
                if isinstance(s, dict):
                    ns = _normalize_section_dict(s)
                    sections_objs.append(Section(**ns))
                else:
                    sections_objs.append(s)
        except Exception:
            raise serializers.ValidationError({"sections": "Invalid section format."})
        try:
            faq_objs = []
            for f in _faq:
                if isinstance(f, dict):
                    nf = _normalize_faq_dict(f)
                    faq_objs.append(FaqEntry(**nf))
                else:
                    faq_objs.append(f)
        except Exception:
            raise serializers.ValidationError({"faq": "Invalid faq format."})

        clinic = Clinic(
            slug=validated["slug"].strip().lower(),
            name=validated["name"].strip(),
            address=validated["address"].strip(),
            country=validated["country"].strip(),
            city=validated["city"].strip(),
            phone=validated["phone"].strip(),
            urgency_phone=validated.get("urgency_phone","").strip(),
            alwaysUrgency=validated.get("alwaysUrgency", False),
            email=validated["email"].strip().lower(),
            website=validated.get("website", "").strip() or None,
            primary_color=validated.get("primary_color") or "",
            secondary_color=validated.get("secondary_color") or "",
            accent_color=validated.get("accent_color") or "",
            slogan=validated.get("slogan") or "",
            about_text=validated.get("about_text") or "",
            horaires=validated.get("horaires") or "",
            is_active=validated.get("is_active", True),
            specialites=validated.get("specialites", []),
            subtitle=validated.get("subtitle") or "",
            sections=sections_objs,
            faq=faq_objs,
        )
        self._apply_status_fields(clinic, validated, user=user)

        try:
            # On sauve d'abord le doc pour être sûr que clinic.slug existe
            clinic.save()
        except NotUniqueError as e:
            raise serializers.ValidationError({"_error": "Contrainte d'unicité violée", "detail": str(e)})

        
        # Fichiers
        self._save_logo_if_any(clinic, request)
        self._save_hero_if_any(clinic, request)
        self._save_about_if_any(clinic, request)
        self._save_gallery_if_any(clinic, request, clear)

        clinic.save()
        return clinic

    def update(self, instance: Clinic, validated):
        request = self.context.get("request")
        clear = bool(validated.pop("clear_images", False))
        user = request.user if request else None
        
          # --- gérer le slug en premier (autorisé)
        if "slug" in validated:
            new_slug_raw = (validated["slug"] or "").strip().lower()
            # on n'impose pas non plus qu'il soit différent, on normalise
            if not new_slug_raw:
                raise serializers.ValidationError({"slug": "Le slug ne peut pas être vide."})
            if new_slug_raw != instance.slug:
                # Vérif d'unicité côté app (plus joli que NotUniqueError)
                exists = Clinic.objects(slug=new_slug_raw, id__ne=instance.id).first()
                if exists:
                    raise serializers.ValidationError({"slug": "Ce slug est déjà utilisé par une autre clinique."})
                instance.slug = new_slug_raw
                
                
        # MàJ simples
        string_fields = [
            "name","address","phone","website","country","city",
            "primary_color","secondary_color","accent_color",
            "slogan","about_text","horaires","urgency_phone","subtitle","email","slug",
        ]
        bool_fields = ["alwaysUrgency", "is_active"]  # <- booléens

        for f in string_fields:
            if f in validated:
                val = validated[f]
                setattr(instance, f, (val or "").strip() or None)

        for f in bool_fields:
            if f in validated:
                setattr(instance, f, bool(validated[f]))
        if "is_active" in validated:
            instance.is_active = bool(validated["is_active"])

        if "email" in validated:
            instance.email = validated["email"].strip().lower()
            
        if "specialites" in validated:
            instance.specialites = validated["specialites"] or []
        if "subtitle" in validated:
            instance.subtitle = validated["subtitle"] or ""
        if "sections" in validated:
            # convert to embedded docs
            _sections = validated["sections"] or []
            try:
                section_list = []
                for s in _sections:
                    if isinstance(s, dict):
                        ns = _normalize_section_dict(s)
                        section_list.append(Section(**ns))
                    else:
                        section_list.append(s)
                instance.sections = section_list
            except Exception:
                raise serializers.ValidationError({"sections": "Format de section invalide."})
        if "faq" in validated:
            _faq = validated["faq"] or []
            try:
                faq_list = []
                for f in _faq:
                    if isinstance(f, dict):
                        nf = _normalize_faq_dict(f)
                        faq_list.append(FaqEntry(**nf))
                    else:
                        faq_list.append(f)
                instance.faq = faq_list
            except Exception:
                raise serializers.ValidationError({"faq": "Format de FAQ invalide."})

        # Fichiers
        self._apply_status_fields(instance, validated, user=user)
        self._save_logo_if_any(instance, request)
        self._save_gallery_if_any(instance, request, clear)
        self._save_hero_if_any(instance, request)
        self._save_about_if_any(instance, request)

        try:
            instance.save()
        except NotUniqueError as e:
            raise serializers.ValidationError({"_error": "Contrainte d'unicité violée", "detail": str(e)})

        return instance

class ClinicMiniSerializer(serializers.Serializer):
    id = serializers.CharField(read_only=True)
    slug = serializers.CharField()
    name = serializers.CharField()
class ClinicStatsSerializer(serializers.Serializer):
    clinic = ClinicMiniSerializer()
    total_patients = serializers.IntegerField()
    total_doctors = serializers.IntegerField()
    total_receptionists = serializers.IntegerField()   
    
    
# -------------------------------
# Helper : clinic_id obligatoire
# -------------------------------
class ClinicIdRequiredMixin(serializers.Serializer):
    clinic_id = serializers.CharField(
        required=True,
        help_text="ObjectId MongoDB (24 hex) de la clinique",
    )

    def _resolve_clinic(self, attrs):
        cid = attrs.get("clinic_id") or getattr(self, "initial_data", {}).get("clinic_id")
        if not cid or not OBJECT_ID_RE.fullmatch(str(cid)):
            raise serializers.ValidationError({"clinic_id": "clinic_id invalide (ObjectId 24 hex attendu)."})
        clinic = Clinic.objects(id=cid).first()
        if not clinic:
            raise serializers.ValidationError({"clinic_id": "Clinique introuvable."})
        return clinic

class ClinicStatusSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=Clinic.STATUSES)