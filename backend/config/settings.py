"""Settings for the METC internal system.

Everything environment-specific comes from environment variables, so the same
image runs locally, in the trial environment and in production.
"""

import os
from datetime import timedelta
from pathlib import Path

import dj_database_url
from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent


def env_bool(name: str, default: bool = False) -> bool:
    return os.environ.get(name, str(default)).strip().lower() in {"1", "true", "yes", "on"}


def env_list(name: str, default: str = "") -> list[str]:
    return [item.strip() for item in os.environ.get(name, default).split(",") if item.strip()]


DEBUG = env_bool("DJANGO_DEBUG")

# Priced add-ons, off until contracted. The dean's own account (approving spending in the
# system rather than on paper) is not built: until it is, the dean role is not granted.
FEATURE_DEAN_APPROVAL = env_bool("FEATURE_DEAN_APPROVAL")
# The developer's decision of 2026-12-09, for a while: the system administrator grants a role
# directly, without a role approver, and the role approver's decisions are suspended. The two
# sensitive roles still wait for an approver. Off, every grant is approved by someone else.
FEATURE_DIRECT_GRANTS = env_bool("FEATURE_DIRECT_GRANTS")

SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "")
if not SECRET_KEY:
    if not DEBUG:
        raise ImproperlyConfigured("DJANGO_SECRET_KEY is required when DJANGO_DEBUG is off.")
    SECRET_KEY = "dev-only-not-a-secret-0123456789abcdefghijklmnopqrstuvwxyz"  # noqa: S105
elif len(SECRET_KEY) < 50:
    raise ImproperlyConfigured("DJANGO_SECRET_KEY must be at least 50 characters long.")

ALLOWED_HOSTS = env_list("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1" if DEBUG else "")

INSTALLED_APPS = [
    "django.contrib.contenttypes",
    "django.contrib.auth",
    "rest_framework",
    "rest_framework_simplejwt",
    "rest_framework_simplejwt.token_blacklist",
    "drf_spectacular",
    "django_otp",
    "django_otp.plugins.otp_totp",
    "apps.identity",
    "apps.audit",
    "apps.treasury",
    "apps.college",
    "apps.access",
    "apps.students",
    "apps.fees",
    "apps.permits",
    "apps.payments",
    "apps.expenses",
    "apps.certificates",
    "apps.imports",
    "apps.rosters",
    "apps.reports",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "apps.kernel.middleware.RefuseNullBytes",
    "apps.kernel.middleware.RefuseHugeBodies",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

X_FRAME_OPTIONS = "DENY"

# The import template is the largest body a command takes, and its command stops at 5 MB.
MAX_REQUEST_BYTES = 8 * 1024 * 1024

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"

# PostgreSQL only: money rules rely on its locks, constraints and partial indexes.
#
# A connection is kept between requests only where a worker lives long enough to
# reuse it. The development server handles each request in a new thread, so a kept
# connection is never reused and stays open until PostgreSQL has no slots left.
DATABASES = {
    "default": dj_database_url.parse(
        os.environ.get("DATABASE_URL", "postgres:///metc_dev"),
        conn_max_age=int(os.environ.get("DJANGO_DB_CONN_MAX_AGE", "0" if DEBUG else "60")),
    )
}
if DATABASES["default"].get("ENGINE") != "django.db.backends.postgresql":
    raise ImproperlyConfigured("DATABASE_URL must point to PostgreSQL.")

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
AUTH_USER_MODEL = "identity.User"

PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.Argon2PasswordHasher",
    # Kept so hashes created before Argon2 still verify and are upgraded on sign-in.
    "django.contrib.auth.hashers.PBKDF2PasswordHasher",
]

# A password setup code stays valid for one day.
PASSWORD_RESET_TIMEOUT = 60 * 60 * 24

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
        "OPTIONS": {"min_length": 10},
    },
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

# Stored in UTC, shown in Khartoum time. The business day is a separate field.
LANGUAGE_CODE = "ar"
TIME_ZONE = "Africa/Khartoum"
USE_I18N = True
USE_TZ = True

REST_FRAMEWORK = {
    # Nothing is open by default; a view must opt out explicitly.
    "DEFAULT_PERMISSION_CLASSES": ["apps.access.permissions.SignedInWithSecondFactorWhereRequired"],
    "DEFAULT_AUTHENTICATION_CLASSES": ["apps.identity.authentication.SessionJWTAuthentication"],
    "EXCEPTION_HANDLER": "apps.kernel.api.exception_handler",
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "DEFAULT_PAGINATION_CLASS": "apps.kernel.api.BoundedPagination",
    "PAGE_SIZE": 50,
    # A coarse limit per network address; the per-account lockout is in identity.services.
    # How many proxies stand in front: Caddy alone on the college's server, none in
    # development. With one, the client's address is the last the proxy appended to
    # X-Forwarded-For; whatever the client wrote before it is ignored.
    "NUM_PROXIES": int(os.environ.get("DJANGO_NUM_PROXIES", "0" if DEBUG else "1")),
    "DEFAULT_THROTTLE_RATES": {"login": os.environ.get("DJANGO_LOGIN_RATE", "30/min")},
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_PARSER_CLASSES": ["rest_framework.parsers.JSONParser"],
    "UNAUTHENTICATED_USER": None,
    # Amounts travel as strings, never as floats.
    "COERCE_DECIMAL_TO_STRING": True,
}

