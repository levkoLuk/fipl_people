"""URL-конфигурация проекта FIPLPEOPLE.RU.

Сейчас доступны административная панель Django и вход через Google.
Публичные страницы каталога и REST API появятся на следующих этапах.
"""

from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    path("admin/", admin.site.urls),
    path("accounts/", include("apps.accounts.urls")),
]
