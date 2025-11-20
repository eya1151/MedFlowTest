# api/views/doctor_schedule.py
from rest_framework_mongoengine.viewsets import ModelViewSet
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework import status
from drf_spectacular.utils import extend_schema, extend_schema_view, OpenApiParameter, OpenApiTypes

from api.models.doctor_schedule import DoctorSchedule
from api.models import Doctor ,UserAccount  
from api.serializers.doctor_schedule import (
    DoctorScheduleReadSerializer, DoctorScheduleCreateUpdateSerializer
)

from api.permissions import (
    IsAuthenticated,
    ClinicMustBeActiveOrSuperAdmin,
)
from api.utils.authz import (
    is_doctor,
    is_clinic_admin,
    is_superadmin,
    )
OBJECT_ID_REGEX = r"[0-9a-f]{24}"


def _resolve_current_doctor(user):
    """
    Résout le Doctor à partir de request.user (AuthUser + JWT).
    - On prend l'id/sub du token JWT => UserAccount
    - Puis on cherche Doctor(user=user_account)
    """
    ua_id = str(getattr(user, "id", "") or getattr(user, "sub", ""))
    if not ua_id:
        return None
    ua = UserAccount.objects(id=ua_id).first()
    if not ua:
        return None
    return Doctor.objects(user=ua).first()

