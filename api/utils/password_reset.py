# api/utils/password_reset.py
import secrets, hashlib, datetime
from django.conf import settings

CODE_LENGTH = getattr(settings, "PASSWORD_RESET_CODE_LENGTH", 6)
CODE_TTL_SECONDS = getattr(settings, "PASSWORD_RESET_TTL_SECONDS", 15 * 60)  # 15 minutes
MAX_REQUESTS_PER_HOUR = getattr(settings, "PASSWORD_RESET_MAX_PER_HOUR", 5)

def gen_numeric_code(n=CODE_LENGTH):
    # code à n chiffres, leading zeros autorisés
    return str(secrets.randbelow(10**n)).zfill(n)

def hash_code(code: str) -> str:
    return hashlib.sha256(code.encode("utf-8")).hexdigest()

def expires_at_from_now():
    return datetime.datetime.utcnow() + datetime.timedelta(seconds=CODE_TTL_SECONDS)
