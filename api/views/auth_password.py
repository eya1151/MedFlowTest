# api/views/auth_password.py
from __future__ import annotations

import datetime
from typing import Optional

from django.conf import settings
from django.contrib.auth.hashers import check_password, make_password

from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status, serializers
from rest_framework import permissions as drf_permissions
from api.utils.mailer import send_admin_forced_password_email

from drf_spectacular.utils import (
    extend_schema,
    OpenApiResponse,
    inline_serializer,
)

from api.auth import JWTAuthentication
from api.models import UserAccount, PasswordReset
from api.serializers.auth_password import (
    PasswordResetRequestSerializer,
    PasswordResetConfirmSerializer,
    ChangePasswordSerializer,
    AdminForcePasswordChangeSerializer,
)
from api.utils.password_reset import (
    gen_numeric_code,
    hash_code,
    expires_at_from_now,
    CODE_TTL_SECONDS,
    MAX_REQUESTS_PER_HOUR,
)



from api.utils.authz import is_superadmin, is_clinic_admin, same_clinic


# ----------------------------------------------------------------------
# Helpers
# ----------------------------------------------------------------------
def _utcnow() -> datetime.datetime:
    """UTC naïf (compatible MongoEngine par défaut)."""
    return datetime.datetime.utcnow()


def _client_ip(request) -> str:
    """Récupère la meilleure IP (best effort) pour le rate-limit/audit."""
    xff = request.META.get("HTTP_X_FORWARDED_FOR")
    if xff:
        return xff.split(",")[0].strip()
    return request.META.get("REMOTE_ADDR", "") or ""


# ----------------------------------------------------------------------
# 1) Forgot Password - Request
# ----------------------------------------------------------------------
class PasswordResetRequestView(APIView):
    """
    Démarre le flux 'mot de passe oublié' : génère un code, le stocke hashé,
    envoie l'email. Réponse générique (ne révèle pas si l'email existe).
    """
    permission_classes = [drf_permissions.AllowAny]

    @extend_schema(
        tags=["Auth / Password"],
        request=PasswordResetRequestSerializer,
        responses={
            200: inline_serializer(
                name="PasswordResetRequestOK",
                fields={"detail": serializers.CharField()}
            ),
            400: OpenApiResponse(description="Validation error"),
            429: OpenApiResponse(description="Too many requests"),
        },
        description="Démarre le flux 'mot de passe oublié' (envoie un code à l’email).",
    )
    def post(self, request):
        ser = PasswordResetRequestSerializer(data=request.data, context={"request": request})
        ser.is_valid(raise_exception=True)

        email: str = ser.validated_data["email"].strip().lower()
        clinic = ser.validated_data.get("clinic")  # peut être None selon ta policy

        # Option: sélectionner l'utilisateur par (email, clinic) si clinic est fourni.
        # Dans tous les cas, la réponse restera générique.
        if clinic:
            user = UserAccount.objects(email=email, clinic=clinic).first()
        else:
            user = UserAccount.objects(email=email).first()

        # Rate-limit simple par email (indifférent que l'user existe ou pas)
        one_hour_ago = _utcnow() - datetime.timedelta(hours=1)
        recent_count = PasswordReset.objects(email=email, created_at__gte=one_hour_ago).count()
        if recent_count >= MAX_REQUESTS_PER_HOUR:
            return Response(
                {"detail": "Trop de demandes récentes. Réessayez plus tard."},
                status=status.HTTP_429_TOO_MANY_REQUESTS,
            )

        # Créer un reset + envoyer le code
        code = gen_numeric_code()
        pr = PasswordReset(
            email=email,
            user=user,  # None si email inconnu → le flux reste générique
            code_hash=hash_code(code),
            created_at=_utcnow(),
            expires_at=expires_at_from_now(),  # utilise CODE_TTL_SECONDS
            used=False,
            attempts=0,
            ip=_client_ip(request),
        ).save()

        # Envoi email (ne révèle pas l’existence réelle du compte)
        from api.utils.mailer import send_password_reset_code
        login_url = getattr(settings, "FRONTEND_LOGIN_URL", "http://" +clinic.slug +".medflow.localhost:5173/login")
        # Tu peux personnaliser le contenu du mail dans utils.mailer
        send_password_reset_code(email=email, code=code, login_url=login_url)

        return Response(
            {"detail": "Si un compte existe pour cet email, un code de vérification a été envoyé."},
            status=status.HTTP_200_OK,
        )


