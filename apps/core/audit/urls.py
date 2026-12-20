from django.urls import path

from . import views

app_name = "audit"
urlpatterns = [
    path("", views.index, name="index"),
    path("<int:pk>/", views.detail, name="detail"),
    path("admin/<int:pk>/", views.detail, {"legacy": True}, name="legacy-detail"),
]
