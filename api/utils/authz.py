from typing import Optional, Union
from api.models import UserAccount, Doctor, Receptionist, Clinic, AdminClinic
from api.models import ROLE_SUPER_ADMIN, ROLE_ADMIN_CLINIC, ROLE_DOCTOR, ROLE_RECEPTIONISTE

# --------- Helpers de normalisation ---------

def _get_user_id_from_auth_user(u) -> Optional[str]:
    """
    Essaie d'extraire l'identifiant UserAccount depuis l'objet request.user (AuthUser).
    On tente dans l'ordre: id / _id / sub / user_id / pk.
    """
    for attr in ("id", "_id", "sub", "user_id", "pk"):
        v = getattr(u, attr, None)
        if v:
            return str(v)
    return None

def to_user_account(user: Union[UserAccount, object, None]) -> Optional[UserAccount]:
    """
    Normalise n'importe quel 'user' (AuthUser JWT ou UserAccount) en document UserAccount.
    - Si c'est déjà un UserAccount -> return tel quel
    - Sinon: cherche par id (sub du JWT), puis par email
    """
    if user is None:
        return None
    if isinstance(user, UserAccount):
        return user

    # 1) via id/sub
    uid = _get_user_id_from_auth_user(user)
    if uid:
        ua = UserAccount.objects(id=uid).first()
        if ua:
            return ua

    # 2) fallback via email
    email = getattr(user, "email", None)
    if email:
        ua = UserAccount.objects(email=str(email).lower().strip()).first()
        if ua:
            return ua

    return None

# --------- Rôles ---------

def is_superadmin(user) -> bool:
    ua = to_user_account(user)
    return bool(ua and getattr(ua, "role", None) == ROLE_SUPER_ADMIN)

def is_clinic_admin(user) -> bool:
    ua = to_user_account(user)
    return bool(ua and getattr(ua, "role", None) == ROLE_ADMIN_CLINIC)
def is_doctor(user) -> bool:
    ua = to_user_account(user)
    return bool(ua and getattr(ua, "role", None) == ROLE_DOCTOR)
def is_receptionist(user) -> bool:
    ua = to_user_account(user)
    return bool(ua and getattr(ua, "role", None) == ROLE_RECEPTIONISTE)
def is_operational(user) -> bool:
    ua = to_user_account(user)
    return bool(ua and getattr(ua, "role", None) in {ROLE_DOCTOR, ROLE_RECEPTIONISTE})
def is_patient(user) -> bool:
    ua = to_user_account(user)
    return bool(ua and getattr(ua, "role", None) == "PATIENT")
# --------- Clinic de l'utilisateur ---------

def resolve_user_clinic(user) -> Optional[Clinic]:
    """
    Retourne la Clinic associée à l'utilisateur (UserAccount):
    - Admin de clinique: profil AdminClinic(user=ua)
    - Docteur: profil Doctor(user=ua)
    - Réceptionniste: profil Receptionist(user=ua)
    - Si UserAccount a un champ direct `clinic`, on le prend en priorité.
    """
    ua = to_user_account(user)
    if not ua:
        return None

    # champ direct
    clinic = getattr(ua, "clinic", None)
    if clinic:
        return clinic

    role = getattr(ua, "role", None)

    if role == ROLE_ADMIN_CLINIC:
        admin = AdminClinic.objects(user=ua).first()
        return getattr(admin, "clinic", None) if admin else None

    if role == ROLE_DOCTOR:
        doc = Doctor.objects(user=ua).first()
        return getattr(doc, "clinic", None) if doc else None

    if role == ROLE_RECEPTIONISTE:
        rec = Receptionist.objects(user=ua).first()
        return getattr(rec, "clinic", None) if rec else None
    return None

def same_clinic(user, clinic: Clinic) -> bool:
    uc = resolve_user_clinic(user)
    return bool(uc and clinic and str(uc.id) == str(clinic.id))
