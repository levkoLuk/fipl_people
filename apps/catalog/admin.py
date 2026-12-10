"""Настройка панели администратора для учебного каталога."""

from django.contrib import admin, messages
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.shortcuts import redirect, render
from django.urls import path, reverse

from apps.catalog.models import Discipline, MaterialType, Semester, SemesterDiscipline
from apps.notifications.models import AuditLog
from apps.notifications.services import record_audit


class CatalogAuditMixin:
    """Фиксирует изменения справочников каталога в журнале действий."""

    def _audit(self, request, obj, *, change: bool) -> None:
        record_audit(
            actor=getattr(request, "user", None),
            action=AuditLog.Action.CATALOG_CHANGED,
            obj=obj,
            details={
                "model": obj._meta.label_lower,
                "operation": "change" if change else "add",
                "label": str(obj),
            },
        )

    def save_model(self, request, obj, form, change) -> None:
        super().save_model(request, obj, form, change)
        self._audit(request, obj, change=change)

    def delete_model(self, request, obj) -> None:
        details = {"model": obj._meta.label_lower, "operation": "delete", "label": str(obj)}
        super().delete_model(request, obj)
        record_audit(
            actor=getattr(request, "user", None),
            action=AuditLog.Action.CATALOG_CHANGED,
            object_type=details["model"],
            object_id=obj.pk,
            details=details,
        )


@admin.register(Semester)
class SemesterAdmin(CatalogAuditMixin, admin.ModelAdmin):
    list_display = ("number", "name", "is_active", "materials_count")
    list_editable = ("is_active",)
    list_filter = ("is_active",)
    search_fields = ("name",)
    ordering = ("number",)

    @admin.display(description="материалов")
    def materials_count(self, obj: Semester) -> int:
        return SemesterDiscipline.objects.filter(semester=obj).count()


@admin.register(Discipline)
class DisciplineAdmin(CatalogAuditMixin, admin.ModelAdmin):
    list_display = ("name", "slug", "is_active", "semesters_display")
    list_editable = ("is_active",)
    list_filter = ("is_active",)
    search_fields = ("name", "slug", "description")
    prepopulated_fields = {"slug": ("name",)}
    ordering = ("name",)

    @admin.display(description="семестры")
    def semesters_display(self, obj: Discipline) -> str:
        numbers = sorted(
            obj.semester_links.values_list("semester__number", flat=True)
        )
        return ", ".join(str(number) for number in numbers) or "—"


