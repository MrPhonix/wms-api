from django.contrib import admin
from django.urls import include, path

from core.views import health

urlpatterns = [
    path("", health),
    path("admin/", admin.site.urls),
    path("health/", health),
    path("api/", include("core.urls")),
]