"""Начальный набор типов учебных материалов.

Миграция данных идемпотентна: существующие записи не перезаписываются,
поэтому изменения, внесённые администратором, сохраняются при повторном
применении. Новые типы добавляются через панель администратора.
"""

from django.db import migrations

INITIAL_MATERIAL_TYPES = (
    ("lektsii", "Лекции"),
    ("seminary", "Семинары"),
    ("domashnie-zadaniya", "Домашние задания"),
    ("kollokviumy", "Коллоквиумы"),
    ("ekzamenatsionnye-bilety", "Экзаменационные билеты"),
    ("kontrolnye-raboty", "Контрольные работы"),
    ("uchebniki", "Учебники"),
    ("dopolnitelnaya-literatura", "Дополнительная литература"),
    ("prochee", "Прочее"),
)


def create_material_types(apps, schema_editor):
    MaterialType = apps.get_model("catalog", "MaterialType")
    existing_names = set(MaterialType.objects.values_list("name", flat=True))
    for slug, name in INITIAL_MATERIAL_TYPES:
        if MaterialType.objects.filter(slug=slug).exists():
            continue
        if name in existing_names:
            # Тип с таким названием уже создан с другим слагом.
            continue
        MaterialType.objects.create(slug=slug, name=name, is_active=True)
        existing_names.add(name)


def remove_material_types(apps, schema_editor):
    MaterialType = apps.get_model("catalog", "MaterialType")
    slugs = [slug for slug, _ in INITIAL_MATERIAL_TYPES]
    for material_type in MaterialType.objects.filter(slug__in=slugs):
        if not material_type.versions.exists():
            material_type.delete()


class Migration(migrations.Migration):
    dependencies = [
        ("catalog", "0001_initial"),
    ]

    operations = [
        migrations.RunPython(create_material_types, remove_material_types),
    ]
