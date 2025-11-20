from rest_framework_mongoengine.viewsets import ModelViewSet
from rest_framework import status
from rest_framework.response import Response
from drf_spectacular.utils import extend_schema, extend_schema_view, OpenApiExample
from api.models import Receptionist
from api.serializers import (
    UserAccountReadSerializer,
    ReceptionistReadSerializer,
    ReceptionistCreateUpdateSerializer,
    ReceptionistCreateUpdateResponseSerializer,
)
from api.permissions import CanManageReceptionistInOwnClinic, IsSuperAdmin, ClinicMustBeActiveOrSuperAdmin
from api.utils.authz import is_superadmin, resolve_user_clinic
from rest_framework.parsers import MultiPartParser, FormParser, JSONParser

OBJECT_ID_REGEX = r"[0-9a-f]{24}"

@extend_schema_view(
    list=extend_schema(tags=['Receptionists'], responses={200: ReceptionistReadSerializer(many=True)}),
    retrieve=extend_schema(tags=['Receptionists'], responses={200: ReceptionistReadSerializer}),
    create=extend_schema(
        tags=['Receptionists'],
        request=ReceptionistCreateUpdateSerializer,
        responses={201: ReceptionistCreateUpdateResponseSerializer},
    ),
    update=extend_schema(
        tags=['Receptionists'],
        request=ReceptionistCreateUpdateSerializer,
        responses={200: ReceptionistCreateUpdateResponseSerializer}
    ),
    partial_update=extend_schema(
        tags=['Receptionists'],
        request=ReceptionistCreateUpdateSerializer,
        responses={200: ReceptionistCreateUpdateResponseSerializer}
    ),
    destroy=extend_schema(tags=['Receptionists']),
)
class ReceptionistViewSet(ModelViewSet):
    lookup_field = "id"
    lookup_value_regex = OBJECT_ID_REGEX
    
    parser_classes = [MultiPartParser, FormParser, JSONParser]
    serializer_class = ReceptionistReadSerializer  # Par défaut, sera surchargé dans get_serializer_class
    
    def get_serializer_class(self):
        if self.action in ["create", "update", "partial_update"]:
            return ReceptionistCreateUpdateSerializer
        return ReceptionistReadSerializer

    def get_queryset(self):
        user = self.request.user
        qs = Receptionist.objects
        if is_superadmin(user):
            return qs
        clinic = resolve_user_clinic(user)
        if clinic:
            return qs.filter(clinic=clinic)
        return qs.none()

    def get_permissions(self):
        """
        - CREATE/UPDATE/DELETE => SUPER_ADMIN ou ADMIN_CLINIC (sa clinique)
        - LIST/RETRIEVE => ADMIN_CLINIC ou SUPER_ADMIN
        """
        if self.action in ["create", "update", "partial_update", "destroy", "list", "retrieve"]:
            return [CanManageReceptionistInOwnClinic(), ClinicMustBeActiveOrSuperAdmin()]
        return [IsSuperAdmin()] 
    def create(self, request, *args, **kwargs):
        ser = self.get_serializer(data=request.data, context={"request": request})
        ser.is_valid(raise_exception=True)
        result = ser.save()
        return Response({
            "user": UserAccountReadSerializer(result["user"]).data,
            "receptionist": ReceptionistReadSerializer(result["receptionist"]).data
        }, status=status.HTTP_201_CREATED)

    def update(self, request, *args, **kwargs):
        instance = self.get_object()
        ser = self.get_serializer(instance, data=request.data, context={"request": request})
        ser.is_valid(raise_exception=True)
        result = ser.save()
        return Response({
            "user": UserAccountReadSerializer(result["user"]).data,
            "receptionist": ReceptionistReadSerializer(result["receptionist"]).data
        }, status=status.HTTP_200_OK)
    
    @extend_schema(
        tags=['Receptionists'],
        request=ReceptionistCreateUpdateSerializer,
        responses={200: ReceptionistCreateUpdateResponseSerializer}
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
        result = ser.save()  # {"user": user, "receptionist": instance}

        return Response({
            "user": UserAccountReadSerializer(result["user"], context={"request": request}).data,
            "receptionist": ReceptionistReadSerializer(result["receptionist"], context={"request": request}).data
        }, status=status.HTTP_200_OK)
