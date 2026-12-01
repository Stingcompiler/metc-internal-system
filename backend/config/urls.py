from django.urls import include, path

from apps.access import api as access_api
from apps.identity import api as identity_api
from config.health import health

api_v1 = [
    path("health/", health, name="health"),
    path("auth/login/", identity_api.LoginView.as_view(), name="auth-login"),
    path("auth/refresh/", identity_api.RefreshView.as_view(), name="auth-refresh"),
    path("auth/logout/", identity_api.LogoutView.as_view(), name="auth-logout"),
    path("auth/me/", access_api.MeView.as_view(), name="auth-me"),
    path("auth/me/theme/", identity_api.ThemeView.as_view(), name="auth-theme"),
    path("college/departments/", access_api.DepartmentListView.as_view(), name="departments"),
    path(
        "college/departments/<int:pk>/",
        access_api.DepartmentDetailView.as_view(),
        name="department",
    ),
    path("access/assignments/", access_api.AssignmentListView.as_view(), name="assignments"),
    path(
        "access/assignments/<int:pk>/revoke/",
        access_api.AssignmentRevokeView.as_view(),
        name="assignment-revoke",
    ),
    path(
        "access/grant-requests/",
        access_api.GrantRequestListCreateView.as_view(),
        name="grant-requests",
    ),
    path(
        "access/grant-requests/<int:pk>/approve/",
        access_api.GrantRequestApproveView.as_view(),
        name="grant-request-approve",
    ),
    path(
        "access/grant-requests/<int:pk>/reject/",
        access_api.GrantRequestRejectView.as_view(),
        name="grant-request-reject",
    ),
    path(
        "access/grant-requests/<int:pk>/cancel/",
        access_api.GrantRequestCancelView.as_view(),
        name="grant-request-cancel",
    ),
]

urlpatterns = [
    path("api/v1/", include((api_v1, "api"), namespace="v1")),
]
