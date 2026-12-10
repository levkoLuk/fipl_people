import unittest

from deploy.classify_migrations import is_backward_compatible


class FakeField:
    def __init__(self, path="django.db.models.CharField", **kwargs):
        self.path, self.kwargs = path, kwargs

    def deconstruct(self):
        return ("field", self.path, [], dict(self.kwargs))


class CreateModel:
    pass


class AddField:
    pass


class AddIndex:
    pass


class AddConstraint:
    pass


class AlterModelOptions:
    pass


class RemoveField:
    pass


class RunPython:
    pass


class AlterField:
    def __init__(self, field, model_name="thing", name="value"):
        self.field, self.model_name, self.name = field, model_name, name


def old_field_returning(field):
    return lambda app_label, model_name, name: field


class ClassifyMigrationsTests(unittest.TestCase):
    def test_additive_operations_are_backward_compatible(self):
        operations = [CreateModel(), AddField(), AddIndex(), AddConstraint(), AlterModelOptions()]
        self.assertTrue(is_backward_compatible(operations, "demo", old_field_returning(None)))

    def test_empty_operations_are_backward_compatible(self):
        self.assertTrue(is_backward_compatible([], "demo", old_field_returning(None)))

    def test_destructive_operations_require_review(self):
        self.assertFalse(is_backward_compatible([RemoveField()], "demo", old_field_returning(None)))
        self.assertFalse(is_backward_compatible([RunPython()], "demo", old_field_returning(None)))

    def test_cosmetic_alter_field_is_backward_compatible(self):
        previous = FakeField(max_length=32, choices=[("a", "A")])
        current = FakeField(max_length=32, choices=[("a", "A"), ("b", "B")])
        self.assertTrue(
            is_backward_compatible([AlterField(current)], "demo", old_field_returning(previous))
        )

    def test_column_changing_alter_field_requires_review(self):
        previous = FakeField(max_length=32)
        current = FakeField(max_length=16)
        self.assertFalse(
            is_backward_compatible([AlterField(current)], "demo", old_field_returning(previous))
        )

    def test_alter_field_without_previous_state_requires_review(self):
        self.assertFalse(
            is_backward_compatible([AlterField(FakeField())], "demo", old_field_returning(None))
        )