@extend_schema_view(
    list=extend_schema(
        tags=["DoctorSchedules"],
        responses={200: DoctorScheduleReadSerializer(many=True)},
        parameters=[
            OpenApiParameter(
                name="doctor",
                type=OpenApiTypes.STR,
                required=False,
                description="Filtrer par ID du médecin"
            ),
            OpenApiParameter(
                name="weekday",
                type=OpenApiTypes.INT,
                required=False,
                description="Filtrer par jour (0=lundi, ... 6=dimanche selon ton mapping)"
            ),
        ],
    ),
    retrieve=extend_schema(tags=["DoctorSchedules"], responses={200: DoctorScheduleReadSerializer}),
    create=extend_schema(
        tags=["DoctorSchedules"],
        request=DoctorScheduleCreateUpdateSerializer,
        responses={201: DoctorScheduleReadSerializer}
    ),
    update=extend_schema(
        tags=["DoctorSchedules"],
        request=DoctorScheduleCreateUpdateSerializer,
        responses={200: DoctorScheduleReadSerializer}
    ),
    partial_update=extend_schema(
        tags=["DoctorSchedules"],
        request=DoctorScheduleCreateUpdateSerializer,
        responses={200: DoctorScheduleReadSerializer}
    ),
    destroy=extend_schema(tags=["DoctorSchedules"]),
)
class DoctorScheduleViewSet(ModelViewSet):
    lookup_field = "id"
    lookup_value_regex = r"[0-9a-f]{24}"

    # --------- queryset ---------
    def get_queryset(self):
        """
        Ici on laisse la lecture assez ouverte : on filtre juste sur les query params.
        La limitation par rôle se fait surtout sur create/update/destroy.
        """
        qs = DoctorSchedule.objects

        # filtres optionnels: ?doctor=&weekday=
        did = (self.request.query_params.get("doctor") or "").strip()
        if did:
            qs = qs.filter(doctor=did)

        wd = self.request.query_params.get("weekday")
        if wd is not None and str(wd).isdigit():
            qs = qs.filter(weekday=int(wd))

        return qs

    # --------- permissions dynamiques ---------
    def get_permissions(self):
        """
        - list / retrieve : accessibles à tout le monde (AllowAny)
        - create / update / partial_update / destroy :
            * docteur connecté : peut gérer uniquement ses propres horaires
            * super admin / admin de clinique : peuvent tout gérer
        """
        if self.action in ("list", "retrieve"):
            return [AllowAny()]

        # Pour les actions d'écriture, on exige un utilisateur connecté
        # et une clinique active (comme dans tes autres viewsets).
        return [IsAuthenticated(), ClinicMustBeActiveOrSuperAdmin()]

    def get_serializer_class(self):
        if self.action in ("create", "update", "partial_update"):
            return DoctorScheduleCreateUpdateSerializer
        return DoctorScheduleReadSerializer

    # --------- CREATE ---------
    def create(self, request, *args, **kwargs):
        user = request.user
        data = request.data.copy()
        
          # 🔒 Garde-fou rôle
        if not (is_doctor(user) or is_clinic_admin(user) or is_superadmin(user)):
            return Response({"detail": "Interdit : vous ne pouvez pas gérer les horaires des médecins."}, status=403)


        # Si c'est un DOCTOR, on force l'ID du médecin à lui-même
        if is_doctor(user):
            me_doc = _resolve_current_doctor(user)
            if not me_doc:
                return Response({"detail": "Compte docteur introuvable pour cet utilisateur."}, status=400)
            # On ignore toute tentative de passer un autre doctor dans le payload
            data["doctor"] = str(me_doc.id)

        # Si c'est un admin de clinique / super admin, on le laisse passer un doctor quelconque
        ser = self.get_serializer(data=data, context={"request": request})
        ser.is_valid(raise_exception=True)
        obj = ser.save()

        return Response(DoctorScheduleReadSerializer(obj).data, status=status.HTTP_201_CREATED)

    # --------- UPDATE / PARTIAL_UPDATE ---------
    def partial_update(self, request, *args, **kwargs):
        """
        - Le docteur ne peut modifier que ses propres horaires.
        - On empêche le docteur de changer le champ `doctor` (il reste lui-même).
        """
        instance: DoctorSchedule = self.get_object()
        user = request.user
        data = request.data.copy()
        
          # 🔒 Garde-fou rôle
        if not (is_doctor(user) or is_clinic_admin(user) or is_superadmin(user)):
            return Response({"detail": "Interdit : vous ne pouvez pas gérer les horaires des médecins."}, status=403)


        if is_doctor(user):
            me_doc = _resolve_current_doctor(user)
            if not me_doc or str(instance.doctor.id) != str(me_doc.id):
                return Response({"detail": "Interdit : vous ne pouvez modifier que vos propres horaires."}, status=403)
            # On interdit de changer le doctor via le payload
            data.pop("doctor", None)

        # Admin de clinique / super admin : libres (gérés par permissions globales)
        ser = self.get_serializer(instance, data=data, partial=True, context={"request": request})
        ser.is_valid(raise_exception=True)
        obj = ser.save()
        return Response(DoctorScheduleReadSerializer(obj).data, status=status.HTTP_200_OK)

    def update(self, request, *args, **kwargs):
        """
        Même logique que partial_update, mais pour PUT.
        """
        instance: DoctorSchedule = self.get_object()
        user = request.user
        data = request.data.copy()
          # 🔒 Garde-fou rôle
        if not (is_doctor(user) or is_clinic_admin(user) or is_superadmin(user)):
            return Response({"detail": "Interdit : vous ne pouvez pas gérer les horaires des médecins."}, status=403)


        if is_doctor(user):
            me_doc = _resolve_current_doctor(user)
            if not me_doc or str(instance.doctor.id) != str(me_doc.id):
                return Response({"detail": "Interdit : vous ne pouvez modifier que vos propres horaires."}, status=403)
            data["doctor"] = str(me_doc.id)

        ser = self.get_serializer(instance, data=data, context={"request": request})
        ser.is_valid(raise_exception=True)
        obj = ser.save()
        return Response(DoctorScheduleReadSerializer(obj).data, status=status.HTTP_200_OK)

    # --------- DESTROY ---------
    def destroy(self, request, *args, **kwargs):
        """
        - Le docteur peut supprimer UNIQUEMENT ses propres horaires.
        - Admin clinique / super admin : peuvent tout supprimer.
        """
        instance: DoctorSchedule = self.get_object()
        user = request.user
        
          # 🔒 Garde-fou rôle
        if not (is_doctor(user) or is_clinic_admin(user) or is_superadmin(user)):
            return Response({"detail": "Interdit : vous ne pouvez pas gérer les horaires des médecins."}, status=403)

        if is_doctor(user):
            me_doc = _resolve_current_doctor(user)
            if not me_doc or str(instance.doctor.id) != str(me_doc.id):
                return Response({"detail": "Interdit : vous ne pouvez supprimer que vos propres horaires."}, status=403)

        # Admin clinique / super admin → gérés par les permissions globales.
        instance.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)
