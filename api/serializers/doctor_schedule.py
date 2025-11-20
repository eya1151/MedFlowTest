import re
from rest_framework import serializers
from mongoengine.errors import NotUniqueError
from api.models.doctor_schedule import DoctorSchedule, TimeRange
from api.models import Doctor
from api.serializers.doctor import DoctorMiniSerializer  # import OK car on référence 'DoctorSchedule' -> 'Doctor' en string côté modèle

TIME_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")

class DoctorTimeRangeSerializer(serializers.Serializer):
    start = serializers.CharField(required=True)
    end   = serializers.CharField(required=True)
    
    class Meta:
        ref_name = "DoctorTimeRange"
        
    def validate(self, attrs):
        s, e = attrs["start"], attrs["end"]
        if not TIME_RE.fullmatch(s) or not TIME_RE.fullmatch(e):
            raise serializers.ValidationError("start/end doivent être au format HH:MM (24h).")
        if s >= e:
            raise serializers.ValidationError("start doit être strictement < end.")
        return attrs

class DoctorScheduleReadSerializer(serializers.Serializer):
    id        = serializers.CharField(read_only=True)
    doctor    = DoctorMiniSerializer()
    weekday   = serializers.IntegerField()
    slots     = DoctorTimeRangeSerializer(many=True)
    
    class Meta:
        ref_name = "DoctorScheduleRead"

    def to_representation(self, obj: DoctorSchedule):
        return {
            "id": str(obj.id),
            "doctor": DoctorMiniSerializer().to_representation(obj.doctor),
            "weekday": obj.weekday,
            "slots": [{"start": s.start, "end": s.end} for s in (obj.slots or [])],
        }

class DoctorScheduleCreateUpdateSerializer(serializers.Serializer):
    doctor    = serializers.CharField(required=True)
    weekday   = serializers.IntegerField(min_value=0, max_value=6, required=True)
    slots     = DoctorTimeRangeSerializer(many=True, required=False)
    
    class Meta:
        ref_name = "DoctorScheduleCU"

    def validate_doctor(self, doctor):
        d = Doctor.objects(id=doctor).first()
        if not d:
            raise serializers.ValidationError("Médecin introuvable.")
        return str(d.id)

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
        doctor = Doctor.objects(id=validated["doctor"]).first()
        # If a schedule for this doctor+weekday already exists, delete it so we can replace it.
        existing = DoctorSchedule.objects(doctor=doctor, weekday=validated["weekday"]).first()
        if existing:
            existing.delete()

        obj = DoctorSchedule(
            doctor=doctor,
            weekday=validated["weekday"],
            slots=[TimeRange(**s) for s in (validated.get("slots") or [])],
        )
        try:
            obj.save()
        except NotUniqueError:
            # Very unlikely, can happen in a race condition — surface a friendly message.
            raise serializers.ValidationError({"weekday": "Conflit d’unicité (doctor, weekday)."})
        return obj

    def update(self, instance: DoctorSchedule, validated):
        if "weekday" in validated:
            instance.weekday = validated["weekday"]
        if "slots" in validated:
            instance.slots = [TimeRange(**s) for s in (validated.get("slots") or [])]
        try:
            instance.save()
        except NotUniqueError:
            raise serializers.ValidationError({"weekday": "Conflit d’unicité (doctor, weekday)."})
        return instance
