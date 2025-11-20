from datetime import date
import datetime
import math
import re

from rest_framework import viewsets, status
from rest_framework.decorators import action
from rest_framework.response import Response

from api.models import Consultation, Doctor, Patient, UserAccount
from api.models.clinic import Clinic
from api.serializers import (
    ConsultationCreateUpdateSerializer,
    ConsultationReadSerializer,
    ConsultationDiagnosticPatchSerializer,
    ConsultationOrdonnancePatchSerializer,
)

from api.permissions import IsAuthenticated, ClinicMustBeActiveOrSuperAdmin
from api.utils.authz import (
    is_superadmin,
    is_clinic_admin,
    is_receptionist,
    is_doctor,
    is_patient,
    resolve_user_clinic,
)

from drf_spectacular.utils import (
    extend_schema,
    extend_schema_view,
    OpenApiResponse,
    OpenApiParameter,
    OpenApiTypes,
)

OBJECT_ID_REGEX = r"[0-9a-f]{24}"
OBJECT_ID_RE = re.compile(OBJECT_ID_REGEX, re.IGNORECASE)


# ==========================
# Helpers
# ==========================

def _resolve_current_doctor(user):
    """
    Résout le Doctor à partir de request.user (AuthUser + JWT).
    On récupère l'ObjectId UserAccount à partir de user.id ou user.sub.
    """
    ua_id = str(getattr(user, "id", "") or getattr(user, "sub", ""))
    if not ua_id:
        return None
    ua = UserAccount.objects(id=ua_id).first()
    if not ua:
        return None
    return Doctor.objects(user=ua).first()

def _resolve_current_patient(user):
    """
    Résout le Patient à partir de request.user (AuthUser + JWT).
    """
    ua_id = str(getattr(user, "id", "") or getattr(user, "sub", ""))
    if not ua_id:
        return None
    ua = UserAccount.objects(id=ua_id).first()
    if not ua:
        return None
    return Patient.objects(user=ua).first()

def _parse_iso_date(value: str):
    if not value:
        return None
    try:
        return date.fromisoformat(value)
    except Exception:
        return None


def _parse_date(value: str):
    if not value:
        return None
    v = value.strip()
    for fmt in ("%Y-%m-%d", "%d/%m/%Y"):
        try:
            return datetime.datetime.strptime(v, fmt).date()
        except Exception:
            continue
    return None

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

# ==========================
# ViewSet
# ==========================

