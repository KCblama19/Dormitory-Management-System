from django.urls import path

from .views import workspace

app_name = "reports"

urlpatterns = [
    path("", workspace, name="index"),
    path("<slug:key>/", workspace, name="report"),
]
