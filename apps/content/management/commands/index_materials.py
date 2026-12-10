"""Дозаполнение индекса RAG для опубликованных материалов.

Команда выполняет явную операторскую индексацию: при публикации RAG работает
в ограниченном по времени режиме, а эта команда догоняет всё, что осталось
``partial``/``failed`` или ещё не индексировалось. Запускается вручную и не
вызывается из deploy автоматически.

Пример::

    python manage.py index_materials --limit 100
    python manage.py index_materials --version-id 42 --reindex
    python manage.py index_materials --prune --dry-run
"""

import time

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db.models import Q

from apps.content import rag
from apps.content.models import ArticleVersion, ContentChunk, VersionIndexState


class Command(BaseCommand):
    help = "Индексирует опубликованные материалы для семантического поиска."

    def add_arguments(self, parser):
        parser.add_argument(
            "--limit", type=int, default=None, help="Максимум редакций за запуск."
        )
        parser.add_argument(
            "--version-id", type=int, default=None, help="Только указанная редакция."
        )
        parser.add_argument(
            "--reindex",
            action="store_true",
            help="Переиндексировать и уже проиндексированные редакции.",
        )
        parser.add_argument(
            "--prune",
            action="store_true",
            help="Удалить фрагменты и состояния непубличных редакций.",
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Только показать объём работы, без вызовов провайдера.",
        )
        parser.add_argument(
            "--sleep",
            type=float,
            default=0.0,
            help="Пауза между редакциями в секундах.",
        )

    def handle(self, *args, **options):
        if not rag.backfill_available():
            raise CommandError(
                "index_materials требует PostgreSQL с pgvector и настроенный "
                "AI_EMBEDDING_* (ключ, модель, размерность 1536)."
            )

        dry_run = bool(options["dry_run"])
        if options["prune"]:
            self._prune(dry_run=dry_run)

        selected = self._select(
            limit=options["limit"],
            version_id=options["version_id"],
            reindex=bool(options["reindex"]),
        )
        if dry_run:
            self.stdout.write(f"К индексации: {len(selected)}.")
            return

        counts: dict[str, int] = {}
        for position, version in enumerate(selected):
            state = rag.index_version(
                version,
                max_pages=int(getattr(settings, "RAG_MAX_PDF_PAGES", 300)),
                max_file_bytes=int(
                    getattr(settings, "RAG_MAX_FILE_BYTES", 400 * 1024 * 1024)
                ),
            )
            counts[state.status] = counts.get(state.status, 0) + 1
            if options["sleep"] and position < len(selected) - 1:
                time.sleep(max(0.0, float(options["sleep"])))

        summary = ", ".join(f"{status}={count}" for status, count in sorted(counts.items()))
        self.stdout.write(f"Обработано редакций: {len(selected)}. {summary or 'Нет работы.'}")

    def _select(self, *, limit, version_id, reindex):
        queryset = ArticleVersion.objects.public()
        if version_id is not None:
            queryset = queryset.filter(pk=version_id)
        if not reindex:
            queryset = queryset.filter(
                Q(index_state__isnull=True)
                | Q(
                    index_state__status__in=[
                        VersionIndexState.Status.PENDING,
                        VersionIndexState.Status.PARTIAL,
                        VersionIndexState.Status.FAILED,
                        VersionIndexState.Status.SKIPPED,
                    ]
                )
            )
        queryset = queryset.order_by("pk")
        if limit is not None:
            queryset = queryset[: max(0, int(limit))]
        return list(queryset)

    def _prune(self, *, dry_run: bool) -> None:
        public_ids = ArticleVersion.objects.public().values("pk")
        stale_chunks = ContentChunk.objects.exclude(version_id__in=public_ids)
        stale_states = VersionIndexState.objects.exclude(version_id__in=public_ids)
        if dry_run:
            self.stdout.write(
                f"К удалению: фрагментов {stale_chunks.count()}, "
                f"состояний {stale_states.count()}."
            )
            return
        chunks_deleted, _ = stale_chunks.delete()
        states_deleted, _ = stale_states.delete()
        self.stdout.write(
            f"Удалено фрагментов: {chunks_deleted}, состояний: {states_deleted}."
        )
