# api/views.py
from drf_spectacular.utils import extend_schema, extend_schema_view, OpenApiExample
from rest_framework_mongoengine.viewsets import ModelViewSet, ReadOnlyModelViewSet
from rest_framework import status
from rest_framework.response import Response

from api.serializers import (
    # READ
     UserAccountReadSerializer,
    AdminClinicReadSerializer, 
    # CREATE/UPDATE (payloads d'entrée)
    AdminClinicCreateUpdateSerializer, 
    # WRAPPERS de réponses pour Swagger (forme {"user": ..., "<profil>": ...})
    AdminClinicCreateUpdateResponseSerializer,
)
from api.models import AdminClinic
from api.permissions import IsSuperAdmin, ClinicMustBeActiveOrSuperAdmin
from rest_framework.permissions import IsAuthenticated 
from rest_framework.parsers import MultiPartParser, FormParser, JSONParser

# Ancre le motif pour que DRF/Swagger reconnaisse correctement l'ObjectId
OBJECT_ID_REGEX = r"[0-9a-f]{24}"

@extend_schema_view(
    list=extend_schema(tags=['Admins'], responses={200: AdminClinicReadSerializer(many=True)}),
    retrieve=extend_schema(tags=['Admins'], responses={200: AdminClinicReadSerializer}),
    create=extend_schema(
        tags=['Admins'],
        request=AdminClinicCreateUpdateSerializer,
        responses={201: AdminClinicCreateUpdateResponseSerializer},
        examples=[OpenApiExample(
            "Create admin (clinic_id only)",
            value={
                "clinic_id": "652f3e6b7c1a2b4d1e0f9a12",
                "email": "admin@clinique.tn",
                "password": "Passw0rd!",
                "full_name": "Admin Clinique",
                "phone": "+21671000000"
            },
            request_only=True
        )]
    ),
    update=extend_schema(
        tags=['Admins'],
        request=AdminClinicCreateUpdateSerializer,
        responses={200: AdminClinicCreateUpdateResponseSerializer}
    ),
    partial_update=extend_schema(
        tags=['Admins'],
        request=AdminClinicCreateUpdateSerializer,
        responses={200: AdminClinicCreateUpdateResponseSerializer}
    ),
    destroy=extend_schema(tags=['Admins']),
)
class AdminClinicViewSet(ModelViewSet):
    lookup_field = "id"
    lookup_value_regex = OBJECT_ID_REGEX
    parser_classes = [MultiPartParser, FormParser, JSONParser]

    def get_queryset(self):
        # Précharge user & clinic (références) pour éviter N+1
        return AdminClinic.objects

    def get_serializer_class(self):
        # Formulaires (create/update) avec clinic_id uniquement
        if self.action in ("create", "update", "partial_update"):
            return AdminClinicCreateUpdateSerializer
        # Lecture nested (populate)
        return AdminClinicReadSerializer

    def get_permissions(self):
        # Appliquer des permissions spécifiques par action
        if self.action in ["create", "destroy"]:
            return [IsSuperAdmin(), IsAuthenticated(), ClinicMustBeActiveOrSuperAdmin()]
        return [IsAuthenticated()]

    def create(self, request, *args, **kwargs):
        ser = self.get_serializer(data=request.data)
        ser.is_valid(raise_exception=True)
        result = ser.save()
        return Response({
            "user": UserAccountReadSerializer(result["user"]).data,
            "admin": AdminClinicReadSerializer(result["admin"]).data
        }, status=status.HTTP_201_CREATED)

    def update(self, request, *args, **kwargs):
        instance = self.get_object()
        ser = self.get_serializer(data=request.data)
        ser.is_valid(raise_exception=True)
        result = ser.update(instance, ser.validated_data)
        return Response({
            "user": UserAccountReadSerializer(result["user"]).data,
            "admin": AdminClinicReadSerializer(result["admin"]).data
        }, status=status.HTTP_200_OK)
    
    @extend_schema(
        tags=['Admins'],
        request=AdminClinicCreateUpdateSerializer,
        responses={200: AdminClinicCreateUpdateResponseSerializer}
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
        result = ser.save()  # doit renvoyer {"user": user, "admin": admin}

        return Response({
            "user": UserAccountReadSerializer(result["user"], context={"request": request}).data,
            "admin": AdminClinicReadSerializer(result["admin"], context={"request": request}).data,
        }, status=status.HTTP_200_OK)