# Sessions. Roles are not in the token: each command reads assignments from the database.
SIMPLE_JWT = {
    "ACCESS_TOKEN_LIFETIME": timedelta(minutes=int(os.environ.get("DJANGO_ACCESS_MINUTES", "10"))),
    "REFRESH_TOKEN_LIFETIME": timedelta(hours=int(os.environ.get("DJANGO_REFRESH_HOURS", "12"))),
    "ROTATE_REFRESH_TOKENS": True,
    "BLACKLIST_AFTER_ROTATION": True,
    # A password change ends every session opened before it.
    "CHECK_REVOKE_TOKEN": True,
    "UPDATE_LAST_LOGIN": False,
}
# How long a just-exchanged refresh token is still accepted, in case its replacement was
# lost on a weak connection. Zero turns the grace off.
REFRESH_REUSE_GRACE_SECONDS = int(os.environ.get("DJANGO_REFRESH_GRACE_SECONDS", "30"))
# Second factor for privileged roles: time-based codes from an authenticator app.
OTP_TOTP_ISSUER = "METC"
# Brute force is stopped by the sign-in lockout, which counts wrong codes too.
OTP_TOTP_THROTTLE_FACTOR = 0

REFRESH_COOKIE_NAME = "metc_refresh"
REFRESH_COOKIE_PATH = "/api/v1/auth/"
REFRESH_COOKIE_SECURE = not DEBUG

SPECTACULAR_SETTINGS = {
    "TITLE": "METC internal system API",
    "VERSION": "1",
    "SERVE_INCLUDE_SCHEMA": False,
    "SCHEMA_PATH_PREFIX": "/api/v1",
    # A status shown by more than one serializer gets its name here, so the
    # generated types do not depend on which serializer was met first.
    "ENUM_NAME_OVERRIDES": {
        "YearStatusEnum": "apps.college.models.AcademicYear.Status",
        "PermitKindEnum": "apps.permits.models.Permit.Kind",
        "PermitBatchStatusEnum": "apps.permits.models.PermitBatch.Status",
        "RegistrationKindEnum": "apps.students.models.TermRegistration.Kind",
        "StateEnum": "apps.permits.api.STATES",
        "DecisionKindEnum": "apps.students.models.StatusDecision.Kind",
        "DecisionStateEnum": "apps.students.models.StatusDecision.State",
        "SourceEnum": "apps.payments.models.Receipt.Source",
        "ExpenseSourceEnum": "apps.expenses.models.ExpenseRequest.Source",
        "CertificateRequestStatusEnum": "apps.certificates.models.CertificateRequest.Status",
        "OfficeEnum": "apps.certificates.models.Office",
        "EmergencyReceiptOutcomeEnum": "apps.payments.models.EmergencyReceipt.Outcome",
        "EmergencyDecisionOutcomeEnum": "apps.payments.models.EmergencyDecision.Outcome",
        "EmergencyReviewEnum": "apps.payments.api.REVIEWS",
        "CashCountKindEnum": "apps.treasury.models.CashCount.Kind",
        "DuesReviewOutcomeEnum": "apps.certificates.models.DuesReview.Outcome",
        "MovedKindEnum": "apps.reports.services.MOVED_KINDS",
        "ImportBatchStatusEnum": "apps.imports.models.ImportBatch.Status",
        "RosterStatusEnum": "apps.rosters.models.Roster.Status",
        "RosterKindEnum": "apps.rosters.models.Roster.Kind",
        "RosterRowOutcomeEnum": "apps.rosters.models.RosterRow.Outcome",
    },
}

# The deploy script and the reverse proxy probe health over plain HTTP on the
# server itself, so this one path is not redirected to HTTPS.
SECURE_REDIRECT_EXEMPT = [r"^api/v1/health/$"]

if not DEBUG:
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SECURE_SSL_REDIRECT = env_bool("DJANGO_SECURE_SSL_REDIRECT", True)
    SECURE_HSTS_SECONDS = 60 * 60 * 24 * 30
    SECURE_HSTS_INCLUDE_SUBDOMAINS = env_bool("DJANGO_HSTS_INCLUDE_SUBDOMAINS")
    SECURE_CONTENT_TYPE_NOSNIFF = True
    CSRF_COOKIE_SECURE = True
    SESSION_COOKIE_SECURE = True

# Whether HSTS covers every subdomain, and preloading, depend on what else the
# college serves from its domain. Decided when hosting is chosen, not here.
SILENCED_SYSTEM_CHECKS = ["security.W005", "security.W021"]

# A server error is written to the container's output, where `docker compose logs`
# and journald keep it. Django's default outside debug is mail to ADMINS, and there
# are none, so an error left no trace. The line carries the path and the traceback:
# never the query string, the headers, the cookies or the body.
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "plain": {"format": "%(asctime)s %(levelname)s %(name)s %(message)s"},
    },
    "handlers": {
        "stderr": {"class": "logging.StreamHandler", "formatter": "plain"},
    },
    "loggers": {
        "django": {
            "handlers": ["stderr"],
            "level": "INFO" if DEBUG else "WARNING",
            "propagate": False,
        },
    },
}
