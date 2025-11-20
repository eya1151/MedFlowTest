# api/views/admin_stats.py
from datetime import datetime, timedelta
from django.utils import timezone
from rest_framework import viewsets, status
from rest_framework.decorators import action
from rest_framework.response import Response

from drf_spectacular.utils import extend_schema, extend_schema_view, OpenApiResponse

from api.permissions import IsAuthenticated, IsSuperAdmin
from api.models import Clinic, ClinicRequest, UserAccount
from api.serializers.admin_stats import SuperAdminStatsSerializer

def _to_utc_naive(dt):
    """Normalise en UTC naive (utile si tes DateTime en DB sont stockés en naive UTC)."""
    if dt.tzinfo:
        return dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt

@extend_schema_view(
    summary=extend_schema(tags=["SuperAdmin Stats"])
)
class SuperAdminStatsViewSet(viewsets.ViewSet):
    """
    Stats globales réservées au SUPER_ADMIN.
    """
    permission_classes = [IsAuthenticated, IsSuperAdmin]

    @extend_schema(
        tags=["SuperAdmin Stats"],
        responses={200: OpenApiResponse(response=SuperAdminStatsSerializer)}
    )
    @action(detail=False, methods=["get"], url_path="summary")
    def summary(self, request):
        # Fenêtres temporelles (UTC)
        now_aw = timezone.now()
        today = now_aw.date()
        # début de la semaine (lundi)
        week_start_aw = timezone.make_aware(datetime.combine(today - timedelta(days=today.weekday()), datetime.min.time()))
        # début du mois
        month_start_aw = timezone.make_aware(datetime.combine(today.replace(day=1), datetime.min.time()))

        # Si tes champs sont stockés en naive UTC, passe les bornes en naive:
        now = _to_utc_naive(now_aw)
        week_start = _to_utc_naive(week_start_aw)
        month_start = _to_utc_naive(month_start_aw)

        # --- Clinics ---
        clinics_total = Clinic.objects.count()
        clinics_active = Clinic.objects(status=Clinic.STATUS_ACTIVE).count()
        clinics_active_percent = float(round((clinics_active / clinics_total) * 100, 2)) if clinics_total else 0.0

        # "clinics créées ce mois" = approuvées ce mois (date_approbation)
        clinics_created_this_month = Clinic.objects(date_approbation__gte=month_start, date_approbation__lt=now).count()

        # demandes de clinique (en attente = présentes dans ClinicRequest)
        clinic_requests_pending = ClinicRequest.objects.count()

        # délai moyen de réponse (jours) entre demande et approbation
        approved = Clinic.objects(date_demande_creation__ne=None, date_approbation__ne=None).only("date_demande_creation", "date_approbation")
        total_secs = 0.0
        n = 0
        for c in approved:
            try:
                start = c.date_demande_creation
                end = c.date_approbation
                if start and end:
                    # si aware, normaliser; si naive, laisser comme tel
                    if hasattr(start, "tzinfo") and start.tzinfo:
                        start = _to_utc_naive(start)
                    if hasattr(end, "tzinfo") and end.tzinfo:
                        end = _to_utc_naive(end)
                    delta = (end - start).total_seconds()
                    if delta >= 0:
                        total_secs += delta
                        n += 1
            except Exception:
                pass
        avg_response_days = round(total_secs / n / 86400.0, 2) if n else None

        # --- Users ---
        users_total = UserAccount.objects.count()
        users_created_this_week = UserAccount.objects(created_at__gte=week_start, created_at__lt=now).count()

        payload = {
            "clinics_total": clinics_total,
            "clinics_active": clinics_active,
            "clinics_active_percent": clinics_active_percent,
            "clinics_created_this_month": clinics_created_this_month,
            "clinic_requests_pending": clinic_requests_pending,
            "avg_response_days": avg_response_days,
            "users_total": users_total,
            "users_created_this_week": users_created_this_week,
            "window": {
                "today": now_aw.isoformat(),
                "week_start": week_start_aw.isoformat(),
                "month_start": month_start_aw.isoformat()
            }
        }

        return Response(SuperAdminStatsSerializer(payload).data, status=status.HTTP_200_OK)
