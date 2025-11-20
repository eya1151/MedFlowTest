# api/views_auth.py
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status, permissions, serializers
from django.contrib.auth.hashers import check_password, make_password
from django.conf import settings
from drf_spectacular.utils import extend_schema
import secrets
import re

from api.models import (
    UserAccount, Clinic, AdminClinic, Doctor, Patient, Receptionist,
    ROLE_SUPER_ADMIN, ROLE_ADMIN_CLINIC, ROLE_DOCTOR, ROLE_PATIENT, ROLE_RECEPTIONISTE
)
from .serializers import (
    LoginSerializer, TokenPairSerializer, RefreshSerializer, UserAccountReadSerializer
)
from .jwt_utils import create_access_token, create_refresh_token, decode_token
from .auth import JWTAuthentication, AuthUser
from api.serializers.clinic import ClinicMiniSerializer
from api.serializers.doctor import DoctorReadSerializer
from api.serializers.patient import PatientReadSerializer
from api.serializers.receptionist import ReceptionistReadSerializer
from api.serializers.adminClinic import AdminClinicReadSerializer

ACCESS_TTL_SECONDS = int(settings.JWT_ACCESS_TTL.total_seconds())
OBJECT_ID_RE = re.compile(r"[0-9a-f]{24}", re.IGNORECASE)


# --------------------------
# 1) Super Admin Login
# --------------------------
class LoginSuperAdminView(APIView):
    permission_classes = [permissions.AllowAny]

    @extend_schema(
        tags=["Auth"],
        request=LoginSerializer,
        responses={200: TokenPairSerializer},
        description="Login pour SUPER_ADMIN uniquement (email + password)."
    )
    def post(self, request):
        ser = LoginSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        email = ser.validated_data["email"].strip().lower()
        password = ser.validated_data["password"]

        user = UserAccount.objects(email=email).first()
        if not user or user.role != ROLE_SUPER_ADMIN or user.clinic is not None: 
            return Response({"detail": "Mot de passe ou email incorrect."}, status=status.HTTP_401_UNAUTHORIZED)

        if not check_password(password, user.password_hash):
            return Response({"detail": "Mot de passe ou email incorrect."}, status=status.HTTP_401_UNAUTHORIZED)

        if not user.is_active:
            return Response({"detail": "Compte inactif."}, status=status.HTTP_403_FORBIDDEN)

        # (Pas de contexte clinique pour le super admin)
        access = create_access_token(user)                     # -> claims par défaut
        refresh = create_refresh_token(user)

        return Response({
            "access": access,
            "refresh": refresh,
            "token_type": "Bearer",
            "expires_in": ACCESS_TTL_SECONDS,
            "user": UserAccountReadSerializer(user).data,
        }, status=status.HTTP_200_OK)


# -------------------------------------
# 2) Login Utilisateurs (avec clinic_id)
# -------------------------------------
class LoginWithClinicSerializer(LoginSerializer):
    clinic_id = serializers.CharField()

    def validate_clinic_id(self, v):
        v = (v or "").strip()
        if not OBJECT_ID_RE.fullmatch(v):
            raise serializers.ValidationError("clinic_id invalide (ObjectId 24 hex attendu).")
        clinic = Clinic.objects(id=v).first()
        if not clinic:
            raise serializers.ValidationError("Clinique introuvable.")
        # Optionnel : refuser la connexion si la clinique n'est pas ACTIVE
        if getattr(clinic, "status", getattr(Clinic, "STATUS_ACTIVE", "ACTIVE")) != getattr(Clinic, "STATUS_ACTIVE", "ACTIVE"):
            raise serializers.ValidationError("Cette clinique est en pause ou inactive.")
        return v


def _user_belongs_to_clinic(user: UserAccount, clinic: Clinic) -> bool:
    """Vérifie qu'un user (non super-admin) possède un profil rattaché à la clinique selon son rôle."""
    role = user.role
    if role == ROLE_ADMIN_CLINIC:
        return AdminClinic.objects(user=user, clinic=clinic).first() is not None
    if role == ROLE_DOCTOR:
        return Doctor.objects(user=user, clinic=clinic).first() is not None
    if role == ROLE_RECEPTIONISTE:
        return Receptionist.objects(user=user, clinic=clinic).first() is not None
    if role == ROLE_PATIENT:
        return Patient.objects(user=user, clinic=clinic).first() is not None
    return False


