# api/urls.py
from django.urls import path, include
from rest_framework.routers import DefaultRouter
from .views import (
    ClinicViewSet, UserAccountViewSet, ServiceViewSet,
    DoctorViewSet, ReceptionistViewSet, AdminClinicViewSet, PatientViewSet, ClinicRequestViewSet,
    ClinicScheduleViewSet, ConsultationViewSet, SuperAdminStatsViewSet,  DoctorScheduleViewSet,
    ConsultationRequestViewSet,
)
from .views_auth import RefreshView, MeView, LoginUserView, LoginSuperAdminView
from .views_auth import CreateSuperAdminView
from api.views.auth_password import ChangePasswordView, PasswordResetRequestView, PasswordResetConfirmView, AdminForcePasswordChangeView

router = DefaultRouter()
router.register(r"clinics", ClinicViewSet, basename="clinic")
router.register(r"users", UserAccountViewSet, basename="user")
router.register(r"doctors", DoctorViewSet, basename="doctor")
router.register(r"receptionists", ReceptionistViewSet, basename="receptionist")
router.register(r"admin-clinics", AdminClinicViewSet, basename="admin-clinic")
router.register(r"patients", PatientViewSet, basename="patient")
router.register(r"clinic-requests", ClinicRequestViewSet, basename="clinic-request")
router.register(r"services", ServiceViewSet, basename="service")
router.register(r"clinic-schedules", ClinicScheduleViewSet, basename="clinic-schedule")
router.register(r"doctor-schedules", DoctorScheduleViewSet, basename="doctor-schedule")
router.register(r"consultations", ConsultationViewSet, basename="consultation")
router.register(r"superadmin-stats", SuperAdminStatsViewSet, basename="super-admin-stats")
router.register(r"consultation-requests", ConsultationRequestViewSet, basename="consultation-request")



urlpatterns = [
    path("", include(router.urls)),
    path("auth/super-login/", LoginSuperAdminView.as_view(), name="auth-super-login"),
    path("auth/login/", LoginUserView.as_view(), name="auth-login"),
    path("auth/refresh/", RefreshView.as_view(), name="auth-refresh"),
    path("auth/password/request/", PasswordResetRequestView.as_view(), name="password-reset-request"),
    path("auth/password/confirm/", PasswordResetConfirmView.as_view(), name="password-reset-confirm"),
    path("auth/password/change/", ChangePasswordView.as_view(), name="password-change"),
    path("auth/password/admin-force-change/", AdminForcePasswordChangeView.as_view(), name="admin-force-password-change"),
    path("auth/me/", MeView.as_view(), name="auth-me"),
    path("utils/create-superadmin/", CreateSuperAdminView.as_view(), name="create-superadmin"),
]
