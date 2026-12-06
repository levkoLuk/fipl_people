import json
import unittest
from unittest.mock import Mock

from deploy.migration_policy import MigrationPolicyError, validate

SHA = "a" * 40


class MigrationPolicyTests(unittest.TestCase):
    def setUp(self):
        self.path = Mock()
        self.path.is_symlink.return_value = False
        self.path.stat.return_value = Mock(st_uid=0, st_mode=0o640)

    def test_only_reviewed_migrations_for_requested_sha_pass(self):
        self.path.read_text.return_value = json.dumps({"releases": {SHA: {"expand": ["catalog.0003_add"]}}})
        validate(self.path, SHA, ["catalog.0003_add"], bootstrap=False)
        with self.assertRaises(MigrationPolicyError):
            validate(self.path, "b" * 40, ["catalog.0003_add"], bootstrap=False)

    def test_bootstrap_requires_all_labels(self):
        self.path.read_text.return_value = json.dumps({"bootstrap": {SHA: ["accounts.0001_initial"]}})
        with self.assertRaises(MigrationPolicyError):
            validate(self.path, SHA, ["accounts.0001_initial", "auth.0001_initial"], bootstrap=True)
