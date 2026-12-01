
"""URL configuration for university management."""

from django.urls import path

from apps.university.views import (
    UniversityCreateView,
    UniversityListView,
    UniversityStatusView,
    UniversityUpdateView,
    UniversityDeleteView,
)


app_name = "university"


urlpatterns = [
    path(
        "",
        UniversityListView.as_view(),
        name="university-list",
    ),
    path(
        "new/",
        UniversityCreateView.as_view(),
        name="university-create",
    ),
    path(
        "<int:pk>/edit/",
        UniversityUpdateView.as_view(),
        name="university-update",
    ),
    path(
        "<int:pk>/activate/",
        UniversityStatusView.as_view(action="activate"),
        name="university-activate",
    ),
    path(
        "<int:pk>/deactivate/",
        UniversityStatusView.as_view(action="deactivate"),
        name="university-deactivate",
    ),
    path(
        "<int:pk>/delete/",
        UniversityDeleteView.as_view(),
        name="university-delete",
    ),
]
