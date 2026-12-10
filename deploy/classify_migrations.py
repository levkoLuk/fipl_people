"""Classify pending migrations as backward-compatible or review-required.

Runs inside the release virtualenv so it can inspect real Django migration
operations and compare an ``AlterField`` against the previous field state.
Backward-compatible (additive) migrations are auto-approved by the deploy
transaction; anything that can break the previously running release still
requires an explicit entry in the root-owned migration policy.
"""

import json
import os
import sys

# Operations that only add schema/objects and stay readable by the previous
# release. The previous release keeps running against the migrated database.
ADDITIVE_OPERATIONS = frozenset({
    "CreateModel",
    "AddField",
    "AddIndex",
    "AddConstraint",
    "AlterModelOptions",
    "AlterUniqueTogether",
    "AlterIndexTogether",
})

# Field attributes that change the physical column. Differences here can break
# rollback compatibility; cosmetic attributes (choices, help_text, verbose_name,
# validators) are ignored.
DB_AFFECTING = ("null", "max_length", "db_column", "unique", "db_index", "primary_key")


def _db_signature(field):
    _, path, args, kwargs = field.deconstruct()
    return (path, tuple(args), tuple(sorted((key, kwargs.get(key)) for key in DB_AFFECTING)))


def is_backward_compatible(operations, app_label, old_field):
    """Return True when every operation is safe for the running release.

    ``old_field(app_label, model_name, field_name)`` must return the field as it
    existed before this migration, or ``None`` when it cannot be determined.
    """
    for operation in operations:
        name = type(operation).__name__
        if name == "AlterField":
            previous = old_field(app_label, operation.model_name, operation.name)
            if previous is None or _db_signature(previous) != _db_signature(operation.field):
                return False
        elif name not in ADDITIVE_OPERATIONS:
            return False
    return True


def classify(loader, app_label, name):
    migration = loader.disk_migrations[(app_label, name)]
    state = loader.project_state(migration.dependencies)

    def old_field(_app_label, model_name, field_name):
        try:
            return state.apps.get_model(_app_label, model_name)._meta.get_field(field_name)
        except Exception:
            return None

    return is_backward_compatible(migration.operations, app_label, old_field)


def main(argv=None):
    labels = list(sys.argv[1:] if argv is None else argv)
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    import django

    django.setup()
    from django.db.migrations.loader import MigrationLoader

    # No database connection: the migration graph is built from disk only.
    loader = MigrationLoader(None, ignore_no_migrations=True)
    auto, review = [], []
    for label in labels:
        app_label, name = label.split(".", 1)
        (auto if classify(loader, app_label, name) else review).append(label)
    json.dump({"auto": auto, "review": review}, sys.stdout)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
