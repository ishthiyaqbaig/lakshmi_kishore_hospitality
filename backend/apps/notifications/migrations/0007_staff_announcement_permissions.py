from django.db import migrations


def grant_hr_staff_announcements(apps, schema_editor):
    Permission = apps.get_model("iam", "Permission")
    Role = apps.get_model("iam", "Role")
    RolePermission = apps.get_model("iam", "RolePermission")
    db = schema_editor.connection.alias
    role = Role.objects.using(db).filter(code="R-12").first()
    for action in ("view", "create", "update"):
        permission, _ = Permission.objects.using(db).get_or_create(
            module_code="FR-COM", resource_code="staff_announcement", action=action,
            defaults={"description": "HRMS staff announcements"})
        if role:
            RolePermission.objects.using(db).get_or_create(
                role=role, permission=permission, scope_type="hospital")


class Migration(migrations.Migration):
    dependencies = [("notifications", "0006_scheduled_dispatch"), ("iam", "0001_initial")]
    operations = [migrations.RunPython(grant_hr_staff_announcements, migrations.RunPython.noop)]
