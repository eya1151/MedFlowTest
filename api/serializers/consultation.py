from rest_framework import serializers
from api.models import Doctor, Patient, Consultation, CONSULTATION_STATUS
from api.models.userAccount import UserAccount
from api.serializers.clinic import ClinicMiniSerializer, ClinicReadSerializer
from api.serializers.doctor import DoctorMiniSerializer, DoctorReadSerializer
from api.serializers.patient import PatientMiniSerializer, PatientReadSerializer
from api.utils.authz import (
    is_superadmin, is_clinic_admin, is_receptionist, is_doctor, is_patient,
    resolve_user_clinic, same_clinic,
)

def _hhmm_to_minutes(hhmm: str) -> int:
    h, m = hhmm.split(":")
    return int(h)*60 + int(m)

def _minutes_to_hhmm(total: int) -> str:
    h = total // 60
    m = total % 60
    return f"{h:02d}:{m:02d}"

def _compute_end_from_doctor(doctor, start_hhmm: str) -> str:
    """
    Calcule l'heure de fin à partir de l'heure de début + durée du médecin.
    Durée minimale = 30 minutes si non configurée/incorrecte.
    """
    duration = getattr(doctor, "duree_consultation", None)
    try:
        duration = int(duration) if duration is not None else None
    except Exception:
        duration = None
    if not duration:
        duration = 30

    end_min = _hhmm_to_minutes(start_hhmm) + duration
    if end_min > 23*60 + 59:  # on borne sur la même journée
        end_min = 23*60 + 59
    return _minutes_to_hhmm(end_min)

class ConsultationCreateUpdateSerializer(serializers.Serializer):
    id = serializers.CharField(read_only=True)

    date = serializers.DateField()
    heure_debut = serializers.RegexField(r"^([01]\d|2[0-3]):([0-5]\d)$")
    heure_fin   = serializers.RegexField(r"^([01]\d|2[0-3]):([0-5]\d)$", required=False)

    diagnostique = serializers.CharField(allow_blank=True, required=False)
    ordonnance   = serializers.CharField(allow_blank=True, required=False)

    doctor  = serializers.CharField()  # Doctor.id
    patient = serializers.CharField()  # Patient.id
    

    created_at = serializers.DateTimeField(read_only=True)
    updated_at = serializers.DateTimeField(read_only=True)

    # --------- helpers ---------
    def _get_doctor(self, doc_id):
        d = Doctor.objects(id=doc_id).first()
        if not d:
            raise serializers.ValidationError("Docteur introuvable.")
        return d

    def _get_patient(self, pat_id):
        p = Patient.objects(id=pat_id).first()
        if not p:
            raise serializers.ValidationError("Patient introuvable.")
        return p

    # --------- validations globales ---------
    def validate(self, attrs):
        """
        - Une consultation annulée ne redevient pas active.
        - Cohérence rôle/utilisateur: PATIENT/MEDECIN ne peuvent créer que pour eux-mêmes.
        - Si l'utilisateur est rattaché à une clinique (réceptionniste / admin_clinic),
          il ne peut manipuler que des consultations de SA clinique (via le docteur choisi).
        """
        request = self.context.get("request")
        user = getattr(request, "user", None) if request else None

        # Cas update : transition depuis "annule"
        if self.instance:
            cur = self.instance.statusConsultation
            new = attrs.get("statusConsultation", cur)
            if cur == "annule" and new != "annule":
                raise serializers.ValidationError("Une consultation annulée ne peut pas changer de statut.")

        # Résolution relations si présentes (create/partial_update)
        doc_id = attrs.get("doctor") if "doctor" in attrs else (str(self.instance.doctor.id) if self.instance else None)
        pat_id = attrs.get("patient") if "patient" in attrs else (str(self.instance.patient.id) if self.instance else None)

        doctor = self._get_doctor(doc_id) if doc_id else (self.instance.doctor if self.instance else None)
        patient = self._get_patient(pat_id) if pat_id else (self.instance.patient if self.instance else None)

        # 1) PATIENT connecté ne peut agir QUE pour son propre patient record
        if user and is_patient(user):
            ua = UserAccount.objects(id=user.id).first()
            me_patient = Patient.objects(user=ua).first()
            if not me_patient:
                raise serializers.ValidationError("Compte patient introuvable pour l'utilisateur.")
            if patient and str(patient.id) != str(me_patient.id):
                raise serializers.ValidationError("Un patient ne peut créer/modifier qu'une consultation à son nom.")

        # 2) DOCTOR connecté ne peut agir QUE pour lui-même
        if user and is_doctor(user):
            ua = UserAccount.objects(id=user.id).first()
            me_doctor = Doctor.objects(user=ua).first()
            if not me_doctor:
                raise serializers.ValidationError("Compte docteur introuvable pour l'utilisateur.")
            if doctor and str(doctor.id) != str(me_doctor.id):
                raise serializers.ValidationError("Un docteur ne peut créer/modifier qu'une consultation où il est le médecin.")

        # 3) RÉCEPTIONNISTE / ADMIN_CLINIC doivent rester dans leur clinique
        if user and (is_receptionist(user) or is_clinic_admin(user)):
            my_clinic = resolve_user_clinic(user)
            if doctor and not same_clinic(user, doctor.clinic):
                raise serializers.ValidationError("Vous ne pouvez gérer que les consultations de votre clinique.")
            if patient and getattr(patient, "clinic", None) and patient.clinic != my_clinic:
                # si tu ne stockes pas clinic sur Patient, ce bloc est ignoré
                raise serializers.ValidationError("Le patient n'appartient pas à votre clinique.")

  
        # stocker pour create/update
        attrs["_doctor_obj"] = doctor
        attrs["_patient_obj"] = patient
        return attrs

    # --------- create / update ---------
    def create(self, validated):
        doctor = validated.pop("_doctor_obj")
        patient = validated.pop("_patient_obj")
        # --- Heure de fin ---
        # Si heure_fin est envoyée dans le payload, on la garde.
        # Sinon on la calcule à partir de heure_debut + durée du médecin.
        if "heure_fin" not in validated:
            start = validated.get("heure_debut")
            if start and doctor:
                validated["heure_fin"] = _compute_end_from_doctor(doctor, start)
            else:
                raise serializers.ValidationError(
                    {"heure_fin": ["Heure de fin absente et impossible à calculer."]}
                )

        obj = Consultation(
            date=validated["date"],
            heure_debut=validated["heure_debut"],
            heure_fin=validated["heure_fin"],
            diagnostique=validated.get("diagnostique", ""),
            ordonnance=validated.get("ordonnance", ""),
            statusConsultation=validated.get("statusConsultation", "confirme"),
            doctor=doctor,
            patient=patient,
            clinic = doctor.clinic,
            
        )
        try:
            obj.clean()
            obj.save()
        except Exception as e:
            # transforme le ValueError en 400 propre
            raise serializers.ValidationError({"non_field_errors": [str(e)]})
        return obj

    def update(self, instance, validated):
        # DRF appelle déjà validate() → nos _doctor_obj/_patient_obj sont présents si modifiés
         # Résoudre docteur/patient potentiellement modifiés
        doctor = validated.get("_doctor_obj") or instance.doctor
        if "_doctor_obj" in validated and validated["_doctor_obj"]:
            instance.doctor = validated["_doctor_obj"]

        if "_patient_obj" in validated and validated["_patient_obj"]:
            instance.patient = validated["_patient_obj"]

        # Gestion de heure_fin :
        if "heure_fin" not in validated:
            # on utilise soit la nouvelle heure_debut, soit l'existante
            start = validated.get("heure_debut", instance.heure_debut)
            if start and doctor:
                validated["heure_fin"] = _compute_end_from_doctor(doctor, start)

        for f in ["date", "heure_debut", "heure_fin", "diagnostique", "ordonnance", "statusConsultation"]:
            if f in validated:
                setattr(instance, f, validated[f])
        try:
            instance.clean()
            instance.save()
        except Exception as e:
            raise serializers.ValidationError({"non_field_errors": [str(e)]})
        return instance


