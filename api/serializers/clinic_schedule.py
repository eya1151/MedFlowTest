import re
from rest_framework import serializers
from mongoengine.errors import NotUniqueError
from api.models.clinic_schedule import ClinicSchedule, TimeRange
from api.models import Clinic
from api.serializers.clinic import ClinicMiniSerializer  # import OK car on référence 'ClinicSchedule' -> 'Clinic' en string côté modèle

TIME_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")

class ClinicTimeRangeSerializer(serializers.Serializer):
    start = serializers.CharField(required=True)
    end   = serializers.CharField(required=True)
    
    class Meta:
        ref_name = "ClinicTimeRange"

    def validate(self, attrs):
        s, e = attrs["start"], attrs["end"]
        if not TIME_RE.fullmatch(s) or not TIME_RE.fullmatch(e):
            raise serializers.ValidationError("start/end doivent être au format HH:MM (24h).")
        if s >= e:
            raise serializers.ValidationError("start doit être strictement < end.")
        return attrs

class ClinicScheduleReadSerializer(serializers.Serializer):
    id        = serializers.CharField(read_only=True)
    clinic    = ClinicMiniSerializer()
    weekday   = serializers.IntegerField()
    open      = serializers.BooleanField()
    emergency = serializers.BooleanField()
    slots     = ClinicTimeRangeSerializer(many=True)
    
    class Meta:
        ref_name = "ClinicScheduleRead"

    def to_representation(self, obj: ClinicSchedule):
        return {
            "id": str(obj.id),
            "clinic": ClinicMiniSerializer().to_representation(obj.clinic),
            "weekday": obj.weekday,
            "open": bool(obj.open),
            "emergency": bool(obj.emergency),
            "slots": [{"start": s.start, "end": s.end} for s in (obj.slots or [])],
        }

class ClinicScheduleCreateUpdateSerializer(serializers.Serializer):
    clinic    = serializers.CharField(required=True)
    weekday   = serializers.IntegerField(min_value=0, max_value=6, required=True)
    open      = serializers.BooleanField(required=False, default=True)
    emergency = serializers.BooleanField(required=False, default=False)
    slots     = ClinicTimeRangeSerializer(many=True, required=False)
    
    class Meta:
        ref_name = "ClinicScheduleCU"

    def validate_clinic(self, clinic):
        c = Clinic.objects(id=clinic).first()
        if not c:
            raise serializers.ValidationError("Clinique introuvable.")
        return str(c.id)

    def validate(self, attrs):
        # anti-chevauchement des slots
        slots = attrs.get("slots") or []
        xs = sorted(slots, key=lambda p: p["start"])
        for i in range(1, len(xs)):
            if xs[i-1]["end"] > xs[i]["start"]:
                raise serializers.ValidationError(
                    f"Chevauchement: {xs[i-1]['start']}-{xs[i-1]['end']} avec {xs[i]['start']}-{xs[i]['end']}"
                )
        return attrs

    def create(self, validated):
        clinic = Clinic.objects(id=validated["clinic"]).first()
        # If a schedule for this clinic+weekday already exists, delete it so we can replace it.
        existing = ClinicSchedule.objects(clinic=clinic, weekday=validated["weekday"]).first()
        if existing:
            existing.delete()

        obj = ClinicSchedule(
            clinic=clinic,
            weekday=validated["weekday"],
            open=validated.get("open", True),
            emergency=validated.get("emergency", False),
            slots=[TimeRange(**s) for s in (validated.get("slots") or [])],
        )
        try:
            obj.save()
        except NotUniqueError:
            # Very unlikely, can happen in a race condition — surface a friendly message.
            raise serializers.ValidationError({"weekday": "Conflit d’unicité (clinic, weekday)."})
        return obj

    def update(self, instance: ClinicSchedule, validated):
        if "weekday" in validated:
            instance.weekday = validated["weekday"]
        if "open" in validated:
            instance.open = bool(validated["open"])
        if "emergency" in validated:
            instance.emergency = bool(validated["emergency"])
        if "slots" in validated:
            instance.slots = [TimeRange(**s) for s in (validated.get("slots") or [])]
        try:
            instance.save()
        except NotUniqueError:
            raise serializers.ValidationError({"weekday": "Conflit d’unicité (clinic, weekday)."})
        return instance
