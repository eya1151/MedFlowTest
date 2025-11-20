from .userAccount import UserAccountViewSet
from .clinic import ClinicViewSet
from .doctor import DoctorViewSet
from .receptionist import ReceptionistViewSet
from .adminClinic import AdminClinicViewSet
from .patient import PatientViewSet
from .clinic_request import ClinicRequestViewSet
from .service import ServiceViewSet
from .clinic_schedule import ClinicScheduleViewSet
from .consultation import ConsultationViewSet
from .admin_stats import SuperAdminStatsViewSet
from .doctor_schedule import DoctorScheduleViewSet
from .consultation_request import ConsultationRequestViewSet

__all__ = [
    "UserAccountViewSet",
    "ClinicViewSet",
    "DoctorViewSet",
    "ReceptionistViewSet",
    "AdminClinicViewSet",
    "PatientViewSet",
    "ClinicRequestViewSet",
    "ServiceViewSet",
    "ClinicScheduleViewSet",
    "ConsultationViewSet",
    "SuperAdminStatsViewSet",
    "DoctorScheduleViewSet",
    "ConsultationRequestViewSet",
]