@admin.register(SemesterDiscipline)
class SemesterDisciplineAdmin(CatalogAuditMixin, admin.ModelAdmin):
    list_display = ("semester", "discipline", "versions_count")
    list_filter = ("semester", "discipline")
    search_fields = ("discipline__name", "semester__name")
    list_select_related = ("semester", "discipline")
    autocomplete_fields = ("semester", "discipline")
    change_list_template = "admin/catalog/semesterdiscipline/change_list.html"

    def get_urls(self):
        urls = super().get_urls()
        custom = [
            path(
                "matrix/",
                self.admin_site.admin_view(self.matrix_view),
                name="catalog_semesterdiscipline_matrix",
            ),
        ]
        return custom + urls

    @staticmethod
    def _selected_cells(values):
        """Разбирает значения чекбоксов вида ``<discipline_id>:<semester_id>``."""
        selected = set()
        for raw in values:
            try:
                discipline_id, semester_id = (int(part) for part in raw.split(":", 1))
            except (AttributeError, TypeError, ValueError):
                continue
            selected.add((semester_id, discipline_id))
        return selected

    def matrix_view(self, request):
        """Матрица «дисциплины × семестры»: отметка включает и выключает связи.

        Снятая отметка удаляет связь, только если на неё ещё нет редакций
        материалов: ``ArticleVersion.semester_discipline`` защищён ``PROTECT``.
        Связи с материалами остаются и показываются в предупреждении.
        """
        if not self.has_change_permission(request):
            raise PermissionDenied

        disciplines = list(Discipline.objects.order_by("name"))
        semesters = list(Semester.objects.order_by("number"))
        existing = {
            (link.semester_id, link.discipline_id): link
            for link in SemesterDiscipline.objects.all()
        }
        with_versions = set(
            SemesterDiscipline.objects.filter(versions__isnull=False)
            .values_list("semester_id", "discipline_id")
            .distinct()
        )
        discipline_by_pk = {discipline.pk: discipline for discipline in disciplines}
        semester_by_pk = {semester.pk: semester for semester in semesters}
        can_add = self.has_add_permission(request)
        can_delete = self.has_delete_permission(request)

        if request.method == "POST":
            selected = {
                pair
                for pair in self._selected_cells(request.POST.getlist("cell"))
                if pair[0] in semester_by_pk and pair[1] in discipline_by_pk
            }
            to_add = selected - set(existing)
            to_remove = set(existing) - selected

            added_labels = []
            removed_links = []
            blocked_links = []
            with transaction.atomic():
                if can_add and to_add:
                    SemesterDiscipline.objects.bulk_create(
                        [
                            SemesterDiscipline(
                                semester_id=semester_id, discipline_id=discipline_id
                            )
                            for semester_id, discipline_id in sorted(to_add)
                        ],
                        ignore_conflicts=True,
                    )
                    added_labels = [
                        f"{semester_by_pk[semester_id]} — {discipline_by_pk[discipline_id]}"
                        for semester_id, discipline_id in sorted(to_add)
                    ]
                if can_delete:
                    for pair in sorted(to_remove):
                        link = existing[pair]
                        if pair in with_versions:
                            blocked_links.append(link)
                        else:
                            removed_links.append(link)
                    for link in removed_links:
                        link.delete()
                else:
                    blocked_links = [existing[pair] for pair in sorted(to_remove)]

            if added_labels or removed_links or blocked_links:
                record_audit(
                    actor=request.user,
                    action=AuditLog.Action.CATALOG_CHANGED,
                    object_type="catalog.semesterdiscipline",
                    details={
                        "operation": "bulk_matrix",
                        "added": added_labels,
                        "removed": [str(link) for link in removed_links],
                        "blocked": [str(link) for link in blocked_links],
                    },
                )

            if added_labels:
                messages.success(request, f"Добавлено связей: {len(added_labels)}.")
            if removed_links:
                messages.success(request, f"Удалено связей: {len(removed_links)}.")
            if blocked_links:
                messages.warning(
                    request,
                    "Не удалено связей с материалами: "
                    + ", ".join(str(link) for link in blocked_links)
                    + ".",
                )
            if not (added_labels or removed_links or blocked_links):
                messages.info(request, "Изменений нет.")
            return redirect(reverse("admin:catalog_semesterdiscipline_matrix"))

        rows = []
        for discipline in disciplines:
            cells = []
            for semester in semesters:
                pair = (semester.pk, discipline.pk)
                cells.append(
                    {
                        "value": f"{discipline.pk}:{semester.pk}",
                        "checked": pair in existing,
                        "has_versions": pair in with_versions,
                    }
                )
            rows.append({"discipline": discipline, "cells": cells})

        context = {
            **self.admin_site.each_context(request),
            "title": "Массовое редактирование связей «семестр — дисциплина»",
            "opts": self.model._meta,
            "rows": rows,
            "semesters": semesters,
            "can_add": can_add,
            "can_delete": can_delete,
        }
        return render(
            request, "admin/catalog/semesterdiscipline/matrix.html", context
        )

    @admin.display(description="редакций")
    def versions_count(self, obj: SemesterDiscipline) -> int:
        return obj.versions.count()


@admin.register(MaterialType)
class MaterialTypeAdmin(CatalogAuditMixin, admin.ModelAdmin):
    list_display = ("name", "slug", "is_active", "versions_count")
    list_editable = ("is_active",)
    list_filter = ("is_active",)
    search_fields = ("name", "slug")
    prepopulated_fields = {"slug": ("name",)}

    @admin.display(description="редакций")
    def versions_count(self, obj: MaterialType) -> int:
        return obj.versions.count()
