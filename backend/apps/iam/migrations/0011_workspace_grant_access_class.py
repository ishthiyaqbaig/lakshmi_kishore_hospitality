from django.db import migrations, models


class AddAccessClass(migrations.AddField):
    def database_forwards(self, app_label, schema_editor, from_state, to_state):
        table = to_state.apps.get_model(app_label, self.model_name)._meta.db_table
        with schema_editor.connection.cursor() as cursor:
            info = schema_editor.connection.introspection
            for column in info.get_table_description(cursor, table):
                if column.name == self.name:
                    if column.null_ok or info.get_field_type(column.type_code, column) != "CharField" or column.internal_size != 16:
                        raise RuntimeError("Incompatible workspace grant access_class")
                    return
        super().database_forwards(app_label, schema_editor, from_state, to_state)


class AddAccessConstraint(migrations.AddConstraint):
    def database_forwards(self, app_label, schema_editor, from_state, to_state):
        table = to_state.apps.get_model(app_label, self.model_name)._meta.db_table
        with schema_editor.connection.cursor() as cursor:
            existing = schema_editor.connection.introspection.get_constraints(cursor, table)
            if self.constraint.name in existing:
                check = existing[self.constraint.name]
                if not check["check"] or check["columns"] != ["access_class"]:
                    raise RuntimeError("Incompatible workspace grant access constraint")
                return
        super().database_forwards(app_label, schema_editor, from_state, to_state)


class Migration(migrations.Migration):
    dependencies = [("iam", "0010_enrollment_delivery_state")]
    operations = [
        AddAccessClass(model_name="workspacegrant", name="access_class", field=models.CharField(default="clinical", max_length=16)),
        AddAccessConstraint(model_name="workspacegrant", constraint=models.CheckConstraint(condition=models.Q(access_class__in=["clinical", "restricted"]), name="ck_iam_grant_access_class")),
    ]