@extend_schema_view(
    list=extend_schema(
        tags=["Consultations"],
        summary="Lister les consultations avec filtres",
        description=(
            "Retourne les consultations filtrées par clinique, médecin, patient, date et heure.\n\n"
            "Règles d'accès :\n"
            "- SUPER_ADMIN : voit tout.\n"
            "- ADMIN_CLINIC / RÉCEPTIONNISTE : voient uniquement les consultations de leur clinique.\n"
            "- MÉDECIN : voit uniquement SES consultations.\n"
            "- PATIENT : voit uniquement SES consultations.\n\n"
            "Filtres disponibles :\n"
            "- clinic_id   : ObjectId de la clinique\n"
            "- doctor_id   : ObjectId du médecin\n"
            "- patient_id  : ObjectId du patient\n"
            "- date        : YYYY-MM-DD (filtre exact sur la date de consultation)\n"
            "- heure       : heure de début (par ex. 17:00 → match toutes les consultations dont "
            "`heure_debut` commence par '17', ex: 17:00, 17:24, 17:55...)"
        ),
        parameters=[
            OpenApiParameter(
                name="clinic_id",
                type=OpenApiTypes.STR,
                required=False,
                description="ID de la clinique"
            ),
            OpenApiParameter(
                name="doctor_id",
                type=OpenApiTypes.STR,
                required=False,
                description="ID du médecin"
            ),
            OpenApiParameter(
                name="patient_id",
                type=OpenApiTypes.STR,
                required=False,
                description="ID du patient"
            ),
            OpenApiParameter(
                name="date",
                type=OpenApiTypes.DATE,
                required=False,
                description="Date de la consultation (YYYY-MM-DD)"
            ),
            OpenApiParameter(
                name="heure",
                type=OpenApiTypes.STR,
                required=False,
                description="Heure de début. Exemple: 17:00 → match 17:00, 17:24, 17:55…"
            ),
            OpenApiParameter(name="page", type=OpenApiTypes.INT, required=False),
            OpenApiParameter(name="perPage", type=OpenApiTypes.INT, required=False),
        ],
        responses={200: OpenApiResponse(response=ConsultationReadSerializer(many=True))},
    ),
    retrieve=extend_schema(tags=['Consultations']),
    create=extend_schema(tags=['Consultations']),
    partial_update=extend_schema(tags=['Consultations']),
    update=extend_schema(tags=['Consultations']),
    destroy=extend_schema(tags=['Consultations']),
)
class ConsultationViewSet(viewsets.ModelViewSet):
    lookup_field = "id"
    lookup_url_kwarg = "id"
    lookup_value_regex = OBJECT_ID_REGEX

    serializer_class = ConsultationCreateUpdateSerializer
    queryset = Consultation.objects
    permission_classes = [IsAuthenticated, ClinicMustBeActiveOrSuperAdmin]

    # Utiliser Read pour list/retrieve
    def get_serializer_class(self):
        if self.action in ("list", "retrieve"):
            return ConsultationReadSerializer
        return ConsultationCreateUpdateSerializer

    # ==========================
    #   Base queryset (scope rôle)
    # ==========================

    def _base_scoped_qs(self):
        """
        Applique uniquement le scope par rôle (superadmin, admin, receptionniste, doctor, patient).
        Les filtres de query params sont appliqués uniquement dans `list()`.
        """
        user = self.request.user

        # SUPER ADMIN -> tout
        if is_superadmin(user):
            return Consultation.objects.order_by("-date", "heure_debut")

        # Admin / Réceptionniste : consultations de leur clinique (via les doctors)
        if is_clinic_admin(user) or is_receptionist(user):
            my_clinic = resolve_user_clinic(user)
            if not my_clinic:
                return Consultation.objects.none()
            doctor_ids = Doctor.objects(clinic=my_clinic).only("id").scalar("id")
            return Consultation.objects(doctor__in=list(doctor_ids)).order_by("-date", "heure_debut")

        # Médecin : ses consultations (en passant par UserAccount)
        if is_doctor(user):
            d = _resolve_current_doctor(user)
            if not d:
                return Consultation.objects.none()
            return Consultation.objects(doctor=d).order_by("-date", "heure_debut")

        # Patient : ses consultations (en passant par UserAccount)
        if is_patient(user):
            p = _resolve_current_patient(user)
            if not p:
                return Consultation.objects.none()
            return Consultation.objects(patient=p).order_by("-date", "heure_debut")

        # Autres rôles -> rien
        return Consultation.objects.none()

    def get_queryset(self):
        # Pour retrieve / update / actions, on ne prend que le scope rôle,
        # pas les filtres query params.
        return self._base_scoped_qs()

    # ==========================
    #   CREATE
    # ==========================

    def create(self, request, *args, **kwargs):
        data = request.data.copy()
        # Valeur par défaut du statut
        data.setdefault("statusConsultation", "attente")

        ser = self.get_serializer(data=data, context={"request": request})
        ser.is_valid(raise_exception=True)
        obj = ser.save()
        r = ConsultationReadSerializer(obj, context={"request": request}).data
        return Response(r, status=status.HTTP_201_CREATED)

    # ==========================
    #   PARTIAL UPDATE
    # ==========================

    def partial_update(self, request, *args, **kwargs):
        instance = self.get_object()
        user = request.user
        data = request.data.copy()

        # Médecin → uniquement ses consults + uniquement diagnostique/ordonnance
        if is_doctor(user):
            me_doc =  _resolve_current_doctor(user) 
            if not me_doc or str(instance.doctor.id) != str(me_doc.id):
                return Response({"detail": "Interdit."}, status=403)

             # On ne laisse passer QUE ces 2 champs
            changed = False

            if "diagnostique" in data:
                instance.diagnostique = data.get("diagnostique")
                changed = True

            if "ordonnance" in data:
                instance.ordonnance = data.get("ordonnance")
                changed = True

            if not changed:
                return Response(
                    {"detail": "Le médecin ne peut modifier que diagnostique/ordonnance."},
                    status=403,
                )

            # Sauvegarde directe du document MongoEngine
            instance.save()
            return Response(
                ConsultationReadSerializer(instance, context={"request": request}).data,
                status=200,
            )
        # Réceptionniste / Admin-clinic / Super-admin → peuvent modifier librement
        if is_receptionist(user) or is_clinic_admin(user) or is_superadmin(user):
            ser = self.get_serializer(
                instance,
                data=data,
                partial=True,
                context={"request": request},
            )
            ser.is_valid(raise_exception=True)
            obj = ser.save()
            return Response(ConsultationReadSerializer(obj, context={"request": request}).data)

        # Patient → interdit (utiliser /cancel)
        if is_patient(user):
            return Response(
                {"detail": "Utilisez l'action 'cancel' pour annuler votre consultation."},
                status=403,
            )

        return Response({"detail": "Interdit."}, status=403)

    # ==========================
    #   LIST + filtres (clinic_id, doctor_id, patient_id, date, heure)
    # ==========================

    def list(self, request, *args, **kwargs):
        qs = self._base_scoped_qs()
        params = request.query_params

        # --- Filtre clinic_id (utile surtout pour SUPER_ADMIN) ---
        clinic_id = (params.get("clinic_id") or "").strip()
        if clinic_id:
            qs = qs.filter(clinic=clinic_id)

        # --- Filtre doctor_id ---
        doctor_id = (params.get("doctor_id") or "").strip()
        if doctor_id:
            qs = qs.filter(doctor=doctor_id)

        # --- Filtre patient_id ---
        patient_id = (params.get("patient_id") or "").strip()
        if patient_id:
            qs = qs.filter(patient=patient_id)

        # --- Filtre date ---
        date_str = (params.get("date") or "").strip()
        if date_str:
            d = _parse_date(date_str)
            if d:
                qs = qs.filter(date=d)

        # --- Filtre heure : on prend seulement l'heure (17 pour 17:00) et on fait startswith ---
        heure = (params.get("heure") or "").strip()
        if heure:
            m = re.match(r"^(\d{1,2})", heure)
            if m:
                hour = m.group(1).zfill(2)  # "17"
                qs = qs.filter(heure_debut__startswith=hour)

        # Tri (au cas où on ait modifié le queryset)
        try:
            qs = qs.order_by("-date", "heure_debut")
        except Exception:
            pass

        # Pagination générique
        return self._paginate_role_queryset(request, qs, ConsultationReadSerializer)

    # ==========================
    #   Pagination utilitaire
    # ==========================

    def _paginate_role_queryset(self, request, qs, serializer_cls):
        """
        Paginate any MongoEngine QuerySet or list with ?page=&perPage=
        Returns: Response({data: [...], meta: {...}})
        """
        # 1) Paramètres
        try:
            page = int(request.query_params.get("page", 1) or 1)
        except (TypeError, ValueError):
            page = 1

        # support perPage et per_page
        raw_per_page = request.query_params.get(
            "perPage", request.query_params.get("per_page", 10)
        )
        try:
            per_page = int(raw_per_page or 10)
        except (TypeError, ValueError):
            per_page = 10

        if page < 1:
            page = 1
        if per_page < 1:
            per_page = 10

        MAX_PER_PAGE = 200
        if per_page > MAX_PER_PAGE:
            per_page = MAX_PER_PAGE

        # 2) Total
        try:
            total = qs.count()
        except Exception:
            try:
                total = len(qs)
            except Exception:
                total = len(list(qs))

        total_pages = math.ceil(total / per_page) if per_page else 0

        # 3) Fenêtre
        if total == 0 or page > max(total_pages, 1):
            items_list = []
        else:
            start = (page - 1) * per_page
            try:
                window = qs.skip(start).limit(per_page)   # MongoEngine
            except Exception:
                window = qs[start: start + per_page]      # List fallback
            items_list = list(window)

        # 4) Sérialisation
        ser = serializer_cls(items_list, many=True, context={"request": request})

        return Response(
            {
                "data": ser.data,
                "meta": {
                    "total": total,
                    "page": page,
                    "perPage": per_page,
                    "totalPages": total_pages,
                },
            },
            status=status.HTTP_200_OK,
        )

    # ==========================
    #   Actions métier
    # ==========================

    # --------- CONFIRM ---------
    @extend_schema(
        tags=['Consultations'],
        request=None,
        responses={200: OpenApiResponse(response=ConsultationReadSerializer)},
    )
    @action(detail=True, methods=["patch"], url_path="confirm", permission_classes=[IsAuthenticated])
    def confirm(self, request, id=None):
        instance = self.get_object()
        user = request.user

        if not (is_receptionist(user) or is_doctor(user) or is_clinic_admin(user) or is_superadmin(user)):
            return Response({"detail": "Interdit."}, status=403)

        if (is_receptionist(user) or is_clinic_admin(user)) and not instance.doctor:
            return Response({"detail": "Docteur non défini pour la consultation."}, status=400)

        if is_receptionist(user) or is_clinic_admin(user):
            if not resolve_user_clinic(user) or instance.doctor.clinic != resolve_user_clinic(user):
                return Response({"detail": "Hors de votre clinique."}, status=403)

        if instance.statusConsultation == "annule":
            return Response({"detail": "Impossible de confirmer une consultation annulée."}, status=400)

        instance.statusConsultation = "confirme"
        instance.save()
        return Response(ConsultationReadSerializer(instance, context={"request": request}).data, status=200)

    # --------- CANCEL ---------
    @extend_schema(
        tags=['Consultations'],
        request=None,
        responses={200: OpenApiResponse(response=ConsultationReadSerializer)},
    )
    @action(detail=True, methods=["patch"], url_path="cancel", permission_classes=[IsAuthenticated])
    def cancel(self, request, id=None):
        instance = self.get_object()
        user = request.user

        allowed = is_receptionist(user) or is_doctor(user) or is_clinic_admin(user) or is_superadmin(user)
        if not allowed and is_patient(user):
            p =  _resolve_current_patient(user)
            allowed = bool(p and str(instance.patient.id) == str(p.id))
        if not allowed:
            return Response({"detail": "Interdit."}, status=403)

        if (is_receptionist(user) or is_clinic_admin(user)) and instance.doctor:
            if instance.doctor.clinic != resolve_user_clinic(user):
                return Response({"detail": "Hors de votre clinique."}, status=403)

        instance.statusConsultation = "annule"
        instance.save()
        return Response(ConsultationReadSerializer(instance, context={"request": request}).data, status=200)

    # --------- ADD DIAGNOSTIC ---------
    @extend_schema(
        tags=['Consultations'],
        summary="Ajouter/modifier le diagnostic",
        request=ConsultationDiagnosticPatchSerializer,
        responses={200: OpenApiResponse(response=ConsultationReadSerializer)},
    )
    @action(detail=True, methods=["patch"], url_path="add-diagnostic", permission_classes=[IsAuthenticated])
    def add_diagnostic(self, request, id=None):
        instance = self.get_object()
        user = request.user

        if not is_doctor(user):
            return Response({"detail": "Seul le médecin peut ajouter le diagnostic."}, status=403)

        me_doc =  _resolve_current_doctor(user)
        if not me_doc or str(instance.doctor.id) != str(me_doc.id):
            return Response({"detail": "Seul le médecin assigné peut modifier cette consultation."}, status=403)

        if "diagnostique" not in request.data:
            return Response({"diagnostique": ["Ce champ est requis."]}, status=400)

        payload = {"diagnostique": request.data.get("diagnostique")}
        ser = self.get_serializer(
            instance,
            data=payload,
            partial=True,
            context={"request": request},
        )
        ser.is_valid(raise_exception=True)
        obj = ser.save()
        return Response(ConsultationReadSerializer(obj, context={"request": request}).data, status=200)

    # --------- ADD ORDONNANCE ---------
    @extend_schema(
        tags=['Consultations'],
        summary="Ajouter/modifier l’ordonnance",
        request=ConsultationOrdonnancePatchSerializer,
        responses={200: OpenApiResponse(response=ConsultationReadSerializer)},
    )
    @action(detail=True, methods=["patch"], url_path="add-ordonnance", permission_classes=[IsAuthenticated])
    def add_ordonnance(self, request, id=None):
        instance = self.get_object()
        user = request.user

        if not is_doctor(user):
            return Response({"detail": "Seul le médecin peut ajouter l’ordonnance."}, status=403)

        me_doc = _resolve_current_doctor(user)
        if not me_doc or str(instance.doctor.id) != str(me_doc.id):
            return Response({"detail": "Seul le médecin assigné peut modifier cette consultation."}, status=403)

        if "ordonnance" not in request.data:
            return Response({"ordonnance": ["Ce champ est requis."]}, status=400)

        payload = {"ordonnance": request.data.get("ordonnance")}
        ser = self.get_serializer(
            instance,
            data=payload,
            partial=True,
            context={"request": request},
        )
        ser.is_valid(raise_exception=True)
        obj = ser.save()
        return Response(ConsultationReadSerializer(obj, context={"request": request}).data, status=200)

    # --------- CHECK-IN ---------
    @extend_schema(
        tags=['Consultations'],
        summary="Check-in d'une consultation (réceptionniste)",
        description=(
            "Action utilisée par la réception pour marquer qu’un patient est arrivé. "
            "Le statut passe à 'encours'."
        ),
        request=None,
        responses={200: OpenApiResponse(response=ConsultationReadSerializer)},
    )
    @action(detail=True, methods=["patch"], url_path="check-in", permission_classes=[IsAuthenticated])
    def check_in(self, request, id=None):
        instance = self.get_object()
        user = request.user

        if not (is_receptionist(user) or is_clinic_admin(user) or is_superadmin(user)):
            return Response({"detail": "Interdit. Réservé au staff de la clinique."}, status=403)

        if not is_superadmin(user):
            clinic = resolve_user_clinic(user)
            if not clinic or not instance.doctor or instance.doctor.clinic != clinic:
                return Response({"detail": "Hors de votre clinique."}, status=403)

        if instance.statusConsultation == "annule":
            return Response({"detail": "Impossible de faire le check-in d'une consultation annulée."}, status=400)
        if instance.statusConsultation == "termine":
            return Response({"detail": "Cette consultation est déjà terminée."}, status=400)
        if instance.statusConsultation == "encours":
            return Response({"detail": "La consultation est déjà en cours."}, status=400)

        instance.statusConsultation = "encours"
        instance.date = datetime.date.today()
        instance.heure_debut = datetime.datetime.now().strftime("%H:%M")
        
        start = instance.heure_debut
        if start and instance.doctor :
                end= _compute_end_from_doctor(instance.doctor, start)
        instance.heure_fin = end
        instance.save()
        return Response(ConsultationReadSerializer(instance, context={"request": request}).data, status=200)

    # --------- CHECK-OUT ---------
    @extend_schema(
        tags=['Consultations'],
        summary="Check-out d'une consultation (réceptionniste)",
        description=(
            "Action utilisée par la réception pour marquer qu’un patient est parti. "
            "Le statut passe à 'termine'."
        ),
        request=None,
        responses={200: OpenApiResponse(response=ConsultationReadSerializer)},
    )
    @action(detail=True, methods=["patch"], url_path="check-out", permission_classes=[IsAuthenticated])
    def check_out(self, request, id=None):
        instance = self.get_object()
        user = request.user

        if not (is_receptionist(user) or is_clinic_admin(user) or is_superadmin(user)):
            return Response({"detail": "Interdit. Réservé au staff de la clinique."}, status=403)

        if not is_superadmin(user):
            clinic = resolve_user_clinic(user)
            if not clinic or not instance.doctor or instance.doctor.clinic != clinic:
                return Response({"detail": "Hors de votre clinique."}, status=403)

        if instance.statusConsultation == "annule":
            return Response({"detail": "Impossible de faire le check-out d'une consultation annulée."}, status=400)
        if instance.statusConsultation == "attente":
            return Response({"detail": "La consultation n'est pas encore en cours (status='attente')."}, status=400)
        if instance.statusConsultation == "confirme":
            return Response({"detail": "Vous devez faire un check-in avant le check-out."}, status=400)
        if instance.statusConsultation == "termine":
            return Response({"detail": "La consultation est déjà terminée."}, status=400)

        instance.statusConsultation = "termine"
        instance.heure_fin = datetime.datetime.now().strftime("%H:%M")
        instance.save()
        return Response(ConsultationReadSerializer(instance, context={"request": request}).data, status=200)

    # ==========================
    #  LISTE CONSULTATIONS DU PATIENT CONNECTÉ
    # ==========================

    @extend_schema(
        tags=['Consultations'],
        summary="Liste des consultations de mon compte patient",
        description=(
            "Retourne toutes les consultations du patient connecté.\n\n"
            "Filtres disponibles :\n"
            "- doctorName : filtre sur le nom du docteur (contains, case-insensitive)\n"
            "- statusConsultation : filtre sur le statut de la consultation "
            "(attente, confirme, annule, encours, termine)."
        ),
        parameters=[
            OpenApiParameter(
                name="doctorName",
                type=OpenApiTypes.STR,
                required=False,
                description="Filtrer par nom du docteur (contains, insensible à la casse).",
            ),
            OpenApiParameter(
                name="statusConsultation",
                type=OpenApiTypes.STR,
                required=False,
                description="Filtrer par statut (attente, confirme, annule, encours, termine).",
            ),
        ],
        responses={200: ConsultationReadSerializer(many=True)},
    )
    @action(detail=False, methods=["get"], url_path="my-consultations", permission_classes=[IsAuthenticated])
    def my_consultations(self, request):
        user = request.user

        if not is_patient(user):
            return Response({"detail": "Interdit. Réservé aux patients."}, status=403)

        ua_id = str(getattr(user, "id", "") or getattr(user, "sub", "") or "")
        if not ua_id or not OBJECT_ID_RE.fullmatch(ua_id):
            return Response([], status=200)

        ua = UserAccount.objects(id=ua_id).first()
        if not ua:
            return Response([], status=200)

        p =  _resolve_current_patient(user)
        if not p:
            return Response([], status=200)

        qs = Consultation.objects(patient=p)

        doctor_name = (request.query_params.get("doctorName") or "").strip()
        if doctor_name:
            doctor_ids = Doctor.objects(full_name__icontains=doctor_name).only("id").scalar("id")
            doctor_ids = list(doctor_ids)
            if doctor_ids:
                qs = qs.filter(doctor__in=doctor_ids)
            else:
                return Response([], status=200)

        status_filter = (request.query_params.get("statusConsultation") or "").strip()
        if status_filter:
            qs = qs.filter(statusConsultation=status_filter)

        qs = qs.order_by("-date", "heure_debut")
        data = ConsultationReadSerializer(qs, many=True, context={"request": request}).data
        return Response(data, status=200)

    # ==========================
    #  LISTE CONSULTATIONS PAR MÉDECIN
    # ==========================

    @extend_schema(
        tags=["Consultations"],
        summary="Liste paginée des consultations par médecin",
        description=(
            "Retourne les consultations d’un médecin donné.\n\n"
            "- Si l'utilisateur est un DOCTOR : le `doctor` est automatiquement "
            "son propre profil (paramètre `doctor` ignoré).\n"
            "- Si l'utilisateur est ADMIN de clinique ou RÉCEPTIONNISTE : il doit "
            "se trouver dans la même clinique que le médecin.\n"
            "- Si SUPER_ADMIN : peut voir n'importe quel médecin.\n\n"
            "Filtres disponibles :\n"
            "- week_start (YYYY-MM-DD) : date début de semaine (inclus)\n"
            "- week_end   (YYYY-MM-DD) : date fin de semaine (inclus)\n"
            "- status : statut exact de la consultation\n"
            "- patient : ID du patient\n"
            "- clinic : ID de la clinique (utile surtout pour SUPER_ADMIN)\n"
        ),
        parameters=[
            OpenApiParameter(name="page", type=OpenApiTypes.INT, required=False),
            OpenApiParameter(name="perPage", type=OpenApiTypes.INT, required=False),
            OpenApiParameter(
                name="doctor",
                type=OpenApiTypes.STR,
                required=False,
                description="ID du médecin (ignoré si l'utilisateur est DOCTOR)",
            ),
            OpenApiParameter(
                name="week_start",
                type=OpenApiTypes.DATE,
                required=False,
                description="Date début de semaine (YYYY-MM-DD)",
            ),
            OpenApiParameter(
                name="week_end",
                type=OpenApiTypes.DATE,
                required=False,
                description="Date fin de semaine (YYYY-MM-DD)",
            ),
            OpenApiParameter(
                name="status",
                type=OpenApiTypes.STR,
                required=False,
                description="Statut exact de la consultation",
            ),
            OpenApiParameter(
                name="patient",
                type=OpenApiTypes.STR,
                required=False,
                description="ID du patient",
            ),
            OpenApiParameter(
                name="clinic",
                type=OpenApiTypes.STR,
                required=False,
                description="ID de la clinique (SUPER_ADMIN uniquement ou pour sécurité)",
            ),
        ],
        responses={200: OpenApiResponse(response=ConsultationReadSerializer(many=True))},
    )
    @action(
        detail=False,
        methods=["get"],
        url_path="by-doctor",
        permission_classes=[IsAuthenticated, ClinicMustBeActiveOrSuperAdmin],
    )
    def by_doctor(self, request, *args, **kwargs):
        """
        GET /api/consultations/by-doctor/?doctor=<id>&week_start=2025-11-10&week_end=2025-11-16&status=encours
        """
        user = request.user
        params = request.query_params

        # 1) Résoudre le médecin cible
        if is_doctor(user):
            doctor_obj = _resolve_current_doctor(user)
            if not doctor_obj:
                return Response(
                    {"detail": "Compte docteur introuvable pour cet utilisateur."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
        else:
            doctor_id = (params.get("doctor") or "").strip()
            if not doctor_id:
                return Response(
                    {"detail": "Paramètre 'doctor' obligatoire pour ce rôle."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            doctor_obj = Doctor.objects(id=doctor_id).first()
            if not doctor_obj:
                return Response({"detail": "Médecin introuvable."}, status=status.HTTP_404_NOT_FOUND)

        # 2) Vérifier clinique (sécurité)
        doctor_clinic = getattr(doctor_obj, "clinic", None)
        if not is_superadmin(user):
            user_clinic = resolve_user_clinic(user)
            if not user_clinic or not doctor_clinic or str(user_clinic.id) != str(doctor_clinic.id):
                return Response(
                    {"detail": "Interdit : vous n'appartenez pas à la même clinique que ce médecin."},
                    status=status.HTTP_403_FORBIDDEN,
                )

        # 3) Base queryset
        qs = Consultation.objects(doctor=doctor_obj)

        # 4) Filtres période
        week_start = _parse_iso_date(params.get("week_start"))
        week_end = _parse_iso_date(params.get("week_end"))
        if week_start:
            qs = qs.filter(date__gte=week_start)
        if week_end:
            qs = qs.filter(date__lte=week_end)

        # 5) Autres filtres
        status_q = (params.get("status") or "").strip()
        if status_q:
            qs = qs.filter(statusConsultation=status_q)

        patient_id = (params.get("patient") or "").strip()
        if patient_id:
            qs = qs.filter(patient=patient_id)

        clinic_id = (params.get("clinic") or "").strip()
        if clinic_id:
            clinic_obj = Clinic.objects(id=clinic_id).first()
            if clinic_obj:
                qs = qs.filter(clinic=clinic_obj)

        qs = qs.order_by("-date", "heure_debut")
        return self._paginate_role_queryset(request, qs, ConsultationReadSerializer)

    # ==========================
    #  LISTE CONSULTATIONS PAR PATIENT
    # ==========================

    @extend_schema(
        tags=["Consultations"],
        summary="Liste paginée des consultations par patient",
        description=(
            "Retourne les consultations d’un patient donné.\n\n"
            "- Si l'utilisateur est PATIENT : le `patient` est automatiquement son propre profil (paramètre `patient` ignoré).\n"
            "- Si l'utilisateur est ADMIN de clinique ou RÉCEPTIONNISTE : il doit "
            "se trouver dans la même clinique que le patient (si le patient a une clinique associée).\n"
            "- Si SUPER_ADMIN : peut voir n'importe quel patient.\n\n"
            "Filtres disponibles :\n"
            "- week_start (YYYY-MM-DD) : date début de période (inclus)\n"
            "- week_end   (YYYY-MM-DD) : date fin de période (inclus)\n"
            "- status : statut exact de la consultation\n"
            "- doctor : ID du médecin\n"
            "- clinic : ID de la clinique (SUPER_ADMIN uniquement ou pour sécurité)\n"
        ),
        parameters=[
            OpenApiParameter(name="page", type=OpenApiTypes.INT, required=False),
            OpenApiParameter(name="perPage", type=OpenApiTypes.INT, required=False),
            OpenApiParameter(
                name="patient",
                type=OpenApiTypes.STR,
                required=False,
                description="ID du patient (ignoré si l'utilisateur est PATIENT)",
            ),
            OpenApiParameter(
                name="week_start",
                type=OpenApiTypes.DATE,
                required=False,
                description="Date début (YYYY-MM-DD)",
            ),
            OpenApiParameter(
                name="week_end",
                type=OpenApiTypes.DATE,
                required=False,
                description="Date fin (YYYY-MM-DD)",
            ),
            OpenApiParameter(
                name="status",
                type=OpenApiTypes.STR,
                required=False,
                description="Statut exact de la consultation",
            ),
            OpenApiParameter(
                name="doctor",
                type=OpenApiTypes.STR,
                required=False,
                description="ID du médecin",
            ),
            OpenApiParameter(
                name="clinic",
                type=OpenApiTypes.STR,
                required=False,
                description="ID de la clinique (SUPER_ADMIN uniquement ou pour sécurité)",
            ),
        ],
        responses={200: OpenApiResponse(response=ConsultationReadSerializer(many=True))},
    )
    @action(
        detail=False,
        methods=["get"],
        url_path="by-patient",
        permission_classes=[IsAuthenticated, ClinicMustBeActiveOrSuperAdmin],
    )
    def by_patient(self, request, *args, **kwargs):
        """
        GET /api/consultations/by-patient/?patient=<id>&week_start=2025-11-10&week_end=2025-11-16&status=encours
        """
        user = request.user
        params = request.query_params

        # 1) Résoudre le patient cible
        if is_patient(user):
            ua_id = str(getattr(user, "id", "") or getattr(user, "sub", "") or "")
            if not ua_id or not OBJECT_ID_RE.fullmatch(ua_id):
                return Response({"detail": "Compte utilisateur introuvable."}, status=400)
            ua = UserAccount.objects(id=ua_id).first()
            if not ua:
                return Response({"detail": "Compte utilisateur introuvable."}, status=400)
            patient_obj =  _resolve_current_patient(user)
            if not patient_obj:
                return Response({"detail": "Profil patient introuvable."}, status=404)
        else:
            patient_id = (params.get("patient") or "").strip()
            if not patient_id:
                return Response({"detail": "Paramètre 'patient' requis pour ce rôle."}, status=400)
            patient_obj = Patient.objects(id=patient_id).first()
            if not patient_obj:
                return Response({"detail": "Patient introuvable."}, status=404)

        # 2) Vérifier scope clinique (si applicable)
        patient_clinic = getattr(patient_obj, "clinic", None)
        if not is_superadmin(user):
            user_clinic = resolve_user_clinic(user)
            if user_clinic and patient_clinic and str(user_clinic.id) != str(patient_clinic.id):
                return Response(
                    {"detail": "Interdit : vous n'appartenez pas à la même clinique que ce patient."},
                    status=403,
                )

        # 3) Base queryset
        qs = Consultation.objects(patient=patient_obj)

        # 4) Filtres période
        week_start = _parse_iso_date(params.get("week_start"))
        week_end = _parse_iso_date(params.get("week_end"))
        if week_start:
            qs = qs.filter(date__gte=week_start)
        if week_end:
            qs = qs.filter(date__lte=week_end)

        # 5) Autres filtres
        status_q = (params.get("status") or "").strip()
        if status_q:
            qs = qs.filter(statusConsultation=status_q)

        doctor_id = (params.get("doctor") or "").strip()
        if doctor_id:
            qs = qs.filter(doctor=doctor_id)

        clinic_id = (params.get("clinic") or "").strip()
        if clinic_id:
            clinic_obj = Clinic.objects(id=clinic_id).first()
            if clinic_obj:
                qs = qs.filter(clinic=clinic_obj)

        qs = qs.order_by("-date", "heure_debut")
        return self._paginate_role_queryset(request, qs, ConsultationReadSerializer)
