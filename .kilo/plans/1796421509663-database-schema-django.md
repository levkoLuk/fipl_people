# Database Schema Implementation in Django

## Finding

The schema described by `docs/database-schema.md` is **already implemented** in Django:

- 17 models exist in `apps/accounts`, `apps/catalog`, `apps/content`, `apps/moderation`, and `apps/notifications`.
- Migrations already exist:
  - `accounts/0001`–`0003`
  - `catalog/0001`–`0002`
  - `content/0001`–`0002`
  - `moderation/0001`–`0002`
  - `notifications/0001`
- Models are registered in `INSTALLED_APPS` (`config/settings.py:55`) and in Django Admin.
- `tools/verify_diagrams.py` and `apps/accounts/tests/test_docs.py` exist specifically to keep docs, diagrams, and models aligned.

Therefore this plan does **not** recreate or rewrite the schema. It verifies completeness, closes any real gap with additive migrations, and activates the existing schema in the configured database.

## Goal

1. Confirm the code is a faithful implementation of the documented schema.
2. Apply the existing migrations to the target database.
3. Initialize the standard roles and validate the result.

## Decisions and constraints

- Treat `docs/database-schema.md` as the schema specification.
- Do not create duplicate models or rewrite applied migrations.
- Never edit migrations that may already be applied; if a real gap is found, add a new migration.
- Target database comes from the existing settings: PostgreSQL 16 is the production target; SQLite is acceptable for local verification.
- Do not drop or reset a non-empty database. Back up before applying migrations outside a disposable local DB.
- Out of scope: new schema features, data import, public UI, REST API, and account-management UI.

## Tasks

### 1. Baseline verification (read-only)

Run:

```bash
python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py showmigrations --plan
python tools/verify_diagrams.py --verbose
```

Expected:

- `check` reports no errors.
- `makemigrations --check --dry-run` prints **No changes detected**. This is the key proof that models and migrations agree.
- `showmigrations --plan` shows the existing migration chain.
- Diagram verification passes.

Also confirm the documented 17 models exist in code and that the migration list matches section 12.3 of `docs/database-schema.md`.

### 2. Handle real gaps only

If step 1 reveals a mismatch:

- Add a new additive migration; do not edit existing migration files.
- Update `docs/database-schema.md` and the relevant `docs/diagrams/*.mmd` if the model changes.
- Re-run all checks from step 1.

Expected outcome: no source changes. If edits are required, keep them limited to the mismatch.

### 3. Preflight the target database

Before `migrate`, check for data that would violate the new unique constraints documented in section 12.4:

- emails that differ only by case;
- more than one `pending` version per article;
- more than one external account per user/provider pair;
- invalid status values inserted outside the ORM.

If any exist, stop and resolve them manually before migrating.

Also inspect the plan:

```bash
python manage.py migrate --plan
```

For a non-empty or production database, take a backup first.

### 4. Apply the schema

```bash
python manage.py migrate
python manage.py init_roles --dry-run
python manage.py init_roles
```

Create a superuser only if the project has no administrative account yet:

```bash
python manage.py createsuperuser
```

### 5. Validate activation

```bash
python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py showmigrations
python manage.py test
python tools/verify_diagrams.py
```

Use SQLite only if PostgreSQL is unavailable locally:

```bash
DJANGO_DB_ENGINE=sqlite python manage.py test
```

Database spot checks:

- all 17 application tables exist;
- partial unique indexes `uniq_published_version_per_article`, `uniq_pending_version_per_article`, and `uniq_user_email_case_insensitive` exist;
- CHECK constraints listed in section 5.2 exist;
- `USER`, `MODERATOR`, and `ADMIN` groups exist with the expected permission counts.

## Acceptance criteria

- `makemigrations --check --dry-run` reports no changes.
- All migrations are applied to the target database.
- Application tables, indexes, and CHECK constraints match the documented schema.
- Standard roles are initialized.
- `python manage.py test` passes.
- Diagram verification passes.
- No unintended changes to existing migrations or models.

## Stop conditions

- The request actually means a **different** schema: stop and provide the alternate specification.
- The target database contains data that violates the new constraints: stop and resolve manually.
- The target is production and no backup/approval is available: stop before `migrate`.
