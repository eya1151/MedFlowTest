# api/views/consultation_request.py
import datetime
import math
import re
from drf_spectacular.utils import extend_schema, extend_schema_view, OpenApiParameter, OpenApiTypes,OpenApiResponse
from rest_framework_mongoengine.viewsets import ModelViewSet
from rest_framework.response import Response
from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.decorators import action

from api.models import Consultation, Doctor, Clinic
from api.models.consultation_request import ConsultationRequest
from api.serializers.consultation_request import (
    ConsultationRequestReadSerializer,
    ConsultationRequestCreateSerializer,
    ConsultationRequestApproveSerializer,
    ConsultationRequestRejectSerializer,
    ConsultationRequestPendingCountSerializer,
)
from api.serializers.consultation import ConsultationReadSerializer
from api.permissions import IsAuthenticated, ClinicMustBeActiveOrSuperAdmin
from api.utils.authz import is_doctor, is_superadmin, is_clinic_admin, is_receptionist, is_patient, resolve_user_clinic, to_user_account
from api.utils.mailer import send_consultation_request_approved_email, send_consultation_request_rejected_email
from api.models import Patient, UserAccount

OBJECT_ID_REGEX = r"[0-9a-f]{24}"
OBJECT_ID_RE = re.compile(OBJECT_ID_REGEX, re.IGNORECASE)

def _parse_date(value: str):
    if not value:
        return None
    try:
        return datetime.strptime(value, "%Y-%m-%d").date()
    except (TypeError, ValueError):
        return None

def _hhmm_to_minutes(hhmm: str) -> int:
    """'HH:MM' -> minutes depuis 00:00"""
    h, m = hhmm.split(":")
    return int(h) * 60 + int(m)

def _minutes_to_hhmm(total: int) -> str:
    """minutes -> 'HH:MM' (24h, borne dans [0, 1439] si tu veux forcer)"""
    h = total // 60
    m = total % 60
    # on ne gère pas le dépassement de jour ici car on reste sur la même date
    return f"{h:02d}:{m:02d}"

def _compute_end_from_doctor(doctor, start_hhmm: str) -> str:
    """
    Calcule l'heure de fin à partir de l'heure de début + durée du médecin.
    Si durée absente ou < 30, on force 30 min (valeur minimale).
    """
    duration = getattr(doctor, "duree_consultation", None)
    try:
        duration = int(duration) if duration is not None else None
    except Exception:
        duration = None
    if not duration :
        duration = 30 

    start_min = _hhmm_to_minutes(start_hhmm)
    end_min = start_min + duration
    # sécurité simple : si dépasse 24h, on tronque à 23:59
    if end_min > 23*60 + 59:
        end_min = 23*60 + 59
    return _minutes_to_hhmm(end_min)

def _interval_in_patient_options(req, date: str, start_hhmm: str, end_hhmm: str) -> bool:
    """
    Vrai si l'intervalle [start, end] est entièrement contenu dans
    au moins une des options (date, start, end) proposées par le patient.
    """
    start_min = _hhmm_to_minutes(start_hhmm)
    end_min   = _hhmm_to_minutes(end_hhmm)
    for opt in (req.patient_options or []):
        if opt.date != date:
            continue
        o_start = _hhmm_to_minutes(opt.start)
        o_end   = _hhmm_to_minutes(opt.end)
        if o_start <= start_min and end_min <= o_end:
            return True
    return False