# ----------------------------------------------------------------------
# 2) Forgot Password - Confirm
# ----------------------------------------------------------------------
class PasswordResetConfirmView(APIView):
    """
    Vérifie le code + applique le nouveau mot de passe. Marque le reset comme 'used'.
    Refuse après 5 tentatives invalides.
    """
    permission_classes = [drf_permissions.AllowAny]

    @extend_schema(
        tags=["Auth / Password"],
        request=PasswordResetConfirmSerializer,
        responses={
            200: inline_serializer(
                name="PasswordResetConfirmOK",
                fields={"detail": serializers.CharField()}
            ),
            400: OpenApiResponse(description="Invalid code / Validation error"),
            404: OpenApiResponse(description="Compte introuvable"),
        },
        description="Confirme le reset avec code de vérification + nouveau mot de passe.",
    )
    def post(self, request):
        ser = PasswordResetConfirmSerializer(data=request.data, context={"request": request})
        ser.is_valid(raise_exception=True)

        email: str = ser.validated_data["email"].strip().lower()
        code: str = ser.validated_data["code"].strip()
        new_password: str = ser.validated_data["new_password"]

        # Chercher le reset le plus récent, non utilisé et non expiré
        now = _utcnow()
        pr_qs = PasswordReset.objects(email=email, used=False, expires_at__gte=now).order_by("-created_at")
        if pr_qs.count() == 0:
            return Response({"detail": "Code invalide ou expiré."}, status=status.HTTP_400_BAD_REQUEST)

        pr = pr_qs.first()

        # Bloquer après 5 tentatives
        if (pr.attempts or 0) >= 5:
            return Response({"detail": "Trop de tentatives. Demandez un nouveau code."}, status=status.HTTP_400_BAD_REQUEST)

        # Comparer les hash
        if hash_code(code) != pr.code_hash:
            pr.attempts = (pr.attempts or 0) + 1
            pr.save()
            return Response({"detail": "Code invalide."}, status=status.HTTP_400_BAD_REQUEST)

        # Récupérer l'utilisateur cible
        user: Optional[UserAccount] = pr.user
        if not user:
            user = UserAccount.objects(email=email).first()
            if not user:
                return Response({"detail": "Compte introuvable."}, status=status.HTTP_404_NOT_FOUND)

        # Appliquer le nouveau mot de passe
        user.password_hash = make_password(new_password)
        # Option: marquer une empreinte temporelle pour invalider les refresh tokens coté auth
        # user.password_changed_at = _utcnow()
        user.save()

        # Marquer le reset comme utilisé
        pr.used = True
        pr.save()

        return Response({"detail": "Mot de passe mis à jour avec succès."}, status=status.HTTP_200_OK)


