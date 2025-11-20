import os
from celery import Celery

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "MedFlowBackend.settings")

app = Celery("MedFlowBackend")
app.config_from_object("django.conf:settings", namespace="CELERY")
app.autodiscover_tasks()