@extend_schema_view(
    list=extend_schema(tags=["ConsultationRequests"], responses={200: ConsultationRequestReadSerializer(many=True)}),
    retrieve=extend_schema(tags=["ConsultationRequests"], responses={200: ConsultationRequestReadSerializer}),
    create=extend_schema(tags=["ConsultationRequests"], request=ConsultationRequestCreateSerializer, responses={201: ConsultationRequestReadSerializer}),
    update=extend_schema(tags=["ConsultationRequests"]),   # non utilisé
    partial_update=extend_schema(tags=["ConsultationRequests"]),
    destroy=extend_schema(tags=["ConsultationRequests"]),
)
class ConsultationRequestViewSet(ModelViewSet):
    lookup_field = "id"
    lookup_value_regex = OBJECT_ID_REGEX
    serializer_class = ConsultationRequestCreateSerializer
    queryset = ConsultationRequest.objects
    permission_classes = [IsAuthenticated, ClinicMustBeActiveOrSuperAdmin]

    def get_queryset(self):
        user = self.request.user
        qs = ConsultationRequest.objects

        # Filtrage par rôle
        if is_superadmin(user):
            pass
        elif is_clinic_admin(user) or is_receptionist(user):
            clinic = resolve_user_clinic(user)
            if not clinic:
                return qs.none()
            doctor_ids = [d.id for d in Doctor.objects(clinic=clinic).only("id")]
            if not doctor_ids:
                return qs.none()
            qs = qs.filter(doctor__in=doctor_ids)
       
        elif is_patient(user):
            # Résoudre le Patient depuis le token
            ua_id = str(getattr(user, "id", "") or getattr(user, "sub", ""))
            ua = UserAccount.objects(id=ua_id).first() if ua_id else None
            p = Patient.objects(user=ua).first() if ua else None
            if not p:
                return qs.none()
            qs = qs.filter(patient=p)

        else:
            return qs.none()

        # Filtres optionnels
        doc = self.request.query_params.get("doctor")
        if doc:
            qs = qs.filter(doctor=doc)
        st = self.request.query_params.get("statusDemandeConsultation")
        if st:
            qs = qs.filter(statusDemandeConsultation=st)

        return qs.order_by("-created_at")

    def get_serializer_class(self):
        if self.action in ("create",):
            return ConsultationRequestCreateSerializer
        return ConsultationRequestReadSerializer

    def _doctor_slot_overlaps(self, doctor, date, start, end):
        """Vérifie chevauchement avec Consultation existante pour ce médecin."""
        return Consultation.objects(
            doctor=doctor,
            date=date,
            heure_debut__lt=end,
            heure_fin__gt=start
        ).first() is not None

    # --- CREATE (patient)
    def create(self, request, *args, **kwargs):
        ser = ConsultationRequestCreateSerializer(data=request.data, context={"request": request})
        ser.is_valid(raise_exception=True)
        obj = ser.save()
        return Response(ConsultationRequestReadSerializer(obj).data, status=status.HTTP_201_CREATED)


    #Pagination
    def _paginate_role_queryset(self, request, qs, serializer_cls):
        """
        Paginate any MongoEngine QuerySet or list with ?page=&perPage=
        Returns: Response({items: [...], meta: {...}})
        """
        # 1) Paramètres
        try:
            page = int(request.query_params.get("page", 1) or 1)
        except (TypeError, ValueError):
            page = 1

        # support perPage et per_page
        raw_per_page = request.query_params.get("perPage", request.query_params.get("per_page", 10))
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

        # 2) Total (robuste sur liste ou QuerySet MongoEngine)
        try:
            total = qs.count()
        except Exception:
            # Eviter de consommer le curseur : si c'est déjà une liste, len() direct
            try:
                total = len(qs)
            except Exception:
                # Dernier recours, on matérialise (rare)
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

            # Si window est itérable/QuerySet, list() le matérialise une seule fois
            items_list = list(window)

        # 4) Sérialisation avec le request context (pour construire des URLs absolues)
        ser = serializer_cls(items_list, many=True, context={"request": request})

        # 5) Réponse uniforme
        return Response({
            "data": ser.data,
            "meta": {
                "total": total,
                "page": page,
                "perPage": per_page,
                "totalPages": total_pages,
            }
        }, status=status.HTTP_200_OK)
    
    # --- ACTIONS MÉTIER ---

    @extend_schema(
        tags=["ConsultationRequests"],
        request=ConsultationRequestApproveSerializer,
        responses={200: ConsultationReadSerializer},
        description="Réceptionniste/Administrateur: approuve une demande en choisissant un créneau; crée la Consultation et notifie le patient."
    )
    @action(detail=True, methods=["patch"], url_path="approve")
    def approve(self, request, id=None):
        user = request.user
        if not (is_superadmin(user) or is_clinic_admin(user) or is_receptionist(user)):
            return Response({"detail": "Interdit: rôle utilisateur non autorisé."}, status=403)

        req: ConsultationRequest = self.get_object()

        # sécurité clinique
        if not is_superadmin(user):
            clinic = resolve_user_clinic(user)
            req_clinic = getattr(req.doctor, "clinic", None)
            if not clinic or not req_clinic or str(clinic.id) != str(req_clinic.id):
                return Response({"detail": "Hors de votre clinique."}, status=403)
        if req.statusDemandeConsultation != ConsultationRequest.STATUS_PENDING:
            return Response({"detail": "Cette demande n'est plus en attente."}, status=400)
        
        # 1) Charger et valider date et start (l'heure de fin sera calculée)
        ser = ConsultationRequestApproveSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        date  = ser.validated_data["date"]
        start = ser.validated_data["start"]
        
        # 2) Calculer end à partir de la durée du médecin (min 30 min)
        end = _compute_end_from_doctor(req.doctor, start)
        
        # 3) Vérifier que [start, end] tient dans AU MOINS une disponibilité du patient pour 'date'
        if not _interval_in_patient_options(req, date, start, end):
            return Response(
                {"detail": f"L'intervalle {start}-{end} ne rentre dans aucune disponibilité fournie pour {date}."},
                status=400
            )

        # 4) Vérifier chevauchement avec consultations existantes
        #if self._doctor_slot_overlaps(req.doctor, date, start, end):
        #    return Response({"detail": "Ce créneau chevauche une autre consultation du même docteur."}, status=400)

        # 5) Optionnel: vérifier contre le planning du médecin (DoctorSchedule)
        # (si tu veux forcer la conformité aux slots déclarés)
        # -> à implémenter si besoin (lookup sur DoctorSchedule(doctor, weekday) + match HH:MM)

        # 6) Créer la Consultation
        cons = Consultation(
            date=date,
            heure_debut=start,
            heure_fin=end,
            diagnostique="",
            ordonnance="",
            statusConsultation="confirme",         # ou "confirme" si tu veux
            doctor=req.doctor,
            patient=req.patient,
        ).save()

        # 7) Marquer la demande comme approuvée + fige le créneau choisi
        req.statusDemandeConsultation = ConsultationRequest.STATUS_APPROVED
        req.chosen_date, req.chosen_start, req.chosen_end = date, start, end
        req.save()

        # 8) Notifier le patient par email
        try:
            send_consultation_request_approved_email(
                patient=req.patient,
                doctor=req.doctor,
                clinic=req.clinic,
                date=date,
                start=start,
                end=end,
            )
        except Exception:
            pass  # on ignore l'erreur email pour ne pas casser l'API

        return Response(ConsultationReadSerializer.from_instance(cons).data, status=200)

    @extend_schema(
        tags=["ConsultationRequests"],
        request=ConsultationRequestRejectSerializer,
        responses={200: ConsultationRequestReadSerializer},
        description="Réceptionniste/Administrateur: rejette une demande (avec note optionnelle) et notifie le patient."
    )
    @action(detail=True, methods=["patch"], url_path="reject")
    def reject(self, request, id=None):
        user = request.user
        if not (is_superadmin(user) or is_clinic_admin(user) or is_receptionist(user)):
            return Response({"detail": "Interdit: rôle utilisateur non autorisé."}, status=403)

        req: ConsultationRequest = self.get_object()
        if not is_superadmin(user):
            clinic = resolve_user_clinic(user)
            if clinic != req.clinic:
                return Response({"detail": "Hors de votre clinique."}, status=403)

        if req.statusDemandeConsultation != ConsultationRequest.STATUS_PENDING:
            return Response({"detail": "Cette demande n'est plus en attente."}, status=400)

        ser = ConsultationRequestRejectSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        req.statusDemandeConsultation = ConsultationRequest.STATUS_REJECTED
        req.receptionist_note = ser.validated_data.get("note", "")
        req.save()

        try:
            send_consultation_request_rejected_email(
                patient=req.patient, doctor=req.doctor, clinic=req.clinic, note=req.receptionist_note or ""
            )
        except Exception:
            pass

        return Response(ConsultationRequestReadSerializer(req).data, status=200)

    @extend_schema(
        tags=["ConsultationRequests"],
        responses={200: ConsultationRequestReadSerializer},
        description="Patient: annule sa demande (si encore en attente)."
    )
    @action(detail=True, methods=["patch"], url_path="cancel")
    def cancel(self, request, id=None):
        user = request.user
        if not is_patient(user):
            return Response({"detail": "Interdit."}, status=403)

        req: ConsultationRequest = self.get_object()
        # vérifier propriétaire
        from api.models import Patient as PatientModel
        p = PatientModel.objects(user=user).first()
        if not p or str(p.id) != str(req.patient.id):
            return Response({"detail": "Interdit."}, status=403)

        if req.statusDemandeConsultation != ConsultationRequest.STATUS_PENDING:
            return Response({"detail": "La demande n'est plus en attente."}, status=400)

        req.status = ConsultationRequest.STATUS_CANCELED
        req.save()
        return Response(ConsultationRequestReadSerializer(req).data, status=200)
    
     # ============================================================
    #  LISTE DES DEMANDES DE CONSULTATION DU PATIENT CONNECTÉ
    # ============================================================
    @extend_schema(
        tags=["ConsultationRequests"],
        summary="Liste des demandes de consultation de mon compte patient",
        description=(
            "Retourne toutes les demandes de consultation (consultation_requests) "
            "du patient connecté.\n\n"
            "Filtres disponibles :\n"
            "- doctorName : filtre sur le nom du docteur (contains, case-insensitive)\n"
            "- statusDemandeConsultation : filtre sur le statut de la demande "
            "(pending, approved, rejected, canceled)."
        ),
        parameters=[
            OpenApiParameter(
                name="doctorName",
                type=OpenApiTypes.STR,
                required=False,
                description="Filtrer par nom du docteur (contains, insensible à la casse)."
            ),
            OpenApiParameter(
                name="statusDemandeConsultation",
                type=OpenApiTypes.STR,
                required=False,
                description="Filtrer par statut de la demande (pending, approved, rejected, canceled)."
            ),
        ],
        responses={200: ConsultationRequestReadSerializer(many=True)},
    )
    @action(detail=False, methods=["get"], url_path="my-requests", permission_classes=[IsAuthenticated])
    def my_requests(self, request):
        """
        Endpoint patient :
        - retourne toutes ses demandes de consultation,
        - filtrables par nom de docteur et statut.
        """
        user = request.user

        if not is_patient(user):
            return Response({"detail": "Interdit. Réservé aux patients."}, status=403)

        #  Résoudre le UserAccount à partir du token (sub ou id)
        ua_id = str(getattr(user, "id", "") or getattr(user, "sub", "") or "")
        if not ua_id or not OBJECT_ID_RE.fullmatch(ua_id):
            # Impossible de résoudre correctement l'ObjectId => on renvoie liste vide
            return Response([], status=200)

        ua = UserAccount.objects(id=ua_id).first()
        if not ua:
            return Response([], status=200)

        # Récupérer le Patient lié à ce user
        p = Patient.objects(user=ua).first()
        if not p:
            return Response([], status=200)

        qs = ConsultationRequest.objects(patient=p)

        # --- Filtre doctorName
        doctor_name = (request.query_params.get("doctorName") or "").strip()
        if doctor_name:
            doctor_ids = Doctor.objects(full_name__icontains=doctor_name).only("id").scalar("id")
            doctor_ids = list(doctor_ids)
            if doctor_ids:
                qs = qs.filter(doctor__in=doctor_ids)
            else:
                return Response([], status=200)

        # --- Filtre statusDemandeConsultation
        st = (request.query_params.get("statusDemandeConsultation") or "").strip()
        if st:
            qs = qs.filter(statusDemandeConsultation=st)

        qs = qs.order_by("-created_at")

        data = ConsultationRequestReadSerializer(qs, many=True).data
        return Response(data, status=200)
 
    @extend_schema(
        tags=["ConsultationRequests"],
        summary="Liste paginée des demandes de consultation de MA clinique",
        description=(
            "Accessible aux réceptionnistes, admins de clinique et super admin.\n"
            "Retourne les ConsultationRequests rattachées à la clinique de l'utilisateur connecté.\n\n"
            "Filtres disponibles :\n"
            "- status : filtre exact sur le statut\n"
            "- doctor_name : nom complet du médecin (contient)\n"
            "- patient_name : nom complet du patient (contient)\n"
        ),
        parameters=[
            OpenApiParameter(name="page", type=OpenApiTypes.INT, required=False),
            OpenApiParameter(name="perPage", type=OpenApiTypes.INT, required=False),
            OpenApiParameter(name="status", type=OpenApiTypes.STR, required=False),
            OpenApiParameter(name="doctor_name", type=OpenApiTypes.STR, required=False),
            OpenApiParameter(name="patient_name", type=OpenApiTypes.STR, required=False),
        ],
        responses={200: OpenApiResponse(response=ConsultationRequestReadSerializer(many=True))},
    )
    @action(
        detail=False,
        methods=["get"],
        url_path="by-clinic",
        permission_classes=[IsAuthenticated, ClinicMustBeActiveOrSuperAdmin],
    )
    def by_clinic(self, request, *args, **kwargs):
        """
        GET /api/consultation-requests/by-clinic/?page=1&perPage=10
            &status=PENDING&doctor_name=ali&patient_name=sami
        """
        user = request.user

        # 1) Vérifier le rôle
        if not (is_superadmin(user) or is_clinic_admin(user) or is_receptionist(user)):
            return Response(
                {"detail": "Interdit : réservé aux admins de clinique et réceptionnistes."},
                status=status.HTTP_403_FORBIDDEN,
            )

        # 2) Récupérer la clinique de l'utilisateur
        clinic = resolve_user_clinic(user)
        print("Clinic resolved:", clinic)
        if not clinic:
            return Response(
                {"detail": "Aucune clinique associée à cet utilisateur."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # 3) Base queryset : toutes les demandes de la clinique
        qs = ConsultationRequest.objects(clinic=clinic)

        # 4) Filtres optionnels
        params = request.query_params

        status_q = (params.get("status") or "").strip()
        if status_q:
            qs = qs.filter(status=status_q)

        # --- Filtre par nom complet du DOCTEUR ---
        doctor_name = (params.get("doctor_name") or "").strip()
        if doctor_name:
            # 1) Users qui matchent sur full_name
            doctor_users = UserAccount.objects(
                full_name__icontains=doctor_name
            ).only("id")
            doctor_user_ids = [u.id for u in doctor_users]

            if doctor_user_ids:
                # 2) Doctors qui ont ces users
                doctor_ids = list(
                    Doctor.objects(user__in=doctor_user_ids).only("id").scalar("id")
                )
                if doctor_ids:
                    qs = qs.filter(doctor__in=doctor_ids)
                else:
                    # Aucun médecin ne matche -> pas de résultats
                    return self._paginate_role_queryset(request, ConsultationRequest.objects.none(), ConsultationRequestReadSerializer)
            else:
                return self._paginate_role_queryset(request, ConsultationRequest.objects.none(), ConsultationRequestReadSerializer)

        # --- Filtre par nom complet du PATIENT ---
        patient_name = (params.get("patient_name") or "").strip()
        if patient_name:
            patient_users = UserAccount.objects(
                full_name__icontains=patient_name
            ).only("id")
            patient_user_ids = [u.id for u in patient_users]

            if patient_user_ids:
                patient_ids = list(
                    Patient.objects(user__in=patient_user_ids).only("id").scalar("id")
                )
                if patient_ids:
                    qs = qs.filter(patient__in=patient_ids)
                else:
                    return self._paginate_role_queryset(request, ConsultationRequest.objects.none(), ConsultationRequestReadSerializer)
            else:
                return self._paginate_role_queryset(request, ConsultationRequest.objects.none(), ConsultationRequestReadSerializer)

        # 5) Pagination + réponse uniforme
        return self._paginate_role_queryset(request, qs, ConsultationRequestReadSerializer)

    @extend_schema(
        tags=["ConsultationRequests"],
        summary="Nombre de demandes de consultation EN ATTENTE pour MA clinique",
        description=(
            "Accessible aux réceptionnistes, admins de clinique et super admin.\n"
            "Retourne uniquement le nombre de ConsultationRequests avec statut 'PENDING' "
            "rattachées à la clinique de l'utilisateur connecté."
        ),
        responses={200: OpenApiResponse(response=ConsultationRequestPendingCountSerializer)},
    )
    @action(
        detail=False,
        methods=["get"],
        url_path="pending-count",
        permission_classes=[IsAuthenticated, ClinicMustBeActiveOrSuperAdmin],
    )
    def pending_count(self, request, *args, **kwargs):
        """
        GET /api/consultation-requests/pending-count/

        Réponse :
        {
          "clinic": {"id": "...", "slug": "...", "name": "..."},
          "total_pending": 5
        }
        """
        user = request.user

        # Vérifier le rôle
        if not (is_superadmin(user) or is_clinic_admin(user) or is_receptionist(user)):
            return Response(
                {"detail": "Interdit : réservé aux admins de clinique, réceptionnistes et super admins."},
                status=status.HTTP_403_FORBIDDEN,
            )

        # Récupérer la clinique associée
        clinic = resolve_user_clinic(user)
        if not clinic:
            return Response(
                {"detail": "Aucune clinique associée à cet utilisateur."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Déterminer la valeur du statut 'pending'
        pending_status = getattr(ConsultationRequest, "STATUS_PENDING", "PENDING")

        # Compter les demandes en attente pour cette clinique
        total_pending = ConsultationRequest.objects(
            clinic=clinic,
            statusDemandeConsultation=pending_status,
        ).count()

        payload = {
            "clinic": {
                "id": str(clinic.id),
                "slug": clinic.slug,
                "name": clinic.name,
            },
            "total_pending": total_pending,
        }
        ser = ConsultationRequestPendingCountSerializer(payload)
        return Response(ser.data, status=status.HTTP_200_OK)

    @extend_schema(
        tags=["ConsultationRequests"],
        summary="Liste paginée des demandes de consultation par médecin",
        description=(
            "Accessible au médecin lui-même, aux admins de clinique, aux réceptionnistes et au super admin.\n\n"
            "Si l'utilisateur est un MÉDECIN : il voit uniquement SES demandes, même sans paramètre `doctor`.\n"
            "Si l'utilisateur est ADMIN / RÉCEPTIONNISTE / SUPER_ADMIN : il doit passer `doctor=<id>`.\n\n"
            "Filtres disponibles :\n"
            "- status : statut exact (ex: PENDING, APPROVED, REJECTED…)\n"
            "- date_from : date minimale (YYYY-MM-DD) sur le champ `date` de la demande\n"
            "- date_to   : date maximale (YYYY-MM-DD) sur le champ `date`\n"
            "- patient_name : recherche sur nom / email / téléphone du patient\n"
        ),
        parameters=[
            OpenApiParameter(name="doctor", type=OpenApiTypes.STR, required=False,
                             description="ID du médecin (obligatoire pour admin / réceptionniste / super admin)"),
            OpenApiParameter(name="status", type=OpenApiTypes.STR, required=False),
            OpenApiParameter(name="date_from", type=OpenApiTypes.DATE, required=False,
                             description="Format YYYY-MM-DD"),
            OpenApiParameter(name="date_to", type=OpenApiTypes.DATE, required=False,
                             description="Format YYYY-MM-DD"),
            OpenApiParameter(name="patient_name", type=OpenApiTypes.STR, required=False,
                             description="Recherche sur full_name / email / phone du patient"),
            OpenApiParameter(name="page", type=OpenApiTypes.INT, required=False),
            OpenApiParameter(name="perPage", type=OpenApiTypes.INT, required=False),
        ],
        responses={200: OpenApiResponse(response=ConsultationRequestReadSerializer(many=True))},
    )
    @action(
        detail=False,
        methods=["get"],
        url_path="by-doctor",
        permission_classes=[IsAuthenticated, ClinicMustBeActiveOrSuperAdmin],
    )
    def by_doctor(self, request, *args, **kwargs):
        """
        GET /api/consultation-requests/by-doctor/?doctor=<id>&status=PENDING&date_from=2025-11-10&date_to=2025-11-17&patient_name=ahmed
        """
        user = request.user
        params = request.query_params

        # -----------------------
        # 1) Déterminer le médecin
        # -----------------------
        doctor_param = (params.get("doctor") or "").strip()

        # Cas médecin connecté : il ne voit que SES demandes
        if is_doctor(user):
            ua = to_user_account(user)
            me_doc = Doctor.objects(user=ua).first()
            if not me_doc:
                return Response(
                    {"detail": "Compte médecin introuvable pour cet utilisateur."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            # S'il fournit un autre doctor dans les params → interdit
            if doctor_param and doctor_param != str(me_doc.id):
                return Response(
                    {"detail": "Un médecin ne peut consulter que ses propres demandes."},
                    status=status.HTTP_403_FORBIDDEN,
                )
            doctor = me_doc

        # Cas admin / réceptionniste / super admin
        else:
            if not (is_superadmin(user) or is_clinic_admin(user) or is_receptionist(user)):
                return Response(
                    {"detail": "Interdit : réservé aux médecins, admins de clinique, réceptionnistes et super admins."},
                    status=status.HTTP_403_FORBIDDEN,
                )

            if not doctor_param:
                return Response(
                    {"detail": "Le paramètre 'doctor' est requis pour ce rôle."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            try:
                doctor = Doctor.objects.get(id=doctor_param)
            except Doctor.DoesNotExist:
                return Response({"detail": "Médecin introuvable."}, status=status.HTTP_404_NOT_FOUND)

            # Admin / réceptionniste : on vérifie que le médecin appartient à leur clinique
            if (is_clinic_admin(user) or is_receptionist(user)) and not is_superadmin(user):
                clinic = resolve_user_clinic(user)
                if not clinic or str(getattr(doctor.clinic, "id", "")) != str(clinic.id):
                    return Response(
                        {"detail": "Ce médecin n'appartient pas à votre clinique."},
                        status=status.HTTP_403_FORBIDDEN,
                    )

        # -----------------------
        # 2) Base queryset
        # -----------------------
        qs = ConsultationRequest.objects(doctor=doctor)

        # -----------------------
        # 3) Filtres optionnels
        # -----------------------
        status_q = (params.get("status") or "").strip()
        if status_q:
            qs = qs.filter(status=status_q)

        date_from = _parse_date(params.get("date_from"))
        date_to = _parse_date(params.get("date_to"))
        if date_from:
            qs = qs.filter(date__gte=date_from)
        if date_to:
            qs = qs.filter(date__lte=date_to)

        # Filtre par nom de patient (nom/email/téléphone → via UserAccount)
        patient_name = (params.get("patient_name") or "").strip()
        if patient_name:
            try:
                user_matches = UserAccount.objects(__raw__={
                    "$or": [
                        {"full_name": {"$regex": patient_name, "$options": "i"}},
                        {"email":     {"$regex": patient_name, "$options": "i"}},
                        {"phone":     {"$regex": patient_name, "$options": "i"}},
                    ]
                }).only("id")
                user_ids = [u.id for u in user_matches]

                if user_ids:
                    patient_ids = Patient.objects(user__in=user_ids).only("id").scalar("id")
                    patient_ids = list(patient_ids)
                    if patient_ids:
                        qs = qs.filter(patient__in=patient_ids)
                    else:
                        # Aucun patient correspondant → liste vide paginée
                        return self._paginate_role_queryset(
                            request,
                            ConsultationRequest.objects.none(),
                            ConsultationRequestReadSerializer,
                        )
                else:
                    return self._paginate_role_queryset(
                        request,
                        ConsultationRequest.objects.none(),
                        ConsultationRequestReadSerializer,
                    )
            except Exception:
                # En cas de souci, on ne filtre pas par nom (ou tu peux retourner une erreur)
                pass

        # Tri par date décroissante (ajuste si tu veux autre chose)
        try:
            qs = qs.order_by("-date")
        except Exception:
            pass

        # -----------------------
        # 4) Pagination standard
        # -----------------------
        return self._paginate_role_queryset(request, qs, ConsultationRequestReadSerializer)
