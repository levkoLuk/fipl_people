from django.contrib.auth.views import LogoutView
from django.urls import path, reverse_lazy

from apps.accounts import signin, views

app_name = "accounts"

urlpatterns = [
    path("people/", views.people, name="people"),
    path("people/<int:pk>/", views.profile, name="profile"),
    path("people/<int:pk>/avatar/", views.avatar, name="avatar"),
    path("account/", views.dashboard, name="dashboard"),
    path("account/pending/", views.pending, name="pending"),
    path("account/approval-rejected/", views.approval_rejected, name="approval_rejected"),
    path("account/login/", signin.login_page, name="login"),
    path("account/logout/", LogoutView.as_view(next_page=reverse_lazy("home")), name="logout"),
    path("account/google/start/", signin.google_start, name="google_start"),
    path("account/google/callback/", signin.google_callback, name="google_callback"),
    path("account/profile/", views.profile_edit, name="profile_edit"),
    path("account/notifications/", views.notifications, name="notifications"),
    path("account/notifications/<int:pk>/read/", views.read_notification, name="read_notification"),
]
