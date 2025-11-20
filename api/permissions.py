from rest_framework.permissions import BasePermission, SAFE_METHODS
from api.utils.authz import is_patient, is_superadmin, is_clinic_admin, same_clinic, resolve_user_clinic, is_doctor, is_receptionist
from typing import Optional
from api.models import Clinic, Doctor, Receptionist
from api.models import ROLE_DOCTOR, ROLE_RECEPTIONISTE, ROLE_ADMIN_CLINIC, ROLE_SUPER_ADMIN

# Permission pour les superadmins uniquement
class IsSuperAdmin(BasePermission):
    def has_permission(self, request, view):
        return is_superadmin(request.user)

# Permission pour les clinic admins uniquement
class IsClinicAdmin(BasePermission):
    def has_permission(self, request, view):
        return is_clinic_admin(request.user)

# Permission pour les superadmins ou clinic admins
class IsSuperOrClinicAdmin(BasePermission):
    def has_permission(self, request, view):
        u = request.user
        return is_superadmin(u) or is_clinic_admin(u)
#Permission pour les patients uniquement
class IsPatient(BasePermission):
    def has_permission(self, request, view):
        u = request.user
        return bool(u and is_patient(u))
#Permission pour les docteurs uniquement
class IsDoctor(BasePermission):
    def has_permission(self, request, view):
        u = request.user
        return bool(u and is_doctor(u))
#Permission pour les réceptionnistes uniquement
class IsReceptionist(BasePermission):
    def has_permission(self, request, view):
        u = request.user
        return bool(u and is_receptionist(u))
#Permission pour les opertionals (doctor/receptionist)
class IsOperational(BasePermission):
    def has_permission(self, request, view):
        u = request.user
        return bool(u and (is_doctor(u) or is_receptionist(u)))
    
#Permission is authentificated
class IsAuthenticated(BasePermission):
    def has_permission(self, request, view):
        return request.user and request.user.is_authenticated

# Permission pour les clinic admins sur leur propre clinique
class IsClinicAdminOfObject(BasePermission):
    """
    L'utilisateur doit être CLINIC_ADMIN et appartenir à la même clinique que l'objet.
    Pour Clinic : obj est la clinique.
    Pour Doctor/Receptionist : obj.clinic est la clinique.
    """
    def has_object_permission(self, request, view, obj):
        if is_superadmin(request.user):
            return True
        if not is_clinic_admin(request.user):
            return False
        # obj peut être Clinic ou un modèle ayant .clinic
        clinic = obj if isinstance(obj, Clinic) else getattr(obj, "clinic", None)
        return same_clinic(request.user, clinic)

# Permission pour les clinic admins sur leur propre clinique pour gérer les docteurs
class CanManageDoctorInOwnClinic(BasePermission):
    """
    CREATE/UPDATE/DELETE doctor seulement si:
      - superadmin
      - OU clinic_admin de la clinique ciblée
    """
    def has_permission(self, request, view):
        if is_superadmin(request.user):
            return True
        if not is_clinic_admin(request.user):
            return False
        # on récupère clinic_id depuis payload pour les actions CREATE
        clinic_id = request.data.get("clinic_id") or request.query_params.get("clinic_id")
        if not clinic_id:
            # pour update/destroy, l’object-level check s’applique
            return True
        try:
            clinic = Clinic.objects(id=clinic_id).first()
        except Exception:
            return False
        return same_clinic(request.user, clinic)

    def has_object_permission(self, request, view, obj: Doctor):
        if is_superadmin(request.user):
            return True
        if not is_clinic_admin(request.user):
            return False
        return same_clinic(request.user, obj.clinic)

class CanManageReceptionistInOwnClinic(BasePermission):
    """
    Permission :
      - SUPER_ADMIN : peut tout faire
      - ADMIN_CLINIC : peut gérer les réceptionnistes de sa propre clinique
    """
    def has_permission(self, request, view):
        user = request.user
        if is_superadmin(user):
            return True
        if not is_clinic_admin(user):
            return False

        # Pour la création (POST), on vérifie le clinic_id envoyé
        clinic_id = request.data.get("clinic_id")
        if clinic_id:
            clinic = Clinic.objects(id=clinic_id).first()
            return same_clinic(user, clinic)
        return True  # pour update/delete → check object plus bas

    def has_object_permission(self, request, view, obj: Receptionist):
        user = request.user
        if is_superadmin(user):
            return True
        if not is_clinic_admin(user):
            return False
        return same_clinic(user, obj.clinic)