class LoginUserView(APIView):
    """
    Login pour les users liés à une clinique (AdminClinic, Doctor, Receptionist, Patient).
    Requiert: email, password, clinic_id
    Refuse: SUPER_ADMIN (utiliser /auth/super-login/).
    """
    permission_classes = [permissions.AllowAny]

    @extend_schema(
        tags=["Auth"],
        request=LoginWithClinicSerializer,
        responses={200: TokenPairSerializer},
        description="Login pour les utilisateurs liés à une clinique (email + password + clinic_id)."
    )
    def post(self, request):
        ser = LoginWithClinicSerializer(data=request.data)
        ser.is_valid(raise_exception=True)

        email = ser.validated_data["email"].strip().lower()
        password = ser.validated_data["password"]
        clinic_id = ser.validated_data["clinic_id"]

        clinic = Clinic.objects(id=clinic_id).first()
        if not clinic:
            return Response({"detail": "Clinique introuvable."}, status=status.HTTP_404_NOT_FOUND)

        user = UserAccount.objects(email=email, clinic=clinic).first() 
        if not user:
            return Response({"detail": "Mot de passe ou email incorrect."}, status=status.HTTP_401_UNAUTHORIZED)

        # Interdit aux super admins d'utiliser cet endpoint
        if user.role == ROLE_SUPER_ADMIN:
            return Response({"detail": "Utiliser le login SUPER_ADMIN."}, status=status.HTTP_403_FORBIDDEN)

        if not check_password(password, user.password_hash):
            return Response({"detail": "Mot de passe ou email incorrect."}, status=status.HTTP_401_UNAUTHORIZED)

        if not user.is_active:
            return Response({"detail": "Compte inactif."}, status=status.HTTP_403_FORBIDDEN)

        clinic = Clinic.objects(id=clinic_id).first()
        if not clinic:
            return Response({"detail": "Clinique introuvable."}, status=status.HTTP_404_NOT_FOUND)

        # Vérifier l'appartenance selon le rôle
        if not _user_belongs_to_clinic(user, clinic):
            return Response({"detail": "Aucun profil rattaché à cette clinique."}, status=status.HTTP_403_FORBIDDEN)

        # Ajouter le contexte clinique dans le token (claims)
        extra_claims = {
            "clinic_id": str(clinic.id),
            "clinic_slug": getattr(clinic, "slug", None),
        }
        access = create_access_token(user, extra_claims=extra_claims)
        refresh = create_refresh_token(user, extra_claims=extra_claims)

        user_data = UserAccountReadSerializer(user).data
        # Petit bonus côté front : renvoyer aussi un mini objet clinic
        clinic_data = {
            "id": str(clinic.id),
            "slug": getattr(clinic, "slug", None),
            "name": clinic.name,
        }

        return Response({
            "access": access,
            "refresh": refresh,
            "token_type": "Bearer",
            "expires_in": ACCESS_TTL_SECONDS,
            "user": UserAccountReadSerializer(user).data,
            "clinic": {"id": str(clinic.id), "slug": clinic.slug, "name": clinic.name},
        }, status=status.HTTP_200_OK)


# --------------------------
# Refresh & Me (inchangés)
# --------------------------
class RefreshView(APIView):
    permission_classes = [permissions.AllowAny]

    @extend_schema(
        tags=["Auth"],
        request=RefreshSerializer,
        responses={200: TokenPairSerializer}
    )
    def post(self, request):
        ser = RefreshSerializer(data=request.data)
        ser.is_valid(raise_exception=True)

        try:
            payload = decode_token(ser.validated_data["refresh"], verify_exp=True)
        except Exception:
            return Response({"detail": "Invalid or expired refresh token."}, status=status.HTTP_401_UNAUTHORIZED)

        if payload.get("type") != "refresh":
            return Response({"detail": "Wrong token type."}, status=status.HTTP_401_UNAUTHORIZED)

        user_id = payload.get("sub")
        user = UserAccount.objects(id=user_id).first()
        if not user or not user.is_active:
            return Response({"detail": "User inactive or not found."}, status=status.HTTP_401_UNAUTHORIZED)

        # On propage les claims cliniques si présents
        extra_claims = {}
        for k in ("clinic_id", "clinic_slug"):
            if k in payload:
                extra_claims[k] = payload[k]

        access = create_access_token(user, extra_claims=extra_claims)
        refresh = create_refresh_token(user, extra_claims=extra_claims)
        return Response({
            "access": access,
            "refresh": refresh,
            "token_type": "Bearer",
            "expires_in": ACCESS_TTL_SECONDS
        }, status=status.HTTP_200_OK)
