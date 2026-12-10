"""Administrator-installed release transaction. Run as the deployment user."""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

if not __package__:
    # systemd uses isolated mode. Only import siblings from this installed path.
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from migration_policy import validate
    import runtime
else:
    from .migration_policy import validate
    from . import runtime


class DeploymentError(RuntimeError):
    pass


class Transaction:
    def __init__(self, paths=None, runner=runtime.run):
        self.paths = paths or runtime.Paths()
        self.run = runner

    def fetch_exact(self, sha):
        repo = self.paths.root / "repo"
        self.run(["git", "fetch", "--no-tags", "origin", "refs/heads/main"], cwd=repo, timeout=90)
        result = self.run(["git", "rev-parse", "FETCH_HEAD^{commit}"], cwd=repo, timeout=10)
        if result.stdout.strip() != sha:
            raise DeploymentError("Requested SHA is obsolete or is outside origin/main")

    def manage(self, release, *args, timeout=90, static_storage=None, sha=None):
        env = runtime.release_environment(sha or release.name)
        if static_storage:
            env["DJANGO_STATIC_STORAGE"] = static_storage
        env["PGOPTIONS"] = "-c lock_timeout=5000 -c statement_timeout=120000"
        return self.run([str(release / ".venv/bin/python"), "manage.py", *args],
                        cwd=release, env=env, timeout=timeout).stdout

    def classify(self, release, labels, sha):
        """Split pending migrations into auto-approved and review-required."""
        if not labels:
            return {"auto": [], "review": []}
        env = runtime.release_environment(sha)
        env["DJANGO_SETTINGS_MODULE"] = "config.settings"
        env["PYTHONPATH"] = str(release)
        # Capture stdout only: Django warnings on stderr must not corrupt the JSON.
        result = subprocess.run(
            [str(release / ".venv/bin/python"),
             str(self.paths.scripts / "classify_migrations.py"), *labels],
            cwd=release, env=env, text=True, stdout=subprocess.PIPE, timeout=120,
        )
        if result.returncode != 0:
            raise DeploymentError("Migration classification failed")
        return json.loads(result.stdout)

    def prepare(self, sha):
        releases = self.paths.releases
        if (releases / sha).exists():
            return runtime.complete_release(self.paths, sha)
        build = Path(tempfile.mkdtemp(prefix=f".{sha}.", dir=releases))
        try:
            with tempfile.TemporaryFile() as archive:
                subprocess.run(["git", "archive", sha], cwd=self.paths.root / "repo",
                               stdout=archive, timeout=90, check=True)
                archive.seek(0)
                subprocess.run(["tar", "-xf", "-", "-C", str(build)],
                               stdin=archive, timeout=90, check=True)
            self.run(["/usr/bin/python3.12", "-m", "venv", str(build / ".venv")], timeout=90)
            self.run([str(build / ".venv/bin/python"), "-m", "pip", "--isolated", "install",
                      "--only-binary=:all:", "-r", "requirements-prod.lock"], cwd=build, timeout=300)
            self.manage(build, "check", "--deploy", "--fail-level", "WARNING", sha=sha)
            self.manage(build, "collectstatic", "--noinput", static_storage="local", sha=sha)
            if not (build / "staticfiles/css/style.css").is_file():
                raise DeploymentError("Collected stylesheet missing")
            self.manage(build, "collectstatic", "--noinput", static_storage="yandex", sha=sha)
            (build / ".cloud-static").write_text(sha + "\n", encoding="ascii")
            (build / ".complete").write_text(sha + "\n", encoding="ascii")
            build.chmod(0o755)
            runtime.publish_release(build, releases / sha)
            return releases / sha
        finally:
            if build.exists():
                shutil.rmtree(build)

    def backup(self, sha):
        directory = Path(os.environ["FIPLHUB_BACKUP_DIR"]).resolve(strict=True)
        if (directory.is_relative_to(self.paths.root.resolve())
                or directory.is_relative_to(self.paths.state.resolve())
                or directory.stat().st_mode & 0o077):
            raise DeploymentError("Backup directory must be private and outside release and state paths")
        self.run(["/usr/bin/mountpoint", "-q", str(directory)], timeout=10)
        env = {**os.environ, "PGDATABASE": os.environ["POSTGRES_DB"],
               "PGUSER": os.environ["POSTGRES_USER"], "PGPASSWORD": os.environ["POSTGRES_PASSWORD"],
               "PGHOST": os.getenv("POSTGRES_HOST", "127.0.0.1"),
               "PGPORT": os.getenv("POSTGRES_PORT", "5432"), "PGCONNECT_TIMEOUT": "5",
               "PGSSLMODE": os.getenv("POSTGRES_SSLMODE", "prefer")}
        fd, name = tempfile.mkstemp(prefix=f".{sha}.", dir=directory)
        os.close(fd)
        staging = Path(name)
        try:
            self.run(["/usr/bin/pg_dump", "--no-password", "--format=custom",
                      "--lock-wait-timeout=5s", "--file", name], env=env, timeout=240)
            # Read the complete archive, including its data blocks.
            self.run(["/usr/bin/pg_restore", "--file=/dev/null", name], timeout=120)
            with staging.open("rb") as dump:
                os.fsync(dump.fileno())
            os.rename(staging, directory / (staging.name[1:] + ".dump"))
            runtime.sync_directory(directory)
        finally:
            staging.unlink(missing_ok=True)

    def smoke(self, sha, *, candidate=False):
        args = ["/usr/bin/python3.12", str(self.paths.scripts / "smoke.py"),
                "--host", os.environ["FIPLHUB_PUBLIC_HOST"], "--sha", sha]
        if candidate:
            args += ["--port", "8001"]
        else:
            args += ["--static-file", str(self.paths.releases / sha / "staticfiles/css/style.css")]
            if (self.paths.releases / sha / ".cloud-static").is_file():
                bucket = os.environ["YANDEX_STORAGE_PUBLIC_BUCKET"]
                args += ["--static-url", f"https://storage.yandexcloud.net/{bucket}/static/{sha}/css/style.css"]
        self.run(args, timeout=45)

    def restart(self, action="restart-app"):
        self.run(["/usr/bin/sudo", "-n", "/usr/local/sbin/fiplhub-control", action], timeout=60)

    def suppress(self, sha):
        failed = runtime.read_json(self.paths.failed) or []
        if sha not in failed:
            runtime.atomic_json(self.paths.failed, [*failed, sha])

    def recover_locked(self, *, boot=False):
        pending = runtime.read_json(self.paths.pending)
        if pending is None:
            return
        history = runtime.read_json(self.paths.last_good) or []
        if history == pending["committed"]:
            # Promotion was durable and the process stopped before journal cleanup.
            if runtime.selected_sha(self.paths) != history[-1]:
                raise DeploymentError("Committed release does not match current")
            runtime.durable_unlink(self.paths.pending)
            return

        if pending["operation"] == "deploy":
            self.suppress(pending["target"])
        previous = history[-1] if history else None
        if previous is None:
            runtime.durable_unlink(self.paths.current)
            if not boot:
                self.restart("stop-app")
            runtime.durable_unlink(self.paths.pending)
            print("No known-good release. Site is in maintenance.", flush=True)
            return

        release = runtime.complete_release(self.paths, previous)
        # A crash may land between rename and a subsequent state write.
        if not self.paths.current.is_symlink() or self.paths.current.resolve() != release.resolve():
            runtime.switch_current(self.paths.current, release)
        if boot:
            print(f"Restored selector to {previous} before boot. Run live recovery to verify HTTPS.", flush=True)
            return
        if pending["switching"]:
            self.restart()
        if pending["switching"] or pending["database"]:
            self.smoke(previous)
        runtime.durable_unlink(self.paths.pending)
        print(f"Recovered release {previous}", flush=True)

    def recover(self, *, boot=False):
        with runtime.FileLock(self.paths.lock):
            self.recover_locked(boot=boot)

    def history(self):
        history = runtime.read_json(self.paths.last_good) or []
        if runtime.selected_sha(self.paths) != (history[-1] if history else None):
            raise DeploymentError("Current selector does not match the last known-good release")
        return history

    def cutover(self, release, pending):
        pending["switching"] = True
        runtime.atomic_json(self.paths.pending, pending)
        runtime.switch_current(self.paths.current, release)
        self.restart()
        self.smoke(release.name)
        runtime.atomic_json(self.paths.last_good, pending["committed"])
        runtime.durable_unlink(self.paths.pending)
        print(f"Active release: {release.name}", flush=True)

    def recover_failure(self):
        try:
            self.recover_locked()
        except Exception as error:
            raise DeploymentError("ALERT: recovery failed. Pending state retained.") from error

    def deploy(self, sha):
        if not runtime.valid_sha(sha):
            raise DeploymentError("A full lowercase commit SHA is required")
        if (os.getenv("DJANGO_DEBUG") != "false"
                or os.getenv("DJANGO_DB_ENGINE") != "postgresql"
                or os.getenv("DJANGO_MEDIA_STORAGE") != "yandex"):
            raise DeploymentError("Production settings are incomplete")
        with runtime.FileLock(self.paths.lock):
            self.recover_locked()
            history = self.history()
            if sha in (runtime.read_json(self.paths.failed) or []):
                raise DeploymentError("SHA suppressed after failure or manual rollback")
            self.fetch_exact(sha)
            if history and sha == history[-1]:
                self.smoke(sha)
                return
            try:
                self.deploy_locked(sha, history)
            except Exception:
                self.suppress(sha)
                self.recover_failure()
                raise

    def deploy_locked(self, sha, history):
        release = self.prepare(sha)
        bootstrap = not history
        plan = self.manage(release, "showmigrations", "--plan", "--no-color")
        entries = re.findall(r"^\[([ X])\]\s+(\w+)\.(\w+)(?:\s|$)", plan, re.MULTILINE)
        if not entries or len(entries) != sum(line.startswith(("[X]", "[ ]")) for line in plan.splitlines()):
            raise DeploymentError("Could not inspect the complete migration plan")
        pending_migrations = [f"{app}.{name}" for status, app, name in entries if status == " "]
        if bootstrap:
            validate(self.paths.policy, sha,
                     [f"{app}.{name}" for _, app, name in entries], bootstrap=True)
        else:
            classification = self.classify(release, pending_migrations, sha)
            if classification["auto"]:
                print("Auto-approved backward-compatible migrations: "
                      + ", ".join(sorted(classification["auto"])), flush=True)
            validate(self.paths.policy, sha, classification["review"], bootstrap=False)
        mutating = bootstrap or bool(pending_migrations)
        if mutating:
            print(f"Creating and verifying PostgreSQL backup for {sha}", flush=True)
            self.backup(sha)
        self.fetch_exact(sha)
        pending = {"operation": "deploy", "target": sha, "committed": [*history, sha],
                   "database": mutating, "switching": False}
        runtime.atomic_json(self.paths.pending, pending)
        if mutating:
            print(f"Applying reviewed PostgreSQL changes for {sha}", flush=True)
            if pending_migrations:
                self.manage(release, "migrate", "--noinput", timeout=360)
            if bootstrap:
                self.manage(release, "init_roles")
        candidate = runtime.start_candidate(release, sha)
        try:
            self.smoke(sha, candidate=True)
            if candidate.poll() is not None:
                raise DeploymentError("Candidate Gunicorn exited during preflight")
        finally:
            runtime.stop_candidate(candidate)
        self.fetch_exact(sha)
        self.cutover(release, pending)

    def rollback(self):
        with runtime.FileLock(self.paths.lock):
            self.recover_locked()
            history = self.history()
            if len(history) < 2:
                raise DeploymentError("No previous known-good release")
            release = runtime.complete_release(self.paths, history[-2])
            self.suppress(history[-1])
            pending = {"operation": "rollback", "target": release.name, "committed": history[:-1],
                       "database": False, "switching": False}
            try:
                self.cutover(release, pending)
            except Exception:
                self.recover_failure()
                raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("deploy").add_argument("sha")
    commands.add_parser("recover").add_argument("--boot", action="store_true")
    commands.add_parser("rollback")
    args = parser.parse_args()
    if os.geteuid() == 0:
        parser.error("Run this job as fipl-deploy")
    transaction = Transaction()
    try:
        if args.action == "deploy":
            transaction.deploy(args.sha)
        elif args.action == "recover":
            transaction.recover(boot=args.boot)
        else:
            transaction.rollback()
    except (RuntimeError, OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        print(f"Release operation failed: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
