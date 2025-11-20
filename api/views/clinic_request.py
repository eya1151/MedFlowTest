from rest_framework_mongoengine.viewsets import GenericViewSet
from rest_framework import mixins, status
from rest_framework.response import Response
from rest_framework.decorators import action
from rest_framework.permissions import AllowAny
from drf_spectacular.utils import extend_schema, extend_schema_view, OpenApiResponse
from mongoengine.errors import NotUniqueError

from api.models import ClinicRequest
from api.serializers.clinic_request import (
    ClinicRequestPublicCreateSerializer,
    ClinicRequestReadSerializer,
    ClinicRequestApproveSerializer,
    ClinicRequestRejectSerializer,
)
from api.permissions import IsSuperAdmin
from rest_framework.parsers import MultiPartParser, FormParser, JSONParser
@extend_schema_view(
    create=extend_schema(tags=["ClinicRequests"], request=ClinicRequestPublicCreateSerializer, responses={201: ClinicRequestReadSerializer}),
    list=extend_schema(tags=["ClinicRequests"], responses={200: ClinicRequestReadSerializer(many=True)}),
    retrieve=extend_schema(tags=["ClinicRequests"], responses={200: ClinicRequestReadSerializer}),
)
class ClinicRequestViewSet(mixins.CreateModelMixin,
                           mixins.ListModelMixin,
                           mixins.RetrieveModelMixin,
                           GenericViewSet):
  
    lookup_field = "id"
    lookup_value_regex = r"[0-9a-f]{24}"
    queryset = ClinicRequest.objects
    parser_classes = [MultiPartParser, FormParser, JSONParser]

    def get_permissions(self):
        if self.action == "create":
            return [AllowAny()]
        return [IsSuperAdmin()]

    def get_serializer_class(self):
        if self.action == "create":
            return ClinicRequestPublicCreateSerializer
        return ClinicRequestReadSerializer

    def list(self, request, *args, **kwargs):
        """
        List clinic requests with simple query param pagination.
        Supported params: ?page=1&perPage=5
        Returns a JSON object with `meta` and `items`.
        """
        qp = request.query_params
        try:
            page = int(qp.get("page", 1))
        except (TypeError, ValueError):
            page = 1
        try:
            per_page = int(qp.get("perPage", 20))
        except (TypeError, ValueError):
            per_page = 20

        if page < 1:
            page = 1
        if per_page < 1:
            per_page = 20
        # impose a reasonable cap
        per_page = min(per_page, 100)

        qs = self.queryset
        total = qs.count()
        start = (page - 1) * per_page
        end = start + per_page

        # mongoengine QuerySet supports slicing (skip/limit)
        items_qs = list(qs[start:end])

        serializer = ClinicRequestReadSerializer()
        items = [serializer.to_representation(obj) for obj in items_qs]

        total_pages = (total + per_page - 1) // per_page if per_page else 0

        return Response({
            "meta": {
                "page": page,
                "perPage": per_page,
                "total": total,
                "totalPages": total_pages,
            },
            "items": items,
        }, status=status.HTTP_200_OK)

    def create(self, request, *args, **kwargs):
        ser = self.get_serializer(data=request.data, context={"request": request})
        ser.is_valid(raise_exception=True)
        obj = ser.save()
        return Response(ClinicRequestReadSerializer().to_representation(obj), status=status.HTTP_201_CREATED)

    @extend_schema(
            tags=["ClinicRequests"],
            request=None,  # ⬅️ aucun payload côté Swagger
            responses={200: OpenApiResponse(description="Approved & deleted; clinic/admin created.")}
        )
    @action(detail=True, methods=["post"])
    def approve(self, request, id=None):
        cr = self.get_object()
        ser = ClinicRequestApproveSerializer(data=request.data or {}, context={"request": request, "clinic_request": cr})
        ser.is_valid(raise_exception=True)
        try:
            result = ser.save()
        except NotUniqueError as e:
            return Response({"detail": "Lien admin/clinique déjà existant."}, status=status.HTTP_400_BAD_REQUEST)
        # on renvoie le password généré (si nécessaire pour l’admin)
        data = {
            "clinic_id": str(result["clinic"].id),
            "clinic_slug": result["clinic"].slug,
            "admin_email": result["admin_user"].email,
            "generated_password": result["generated_password"],
            "email_sent": bool(result["email_sent"]),
            "deleted_request": True,
        }
        return Response(data, status=status.HTTP_200_OK)
    @extend_schema(
            tags=["ClinicRequests"],
            request=None,  # ⬅️ aucun payload côté Swagger
            responses={200: OpenApiResponse(description="Approved & deleted; clinic/admin created.")}
        )
    @action(detail=True, methods=["post"])
    def reject(self, request, id=None):
        cr = self.get_object()
        ser = ClinicRequestRejectSerializer(data=request.data or {}, context={"request": request, "clinic_request": cr})
        ser.is_valid(raise_exception=True)
        ser.save()
        return Response({"deleted_request": True}, status=status.HTTP_200_OK)
