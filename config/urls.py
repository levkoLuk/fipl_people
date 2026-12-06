"""Публичные страницы и административная панель ФИПЛХАБа."""

from django.contrib import admin
from django.urls import include, path
from django.views.generic import TemplateView

from apps.catalog.views import home
from config.health import readiness

urlpatterns = [
    path("_ops/ready/", readiness, name="readiness"),
    path("", home, name="home"),
    path("about/", TemplateView.as_view(template_name="about.html"), name="about"),
    path("", include("apps.accounts.urls")),
    path("catalog/", include("apps.catalog.urls")),
    path("materials/", include("apps.content.urls")),
    path("", include("apps.moderation.urls")),
    path("admin/", admin.site.urls),
]
