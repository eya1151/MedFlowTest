# api/serializers/consultation_request.py
import re
from rest_framework import serializers
from mongoengine.errors import ValidationError as MEValidationError
from api.models import Clinic, Doctor, Patient, Consultation, ConsultationRequest, UserAccount
from api.serializers.doctor import DoctorMiniSerializer
from api.serializers.patient import PatientMiniSerializer
from api.serializers.clinic import ClinicMiniSerializer
from api.utils.authz import is_patient, is_receptionist, is_clinic_admin, is_superadmin, resolve_user_clinic

TIME_RE  = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
DATE_RE  = re.compile(r"^\d{4}-\d{2}-\d{2}$")   # "YYYY-MM-DD"
OBJECT_ID_RE = re.compile(r"^[0-9a-f]{24}$", re.IGNORECASE)

class PatientTimeOptionSerializer(serializers.Serializer):
    date  = serializers.CharField()
    start = serializers.CharField()
    end   = serializers.CharField()

    def validate(self, attrs):
        d, s, e = attrs.get("date"), attrs.get("start"), attrs.get("end")
        if not DATE_RE.fullmatch(d or ""):
            raise serializers.ValidationError("date doit être au format YYYY-MM-DD.")
        if not TIME_RE.fullmatch(s or "") or not TIME_RE.fullmatch(e or ""):
            raise serializers.ValidationError("start/end doivent être au format HH:MM.")
        if s >= e:
            raise serializers.ValidationError("start doit être strictement < end.")
        return attrs

class ConsultationRequestReadSerializer(serializers.Serializer):
    id       = serializers.CharField(read_only=True)
    doctor   = DoctorMiniSerializer(read_only=True)
    patient  = PatientMiniSerializer(read_only=True)
    clinic  = serializers.SerializerMethodField()

    statusDemandeConsultation   = serializers.ChoiceField(choices=ConsultationRequest.STATUSES)
    patient_options = PatientTimeOptionSerializer(many=True)
    receptionist_note = serializers.CharField(required=False, allow_blank=True)

    chosen_date  = serializers.CharField(allow_null=True, required=False)
    chosen_start = serializers.CharField(allow_null=True, required=False)
    chosen_end   = serializers.CharField(allow_null=True, required=False)

    def get_clinic(self, obj):
        c = getattr(obj, "clinic", None)
        if not c:
            return None
        # ici on est sûr d'avoir une vraie Clinic
        return ClinicMiniSerializer(c, context=self.context).data
    
class ConsultationRequestCreateSerializer(serializers.Serializer):
    doctor = serializers.CharField()  
    patient_options = PatientTimeOptionSerializer(many=True)

    def _current_user_account(self):
        """Récupère l’UserAccount depuis request.user (JWT)."""
        user = self.context["request"].user
        # selon ton AuthUser maison, l’ID peut être déjà un 24-hex:
        ua_id = getattr(user, "id", None) or getattr(user, "sub", None)
        if isinstance(ua_id, (bytes, int)):  # on veut une str
            ua_id = str(ua_id)
        if not ua_id or not OBJECT_ID_RE.fullmatch(ua_id):
            raise serializers.ValidationError({"_auth": "Utilisateur non valide (id manquant ou invalide)."})
        ua = UserAccount.objects(id=ua_id).first()
        if not ua:
            raise serializers.ValidationError({"_auth": "Compte utilisateur introuvable."})
        return ua

    def _current_patient(self):
        ua = self._current_user_account()
        p = Patient.objects(user=ua).first()
        if not p:
            raise serializers.ValidationError({"_auth": "Seul un patient peut créer une demande."})
        return p
    def _current_clinic(self):
        ua = self._current_user_account()
        clinic = resolve_user_clinic(ua)
        if not clinic:
            raise serializers.ValidationError({"_auth": "Aucune clinique associée à cet utilisateur."})
        return clinic

    def validate_doctor(self, value):
        if not OBJECT_ID_RE.fullmatch(value):
            raise serializers.ValidationError("Identifiant médecin invalide (ObjectId attendu).")
        doc = Doctor.objects(id=value).first()
        if not doc:
            raise serializers.ValidationError("Médecin introuvable.")
        return str(doc.id)

    def validate(self, attrs):
        # optionnel: vérifier cohérence horaire start < end pour chaque option (déjà regex-validated)
        for opt in attrs.get("patient_options") or []:
            if opt["start"] >= opt["end"]:
                raise serializers.ValidationError({"patient_options": "start doit être < end."})
        return attrs

    def create(self, validated):
        # Résoudre patient + doctor
        patient = self._current_patient()
        doctor  = Doctor.objects(id=validated["doctor"]).first()
        
          # 🔒 même clinique obligatoire
        if getattr(doctor, "clinic", None) is None or getattr(patient, "clinic", None) is None:
            raise serializers.ValidationError({"_error": "Clinique manquante pour le patient ou le médecin."})
        if str(doctor.clinic.id) != str(patient.clinic.id):
            raise serializers.ValidationError({"_error": "Le patient et le médecin doivent appartenir à la même clinique."})

        # Créer la demande
        obj = ConsultationRequest(
            doctor=doctor,
            patient=patient,
            clinic=patient.clinic,
            patient_options=validated["patient_options"],
            statusDemandeConsultation="pending",   # ou STATUS_PENDING si tu as une constante
        )
        try:
            obj.save()
        except MEValidationError as e:
            raise serializers.ValidationError({"_error": f"Erreur de validation: {e}"})
        return obj

class ConsultationRequestApproveSerializer(serializers.Serializer):
    # le réceptionniste choisit un créneau final
    date  = serializers.CharField()
    start = serializers.CharField()

    def validate(self, attrs):
        if not DATE_RE.fullmatch(attrs.get("date", "")):
            raise serializers.ValidationError({"date": "Format attendu YYYY-MM-DD."})
        if not TIME_RE.fullmatch(attrs.get("start", "")):
            raise serializers.ValidationError({"start": "Format attendu HH:MM (24h)."})
        return attrs

class ConsultationRequestRejectSerializer(serializers.Serializer):
    note = serializers.CharField(required=False, allow_blank=True)

class ConsultationRequestPendingCountSerializer(serializers.Serializer):
    clinic = ClinicMiniSerializer()
    total_pending = serializers.IntegerField()