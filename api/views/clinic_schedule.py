# api/views/clinic_schedule.py
from rest_framework_mongoengine.viewsets import ModelViewSet
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework import status
from drf_spectacular.utils import extend_schema, extend_schema_view, OpenApiParameter, OpenApiTypes

from api.models.clinic_schedule import ClinicSchedule
from api.serializers.clinic_schedule import (
    ClinicScheduleReadSerializer, ClinicScheduleCreateUpdateSerializer
)
from api.permissions import IsSuperOrClinicAdmin  # adapte selon ton besoin

@extend_schema_view(
    list=extend_schema(tags=["ClinicSchedules"], responses={200: ClinicScheduleReadSerializer(many=True)}),
    retrieve=extend_schema(tags=["ClinicSchedules"], responses={200: ClinicScheduleReadSerializer}),
    create=extend_schema(tags=["ClinicSchedules"], request=ClinicScheduleCreateUpdateSerializer, responses={201: ClinicScheduleReadSerializer}),
    update=extend_schema(tags=["ClinicSchedules"], request=ClinicScheduleCreateUpdateSerializer, responses={200: ClinicScheduleReadSerializer}),
    partial_update=extend_schema(tags=["ClinicSchedules"], request=ClinicScheduleCreateUpdateSerializer, responses={200: ClinicScheduleReadSerializer}),
    destroy=extend_schema(tags=["ClinicSchedules"]),
)
class ClinicScheduleViewSet(ModelViewSet):
    lookup_field = "id"
    lookup_value_regex = r"[0-9a-f]{24}"

    def get_queryset(self):
        qs = ClinicSchedule.objects
        # filtres optionnels: ?clinic=&weekday=
        cid = (self.request.query_params.get("clinic") or "").strip()
        if cid:
            qs = qs.filter(clinic=cid)
        wd = self.request.query_params.get("weekday")
        if wd is not None and str(wd).isdigit():
            qs = qs.filter(weekday=int(wd))
        return qs

    def get_permissions(self):
        # lecture publique (si tu veux que les horaires soient visibles par tous)
        if self.action in ("list", "retrieve"):
            return [AllowAny()]
        # écriture: restreinte
        return [IsSuperOrClinicAdmin()]

    def get_serializer_class(self):
        if self.action in ("create", "update", "partial_update"):
            return ClinicScheduleCreateUpdateSerializer
        return ClinicScheduleReadSerializer
