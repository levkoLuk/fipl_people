"""Индекс приближённого поиска по эмбеддингам (только PostgreSQL).

Расширение ``vector`` устанавливает оператор вручную (см. README): Django-
миграции не выполняют ``CREATE EXTENSION``. HNSW доступен начиная с pgvector
0.5.0; на более старых установках миграция откатывается на IVFFlat. На SQLite
индекс не создаётся — векторный поиск там не используется.
"""

from django.db import migrations

HNSW_SQL = (
    "CREATE INDEX IF NOT EXISTS content_chunk_embedding_hnsw "
    "ON content_contentchunk USING hnsw (embedding vector_cosine_ops)"
)
IVFFLAT_SQL = (
    "CREATE INDEX IF NOT EXISTS content_chunk_embedding_ivfflat "
    "ON content_contentchunk USING ivfflat (embedding vector_cosine_ops) "
    "WITH (lists = 100)"
)


def create_vector_index(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    try:
        schema_editor.execute(HNSW_SQL)
    except Exception:
        # pgvector < 0.5 не поддерживает HNSW; IVFFlat доступен с 0.4.
        schema_editor.execute(IVFFLAT_SQL)


def drop_vector_index(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    schema_editor.execute("DROP INDEX IF EXISTS content_chunk_embedding_hnsw")
    schema_editor.execute("DROP INDEX IF EXISTS content_chunk_embedding_ivfflat")


class Migration(migrations.Migration):
    # CREATE INDEX в autocommit-режиме позволяет откатиться на IVFFlat,
    # если HNSW недоступен: ошибка не прерывает транзакцию всей миграции.
    atomic = False

    dependencies = [
        ("content", "0003_rag_chunks"),
    ]

    operations = [
        migrations.RunPython(create_vector_index, drop_vector_index),
    ]
