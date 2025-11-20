# api/views.py
from drf_spectacular.utils import extend_schema, extend_schema_view, OpenApiExample
from rest_framework_mongoengine.viewsets import ModelViewSet, ReadOnlyModelViewSet
from rest_framework import status
from rest_framework.response import Response

from api.serializers import (
    # READ
     UserAccountReadSerializer,

)
from api.models import  UserAccount

# Ancre le motif pour que DRF/Swagger reconnaisse correctement l'ObjectId
OBJECT_ID_REGEX = r"[0-9a-f]{24}"

@extend_schema_view(
    list=extend_schema(tags=['Users'], responses={200: UserAccountReadSerializer(many=True)}),
    retrieve=extend_schema(tags=['Users'], responses={200: UserAccountReadSerializer}),
)
class UserAccountViewSet(ReadOnlyModelViewSet):
    serializer_class = UserAccountReadSerializer
    lookup_field = "id"
    lookup_value_regex = OBJECT_ID_REGEX

    def get_queryset(self):
        return UserAccount.objects
