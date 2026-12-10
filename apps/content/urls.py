from django.urls import path

from apps.content import author, views

app_name = "content"

urlpatterns = [
    path("mine/", author.library, name="library"),
    path("new/", author.new_material, name="new_material"),
    path("bulk/", author.bulk_new_materials, name="bulk_new_materials"),
    path("ai/suggest/", author.ai_suggest, name="ai_suggest"),
    path("<int:pk>/", views.material_detail, name="detail"),
    path("<int:pk>/files/<int:file_id>/", views.download_attachment, name="download"),
    path("<int:pk>/comments/new/", views.comment_create, name="comment_create"),
    path("<int:pk>/comments/<int:parent_id>/reply/", views.comment_create, name="comment_reply"),
    path("<int:pk>/edit/", author.workspace, name="workspace"),
    path("<int:pk>/edit/delete/", author.remove_material, name="remove_material"),
    path("<int:pk>/versions/<int:version_id>/", author.revision, name="revision"),
    path("<int:pk>/versions/<int:version_id>/edit/", author.edit_version, name="edit_version"),
    path("<int:pk>/versions/<int:version_id>/submit/", author.review_submit, name="review_submit"),
    path("<int:pk>/versions/<int:version_id>/files/<int:file_id>/", author.private_download, name="private_download"),
]
