from drf_spectacular.utils import (
    extend_schema, extend_schema_view, OpenApiExample,
    OpenApiParameter, OpenApiTypes,OpenApiResponse
)
from rest_framework_mongoengine.viewsets import ModelViewSet
from rest_framework.parsers import MultiPartParser, FormParser, JSONParser
from rest_framework.response import Response
from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.decorators import action

import math
import re

from api.models import (
    Clinic, UserAccount, AdminClinic, Patient, Doctor, Receptionist,
    ROLE_ADMIN_CLINIC, Service, ClinicSchedule,ClinicRequest
)

from mongoengine.errors import DoesNotExist
from api.serializers import (
        ClinicReadSerializer, ClinicCreateUpdateSerializer, ClinicStatusSerializer,
        ClinicGalleryImageDeleteSerializer,ClinicScheduleReadSerializer,ClinicRequestReadSerializer,
        AdminClinicReadSerializer,PatientReadSerializer,DoctorReadSerializer,ReceptionistReadSerializer,ServiceReadSerializer,ClinicMiniSerializer, ClinicStatsSerializer
        
)

from api.permissions import (
    IsSuperAdmin, IsClinicAdminOfObject, IsSuperOrClinicAdmin, IsReceptionist, IsAuthenticated, IsClinicAdmin, ClinicMustBeActiveOrSuperAdmin,  IsClinicAdminOrReceptionistOfObject
)
from api.utils.authz import is_superadmin, resolve_user_clinic, is_clinic_admin
from api.utils.storage import delete_file_if_exists

from urllib.parse import unquote

OBJECT_ID_REGEX = r"[0-9a-f]{24}"
def _normalize_rel_gallery_path(raw: str) -> str:
        p = unquote(raw or "").strip()
        p = p.replace("\\", "/")
        # enlever éventuel préfixe media
        if p.startswith("/media/"):
            p = p[len("/media/"):]
        elif p.startswith("media/"):
            p = p[len("media/"):]
        p = p.lstrip("/")
        # compacter tous les // en /
        p = re.sub(r"/+", "/", p)
        return p
def _to_bool(value: str):
        if value is None:
            return None
        s = str(value).strip().lower()
        if s in ("true", "1", "yes", "y"):
            return True
        if s in ("false", "0", "no", "n"):
            return False
        return None
