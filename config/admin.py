"""Служебная панель для администраторов и модераторов."""

from django.contrib.admin import AdminSite
from django.contrib.admin.apps import AdminConfig


class FiplAdminSite(AdminSite):
    site_header = "ФИПЛХАБ — управление сайтом"
    site_title = "ФИПЛХАБ"
    index_title = "Каталог, публикации и участники"

    def has_permission(self, request):
        from apps.accounts.roles import ROLE_ADMIN, ROLE_MODERATOR

        return super().has_permission(request) and (
            request.user.is_superuser or request.user.has_role(ROLE_ADMIN, ROLE_MODERATOR)
        )


class FiplAdminConfig(AdminConfig):
    default_site = "config.admin.FiplAdminSite"