class MeSerializer(serializers.Serializer):
    """
    Réponse de /api/auth/me/ :
    - toujours : user, role
    - optionnel : clinic + profil détaillé selon le rôle
    """
  
    clinic = ClinicMiniSerializer(allow_null=True)

    doctor = DoctorReadSerializer(required=False, allow_null=True)
    patient = PatientReadSerializer(required=False, allow_null=True)
    receptionist = ReceptionistReadSerializer(required=False, allow_null=True)
    admin_clinic = AdminClinicReadSerializer(required=False, allow_null=True)


class MeView(APIView):
    authentication_classes = [JWTAuthentication]
    permission_classes = [permissions.IsAuthenticated]

    @extend_schema(tags=["Auth"], responses={200: MeSerializer})
    def get(self, request):
        # user_doc est le vrai UserAccount (via AuthUser._doc)
        user_doc = request.user._doc

        role = user_doc.role
        clinic = user_doc.clinic

        
        base_data = UserAccountReadSerializer(
            user_doc,
            context={"request": request}
        ).data
        clinic_data = ClinicMiniSerializer(clinic).data if clinic else None

        doctor_data = None
        patient_data = None
        receptionist_data = None
        admin_clinic_data = None

        # On récupère le profil détaillé selon le rôle
        if role == ROLE_DOCTOR:
            doc = Doctor.objects(user=user_doc).first()
            if doc:
                doctor_data = DoctorReadSerializer(doc, context={"request": request}).data

        elif role == ROLE_PATIENT:
            pat = Patient.objects(user=user_doc).first()
            if pat:
                patient_data = PatientReadSerializer(pat, context={"request": request}).data

        elif role == ROLE_RECEPTIONISTE:
            r = Receptionist.objects(user=user_doc).first()
            if r:
                receptionist_data = ReceptionistReadSerializer(r, context={"request": request}).data

        elif role == ROLE_ADMIN_CLINIC:
            ac = AdminClinic.objects(user=user_doc).first()
            if ac:
                admin_clinic_data = AdminClinicReadSerializer(ac, context={"request": request}).data

        payload = {
            **base_data,
            "clinic": clinic_data,
            "doctor": doctor_data,
            "patient": patient_data,
            "receptionist": receptionist_data,
            "admin_clinic": admin_clinic_data,
        }

        return Response(payload, status=status.HTTP_200_OK)

# --------------------------
# Utilitaire Super Admin
# --------------------------
class CreateSuperAdminSerializer(serializers.Serializer):
    email = serializers.EmailField()
    full_name = serializers.CharField(max_length=160)
    password = serializers.CharField(required=False, allow_blank=True, min_length=6)


class CreateSuperAdminView(APIView):
    """Temporary public endpoint to create a SUPER_ADMIN user. Remove after use."""
    permission_classes = [permissions.AllowAny]

    @extend_schema(tags=["Utils"], request=CreateSuperAdminSerializer, responses={201: UserAccountReadSerializer})
    def post(self, request):
        ser = CreateSuperAdminSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        email = ser.validated_data["email"].strip().lower()
        full_name = ser.validated_data["full_name"].strip()
        password = ser.validated_data.get("password")
        if not password:
            password = secrets.token_urlsafe(10)

        user = UserAccount(
            email=email,
            password_hash=make_password(password),
            full_name=full_name,
            phone="",
            role=ROLE_SUPER_ADMIN,
            is_active=True,
        ).save()

        data = UserAccountReadSerializer(user).data
        data["generated_password"] = password
        return Response(data, status=status.HTTP_201_CREATED)
