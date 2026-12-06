"""Require an administrator-reviewed migration policy for this exact release."""

import json
import re


class MigrationPolicyError(RuntimeError):
    pass


def validate(path, sha, migrations, *, bootstrap):
    if not migrations and not bootstrap:
        return
    if path.is_symlink() or path.stat().st_uid != 0 or path.stat().st_mode & 0o022:
        raise MigrationPolicyError("Migration policy must be root-owned and not group/world writable")
    policy = json.loads(path.read_text(encoding="utf-8"))
    if bootstrap:
        groups = [policy["bootstrap"][sha]]
    else:
        entry = policy["releases"].get(sha, {})
        if not isinstance(entry, dict) or set(entry) - {"compatible", "expand", "backfill"}:
            raise MigrationPolicyError("Invalid migration classifications")
        groups = entry.values()
    approved = set()
    for group in groups:
        if not isinstance(group, list) or not all(isinstance(item, str) and
                re.fullmatch(r"\w+\.\w+", item) for item in group):
            raise MigrationPolicyError("Invalid list of migration labels")
        approved.update(group)
    if missing := set(migrations) - approved:
        raise MigrationPolicyError("Unclassified migrations: " + ", ".join(sorted(missing)))