@extend_schema_view(
    list=extend_schema(tags=["Clinics"], responses={200: ClinicReadSerializer(many=True)}),
    retrieve=extend_schema(tags=["Clinics"], responses={200: ClinicReadSerializer}),
    create=extend_schema(
        tags=["Clinics"],
        request=ClinicCreateUpdateSerializer,
        responses={201: ClinicReadSerializer},
        examples=[OpenApiExample(
            "Create clinic (multipart for logo/images)",
            value={
                "slug": "tekup",
                "name": "TEK-UP Clinic",
                "address": "Ariana, Tunis",
                "country": "Tunisia",
                "city": "Ariana",
                "phone": "+21671234567",
                "urgency_phone": "+21671234568",
                "alwaysUrgency": True,
                "email": "tekup@example.com",
                "website": "https://tekup.tn",
                "is_active": True,
                "services": ["Radiologie", "Analyse"],
                "specialites": ["Cardiologie", "Pédiatrie"],
                "subtitle": "Votre santé, notre priorité",
                "sections": [{"ordre": 1, "titre": "Urgences"}, {"ordre": 2, "titre": "Pédiatrie"}],
                "faq": [{"question": "Quels sont vos horaires ?", "reponse": "Nous sommes ouverts de 8h à 18h."}, {"question": "Acceptez-vous les nouveaux patients ?", "reponse": "Oui, nous acceptons les nouveaux patients."}],
                "logo": "<file upload>",
                "images": ["<file upload 1>", "<file upload 2>"],
                "clear_images": False,
            },
            request_only=True
        )]
    ),
    update=extend_schema(tags=["Clinics"], request=ClinicCreateUpdateSerializer, responses={200: ClinicReadSerializer}),
    partial_update=extend_schema(tags=["Clinics"], request=ClinicCreateUpdateSerializer, responses={200: ClinicReadSerializer}),
    destroy=extend_schema(tags=["Clinics"]),
)
class ClinicViewSet(ModelViewSet):
    lookup_field = "id"
    lookup_value_regex = OBJECT_ID_REGEX
    parser_classes = [MultiPartParser, FormParser, JSONParser]

    # ----------------------------
    # Queryset & permissions
    # ----------------------------
    def get_queryset(self):
        qs = Clinic.objects

         # Ces actions sont publiques : on ne filtre PAS le queryset
        if getattr(self, "action", None) in ("check_slug", "by_slug", "services","schedules","doctors"):
            return qs
        user = self.request.user
        if is_superadmin(user):
            return qs
        clinic = resolve_user_clinic(user)
        if clinic:
            return qs.filter(id=clinic.id)
        return qs.none()

    def get_permissions(self):
        # check-slug et by-slug sont publics
        if self.action in ("check_slug", "by_slug", "services","schedules","doctors"):
            return [AllowAny()]
        if self.action in ["create", "destroy","stats"]:
            return [IsSuperAdmin()]
        elif self.action in ["update", "partial_update", "retrieve"]:
            return [IsClinicAdminOfObject(), IsSuperOrClinicAdmin()]
        elif self.action in ["admins","receptionists","patients"]:
            return [IsClinicAdminOrReceptionistOfObject()]
        else:  # list
            return [IsSuperOrClinicAdmin()]

    def get_serializer_class(self):
        if self.action in ("create", "update", "partial_update"):
            return ClinicCreateUpdateSerializer
        return ClinicReadSerializer

    # ----------------------------
    # CRUD Clinic
    # ----------------------------
    def create(self, request, *args, **kwargs):
        ser = self.get_serializer(data=request.data)
        ser.is_valid(raise_exception=True)
        clinic = ser.save()
        return Response(ClinicReadSerializer(clinic).data, status=status.HTTP_201_CREATED)

    def update(self, request, *args, **kwargs):
        instance = self.get_object()
        ser = self.get_serializer(instance, data=request.data, partial=False)
        ser.is_valid(raise_exception=True)
        clinic = ser.save()
        return Response(ClinicReadSerializer(clinic).data, status=status.HTTP_200_OK)

    def partial_update(self, request, *args, **kwargs):
        instance = self.get_object()

        # On clone les données et on supprime les champs vides ('', None, []),
        # pour éviter de déclencher des validations "blank" et surtout pour ne pas écraser par du vide.
        data = request.data.copy()
        keys = list(data.keys())
        for k in keys:
            v = data.getlist(k) if hasattr(data, "getlist") else [data.get(k)]
            if all(x in ("", None) for x in v):
                data.pop(k)

        serializer = ClinicCreateUpdateSerializer(
            instance,
            data=data,
            partial=True,                 # <-- IMPORTANT
            context={"request": request},
        )
        serializer.is_valid(raise_exception=True)
        clinic = serializer.save()
        return Response(ClinicReadSerializer(clinic).data, status=status.HTTP_200_OK)
    def list(self, request, *args, **kwargs):
        """
        List clinics with simple page/perPage query parameters.

        Query params:
        - page (int, default=1)
        - perPage (int, default=10)
        - name (str, optional, filtre par nom "contient", insensible à la casse)
        - active (true/false, optionnel) : filtre sur status ACTIVE ou non

        Response:
        {
          "data": [...],
          "meta": {"total": X, "page": p, "perPage": n, "totalPages": m}
        }
        """
        qs = self.filter_queryset(self.get_queryset())

        # --- filtre par nom (icontains-like)
        name_q = (request.query_params.get("name") or "").strip()
        if name_q:
            try:
                qs = qs.filter(name__icontains=name_q)
            except Exception:
                regex = re.compile(re.escape(name_q), re.IGNORECASE)
                try:
                    qs = qs.filter(name__regex=regex)
                except Exception:
                    try:
                        all_items = list(qs)
                        filtered = [it for it in all_items if getattr(it, 'name', '') and regex.search(getattr(it, 'name'))]
                        qs = filtered
                    except Exception:
                        pass

        # --- filtre sur actif (status ACTIVE)
        active_q = request.query_params.get("active")
        if active_q is not None:
            aq = str(active_q).strip().lower()
            if aq in ("true", "1", "yes"):
                try:
                    qs = qs.filter(status=Clinic.STATUS_ACTIVE)
                except Exception:
                    try:
                        all_items = list(qs)
                        qs = [it for it in all_items if getattr(it, "status", None) == Clinic.STATUS_ACTIVE]
                    except Exception:
                        pass
            elif aq in ("false", "0", "no"):
                try:
                    qs = qs.filter(status__ne=Clinic.STATUS_ACTIVE)
                except Exception:
                    try:
                        all_items = list(qs)
                        qs = [it for it in all_items if getattr(it, "status", None) != Clinic.STATUS_ACTIVE]
                    except Exception:
                        pass

        # --- pagination
        try:
            page = int(request.query_params.get("page", 1) or 1)
        except (TypeError, ValueError):
            page = 1
        try:
            per_page = int(request.query_params.get("perPage", request.query_params.get("per_page", 10)) or 10)
        except (TypeError, ValueError):
            per_page = 10

        if page < 1:
            page = 1
        if per_page < 1:
            per_page = 10
        MAX_PER_PAGE = 200
        if per_page > MAX_PER_PAGE:
            per_page = MAX_PER_PAGE

        total = qs.count() if hasattr(qs, "count") else len(list(qs))
        total_pages = math.ceil(total / per_page) if per_page else 0

        start = (page - 1) * per_page
        try:
            items_qs = qs.skip(start).limit(per_page)
        except Exception:
            items_qs = qs[start: start + per_page]

        try:
            items_list = list(items_qs)
        except Exception:
            items_list = items_qs

        data = []
        for clinic_obj in items_list:
            c_ser = ClinicReadSerializer(clinic_obj).data

            try:
                admin_count = AdminClinic.objects(clinic=clinic_obj).count()
            except Exception:
                admin_count = 0
            try:
                doctor_count = Doctor.objects(clinic=clinic_obj).count()
            except Exception:
                doctor_count = 0
            try:
                reception_count = Receptionist.objects(clinic=clinic_obj).count()
            except Exception:
                reception_count = 0
            try:
                patient_count = Patient.objects(clinic=clinic_obj).count()
            except Exception:
                patient_count = 0

            total_users = (admin_count or 0) + (doctor_count or 0) + (reception_count or 0) + (patient_count or 0)
            c_ser["users"] = total_users
            data.append(c_ser)

        return Response({
            "data": data,
            "meta": {
                "total": total,
                "page": page,
                "perPage": per_page,
                "totalPages": total_pages,
            }
        }, status=status.HTTP_200_OK)

    # ----------------------------
    # Helpers
    # ----------------------------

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

    # ----------------------------
    # Actions utilitaires
    # ----------------------------
    @extend_schema(
        tags=["Clinics"],
        description="Vérifie si un slug est disponible (ne nécessite pas d'authentification).",
        parameters=[
            OpenApiParameter(
                name="slug",
                type=OpenApiTypes.STR,
                location=OpenApiParameter.QUERY,
                required=True,
                description="Slug à vérifier (ex: tekup)"
            )
        ],
        examples=[OpenApiExample(
            "Check slug",
            value={"slug": "tekup", "available": True},
            request_only=False
        )]
    )
    @action(detail=False, methods=["get"], permission_classes=[AllowAny], url_path="check-slug")
    def check_slug(self, request):
        slug = request.query_params.get("slug")
        if not slug:
            return Response({"detail": "'slug' query parameter is required."}, status=status.HTTP_400_BAD_REQUEST)

        exists = Clinic.objects.filter(slug=slug).first() is not None
        exists_in_requests = ClinicRequest.objects.filter(clinic_slug=slug).first() is not None
        exists = exists or exists_in_requests
        return Response({"available": not exists}, status=status.HTTP_200_OK)

    @extend_schema(
        tags=["Clinics"],
        request=ClinicStatusSerializer,
        responses={200: ClinicReadSerializer},
        description="Change le statut de la clinique (ACTIVE, PAUSED, etc.). Seul le SUPER_ADMIN peut effectuer cette action."
    )
    @action(detail=True, methods=["post"], permission_classes=[IsSuperAdmin])
    def set_status(self, request, id=None):
        clinic = self.get_object()
        ser = ClinicStatusSerializer(data=request.data)
        ser.is_valid(raise_exception=True)

        new_status = ser.validated_data["status"]
        clinic.status = new_status
        clinic.is_active = (new_status == Clinic.STATUS_ACTIVE)
        clinic.save()
        return Response(ClinicReadSerializer(clinic).data, status=status.HTTP_200_OK)

    @extend_schema(
        tags=["Clinics"],
        description="Retrieve ClinicRequests and Clinics related to an email.",
        parameters=[
            OpenApiParameter(
                name="email",
                type=OpenApiTypes.STR,
                location=OpenApiParameter.QUERY,
                required=True,
                description="Email address to look up (admin email)."
            )
        ]
    )
    @action(detail=False, methods=["get"], permission_classes=[AllowAny], url_path="by-email")
    def by_email(self, request):
        email = (request.query_params.get("email") or "").strip().lower()
        if not email:
            return Response({"detail": "'email' query parameter is required."}, status=status.HTTP_400_BAD_REQUEST)

        crs = ClinicRequest.objects(admin_email=email).all()
        admins = UserAccount.objects(email=email, role=ROLE_ADMIN_CLINIC)

        clinics = []
        for u in admins:
            ac = AdminClinic.objects(user=u).first()
            if not ac:
                continue
            # dereferencing `ac.clinic` can raise DoesNotExist if the referenced
            # Clinic has been deleted while the AdminClinic still holds a DBRef.
            try:
                clinic_obj = ac.clinic
            except DoesNotExist:
                clinic_obj = None

            if clinic_obj:
                clinics.append(clinic_obj)

        cr_ser = ClinicRequestReadSerializer(crs, many=True, context={"request": request})
        clinic_ser = ClinicReadSerializer(clinics, many=True)

        return Response({
            "clinic_requests": cr_ser.data,
            "clinics": clinic_ser.data,
        }, status=status.HTTP_200_OK)

    # ----------------------------
    # Destruction en cascade
    # ----------------------------
    @extend_schema(tags=["Clinics"])
    def destroy(self, request, *args, **kwargs):
        """
        Supprime une clinique ET tout ce qui y est rattaché :
        - Profils: AdminClinic, Doctor, Receptionist, Patient
        - Comptes UserAccount liés à ces profils
        - Fichiers: logo de la clinique, galerie de la clinique, photos des users
        """
        clinic = self.get_object()

        admins = list(AdminClinic.objects(clinic=clinic))
        doctors = list(Doctor.objects(clinic=clinic))
        receptionists = list(Receptionist.objects(clinic=clinic))
        patients = list(Patient.objects(clinic=clinic))

        # fichiers liés à la clinique
        try:
            if getattr(clinic, "logo_path", None):
                delete_file_if_exists(clinic.logo_path)
        except Exception:
            pass

        try:
            for p in getattr(clinic, "images_paths", []) or []:
                delete_file_if_exists(p)
        except Exception:
            pass

        # supprimer photos users
        user_ids = set()

        def collect_user(u):
            if not u:
                return
            try:
                if getattr(u, "photo_path", None):
                    delete_file_if_exists(u.photo_path)
            except Exception:
                pass
            user_ids.add(u.id)

        for ac in admins:
            collect_user(getattr(ac, "user", None))
        for d in doctors:
            collect_user(getattr(d, "user", None))
        for r in receptionists:
            collect_user(getattr(r, "user", None))
        for p in patients:
            collect_user(getattr(p, "user", None))

        # supprimer profils
        try:
            AdminClinic.objects(clinic=clinic).delete()
        except Exception:
            pass
        try:
            Doctor.objects(clinic=clinic).delete()
        except Exception:
            pass
        try:
            Receptionist.objects(clinic=clinic).delete()
        except Exception:
            pass
        try:
            Patient.objects(clinic=clinic).delete()
        except Exception:
            pass
       
        # supprimer planning
        try:
            ClinicSchedule.objects(clinic=clinic).delete()
        except Exception:
            pass

        # supprimer services + leurs photos
        try:
            for svc in list(Service.objects(clinic=clinic)):
                try:
                    if getattr(svc, "photo_path", None):
                        delete_file_if_exists(svc.photo_path)
                except Exception:
                    pass
            Service.objects(clinic=clinic).delete()
        except Exception:
            pass
        # supprimer comptes users
        if user_ids:
            try:
                UserAccount.objects(id__in=list(user_ids)).delete()
            except Exception:
                pass

        clinic.delete()

        return Response(
            {"message": "La clinique a été supprimée avec succès."},
            status=status.HTTP_200_OK
        )

  # ----------------------------