class ConsultationReadSerializer(serializers.Serializer):
    id = serializers.CharField(read_only=True)
    date = serializers.DateField()
    heure_debut = serializers.CharField()
    heure_fin   = serializers.CharField()
    diagnostique = serializers.CharField()
    ordonnance   = serializers.CharField()
    statusConsultation = serializers.CharField()
    doctor  = DoctorMiniSerializer() 
    patient = PatientMiniSerializer() 
   # clinic  = ClinicMiniSerializer() 
    created_at = serializers.DateTimeField()
    updated_at = serializers.DateTimeField()
    
    @classmethod
    def from_instance(cls, obj):
        """
        Helper optionnel si tu veux instancier facilement depuis une instance MongoEngine.
        """
        return cls({
            "id": str(obj.id),
            "date": obj.date,
            "heure_debut": obj.heure_debut,
            "heure_fin": obj.heure_fin,
            "diagnostique": obj.diagnostique,
            "ordonnance": obj.ordonnance,
            "statusConsultation": obj.statusConsultation,
            "created_at": obj.created_at,
            "updated_at": obj.updated_at,
            "doctor": obj.doctor,    # DoctorReadSerializer accepte une instance
            "patient": obj.patient,  # PatientReadSerializer accepte une instance
            #"clinic": obj.clinic,    # ClinicReadSerializer accepte une instance
        })
    
    

class ConsultationDiagnosticPatchSerializer(serializers.Serializer):
    diagnostique = serializers.CharField()

class ConsultationOrdonnancePatchSerializer(serializers.Serializer):
    ordonnance = serializers.CharField()