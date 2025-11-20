# api/views/service.py
from drf_spectacular.utils import extend_schema, extend_schema_view, OpenApiParameter, OpenApiTypes
from rest_framework_mongoengine.viewsets import ModelViewSet
from rest_framework.parsers import MultiPartParser, FormParser, JSONParser
from rest_framework.response import Response
from rest_framework import status
from rest_framework.permissions import AllowAny

from api.models import Clinic
from api.models.service import Service
from api.serializers.service import ServiceReadSerializer, ServiceCreateUpdateSerializer
from api.permissions import IsSuperOrClinicAdmin, IsClinicAdminOfObject
from api.utils.authz import is_superadmin, resolve_user_clinic
from api.utils.storage import delete_file_if_exists
import re
OBJECT_ID_RE = re.compile(r"^[0-9a-f]{24}$", re.IGNORECASE)

def _get_clinic_or_400(request):
    clinic_id = (request.query_params.get("clinic_id") or "").strip()
    if not clinic_id or not OBJECT_ID_RE.fullmatch(clinic_id):
        return None, Response({"detail": "Paramètre clinic_id (ObjectId 24 hex) requis."},
                              status=status.HTTP_400_BAD_REQUEST)
    clinic = Clinic.objects(id=clinic_id).first()
    if not clinic:
        return None, Response({"detail": "Clinique introuvable."}, status=status.HTTP_404_NOT_FOUND)
    return clinic, None

@extend_schema_view(
    list=extend_schema(
        tags=["Services"],
        responses={200: ServiceReadSerializer(many=True)},
        parameters=[
            OpenApiParameter(name="clinic_id", type=OpenApiTypes.STR, required=False,
                             description="Filtrer les services d'une clinique"),
            OpenApiParameter(name="page", type=OpenApiTypes.INT, required=False),
            OpenApiParameter(name="perPage", type=OpenApiTypes.INT, required=False),
            OpenApiParameter(name="q", type=OpenApiTypes.STR, required=False, description="Recherche par name/code"),
        ]
    ),
    retrieve=extend_schema(tags=["Services"], responses={200: ServiceReadSerializer}),
    create=extend_schema(tags=["Services"], request=ServiceCreateUpdateSerializer, responses={201: ServiceReadSerializer}),
    update=extend_schema(tags=["Services"], request=ServiceCreateUpdateSerializer, responses={200: ServiceReadSerializer}),
    partial_update=extend_schema(tags=["Services"], request=ServiceCreateUpdateSerializer, responses={200: ServiceReadSerializer}),
    destroy=extend_schema(tags=["Services"]),
)
class ServiceViewSet(ModelViewSet):
    lookup_field = "id"
    lookup_value_regex = r"[0-9a-f]{24}"
    parser_classes = [MultiPartParser, FormParser, JSONParser]

    def get_permissions(self):
        # la liste est publique même sans authentification
        if self.action == "list":
            return [AllowAny()]
        # récupérer (detail) => superadmin ou admin de clinique
        if self.action == "retrieve":
            return [IsSuperOrClinicAdmin()]
        # créer/modifier/supprimer => admin de la clinique ou super admin
        return [IsClinicAdminOfObject(), IsSuperOrClinicAdmin()]

    def get_queryset(self):
        user = self.request.user
        qs = Service.objects
        clinic_id = (self.request.query_params.get("clinic_id") or "").strip()
        if clinic_id:
            try:
                clinic = Clinic.objects(id=clinic_id).first()
                if clinic:
                    qs = qs.filter(clinic=clinic)
                else:
                    return qs.none()
            except Exception:
                return qs.none()

        # limiter par clinique si l'utilisateur n'est pas superadmin
        if not is_superadmin(user):
            clinic = resolve_user_clinic(user)
            if clinic:
                qs = qs.filter(clinic=clinic)
            else:
                return qs.none()

        # petite recherche simple
        q = (self.request.query_params.get("q") or "").strip()
        if q:
            try:
                qs = qs.filter(name__icontains=q)
            except Exception:
                pass
        return qs

    # pagination simple identique aux autres vues
    @extend_schema(
        tags=["Services"],
        parameters=[OpenApiParameter(
            name="clinic_id", type=OpenApiTypes.STR, location=OpenApiParameter.QUERY,
            description="ObjectId de la clinique dont on liste les services", required=True
        ),
        OpenApiParameter(name="page", type=OpenApiTypes.INT, location=OpenApiParameter.QUERY),
        OpenApiParameter(name="perPage", type=OpenApiTypes.INT, location=OpenApiParameter.QUERY)],
        responses={200: ServiceReadSerializer(many=True)}
    )
    def list(self, request, *args, **kwargs):
        clinic , err = _get_clinic_or_400(request)
        if err:
            return err
        
        qs = self.get_queryset()
        try:
            page = int(request.query_params.get("page", 1) or 1)
        except Exception:
            page = 1
        try:
            per_page = int(request.query_params.get("perPage", 10) or 10)
        except Exception:
            per_page = 10
        if page < 1: page = 1
        if per_page < 1: per_page = 10
        if per_page > 200: per_page = 200

        total = qs.count()
        start = (page - 1) * per_page
        items = list(qs.skip(start).limit(per_page))
        data = ServiceReadSerializer(items, many=True).data
        return Response({
            "data": data,
            "meta": {
                "total": total,
                "page": page,
                "perPage": per_page,
                "totalPages": (total + per_page - 1) // per_page if per_page else 0,
            }
        }, status=status.HTTP_200_OK)

    def get_serializer_class(self):
        if self.action in ("create", "update", "partial_update"):
            return ServiceCreateUpdateSerializer
        return ServiceReadSerializer

    def create(self, request, *args, **kwargs):
        ser = self.get_serializer(data=request.data, context={"request": request})
        ser.is_valid(raise_exception=True)
        obj = ser.save()
        return Response(ServiceReadSerializer(obj).data, status=status.HTTP_201_CREATED)

    def update(self, request, *args, **kwargs):
        instance = self.get_object()
        ser = self.get_serializer(instance, data=request.data, partial=False, context={"request": request})
        ser.is_valid(raise_exception=True)
        obj = ser.save()
        return Response(ServiceReadSerializer(obj).data, status=status.HTTP_200_OK)
   

    @extend_schema(
        tags=['Services'],
        request=ServiceCreateUpdateSerializer,          # adapte le nom
        responses={200: ServiceReadSerializer}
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
        obj = ser.save()

        return Response(ServiceReadSerializer(obj, context={"request": request}).data, status=status.HTTP_200_OK)
 
    def destroy(self, request, *args, **kwargs):
        svc = self.get_object()
        # nettoyer le fichier
        try:
            if svc.photo_path:
                delete_file_if_exists(svc.photo_path)
        except Exception:
            pass
        svc.delete()
        return Response({"message": "Le service a été supprimé avec succès."}, status=status.HTTP_200_OK)