# Listes paginées par rôle + recherche
# ----------------------------
# Admins -----------------------------------------------------------------
    @extend_schema(
        tags=["Clinics"],
        responses={200: AdminClinicReadSerializer(many=True)},
        description=(
            "Liste paginée des Admins de cette clinique. "
            "Params: ?page=&perPage=&name= (match sur user.full_name, user.email, user.phone)"
        ),
        parameters=[
            OpenApiParameter(name="page", type=OpenApiTypes.INT, required=False),
            OpenApiParameter(name="perPage", type=OpenApiTypes.INT, required=False),
            OpenApiParameter(name="name", type=OpenApiTypes.STR, required=False),
        ],
    )
    @action(detail=True, methods=["get"], permission_classes=[IsClinicAdminOrReceptionistOfObject], url_path="admins")
    def admins(self, request, id=None):
        clinic = self.get_object()
        qs = AdminClinic.objects(clinic=clinic)

        name_q = (request.query_params.get("name") or "").strip()
        if name_q:
            # 1) trouver les UserAccount qui matchent
            try:
                users = UserAccount.objects(__raw__={
                    "$or": [
                        {"full_name": {"$regex": name_q, "$options": "i"}},
                        {"email":     {"$regex": name_q, "$options": "i"}},
                        {"phone":     {"$regex": name_q, "$options": "i"}},
                    ]
                }).only("id")
                user_ids = [u.id for u in users]
                # 2) filtrer AdminClinic sur ce set d'ids
                qs = qs.filter(user__in=user_ids)
            except Exception:
                # Fallback Python si jamais
                import re as _re
                _rx = _re.compile(_re.escape(name_q), _re.IGNORECASE)
                items = list(qs)
                qs = [
                    it for it in items
                    if (_rx.search(getattr(getattr(it, "user", None), "full_name", "") or "")
                        or _rx.search(getattr(getattr(it, "user", None), "email", "") or "")
                        or _rx.search(getattr(getattr(it, "user", None), "phone", "") or ""))
                ]

        return self._paginate_role_queryset(request, qs, AdminClinicReadSerializer)


    # Doctors ---------------------------------------------------------------
    @extend_schema(
        tags=["Clinics"],
        responses={200: DoctorReadSerializer(many=True)},
        description=(
            "Liste paginée des médecins. "
            "Params: ?page=&perPage=&name= (match sur user.full_name, user.email, user.phone, speciality si présent)"
        ),
        parameters=[
            OpenApiParameter(name="page", type=OpenApiTypes.INT, required=False),
            OpenApiParameter(name="perPage", type=OpenApiTypes.INT, required=False),
            OpenApiParameter(name="name", type=OpenApiTypes.STR, required=False),
        ],
    )
    @action(detail=True, methods=["get"], permission_classes=[AllowAny], url_path="doctors")
    def doctors(self, request, id=None):
        clinic = self.get_object()
        qs = Doctor.objects(clinic=clinic)

        name_q = (request.query_params.get("name") or "").strip()
        if name_q:
            try:
                users = UserAccount.objects(__raw__={
                    "$or": [
                        {"full_name": {"$regex": name_q, "$options": "i"}},
                        {"email":     {"$regex": name_q, "$options": "i"}},
                        {"phone":     {"$regex": name_q, "$options": "i"}},
                    ]
                }).only("id")
                user_ids = [u.id for u in users]
                qs = qs.filter(__raw__={
                    "$or": [
                        {"user": {"$in": user_ids}},
                        {"speciality": {"$regex": name_q, "$options": "i"}},  # si le champ existe
                    ]
                })
            except Exception:
                import re as _re
                _rx = _re.compile(_re.escape(name_q), _re.IGNORECASE)
                items = list(qs)
                qs = [
                    it for it in items
                    if _rx.search(getattr(getattr(it, "user", None), "full_name", "") or "")
                    or _rx.search(getattr(getattr(it, "user", None), "email", "") or "")
                    or _rx.search(getattr(getattr(it, "user", None), "phone", "") or "")
                    or _rx.search(getattr(it, "speciality", "") or "")
                ]

        return self._paginate_role_queryset(request, qs, DoctorReadSerializer)

   # Receptionists ---------------------------------------------------------
    @extend_schema(
        tags=["Clinics"],
        responses={200: ReceptionistReadSerializer(many=True)},
        description=(
            "Liste paginée des réceptionnistes. "
            "Params: ?page=&perPage=&name= (match sur user.full_name, user.email, user.phone)"
        ),
        parameters=[
            OpenApiParameter(name="page", type=OpenApiTypes.INT, required=False),
            OpenApiParameter(name="perPage", type=OpenApiTypes.INT, required=False),
            OpenApiParameter(name="name", type=OpenApiTypes.STR, required=False),
        ],
    )
    @action(detail=True, methods=["get"], permission_classes=[IsClinicAdminOrReceptionistOfObject], url_path="receptionists")
    def receptionists(self, request, id=None):
        clinic = self.get_object()
        qs = Receptionist.objects(clinic=clinic)

        name_q = (request.query_params.get("name") or "").strip()
        if name_q:
            try:
                users = UserAccount.objects(__raw__={
                    "$or": [
                        {"full_name": {"$regex": name_q, "$options": "i"}},
                        {"email":     {"$regex": name_q, "$options": "i"}},
                        {"phone":     {"$regex": name_q, "$options": "i"}},
                    ]
                }).only("id")
                user_ids = [u.id for u in users]
                qs = qs.filter(user__in=user_ids)
            except Exception:
                
                _rx = re.compile(re.escape(name_q), re.IGNORECASE)
                items = list(qs)
                qs = [
                    it for it in items
                    if _rx.search(getattr(getattr(it, "user", None), "full_name", "") or "")
                    or _rx.search(getattr(getattr(it, "user", None), "email", "") or "")
                    or _rx.search(getattr(getattr(it, "user", None), "phone", "") or "")
                ]

        return self._paginate_role_queryset(request, qs, ReceptionistReadSerializer)
    # Patients --------------------------------------------------------------
    @extend_schema(
        tags=["Clinics"],
        responses={200: PatientReadSerializer(many=True)},
        description=(
            "Liste paginée des patients rattachés à cette clinique.\n"
            "Params: ?page=&perPage=&name=\n"
            "- name : recherche insensible à la casse sur full_name, email, phone\n"
            "Exemples :\n"
            "  /api/clinics/{id}/patients/?name=ahmed\n"
            "  /api/clinics/{id}/patients/?name=ben&page=2&perPage=20"
        ),
        parameters=[
            OpenApiParameter(name="page", type=OpenApiTypes.INT, required=False),
            OpenApiParameter(name="perPage", type=OpenApiTypes.INT, required=False),
            OpenApiParameter(
                name="name",
                type=OpenApiTypes.STR,
                required=False,
                description="Recherche sur full_name, email, phone",
            ),
        ],
    )
    @action(detail=True, methods=["get"],permission_classes=[IsClinicAdminOrReceptionistOfObject], url_path="patients")
    def patients(self, request, id=None):
        clinic = self.get_object()
        qs = Patient.objects(clinic=clinic)

        # ---- Filtre 'name'
        name_q = (request.query_params.get("name") or "").strip()
        if name_q:
            try:
                # Recherche MongoEngine directe
                users = UserAccount.objects(
                    __raw__={
                        "$or": [
                            {"full_name": {"$regex": name_q, "$options": "i"}},
                            {"email":     {"$regex": name_q, "$options": "i"}},
                            {"phone":     {"$regex": name_q, "$options": "i"}},
                        ]
                    }
                ).only("id")
                user_ids = [u.id for u in users]
                qs = qs.filter(user__in=user_ids)
            except Exception:
                # Fallback python
                _rx = re.compile(re.escape(name_q), re.IGNORECASE)

                items = list(qs)
                qs = [
                    it for it in items
                    if _rx.search(getattr(it, "full_name", "") or "")
                    or _rx.search(getattr(it, "email", "") or "")
                    or _rx.search(getattr(it, "phone", "") or "")
                ]

        # ---- Pagination via helper
        return self._paginate_role_queryset(request, qs, PatientReadSerializer)


    @extend_schema(
        tags=["Clinics"],
        responses={200: ServiceReadSerializer(many=True)},
        description=(
            "Liste paginée des services **publics** d’une clinique. "
            "Params: ?page=&perPage=&q=\n"
            "- q: filtre sur name, code, description."
        ),
        parameters=[
            OpenApiParameter(name="page", type=OpenApiTypes.INT, required=False),
            OpenApiParameter(name="perPage", type=OpenApiTypes.INT, required=False),
            OpenApiParameter(
                name="q", type=OpenApiTypes.STR, required=False,
                description="Recherche insensible à la casse sur name, code, description"
            ),
        ],
    )
    @action(detail=True, methods=["get"], url_path="services", permission_classes=[AllowAny])
    def services(self, request, id=None):
        clinic = self.get_object()

        try:
            page = int(request.query_params.get("page", 1))
        except Exception:
            page = 1
        try:
            per_page = int(request.query_params.get("perPage", 20))
        except Exception:
            per_page = 20
        page = max(1, page)
        per_page = max(1, min(200, per_page))

        # services stockés en collection séparée OU embedded ?
        # Si tu as une collection Service indépendante avec champ 'clinic', garde ceci :
        qs = Service.objects(clinic=clinic)

        q = (request.query_params.get("q") or "").strip()
        if q:
            try:
                qs = qs.filter(__raw__={
                    "$or": [
                        {"name":        {"$regex": q, "$options": "i"}},
                        {"code":        {"$regex": q, "$options": "i"}},
                        {"description": {"$regex": q, "$options": "i"}},
                    ]
                })
            except Exception:
                import re as _re
                _rx = _re.compile(_re.escape(q), _re.IGNORECASE)
                items = list(qs)
                qs = [
                    it for it in items
                    if _rx.search(getattr(it, "name", "") or "")
                    or _rx.search(getattr(it, "code", "") or "")
                    or _rx.search(getattr(it, "description", "") or "")
                ]

        total = qs.count() if hasattr(qs, "count") else len(qs)
        try:
            items = list(qs.skip((page - 1) * per_page).limit(per_page))
        except Exception:
            items = list(qs)[(page - 1) * per_page: (page - 1) * per_page + per_page]

        return Response({
            "data": ServiceReadSerializer(items, many=True).data,
            "meta": {"total": total, "page": page, "perPage": per_page}
        }, status=status.HTTP_200_OK)

    # --------------------------------------
        # Get clinic by slug
        # --------------------------------------
    @extend_schema(
        tags=["Clinics"],
        description="Récupère une clinique via son slug.",
        parameters=[
            OpenApiParameter(
                name="slug",
                type=OpenApiTypes.STR,
                location=OpenApiParameter.QUERY,
                required=True,
                description="Slug de la clinique (ex: tekup)"
            )
        ],
        responses={200: ClinicReadSerializer}
    )
    @action(detail=False, methods=["get"], permission_classes=[AllowAny], url_path="by-slug")
    def by_slug(self, request):
        """
        GET /api/clinics/by-slug/?slug=tekup
        Retourne la clinique correspondante si elle existe.
        """
        slug = (request.query_params.get("slug") or "").strip().lower()

        if not slug:
            return Response({"detail": "'slug' query parameter is required."}, status=400)

        clinic = Clinic.objects(slug=slug).first()
        if not clinic:
            return Response({"detail": "Clinic not found."}, status=404)

        return Response(ClinicReadSerializer(clinic).data, status=200)

    @extend_schema(
        tags=["Clinics"],
        description=(
            "Liste paginée des schedules de la clinique.\n"
            "Filtres disponibles: weekday (0-6), open (bool), emergency (bool)."
        ),
        parameters=[
            OpenApiParameter(name="page", type=OpenApiTypes.INT, required=False),
            OpenApiParameter(name="perPage", type=OpenApiTypes.INT, required=False),
            OpenApiParameter(name="weekday", type=OpenApiTypes.INT, required=False, description="0=lundi … 6=dimanche (ou ton mapping)"),
            OpenApiParameter(name="open", type=OpenApiTypes.BOOL, required=False),
            OpenApiParameter(name="emergency", type=OpenApiTypes.BOOL, required=False),
        ],
        responses={200: ClinicScheduleReadSerializer(many=True)},
    )
    @action(detail=True, methods=["get"], url_path="schedules", permission_classes=[AllowAny])
    def schedules(self, request, id=None):
        clinic = self.get_object()
        qs = ClinicSchedule.objects(clinic=clinic)

        # --- Filtres
        w = request.query_params.get("weekday")
        if w is not None and str(w).isdigit():
            qs = qs.filter(weekday=int(w))

        open_q = _to_bool(request.query_params.get("open"))
        if open_q is not None:
            qs = qs.filter(open=open_q)

        emergency_q = _to_bool(request.query_params.get("emergency"))
        if emergency_q is not None:
            qs = qs.filter(emergency=emergency_q)

        # --- Pagination simple
        try:
            page = int(request.query_params.get("page", 1) or 1)
        except Exception:
            page = 1
        try:
            per_page = int(request.query_params.get("perPage", 20) or 20)
        except Exception:
            per_page = 20
        page = max(1, page)
        per_page = max(1, min(200, per_page))

        total = qs.count()
        items = list(qs.skip((page - 1) * per_page).limit(per_page))

        data = ClinicScheduleReadSerializer(items, many=True).data
        return Response({
            "data": data,
            "meta": {
                "total": total,
                "page": page,
                "perPage": per_page,
                "totalPages": (total + per_page - 1) // per_page if per_page else 0
            }
        }, status=status.HTTP_200_OK)
        
    @extend_schema(
        tags=["Clinics"],
        summary="Supprimer une image de la galerie",
        description=(
            "Supprime physiquement le fichier (si présent) **et** retire le chemin de "
            "`clinic.images_paths`. Nécessite SuperAdmin **ou** Admin de la clinique."
        ),
        parameters=[
            OpenApiParameter(
                name="path",
                type=OpenApiTypes.STR,
                location=OpenApiParameter.QUERY,
                required=False,
                description="Chemin relatif de l'image (option; sinon passez-le dans le body)."
            )
        ],
        request=ClinicGalleryImageDeleteSerializer,   # body alternatif: {"path": "..."}
        responses={200: OpenApiResponse(response=ClinicReadSerializer)}
    )
    @action(
        detail=True, methods=["delete"], url_path="gallery-image",
        permission_classes=[IsAuthenticated, IsSuperOrClinicAdmin, ClinicMustBeActiveOrSuperAdmin]
    )
    def delete_gallery_image(self, request, id=None):
        clinic: Clinic = self.get_object()

        raw_path = request.query_params.get("path") or request.data.get("path")
        if not raw_path:
            return Response({"path": ["Ce champ est requis."]}, status=400)

        rel_path = _normalize_rel_gallery_path(raw_path)

        # sécurité minimale
        if ".." in rel_path or not rel_path.startswith("images/clinics/"):
            return Response({"message": "Chemin d'image invalide."}, status=400)

        # On tolère les anciennes variantes dans la DB (avec \, avec /, avec /media)
        candidates = {
            rel_path,
            rel_path.replace("/", "\\"),
            f"/{rel_path}",
            f"\\{rel_path}",
        }

        current_paths = clinic.images_paths or []
        match = next(
            (p for p in current_paths
            if p in candidates
            or p.replace("\\", "/") == rel_path
            or p.lstrip("/").replace("\\", "/") == rel_path),
            None
        )
        if not match:
            return Response({"detail": "Cette image n'appartient pas à la galerie de cette clinique."}, status=404)

        # supprime fichier
        delete_file_if_exists(match)

        # retire toutes les variantes équivalentes
        clinic.images_paths = [
            p for p in current_paths
            if not (
                p == match or
                p.replace("\\", "/") == rel_path or
                p.lstrip("/").replace("\\", "/") == rel_path
            )
        ]
        clinic.save()

        # renvoyer la clinique avec URLs normalisées
        return Response(ClinicReadSerializer(clinic).data, status=200)

 # ⬇️⬇️ Ajoute CE BLOC dans la classe ⬇️⬇️
    @extend_schema(
        tags=["Clinics"],
        summary="Statistiques de MA clinique (admin de clinique)",
        description=(
            "Retourne des statistiques simples pour la clinique de l'utilisateur connecté :\n"
            "- total_patients : nombre total de patients rattachés à la clinique\n"
            "- total_doctors : nombre de médecins de la clinique\n"
            "- total_receptionists : nombre de réceptionnistes de la clinique"
        ),
        responses={200: OpenApiResponse(response=ClinicStatsSerializer)},
    )
    @action(
        detail=False,
        methods=["get"],
        url_path="my-stats",
        permission_classes=[IsAuthenticated, ClinicMustBeActiveOrSuperAdmin],
    )
    def my_stats(self, request):
        """
        Endpoint destiné principalement aux admins de clinique.
        - Si SUPER_ADMIN : il peut aussi voir les stats de *sa* clinique rattachée,
          si resolve_user_clinic() renvoie quelque chose.
        """
        user = request.user

        # 1) Vérifier le rôle
        if not (is_superadmin(user) or is_clinic_admin(user)):
            return Response({"detail": "Interdit : réservé aux administrateurs de clinique."}, status=403)

        # 2) Récupérer la clinique associée
        clinic = resolve_user_clinic(user)
        if not clinic:
            return Response({"detail": "Aucune clinique associée à cet utilisateur."}, status=400)

        # 3) Compter les médecins, patients, réceptionnistes
        # ⚠️ Suppositions :
        #  - Doctor possède un champ `clinic = ReferenceField(Clinic)`
        #  - Patient possède un champ `clinic = ReferenceField(Clinic)` (sinon adapte la logique)
        #  - Receptionist possède un champ `clinic = ReferenceField(Clinic)`
        total_doctors = Doctor.objects(clinic=clinic).count()

        try:
            total_patients = Patient.objects(clinic=clinic).count()
        except Exception:
            # Si tu n'as pas 'clinic' sur Patient, tu peux par exemple le mettre à 0 ou ajuster :
            total_patients = 0

        try:
            total_receptionists = Receptionist.objects(clinic=clinic).count()
        except Exception:
            total_receptionists = 0

        # 4) Construire la réponse avec ClinicStatsSerializer
        payload = {
            "clinic": {
                "id": str(clinic.id),
                "slug": clinic.slug,
                "name": clinic.name,
            },
            "total_patients": total_patients,
            "total_doctors": total_doctors,
            "total_receptionists": total_receptionists,
        }
        ser = ClinicStatsSerializer(payload)
        return Response(ser.data, status=status.HTTP_200_OK)