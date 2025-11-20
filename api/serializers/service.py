# api/serializers/service.py
from rest_framework import serializers
from drf_spectacular.utils import extend_schema_field
from api.models import Clinic
from api.models.service import Service
from api.serializers.clinic import ClinicMiniSerializer
from api.utils.storage import save_uploaded_file, delete_file_if_exists
import re

OBJECT_ID_RE = re.compile(r"[0-9a-f]{24}", re.IGNORECASE)

class ServiceReadSerializer(serializers.Serializer):
    id = serializers.CharField(read_only=True)
    clinic = serializers.SerializerMethodField()
    name = serializers.CharField()
    code = serializers.CharField()
    description = serializers.CharField()
    photo_url = serializers.CharField(allow_null=True)

    @extend_schema_field(ClinicMiniSerializer)
    def get_clinic(self, obj: Service):
        c = getattr(obj, "clinic", None)
        if not c:
            return None
        return {"id": str(c.id), "slug": c.slug, "name": c.name}

    def to_representation(self, obj: Service):
        return {
            "id": str(obj.id),
            "clinic": self.get_clinic(obj),
            "name": obj.name,
            "code": obj.code,
            "description": obj.description or "",
            "photo_url": obj.photo_url,
        }


class ServiceCreateUpdateSerializer(serializers.Serializer):
    clinic_id = serializers.CharField(required=True)
    name = serializers.CharField(max_length=120, required=True)
    code = serializers.CharField(max_length=60, required=True)
    description = serializers.CharField(allow_blank=True, required=False)
    photo = serializers.ImageField(required=False, allow_null=True, write_only=True)

    def validate_clinic_id(self, v):
        v = (v or "").strip()
        if not OBJECT_ID_RE.fullmatch(v):
            raise serializers.ValidationError("clinic_id invalide (ObjectId 24 hex).")
        clinic = Clinic.objects(id=v).first()
        if not clinic:
            raise serializers.ValidationError("Clinique introuvable.")
        return v

    def _save_photo_if_any(self, instance: Service, request):
         # récupère depuis request.FILES ou via le champ validé
        photo_file = None
        if request and "photo" in request.FILES:
            photo_file = request.FILES["photo"]
        else:
            photo_file = self.validated_data.get("photo")

        if not photo_file:
            return
        # remplace l’ancienne si elle existe
        if instance.photo_path:
            delete_file_if_exists(instance.photo_path)
        # nommage: images/clinics/<slug>/services/<code>.<ext>
        rel = save_uploaded_file(
            photo_file,
            entity="services",
            clinic_slug=str(instance.clinic.id),
            name=instance.code,
        )
        instance.photo_path = rel

    def create(self, validated):
        request = self.context.get("request")
        clinic = Clinic.objects(id=validated["clinic_id"]).first()

        # unicité code par clinique est assurée par l’index; on peut pré-valider:
        if Service.objects(clinic=clinic, code=validated["code"]).first():
            raise serializers.ValidationError({"code": "Ce code existe déjà dans cette clinique."})

        svc = Service(
            clinic=clinic,
            name=validated["name"].strip(),
            code=validated["code"].strip(),
            description=(validated.get("description") or "").strip(),
        ).save()

        self._save_photo_if_any(svc, request)
        svc.save()
        return svc

    def update(self, instance: Service, validated):
        request = self.context.get("request")

        if "code" in validated:
            new_code = (validated["code"] or "").strip()
            if new_code and new_code != instance.code and Service.objects(clinic=instance.clinic, code=new_code).first():
                raise serializers.ValidationError({"code": "Ce code existe déjà dans cette clinique."})
            if new_code:
                instance.code = new_code  # ne pas écraser par vide

        if "name" in validated:
            instance.name = (validated.get("name") or "").strip() or instance.name

        if "description" in validated:
            instance.description = (validated.get("description") or "").strip()

        self._save_photo_if_any(instance, request)
        instance.save()
        return instance