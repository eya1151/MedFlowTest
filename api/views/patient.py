# api/views.py
from drf_spectacular.utils import (
    extend_schema,
    extend_schema_view,
    OpenApiExample,
    OpenApiParameter,
    OpenApiTypes,
)
from rest_framework_mongoengine.viewsets import ModelViewSet, ReadOnlyModelViewSet
from rest_framework import status
from rest_framework.response import Response

from api.permissions import IsAuthenticated
from api.serializers import (
    # READ
    UserAccountReadSerializer, PatientReadSerializer,
    # CREATE/UPDATE (payloads d'entrée)
 PatientCreateUpdateSerializer,
    # WRAPPERS de réponses pour Swagger (forme {"user": ..., "<profil>": ...})
     PatientCreateUpdateResponseSerializer,
)
from api.models import Patient, UserAccount
from rest_framework.permissions import AllowAny

from api.serializers.patient import PatientPublicSignupSerializer
from rest_framework.decorators import action
from rest_framework.parsers import MultiPartParser, FormParser, JSONParser
from api.utils.authz import (
    is_superadmin,
    is_clinic_admin,
    is_receptionist,
    is_doctor,
    is_patient,
    resolve_user_clinic,
)
# Ancre le motif pour que DRF/Swagger reconnaisse correctement l'ObjectId
OBJECT_ID_REGEX = r"[0-9a-f]{24}"

