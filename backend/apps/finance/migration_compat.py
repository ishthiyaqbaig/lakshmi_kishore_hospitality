"""Schema-aware migration operations for the shared Finance schema.

The shared database has tables from a parallel Finance migration lineage. These
operations keep Django migration state authoritative while reusing an existing
physical object only when its declared columns have compatible PostgreSQL types.
"""

import re

from django.db import migrations


def _table_names(schema_editor):
    with schema_editor.connection.cursor() as cursor:
        return set(schema_editor.connection.introspection.table_names(cursor))


def _table_columns(schema_editor, table_name):
    with schema_editor.connection.cursor() as cursor:
        return {
            column.name: column
            for column in schema_editor.connection.introspection.get_table_description(
                cursor, table_name
            )
        }


def _assert_compatible_field(schema_editor, table_name, field):
    column_name = field.column
    actual = _table_columns(schema_editor, table_name).get(column_name)
    if actual is None:
        return False
    actual_type = schema_editor.connection.introspection.get_field_type(
        actual.type_code, actual
    )
    expected_field = getattr(field, "target_field", None) or field
    expected_type = expected_field.get_internal_type()
    if actual_type != expected_type:
        positive_integer_alias = (
            (expected_type, actual_type)
            in {
                ("PositiveIntegerField", "IntegerField"),
                ("PositiveSmallIntegerField", "SmallIntegerField"),
            }
        )
        if positive_integer_alias:
            with schema_editor.connection.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT pg_get_constraintdef(oid)
                    FROM pg_constraint
                    WHERE conrelid = %s::regclass AND contype = 'c'
                    """,
                    [schema_editor.quote_name(table_name)],
                )
                definitions = [row[0].lower() for row in cursor.fetchall()]
            col = re.escape(column_name.lower())
            if any(
                re.search(rf'"?{col}"?\s*(?:>=\s*0|>\s*0|>=\s*1)', definition)
                for definition in definitions
            ):
                return True
        raise RuntimeError(
            f"Existing Finance column {table_name}.{column_name} has type "
            f"{actual_type}; expected {expected_type}. Refusing to reuse it."
        )
    return True


class CreateModelIfMissing(migrations.CreateModel):
    def database_forwards(self, app_label, schema_editor, from_state, to_state):
        model = to_state.apps.get_model(app_label, self.name)
        table_name = model._meta.db_table
        if table_name not in _table_names(schema_editor):
            return super().database_forwards(
                app_label, schema_editor, from_state, to_state
            )
        for field_name, _ in self.fields:
            field = model._meta.get_field(field_name)
            if _assert_compatible_field(schema_editor, table_name, field):
                continue
            if not field.null:
                with schema_editor.connection.cursor() as cursor:
                    cursor.execute(
                        f"SELECT EXISTS (SELECT 1 FROM {schema_editor.quote_name(table_name)} LIMIT 1)"
                    )
                    has_rows = cursor.fetchone()[0]
                if has_rows:
                    raise RuntimeError(
                        f"Existing Finance table {table_name} lacks required column "
                        f"{field.column}; a tenant-safe data backfill is required."
                    )
            schema_editor.add_field(model, field)


class AddFieldIfMissing(migrations.AddField):
    def database_forwards(self, app_label, schema_editor, from_state, to_state):
        model = to_state.apps.get_model(app_label, self.model_name)
        table_name = model._meta.db_table
        field = model._meta.get_field(self.name)
        if table_name in _table_names(schema_editor) and _assert_compatible_field(
            schema_editor, table_name, field
        ):
            return
        return super().database_forwards(app_label, schema_editor, from_state, to_state)


class RemoveConstraintIfPresent(migrations.RemoveConstraint):
    def database_forwards(self, app_label, schema_editor, from_state, to_state):
        model = from_state.apps.get_model(app_label, self.model_name)
        with schema_editor.connection.cursor() as cursor:
            if self.name not in schema_editor.connection.introspection.get_constraints(
                cursor, model._meta.db_table
            ):
                return
        return super().database_forwards(app_label, schema_editor, from_state, to_state)


class AddConstraintIfMissing(migrations.AddConstraint):
    def database_forwards(self, app_label, schema_editor, from_state, to_state):
        model = to_state.apps.get_model(app_label, self.model_name)
        with schema_editor.connection.cursor() as cursor:
            if self.constraint.name in schema_editor.connection.introspection.get_constraints(
                cursor, model._meta.db_table
            ):
                return
        return super().database_forwards(app_label, schema_editor, from_state, to_state)


class AddIndexIfMissing(migrations.AddIndex):
    def database_forwards(self, app_label, schema_editor, from_state, to_state):
        model = to_state.apps.get_model(app_label, self.model_name)
        with schema_editor.connection.cursor() as cursor:
            if self.index.name in schema_editor.connection.introspection.get_constraints(
                cursor, model._meta.db_table
            ):
                return
        return super().database_forwards(app_label, schema_editor, from_state, to_state)


def make_compatible(operation):
    if isinstance(operation, migrations.CreateModel):
        return CreateModelIfMissing(
            name=operation.name,
            fields=operation.fields,
            options=operation.options,
            bases=operation.bases,
            managers=operation.managers,
        )
    if isinstance(operation, migrations.AddField):
        return AddFieldIfMissing(
            model_name=operation.model_name,
            name=operation.name,
            field=operation.field,
            preserve_default=operation.preserve_default,
        )
    if isinstance(operation, migrations.RemoveConstraint):
        return RemoveConstraintIfPresent(
            model_name=operation.model_name, name=operation.name
        )
    if isinstance(operation, migrations.AddConstraint):
        return AddConstraintIfMissing(
            model_name=operation.model_name, constraint=operation.constraint
        )
    if isinstance(operation, migrations.AddIndex):
        return AddIndexIfMissing(model_name=operation.model_name, index=operation.index)
    return operation
