# api/auth.py
from typing import Tuple, Optional, Any
from rest_framework.authentication import BaseAuthentication, get_authorization_header
from rest_framework import exceptions
from django.utils.translation import gettext_lazy as _

from .jwt_utils import decode_token
from .models import UserAccount
from api.utils.authz import resolve_user_clinic, is_superadmin  # ✅ nouveau
# (optionnel) si tu préfères comparer le statut textuel plutôt que la prop .is_operational :
# from api.models import Clinic


class AuthUser:
    """Wrapper simple autour de UserAccount pour satisfaire DRF (is_authenticated)."""
    def __init__(self, doc: UserAccount):
        self._doc = doc

    def __getattr__(self, item):
        return getattr(self._doc, item)

    @property
    def is_authenticated(self) -> bool:
        return True

    @property
    def id(self):
        # pour compat avec éventuels usages de request.user.id
        return str(self._doc.id)


class JWTAuthentication(BaseAuthentication):
    keyword = b"Bearer"

    def authenticate(self, request) -> Optional[Tuple[Any, str]]:
        auth = get_authorization_header(request).split()

        if not auth or auth[0].lower() != self.keyword.lower():
            return None  # Pas d'auth fournie

        if len(auth) == 1:
            raise exceptions.AuthenticationFailed(_("Invalid token header. No credentials provided."))
        elif len(auth) > 2:
            raise exceptions.AuthenticationFailed(_("Invalid token header. Token string should not contain spaces."))

        token = auth[1].decode("utf-8")

        try:
            payload = decode_token(token, verify_exp=True)
        except Exception:
            raise exceptions.AuthenticationFailed(_("Invalid or expired token."))

        if payload.get("type") != "access":
            raise exceptions.AuthenticationFailed(_("Wrong token type for authentication."))

        user_id = payload.get("sub")
        if not user_id:
            raise exceptions.AuthenticationFailed(_("Invalid token: missing subject."))

        user = UserAccount.objects(id=user_id).first()
        if not user or not user.is_active:
            raise exceptions.AuthenticationFailed(_("User inactive or not found."))

        # ✅ Bloquer les comptes rattachés à une clinique non ACTIVE (sauf SUPER_ADMIN)
        clinic = resolve_user_clinic(user)  # peut être None pour SUPER_ADMIN ou comptes sans clinique
        if not is_superadmin(user):
            # Utilise la propriété .is_operational que tu as ajoutée sur Clinic (ACTIVE -> True)
            if clinic and hasattr(clinic, "is_operational") and not clinic.is_operational:
                # Tu peux préciser le message si tu veux distinguer PAUSED / DISABLED
                raise exceptions.AuthenticationFailed(_("Clinic is paused or disabled. Contact support."))
            # Variante si tu préfères le champ texte:
            # if clinic and clinic.status != Clinic.STATUS_ACTIVE:
            #     raise exceptions.AuthenticationFailed(_("Clinic is paused or disabled. Contact support."))

        # 🔎 Expose la clinique résolue pour les vues/permissions (pratique)
        setattr(request, "auth_clinic", clinic)

        return AuthUser(user), token
