from django.contrib import admin
from django.urls import path, include

from .views import update_server

urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/", include("api.urls")),
    path("update_server/", update_server, name="update_server"),
]
