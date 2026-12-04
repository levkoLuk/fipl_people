"""Настройка панели администратора для учебного каталога."""

from django.contrib import admin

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
