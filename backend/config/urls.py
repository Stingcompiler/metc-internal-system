from django.urls import include, path

from config.health import health

api_v1 = [
    path("health/", health, name="health"),
]

urlpatterns = [
    path("api/v1/", include((api_v1, "api"), namespace="v1")),
]
