# api/jwt_utils.py
from datetime import datetime, timedelta, timezone
from typing import Optional, Dict
import jwt
from django.conf import settings

ALG = "HS256"
SECRET = settings.SECRET_KEY

def _now_utc() -> datetime:
    return datetime.now(timezone.utc)

def _encode(payload: Dict, ttl: timedelta) -> str:
    iat = _now_utc()
    exp = iat + ttl
    body = {
        "iat": int(iat.timestamp()),
        "exp": int(exp.timestamp()),
        **payload,
    }
    return jwt.encode(body, SECRET, algorithm=ALG)

def decode_token(token: str, verify_exp: bool = True) -> Dict:
    return jwt.decode(
        token,
        SECRET,
        algorithms=[ALG],
        options={"verify_exp": verify_exp},
    )

def create_access_token(
    user,
    ttl: Optional[timedelta] = None,
    extra_claims: Optional[Dict] = None,
) -> str:
    """Génère un access token. extra_claims (ex: clinic_id/clinic_slug) seront mergés."""
    payload = {
        "sub": str(user.id),
        "email": getattr(user, "email", None),
        "role": getattr(user, "role", None),
        "type": "access",
    }
    if extra_claims:
        payload.update(extra_claims)
    return _encode(payload, ttl or settings.JWT_ACCESS_TTL)

def create_refresh_token(
    user,
    ttl: Optional[timedelta] = None,
    extra_claims: Optional[Dict] = None,
) -> str:
    """Génère un refresh token. On peut aussi y propager des claims de contexte."""
    payload = {
        "sub": str(user.id),
        "type": "refresh",
    }
    if extra_claims:
        payload.update(extra_claims)
    return _encode(payload, ttl or settings.JWT_REFRESH_TTL)
