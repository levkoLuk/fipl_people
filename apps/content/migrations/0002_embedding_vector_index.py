"""Индекс приближённого поиска по эмбеддингам (только PostgreSQL)."""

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
    # Неудачный CREATE INDEX не должен прервать транзакцию резервного варианта.
    atomic = False

    dependencies = [("content", "0001_initial")]

    operations = [migrations.RunPython(create_vector_index, drop_vector_index)]
