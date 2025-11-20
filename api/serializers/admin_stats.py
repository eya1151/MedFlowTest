# api/serializers/admin_stats.py
from rest_framework import serializers

class SuperAdminStatsSerializer(serializers.Serializer):
    clinics_total = serializers.IntegerField()
    clinics_active = serializers.IntegerField()
    clinics_active_percent = serializers.FloatField()

    clinics_created_this_month = serializers.IntegerField()
    clinic_requests_pending = serializers.IntegerField()

    avg_response_days = serializers.FloatField(allow_null=True)

    users_total = serializers.IntegerField()
    users_created_this_week = serializers.IntegerField()

    window = serializers.DictField()  # ex: {"today": "...", "week_start": "...", "month_start": "..."}
