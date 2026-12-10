"""Версия приложения для подвала сайта.

Источник задаётся настройкой ``FOOTER_VERSION_SOURCE``:

* ``auto`` — значение из ``version.txt``, если оно задано, иначе короткий SHA;
* ``git`` — короткий SHA текущего коммита (или ``FIPLHUB_RELEASE_SHA``);
* ``file`` — значение из ``version.txt``;
* ``off`` — версия не выводится.
"""

from __future__ import annotations

import os
import re
import subprocess
from functools import lru_cache
from pathlib import Path

from django.conf import settings

_SHA_RE = re.compile(r"[0-9a-f]{7,40}")
_SHORT_SHA_LENGTH = 7


def shorten_sha(value: str) -> str:
    """Возвращает первые 7 символов корректного SHA коммита или пустую строку."""
    candidate = value.strip().lower()
    if _SHA_RE.fullmatch(candidate):
        return candidate[:_SHORT_SHA_LENGTH]
    return ""


def read_version_file(path: Path) -> str:
    """Читает первую непустую строку файла версии."""
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                return line.strip()
    except OSError:
        return ""
    return ""


def git_version(base_dir: Path) -> str:
    """Возвращает короткий SHA текущего релиза или коммита."""
    release = shorten_sha(os.environ.get("FIPLHUB_RELEASE_SHA", ""))
    if release:
        return release
    try:
        result = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=base_dir,
            capture_output=True,
            text=True,
            timeout=2,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    if result.returncode != 0:
        return ""
    return shorten_sha(result.stdout)


@lru_cache(maxsize=8)
def resolve_version(source: str, base_dir: str) -> str:
    """Определяет отображаемую версию для заданного источника."""
    directory = Path(base_dir)
    file_version = read_version_file(directory / "version.txt")
    if source == "file":
        return file_version
    if source == "git":
        return git_version(directory)
    if source == "auto":
        return file_version or git_version(directory)
    return ""


def footer_version(request):
    """Контекстный процессор: добавляет версию приложения в подвал."""
    return {
        "footer_version": resolve_version(
            settings.FOOTER_VERSION_SOURCE, str(settings.BASE_DIR)
        )
    }
