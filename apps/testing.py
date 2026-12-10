"""Вспомогательные функции для тестов.

Модуль используется только автотестами и не является частью прикладной
логики. Функции создают минимальный набор связанных объектов.
"""

import io

from django.contrib.auth.models import Group

from apps.accounts.models import User
from apps.accounts.roles import ROLE_ADMIN, ROLE_MODERATOR, ROLE_USER
from apps.catalog.models import Discipline, MaterialType, Semester, SemesterDiscipline
from apps.content.models import Article, ArticleVersion
from apps.content.services import create_draft_version, submit_for_review


def build_text_pdf(text: str = "Lecture notes on morphology and syntax.") -> bytes:
    """Собирает минимальный одностраничный PDF с текстовым слоем."""
    stream = f"BT /F1 24 Tf 72 720 Td ({text}) Tj ET".encode("latin-1")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length " + str(len(stream)).encode("ascii") + b" >>\nstream\n" + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    output = io.BytesIO()
    output.write(b"%PDF-1.4\n")
    offsets = [0]
    for index, body in enumerate(objects, 1):
        offsets.append(output.tell())
        output.write(f"{index} 0 obj\n".encode("ascii"))
        output.write(body)
        output.write(b"\nendobj\n")
    xref = output.tell()
    output.write(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    output.write(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        output.write(f"{offset:010d} 00000 n \n".encode("ascii"))
    output.write(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF".encode("ascii")
    )
    return output.getvalue()


def create_user(email: str = "student@g.nsu.ru", *, role: str | None = None, **extra) -> User:
    """Создаёт пользователя; при необходимости добавляет в группу роли."""
    extra.setdefault("is_active", True)
    user = User.objects.create_user(email=email, **extra)
    if role is not None:
        group, _ = Group.objects.get_or_create(name=role)
        user.groups.add(group)
    return user


def create_student(email: str = "student@g.nsu.ru", **extra) -> User:
    return create_user(email, role=ROLE_USER, **extra)


def create_moderator(email: str = "moderator@g.nsu.ru", **extra) -> User:
    return create_user(email, role=ROLE_MODERATOR, **extra)


def create_admin(email: str = "admin@g.nsu.ru", **extra) -> User:
    return create_user(email, role=ROLE_ADMIN, **extra)


def create_catalog(
    *,
    semester_number: int = 3,
    semester_name: str = "3 семестр",
    discipline_name: str = "Морфология",
) -> tuple[Semester, Discipline, SemesterDiscipline, MaterialType]:
    """Гарантирует наличие семестра, дисциплины и типа материала «Лекции».

    Функция идемпотентна: повторный вызов с теми же аргументами возвращает
    уже созданные объекты, поэтому её можно вызывать из разных тестов.
    """
    semester, _ = Semester.objects.get_or_create(
        number=semester_number, defaults={"name": semester_name}
    )
    discipline = Discipline.objects.filter(name=discipline_name).first()
    if discipline is None:
        discipline = Discipline.objects.create(
            name=discipline_name,
            slug=f"discipline-{Discipline.objects.count() + 1}",
        )
    semester_discipline, _ = SemesterDiscipline.objects.get_or_create(
        semester=semester, discipline=discipline
    )
    material_type, _ = MaterialType.objects.get_or_create(
        slug="lektsii", defaults={"name": "Лекции"}
    )
    return semester, discipline, semester_discipline, material_type


def create_article(
    author: User,
    *,
    catalog: tuple | None = None,
    title: str = "Конспект лекций",
    content: str = "Содержание конспекта.",
) -> tuple[Article, ArticleVersion]:
    """Создаёт статью с первой редакцией в статусе ``draft``."""
    if catalog is None:
        catalog = create_catalog()
    _, _, semester_discipline, material_type = catalog
    article = Article.objects.create(author=author)
    version = create_draft_version(
        article,
        created_by=author,
        semester_discipline=semester_discipline,
        material_type=material_type,
        title=title,
        content=content,
    )
    return article, version


def create_pending_article(
    author: User,
    *,
    catalog: tuple | None = None,
    title: str = "Конспект лекций",
) -> tuple[Article, ArticleVersion]:
    """Создаёт статью с редакцией, отправленной на проверку."""
    article, version = create_article(author, catalog=catalog, title=title)
    return article, submit_for_review(version)


def create_published_article(
    author: User,
    moderator: User,
    *,
    catalog: tuple | None = None,
    title: str = "Конспект лекций",
) -> tuple[Article, ArticleVersion]:
    """Создаёт статью с опубликованной первой редакцией."""
    from apps.content.services import publish_version

    article, version = create_pending_article(author, catalog=catalog, title=title)
    return article, publish_version(version, moderator=moderator)
