"""Trusted deployment runtime and filesystem primitives."""
from __future__ import annotations

import json
import os
import re
import signal
import subprocess
import tempfile
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

try:
    import fcntl
except ImportError:  # test discovery on Windows; production is Ubuntu
    fcntl = None


@dataclass(frozen=True)
class Paths:
    root: Path = Path("/srv/fiplhub")
    state: Path = Path("/var/lib/fiplhub-deploy")
    config: Path = Path("/etc/fiplhub")
    scripts: Path = Path("/usr/local/lib/fiplhub")

    @property
    def releases(self): return self.root / "releases"
    @property
    def current(self): return self.root / "current"
    @property
    def lock(self): return self.state / "deploy.lock"
    @property
    def pending(self): return self.state / "pending.json"
    @property
    def last_good(self): return self.state / "last-good.json"
    @property
    def failed(self): return self.state / "failed.json"
    @property
    def policy(self): return self.config / "compatible-migrations.json"


def run(argv: Sequence[str], *, cwd: Path | None = None, env: dict[str, str] | None = None,
        timeout: int = 600, check: bool = True):
    return subprocess.run(list(argv), cwd=cwd, env=env, text=True,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          timeout=timeout, check=check)


def atomic_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(value, stream, sort_keys=True, indent=2)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, path)
        sync_directory(path.parent)
    finally:
        if os.path.exists(tmp): os.unlink(tmp)


def sync_directory(path: Path) -> None:
    if os.name == "nt":
        return
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def read_json(path: Path):
    try: return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError: return None


def switch_current(current: Path, release: Path) -> None:
    current.parent.mkdir(parents=True, exist_ok=True)
    tmp = current.parent / f".current.{os.getpid()}"
    try:
        tmp.unlink(missing_ok=True)
        os.symlink(release, tmp, target_is_directory=True)
        os.replace(tmp, current)
        sync_directory(current.parent)
    finally: tmp.unlink(missing_ok=True)


def durable_unlink(path: Path) -> None:
    path.unlink(missing_ok=True)
    sync_directory(path.parent)


def valid_sha(sha: object) -> bool:
    return isinstance(sha, str) and re.fullmatch(r"[0-9a-f]{40}", sha) is not None


def complete_release(paths: Paths, sha: str) -> Path:
    if not valid_sha(sha):
        raise RuntimeError("invalid release SHA")
    release = paths.releases / sha
    marker = release / ".complete"
    if release.is_symlink() or marker.is_symlink() or not marker.is_file():
        raise RuntimeError(f"incomplete release {sha}")
    if marker.read_text(encoding="ascii") != sha + "\n":
        raise RuntimeError(f"invalid completion marker for {sha}")
    return release


def selected_sha(paths: Paths) -> str | None:
    if not paths.current.is_symlink():
        if paths.current.exists():
            raise RuntimeError("current must be a release symlink")
        return None
    selected = paths.current.resolve(strict=True)
    if selected != complete_release(paths, selected.name).resolve(strict=True):
        raise RuntimeError("current points outside the release directory")
    return selected.name


def publish_release(build: Path, release: Path) -> None:
    # Flush the build before publishing its completion marker and directory together.
    for parent, _, files in os.walk(build, topdown=False):
        directory = Path(parent)
        for name in files:
            file = directory / name
            if file.is_symlink() or not file.is_file():
                continue
            with file.open("rb") as stream:
                os.fsync(stream.fileno())
        sync_directory(directory)
    os.rename(build, release)
    sync_directory(release.parent)


class FileLock:
    def __init__(self, path: Path): self.path, self.handle = path, None
    def __enter__(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.handle = self.path.open("a+")
        if fcntl is None:
            self.handle.close()
            raise RuntimeError("deployment locking requires Linux flock")
        fcntl.flock(self.handle.fileno(), fcntl.LOCK_EX)
        return self
    def __exit__(self, *_):
        self.handle.close()


def gunicorn_command(release: Path, port: int) -> list[str]:
    return [str(release / ".venv/bin/python"), "-m", "gunicorn",
            "--bind", f"127.0.0.1:{port}", "--workers", "2", "--no-control-socket",
            "--timeout", "300", "--graceful-timeout", "30", "config.wsgi:application"]


def release_environment(sha: str) -> dict[str, str]:
    return {**os.environ, "FIPLHUB_RELEASE_SHA": sha,
            "PYTHONDONTWRITEBYTECODE": "1", "DJANGO_ENV_FILE": "/dev/null"}


def start_candidate(release: Path, sha: str) -> subprocess.Popen:
    if os.geteuid() == 0:
        raise RuntimeError("candidate Gunicorn must run as fipl-deploy")
    return subprocess.Popen(gunicorn_command(release, 8001), cwd=release,
                            env=release_environment(sha), start_new_session=True)


def stop_candidate(process: subprocess.Popen) -> None:
    if process.poll() is None:
        process.terminate()
    try:
        process.wait(timeout=35)
    except subprocess.TimeoutExpired:
        with suppress(ProcessLookupError):
            os.killpg(process.pid, signal.SIGKILL)
        process.wait(timeout=5)
    else:
        # A master can exit before its workers on abnormal shutdown.
        with suppress(ProcessLookupError):
            os.killpg(process.pid, signal.SIGKILL)


def main() -> None:
    if os.geteuid() == 0:
        raise RuntimeError("Gunicorn must run as fiplhub")
    paths = Paths()
    sha = selected_sha(paths)
    if sha is None:
        raise RuntimeError("no complete release selected; site is in maintenance")
    release = complete_release(paths, sha)
    os.chdir(release)
    command = gunicorn_command(release, 8000)
    os.execve(command[0], command, release_environment(sha))


if __name__ == "__main__":
    main()