@extend_schema_view(
    list=extend_schema(
        tags=['Patients'],
        responses={200: PatientReadSerializer(many=True)},
        parameters=[
            OpenApiParameter(
                name="full_name",
                type=OpenApiTypes.STR,
                required=False,
                description="Filtre (contient) sur le nom complet du patient"
            ),
            OpenApiParameter(
                name="email",
                type=OpenApiTypes.STR,
                required=False,
                description="Filtre (contient) sur l'email du patient"
            ),
            OpenApiParameter(
                name="phone",
                type=OpenApiTypes.STR,
                required=False,
                description="Filtre (contient) sur le téléphone du patient"
            ),
            OpenApiParameter(
                name="genre",
                type=OpenApiTypes.STR,
                required=False,
                description="Filtre exact sur le genre (ex: HOMME, FEMME)"
            ),
            OpenApiParameter(
                name="blood_type",
                type=OpenApiTypes.STR,
                required=False,
                description="Filtre exact sur le groupe sanguin (ex: O+, A-, ...)"
            ),
        ],
    ),
    retrieve=extend_schema(tags=['Patients'], responses={200: PatientReadSerializer}),
    create=extend_schema(
        tags=['Patients'],
        request=PatientCreateUpdateSerializer,
        responses={201: PatientCreateUpdateResponseSerializer},
        examples=[OpenApiExample(
            "Create patient",
            value={
                "email": "patient@clinique.tn",
                "password": "Passw0rd!",
                "full_name": "M. Sami",
                "phone": "+21671000003",
                "date_naissance": "1985-05-15",
                "adresse": "Tunis, Tunisie",
                "genre": "FEMME",
                "blood_type": "O+",
                "allergies": ["Aucune"],
                "chronic_diseases": ["Hypertension"],
                "height_cm": 180,
                "weight_kg": 75,
                "clinic_id": "652f3e6b7c1a2b4d1e0f9a12"
            },
            request_only=True
        )]
    ),
    update=extend_schema(
        tags=['Patients'],
        request=PatientCreateUpdateSerializer,
        responses={200: PatientCreateUpdateResponseSerializer}
    ),
    partial_update=extend_schema(
        tags=['Patients'],
        request=PatientCreateUpdateSerializer,
        responses={200: PatientCreateUpdateResponseSerializer}
    ),
    destroy=extend_schema(tags=['Patients']),
)
class PatientViewSet(ModelViewSet):
    lookup_field = "id"
    lookup_value_regex = OBJECT_ID_REGEX
    parser_classes = [MultiPartParser, FormParser, JSONParser]

    def get_queryset(self):
        """
        - Super admin : voit tous les patients
        - Admin de clinique / Réceptionniste / Docteur : voient seulement les patients de leur clinique
        - Patient : ne voit que lui-même
        + Filtres : full_name, email, phone (via UserAccount), genre, blood_type
        """
        user = self.request.user
        qs = Patient.objects

        # --- Scoping par rôle ---
        if is_superadmin(user):
            # Super admin : accès complet
            qs = qs
        elif is_clinic_admin(user) or is_receptionist(user) or is_doctor(user):
            clinic = resolve_user_clinic(user)
            if not clinic:
                return Patient.objects.none()
            qs = qs.filter(clinic=clinic)
        elif is_patient(user):
            me = Patient.objects(user=user).first()
            if not me:
                return Patient.objects.none()
            qs = Patient.objects(id=me.id)
        else:
            # Autres rôles / non connecté : rien
            return Patient.objects.none()

        # --- Filtres via query params ---
        params = self.request.query_params

        # 🔹 Filtres qui passent par UserAccount
        full_name = (params.get("full_name") or "").strip()
        email     = (params.get("email") or "").strip()
        phone     = (params.get("phone") or "").strip()

        if full_name or email or phone:
            ua_filters = {}
            if full_name:
                ua_filters["full_name__icontains"] = full_name
            if email:
                ua_filters["email__icontains"] = email
            if phone:
                ua_filters["phone__icontains"] = phone

            ua_ids = list(
                UserAccount.objects(**ua_filters).only("id").scalar("id")
            )
            if not ua_ids:
                return Patient.objects.none()

            qs = qs.filter(user__in=ua_ids)

        # 🔹 Filtres sur les champs du Patient lui-même
        genre = (params.get("genre") or "").strip()
        if genre:
            qs = qs.filter(genre=genre)

        blood_type = (params.get("blood_type") or "").strip()
        if blood_type:
            qs = qs.filter(blood_type=blood_type)

        return qs

    def get_permissions(self):
        if self.action in ["list", "retrieve", "public_signup"]:
            return [AllowAny()]
        return [IsAuthenticated()]


    def get_serializer_class(self):
        if self.action in ("create", "update", "partial_update"):
            return PatientCreateUpdateSerializer
        return PatientReadSerializer

    def create(self, request, *args, **kwargs):
        ser = self.get_serializer(data=request.data)
        ser.is_valid(raise_exception=True)
        result = ser.save()
        return Response({
            "user": UserAccountReadSerializer(result["user"]).data,
            "patient": PatientReadSerializer(result["patient"]).data
        }, status=status.HTTP_201_CREATED)

    def update(self, request, *args, **kwargs):
        instance = self.get_object()
        ser = self.get_serializer(data=request.data)
        ser.is_valid(raise_exception=True)
        result = ser.update(instance, ser.validated_data)
        return Response({
            "user": UserAccountReadSerializer(result["user"]).data,
            "patient": PatientReadSerializer(result["patient"]).data
        }, status=status.HTTP_200_OK)
   
    @extend_schema(
        tags=['Patients'],
        request=PatientCreateUpdateSerializer,
        responses={200: PatientCreateUpdateResponseSerializer}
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
        result = ser.save()  # {"user": user, "patient": instance}

        return Response({
            "user": UserAccountReadSerializer(result["user"], context={"request": request}).data,
            "patient": PatientReadSerializer(result["patient"], context={"request": request}).data
        }, status=status.HTTP_200_OK)

    @extend_schema(
        tags=["Patients"],
        request={"multipart/form-data": PatientPublicSignupSerializer},
        responses={201: PatientReadSerializer},
        description="Inscription publique d’un patient (aucune authentification requise)."
    )
    @action(detail=False, methods=["post"], permission_classes=[AllowAny], url_path="public-signup",parser_classes=[MultiPartParser, FormParser, JSONParser])
    def public_signup(self, request, *args, **kwargs):
        ser = PatientPublicSignupSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        result = ser.save()
        data = {
            "user": UserAccountReadSerializer(result["user"]).data,
            "patient": PatientReadSerializer(result["patient"]).data,
        }
        # Option: générer un token de connexion directe après signup
        # from api.jwt_utils import encode_token
        # data["access"] = encode_token({"sub": str(result["user"].id), "type":"access", "role": result["user"].role}, ttl_minutes=60)
        return Response(data, status=status.HTTP_201_CREATED)

