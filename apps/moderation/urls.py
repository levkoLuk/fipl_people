from django.urls import path

from apps.moderation import approvals, views

app_name = "moderation"

urlpatterns = [
    path("moderation/approvals/", approvals.approvals, name="approvals"),
    path("feedback/", views.feedback, name="feedback"),
    path("reports/materials/<int:pk>/", views.report_create, name="report_material"),
    path("reports/materials/<int:pk>/comments/<int:comment_id>/", views.report_create, name="report_comment"),
]