# ----------------------------------------------------------------------
# 3) Change Password (utilisateur authentifié)
# ----------------------------------------------------------------------
class ChangePasswordView(APIView):
    """
    Change le mot de passe pour un utilisateur authentifié :
    - exige current_password + new_password
    - vérifie via JWTAuthentication interne (même logique que /auth/me)
    """
    authentication_classes = [JWTAuthentication]
    permission_classes = [drf_permissions.IsAuthenticated]

    @extend_schema(
        tags=["Auth / Password"],
        request=ChangePasswordSerializer,
        responses={
            200: inline_serializer(
                name="ChangePasswordOK",
                fields={"detail": serializers.CharField()}
            ),
            400: OpenApiResponse(description="Validation error"),
            401: OpenApiResponse(description="Unauthenticated"),
        },
        description=(
            "Change le mot de passe d’un utilisateur authentifié (ancien + nouveau mot de passe). "
            "Utilise la même authentification JWT que /auth/me."
        ),
    )
    def post(self, request):
        ser = ChangePasswordSerializer(data=request.data, context={"request": request})
        ser.is_valid(raise_exception=True)

        current_password = ser.validated_data["current_password"]
        new_password = ser.validated_data["new_password"]

        # Avec ta auth interne, request.user est un wrapper → récupérer le doc
        # Si tu renvoies déjà le document direct, adapte en conséquence.
        user = getattr(request.user, "_doc", None) or request.user
        if not isinstance(user, UserAccount):
            # fallback si jamais
            return Response({"detail": "Utilisateur introuvable."}, status=status.HTTP_401_UNAUTHORIZED)

        if not check_password(current_password, user.password_hash):
            return Response({"detail": "Mot de passe actuel incorrect."}, status=status.HTTP_400_BAD_REQUEST)

        if check_password(new_password, user.password_hash):
            return Response(
                {"detail": "Le nouveau mot de passe doit être différent de l’actuel."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        user.password_hash = make_password(new_password)
        # Option: user.password_changed_at = _utcnow()
        user.save()

        return Response({"detail": "Mot de passe changé avec succès."}, status=status.HTTP_200_OK)



class AdminForcePasswordChangeView(APIView):
    """
    SUPER_ADMIN -> peut changer le mot de passe de n'importe quel user.
    ADMIN_CLINIC -> ne peut changer que le mot de passe des users de *sa* clinique.
    """
    authentication_classes = [JWTAuthentication]
    permission_classes = [drf_permissions.IsAuthenticated]

    @extend_schema(
        tags=["Auth / Password"],
        request=AdminForcePasswordChangeSerializer,
        responses={
            200: inline_serializer(
                name="AdminForcePasswordChangeOK",
                fields={"detail": serializers.CharField()}
            ),
            400: OpenApiResponse(description="Validation error"),
            401: OpenApiResponse(description="Unauthenticated"),
            403: OpenApiResponse(description="Forbidden"),
            404: OpenApiResponse(description="User not found"),
        },
        description=(
            "Force le changement du mot de passe d'un utilisateur.\n"
            "- SUPER_ADMIN : tous les utilisateurs.\n"
            "- ADMIN_CLINIC : uniquement les utilisateurs de sa clinique."
        ),
    )
    def post(self, request):
        # --- toujours définir actor au début ---
        actor = getattr(request.user, "_doc", None) or request.user
        actor_full_name = getattr(actor, "full_name", None) or getattr(actor, "email", "Administrateur")

        ser = AdminForcePasswordChangeSerializer(data=request.data, context={"request": request})
        ser.is_valid(raise_exception=True)

        user_id = ser.validated_data["user_id"]
        new_password = ser.validated_data["new_password"]

        target = UserAccount.objects(id=user_id).first()
        if not target:
            return Response({"detail": "Utilisateur introuvable."}, status=status.HTTP_404_NOT_FOUND)

        # --- règles d'autorisation ---
        if not is_superadmin(actor):
            if not is_clinic_admin(actor):
                return Response({"detail": "Accès refusé."}, status=status.HTTP_403_FORBIDDEN)
            # admin de clinique : ne peut agir que sur sa clinique
            if not same_clinic(actor, target.clinic):
                return Response(
                    {"detail": "Vous ne pouvez modifier que les utilisateurs de votre clinique."},
                    status=status.HTTP_403_FORBIDDEN
                )

        # --- update password ---
        target.password_hash = make_password(new_password)
        target.save()

        # --- email ---
        clinic_name = getattr(getattr(target, "clinic", None), "name", None) or "MedFlow"
        login_url = "http://" + target.clinic.slug + ".medflow.localhost:5173/login"


        try:
            send_admin_forced_password_email(
                to_email=target.email,
                full_name=target.full_name,
                new_password=new_password,
                changed_by=actor_full_name,
                login_url=login_url,
                clinic_name=clinic_name,
            )
        except Exception:
            # on ne casse pas l’API si l’email échoue
            pass

        return Response({"detail": "Mot de passe mis à jour et email envoyé."}, status=status.HTTP_200_OK)