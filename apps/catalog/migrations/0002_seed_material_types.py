"""Заполняет начальные типы материалов на новой базе."""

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
    material_types = apps.get_model("catalog", "MaterialType").objects.using(schema_editor.connection.alias)
    existing_names = set(material_types.values_list("name", flat=True))
    for slug, name in INITIAL_MATERIAL_TYPES:
        if name in existing_names or material_types.filter(slug=slug).exists():
            continue
        material_types.create(slug=slug, name=name, is_active=True)
        existing_names.add(name)


class Migration(migrations.Migration):
    dependencies = [("catalog", "0001_initial")]

    operations = [migrations.RunPython(create_material_types, migrations.RunPython.noop)]