class ClinicMustBeActiveOrSuperAdmin(BasePermission):
    """
    Refuse les opérations d'écriture (POST/PUT/PATCH/DELETE) si la clinique est PAUSED/DISABLED,
    sauf pour SUPER_ADMIN.
    """
    def has_permission(self, request, view):
        if request.method in ("GET", "HEAD", "OPTIONS"):
            return True
        if is_superadmin(request.user):
            return True

        # récupérer la clinique ciblée
        clinic = None
        # 1) si create: via clinic_id dans payload
        clinic_id = request.data.get("clinic_id")
        if clinic_id:
            clinic = Clinic.objects(id=clinic_id).first()
        # 2) sinon on essayera au niveau objet dans has_object_permission
        if clinic is None:
            return True
        return clinic.is_operational  # doit être ACTIVE

    def has_object_permission(self, request, view, obj):
        if request.method in ("GET", "HEAD", "OPTIONS"):
            return True
        if is_superadmin(request.user):
            return True
        clinic = obj if isinstance(obj, Clinic) else getattr(obj, "clinic", None)
        if not clinic:
            # fallback: si pas de clinique, on laisse passer
            return True
        return clinic.is_operational
class IsClinicAdminOrReceptionistOfObject(BasePermission):
    """
    Autorise :
    - SUPER_ADMIN
    - Admin de la clinique liée à l'objet Clinic
    - Réceptionniste de cette même clinique
    """

    def has_permission(self, request, view):
        # Il faut au moins être authentifié
        return bool(request.user and request.user.is_authenticated)

    def has_object_permission(self, request, view, obj):
        user = request.user

        # Super admin : accès total
        if is_superadmin(user):
            return True

        # On récupère la clinique liée à l'objet
        # Ici obj est normalement une Clinic (ClinicViewSet detail=True)
        if isinstance(obj, Clinic):
            clinic = obj
        else:
            clinic = getattr(obj, "clinic", None)

        if not clinic:
            return False

        user_clinic = resolve_user_clinic(user)
        if not user_clinic:
            return False

        # Admin de cette clinique
        if is_clinic_admin(user) and str(user_clinic.id) == str(clinic.id):
            return True

        # Réceptionniste de cette clinique
        if is_receptionist(user) and str(user_clinic.id) == str(clinic.id):
            return True

        return False
# api/permissions.py
from rest_framework.permissions import BasePermission
from api.models import Doctor
from api.utils.authz import to_user_account, is_doctor, is_superadmin, is_clinic_admin


class DoctorCanManageOwnProfile(BasePermission):
    """
    - Le médecin peut modifier UNIQUEMENT son propre profil Doctor.
    - Un super admin ou admin de clinique peut aussi modifier n'importe
      quel Doctor de SA clinique (optionnel, mais pratique).
    """

    def has_permission(self, request, view):
        user = request.user

        # On autorise seulement les utilisateurs authentifiés
        if not user or not user.is_authenticated:
            return False

        # Pour les méthodes d'écriture, on laisse passer :
        # - les médecins
        # - les super admins
        # - les admins de clinique
        if request.method in ("PUT", "PATCH"):
            return is_doctor(user) or is_superadmin(user) or is_clinic_admin(user)

        # Pour les autres méthodes, ne pas bloquer (ou adapter selon tes besoins)
        return True

    def has_object_permission(self, request, view, obj):
        """
        `obj` est une instance de Doctor.
        """
        user = request.user
        if not user or not user.is_authenticated:
            return False

        # Super admin / admin de clinique -> OK (si tu veux limiter par clinique,
        # tu peux vérifier ici que obj.clinic == resolve_user_clinic(user)).
        if is_superadmin(user) or is_clinic_admin(user):
            return True

        # Cas médecin : il peut gérer UNIQUEMENT son propre profil.
        if is_doctor(user):
            ua = to_user_account(user)
            if not ua:
                return False
            return getattr(obj, "user", None) == ua

        return False
