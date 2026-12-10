"""Модели учебного каталога.

Состав:
    * :class:`Semester` — семестр;
    * :class:`Discipline` — дисциплина (не привязана к одному семестру);
    * :class:`SemesterDiscipline` — связь «семестр — дисциплина»;
    * :class:`MaterialType` — тип учебного материала (лекции, семинары и т. д.).

Дисциплина может встречаться в нескольких семестрах: связь реализована
через промежуточную таблицу :class:`SemesterDiscipline` с уникальностью пары.
"""

from django.core.validators import MinValueValidator
from django.db import models


class Semester(models.Model):
    """Семестр учебной программы."""

    number = models.PositiveSmallIntegerField(
        "номер",
        unique=True,
        validators=[MinValueValidator(1)],
        help_text="Порядковый номер семестра, например 3.",
    )
    name = models.CharField(
        "название",
        max_length=100,
        help_text="Отображаемое название, например «3 семестр».",
    )
    is_active = models.BooleanField(
        "активен",
        default=True,
        help_text="Неактивные семестры скрываются из каталога.",
    )

    class Meta:
        verbose_name = "семестр"
        verbose_name_plural = "семестры"
        ordering = ("number",)
        constraints = [
            models.CheckConstraint(
                condition=models.Q(number__gte=1),
                name="semester_number_positive",
            ),
        ]
        indexes = [
            models.Index(fields=["is_active", "number"], name="semester_active_number_idx"),
        ]

    def __str__(self) -> str:
        return self.name


class Discipline(models.Model):
    """Учебная дисциплина.

    Одна дисциплина может встречаться в нескольких семестрах, поэтому прямой
    внешний ключ на семестр отсутствует.
    """

    name = models.CharField("название", max_length=255)
    slug = models.SlugField(
        "слаг",
        max_length=255,
        unique=True,
        help_text="Идентификатор в URL, например morfologiya.",
    )
    description = models.TextField(
        "описание",
        blank=True,
        help_text="Краткая аннотация дисциплины.",
    )
    is_active = models.BooleanField(
        "активна",
        default=True,
        help_text="Неактивные дисциплины скрываются из каталога.",
    )

    class Meta:
        verbose_name = "дисциплина"
        verbose_name_plural = "дисциплины"
        ordering = ("name",)
        indexes = [
            models.Index(fields=["is_active", "name"], name="discipline_active_name_idx"),
        ]

    def __str__(self) -> str:
        return self.name


class SemesterDiscipline(models.Model):
    """Связь семестра и дисциплины — единица привязки учебного материала."""

    semester = models.ForeignKey(
        "catalog.Semester",
        on_delete=models.PROTECT,
        related_name="discipline_links",
        verbose_name="семестр",
    )
    discipline = models.ForeignKey(
        "catalog.Discipline",
        on_delete=models.PROTECT,
        related_name="semester_links",
        verbose_name="дисциплина",
    )

    class Meta:
        verbose_name = "дисциплина семестра"
        verbose_name_plural = "дисциплины семестров"
        ordering = ("semester__number", "discipline__name")
        constraints = [
            models.UniqueConstraint(
                fields=["semester", "discipline"],
                name="uniq_semester_discipline",
            ),
        ]
        indexes = [
            models.Index(
                fields=["discipline", "semester"],
                name="semdisc_discipline_sem_idx",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.semester} — {self.discipline}"

    @property
    def full_name(self) -> str:
        """Заголовок вида «3 семестр — Морфология»."""
        return f"{self.semester.name} — {self.discipline.name}"


class MaterialTypeQuerySet(models.QuerySet):
    """Набор запросов для активных типов материалов."""

    def active(self) -> "MaterialTypeQuerySet":
        return self.filter(is_active=True)


class MaterialType(models.Model):
    """Тип учебного материала.

    Справочник редактируется администратором через панель Django Admin;
    начальный набор создаётся миграцией данных.
    """

    NUMBERED_SLUGS = ("lektsii", "seminary")

    name = models.CharField("название", max_length=100, unique=True)
    slug = models.SlugField("слаг", max_length=63, unique=True)
    is_active = models.BooleanField(
        "активен",
        default=True,
        help_text="Неактивные типы не предлагаются при публикации.",
    )

    objects = MaterialTypeQuerySet.as_manager()

    class Meta:
        verbose_name = "тип материала"
        verbose_name_plural = "типы материалов"
        ordering = ("name",)
        indexes = [
            models.Index(fields=["is_active", "name"], name="materialtype_active_name_idx"),
        ]

    def __str__(self) -> str:
        return self.name
