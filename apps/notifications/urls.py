from django.urls import path

from . import views


app_name = "notifications"

urlpatterns = [
    path("", views.feed, name="feed"),
    path("read-all/", views.mark_read, name="mark-all-read"),
    path("<int:pk>/read/", views.mark_read, name="mark-read"),
    path("<int:pk>/open/", views.open_notification, name="open"),
]
