# api/views.py
from drf_spectacular.utils import ( 
  extend_schema, extend_schema_view, OpenApiExample
, OpenApiParameter, OpenApiTypes, OpenApiResponse
  )
from rest_framework_mongoengine.viewsets import ModelViewSet, ReadOnlyModelViewSet
from rest_framework import status
from rest_framework.response import Response

from api.serializers import (
    # READ
  UserAccountReadSerializer,
    DoctorReadSerializer, 
    # CREATE/UPDATE (payloads d'entrée)
   DoctorCreateUpdateSerializer, 
    # WRAPPERS de réponses pour Swagger (forme {"user": ..., "<profil>": ...})
    DoctorCreateUpdateResponseSerializer,
    DoctorScheduleReadSerializer
)
from rest_framework.permissions import AllowAny
from rest_framework.decorators import action

from api.models import Doctor, DoctorSchedule
from rest_framework.parsers import MultiPartParser, FormParser,JSONParser

from api.permissions import CanManageDoctorInOwnClinic, IsSuperOrClinicAdmin,ClinicMustBeActiveOrSuperAdmin,DoctorCanManageOwnProfile
from api.serializers.doctor_schedule import DoctorScheduleReadSerializer
from api.utils.authz import is_superadmin, resolve_user_clinic

# Ancre le motif pour que DRF/Swagger reconnaisse correctement l'ObjectId
OBJECT_ID_REGEX = r"[0-9a-f]{24}"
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
    list=extend_schema(
            tags=['Doctors'],
            parameters=[
                OpenApiParameter(
                    name="full_name",
                    type=OpenApiTypes.STR,
                    required=False,
                    description="Filtre (contient) sur le nom complet du médecin"
                ),
                OpenApiParameter(
                    name="specialite",
                    type=OpenApiTypes.STR,
                    required=False,
                    description="Filtre (contient) sur la spécialité du médecin"
                ),
            ],
            responses={200: DoctorReadSerializer(many=True)},
        ),    
    retrieve=extend_schema(tags=['Doctors'], responses={200: DoctorReadSerializer}),
    create=extend_schema(
        tags=['Doctors'],
        request=DoctorCreateUpdateSerializer,
        responses={201: DoctorCreateUpdateResponseSerializer},
        examples=[OpenApiExample(
            "Create doctor (clinic_id only)",
            value={
                "clinic_id": "652f3e6b7c1a2b4d1e0f9a12",
                "email": "dr.ali@clinique.tn",
                "password": "Passw0rd!",
                "full_name": "Dr Ali",
                "phone": "+21671000001",
                "specialite": "Cardiologie",
                "bio": "10 ans d'expérience",
                "numero_salle": "C12",
                "photo": "https://cdn.site/ali.png",
                "duree_consultation": 20,
                "tarif_consultation": 5000
            },
            request_only=True
        )]
    ),
    update=extend_schema(
        tags=['Doctors'],
        request=DoctorCreateUpdateSerializer,
        responses={200: DoctorCreateUpdateResponseSerializer}
    ),
    partial_update=extend_schema(
        tags=['Doctors'],
        request=DoctorCreateUpdateSerializer,
        responses={200: DoctorCreateUpdateResponseSerializer}
    ),
    destroy=extend_schema(tags=['Doctors']),
)
class DoctorViewSet(ModelViewSet):
    lookup_field = "id"
    lookup_value_regex = OBJECT_ID_REGEX
    parser_classes = [MultiPartParser, FormParser, JSONParser]
    

    def get_queryset(self):
        user = self.request.user
        qs = Doctor.objects
        if is_superadmin(user):
            qs = qs
        else:
            clinic = resolve_user_clinic(user)
            if clinic:
                qs = qs.filter(clinic=clinic)
            else:
                return qs.none()
    # --- Filtres optionnels sur nom & spécialité ---
        params = self.request.query_params

        full_name = params.get("full_name")
        if full_name:
            # filtre sur UserAccount.full_name (référence : Doctor.user)
            qs = qs.filter(user__full_name__icontains=full_name.strip())

        specialite = params.get("specialite")
        if specialite:
            qs = qs.filter(specialite__icontains=specialite.strip())

        return qs
    
    def get_permissions(self):
        # Création et suppression : réservé à l’admin de clinique / super admin
        if self.action in ["create", "destroy"]:
            permission_classes = [
                CanManageDoctorInOwnClinic(),
                ClinicMustBeActiveOrSuperAdmin(),
            ]

        # Mise à jour (PUT / PATCH) : soit le médecin lui-même, soit admin/superadmin
        elif self.action in ["update", "partial_update"]:
            permission_classes = [
                DoctorCanManageOwnProfile(),
                ClinicMustBeActiveOrSuperAdmin(),  # si tu veux forcer clinique active
            ]

        # Le reste (list, retrieve, schedules, etc.) : public (ou à adapter)
        else:
            permission_classes = [AllowAny()]

        return permission_classes

    
    
    def get_serializer_class(self):
        if self.action in ("create", "update", "partial_update"):
            return DoctorCreateUpdateSerializer
        return DoctorReadSerializer

    def create(self, request, *args, **kwargs):
        ser = self.get_serializer(data=request.data)
        ser.is_valid(raise_exception=True)
        result = ser.save()
        return Response({
            "user": UserAccountReadSerializer(result["user"]).data,
            "doctor": DoctorReadSerializer(result["doctor"]).data
        }, status=status.HTTP_201_CREATED)

    def update(self, request, *args, **kwargs):
        instance = self.get_object()
        ser = self.get_serializer(data=request.data)
        ser.is_valid(raise_exception=True)
        result = ser.update(instance, ser.validated_data)
        return Response({
            "user": UserAccountReadSerializer(result["user"]).data,
            "doctor": DoctorReadSerializer(result["doctor"]).data
        }, status=status.HTTP_200_OK)
   
    @extend_schema(
        tags=['Doctors'],
        request=DoctorCreateUpdateSerializer,
        responses={200: DoctorCreateUpdateResponseSerializer}
    )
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
        ser = self.get_serializer(
            instance,
            data=data,
            partial=True,
            context={"request": request}
        )
        ser.is_valid(raise_exception=True)
        result = ser.save()  # {"user": user, "doctor": instance}

        return Response({
            "user": UserAccountReadSerializer(result["user"], context={"request": request}).data,
            "doctor": DoctorReadSerializer(result["doctor"], context={"request": request}).data
        }, status=status.HTTP_200_OK)

    @extend_schema(
        tags=["Doctors"],
        description=(
            "Liste paginée des schedules d'un médecin.\n"
            "Filtres disponibles: weekday (0-6), open (bool), emergency (bool)."
        ),
        parameters=[
            OpenApiParameter(name="page", type=OpenApiTypes.INT, required=False),
            OpenApiParameter(name="perPage", type=OpenApiTypes.INT, required=False),
            OpenApiParameter(name="weekday", type=OpenApiTypes.INT, required=False, description="0=lundi … 6=dimanche (ou ton mapping)"),
        ],
        responses={200: DoctorScheduleReadSerializer(many=True)},
    )
    
    @action(detail=True, methods=["get"], url_path="schedules", permission_classes=[AllowAny])
    def schedules(self, request, id=None):
        doctor = self.get_object()
        qs = DoctorSchedule.objects(doctor=doctor)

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

        data = DoctorScheduleReadSerializer(items, many=True).data
        return Response({
            "data": data,
            "meta": {
                "total": total,
                "page": page,
                "perPage": per_page,
                "totalPages": (total + per_page - 1) // per_page if per_page else 0
            }
        }, status=status.HTTP_200_OK)
      