from django.db import connections, models
from django.db.models.functions import Lower

RUSSIAN_UPPER = "АБВГДЕЁЖЗИЙКЛМНОПРСТУФХЦЧШЩЪЫЬЭЮЯ"
RUSSIAN_LOWER = RUSSIAN_UPPER.lower()


def match_text(queryset, query, *fields):
    """Ищет каждое слово запроса по полям без учёта регистра кириллицы."""
    if not query:
        return queryset

    connection = connections[queryset.db]
    if connection.vendor == "sqlite":
        # Встроенный SQLite LOWER обрабатывает только ASCII.
        connection.ensure_connection()
        connection.connection.create_function(
            "fipl_lower", 1, str.lower, deterministic=True
        )

    aliases = {}
    for index, field in enumerate(fields):
        if connection.vendor == "sqlite":
            expression = models.Func(
                models.F(field), function="fipl_lower", output_field=models.TextField()
            )
        else:
            # PostgreSQL с локалью C тоже не понижает регистр кириллицы.
            expression = Lower(models.Func(
                field,
                models.Value(RUSSIAN_UPPER),
                models.Value(RUSSIAN_LOWER),
                function="TRANSLATE",
                output_field=models.TextField(),
            ))
        aliases[f"search_text_{index}"] = expression

    queryset = queryset.alias(**aliases)
    for word in query.lower().split():
        matches = models.Q()
        for alias in aliases:
            matches |= models.Q(**{f"{alias}__contains": word})
        queryset = queryset.filter(matches)
    return queryset
