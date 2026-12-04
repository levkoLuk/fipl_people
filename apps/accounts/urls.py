"""URL-маршруты входа и профиля."""

from django.contrib.auth.views import LogoutView
from django.urls import path

from apps.accounts import views

app_name = "accounts"

urlpatterns = [
    path("login/", views.login_page, name="login"),
    path("google/login/", views.google_login, name="google_login"),
    path("google/callback/", views.google_callback, name="google_callback"),
    path("profile/", views.profile, name="profile"),
    path("logout/", LogoutView.as_view(), name="logout"),
]
