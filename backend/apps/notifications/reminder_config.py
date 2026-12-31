"""Hospital-scoped reminder settings with deployment defaults."""
from django.conf import settings
from django.utils import timezone

from apps.administration.models import SystemConfiguration


def reminder_settings(hospital_id):
    row = SystemConfiguration.objects.filter(config_key="FR_COM_REMINDERS_" + str(hospital_id),
        effective_from__lte=timezone.now(), effective_to__isnull=True).first()
    defaults = {"appointment_minutes": list(settings.NEXTCARE_COM_APPOINTMENT_REMINDER_MINUTES),
        "followup_days": settings.NEXTCARE_COM_FOLLOWUP_LEAD_DAYS,
        "maintenance_days": settings.NEXTCARE_COM_MAINTENANCE_LEAD_DAYS}
    return {**defaults, **(row.config_value if row else {})}
