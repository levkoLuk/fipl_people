from django.urls import path

from apps.catalog import views

app_name = "catalog"

urlpatterns = [
    path("", views.catalog_home, name="catalog_home"),
    path("semesters/<int:number>/", views.semester_detail, name="semester_detail"),
    path(
        "semesters/<int:number>/<slug:slug>/",
        views.discipline_detail,
        name="semester_discipline",
    ),
    path("disciplines/", views.disciplines_list, name="disciplines_list"),
    path("disciplines/<slug:slug>/", views.discipline_detail, name="discipline_detail"),
    path("search/", views.search, name="search"),
]
