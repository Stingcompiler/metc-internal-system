"""The settings module must fail closed: a misconfigured server does not start."""

import os
import re
import subprocess
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
LONG_KEY = "test-only-key-0123456789abcdefghijklmnopqrstuvwxyz-0123456789"


def load_settings(**overrides: str) -> subprocess.CompletedProcess[str]:
    env = {
        name: value
        for name, value in os.environ.items()
        if not name.startswith("DJANGO_") and name != "DATABASE_URL"
    }
    env.update(overrides)
    return subprocess.run(
        [sys.executable, "-c", "import config.settings"],
        cwd=BACKEND,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def test_refuses_to_start_without_a_secret_key_outside_debug() -> None:
    result = load_settings()

    assert result.returncode != 0
    assert "DJANGO_SECRET_KEY" in result.stderr


def test_starts_in_debug_without_a_secret_key() -> None:
    assert load_settings(DJANGO_DEBUG="1").returncode == 0


def test_starts_in_production_with_a_secret_key() -> None:
    result = load_settings(DJANGO_SECRET_KEY=LONG_KEY, DJANGO_ALLOWED_HOSTS="example.org")

    assert result.returncode == 0, result.stderr


def test_refuses_a_short_secret_key_in_production() -> None:
    result = load_settings(DJANGO_SECRET_KEY="too-short", DJANGO_ALLOWED_HOSTS="example.org")

    assert result.returncode != 0
    assert "50 characters" in result.stderr


def test_passwords_are_hashed_with_argon2() -> None:
    from django.contrib.auth.hashers import make_password
    from django.test import override_settings

    with override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.Argon2PasswordHasher"]):
        assert make_password("a-long-passphrase").startswith("argon2")


def test_argon2_is_the_configured_first_hasher() -> None:
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "import config.settings as s; print(s.PASSWORD_HASHERS[0])",
        ],
        cwd=BACKEND,
        env={**os.environ, "DJANGO_DEBUG": "1"},
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.stdout.strip().endswith("Argon2PasswordHasher")


def test_refuses_a_database_that_is_not_postgresql() -> None:
    result = load_settings(DJANGO_DEBUG="1", DATABASE_URL="sqlite:///local.db")

    assert result.returncode != 0
    assert "PostgreSQL" in result.stderr


def conn_max_age(**overrides: str) -> str:
    env = {
        name: value
        for name, value in os.environ.items()
        if not name.startswith("DJANGO_") and name != "DATABASE_URL"
    }
    env.update(overrides)
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "import config.settings as s; print(s.DATABASES['default']['CONN_MAX_AGE'])",
        ],
        cwd=BACKEND,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    return result.stdout.strip()


def test_the_development_server_does_not_keep_database_connections() -> None:
    # runserver handles each request in a new thread, so a kept connection is
    # never reused: it stays open until PostgreSQL runs out of slots.
    assert conn_max_age(DJANGO_DEBUG="1") == "0"


def test_production_reuses_database_connections() -> None:
    assert conn_max_age(DJANGO_SECRET_KEY=LONG_KEY, DJANGO_ALLOWED_HOSTS="example.org") == "60"


def test_connection_lifetime_can_be_set_from_the_environment() -> None:
    assert conn_max_age(DJANGO_DEBUG="1", DJANGO_DB_CONN_MAX_AGE="30") == "30"


def _log_a_server_error(**overrides: str) -> subprocess.CompletedProcess[str]:
    """What Django does when a view raises: one error on django.request, with the request."""
    env = {
        name: value
        for name, value in os.environ.items()
        if not name.startswith("DJANGO_") and name != "DATABASE_URL"
    }
    env.update(overrides, DJANGO_SETTINGS_MODULE="config.settings")
    script = (
        "import django, logging\n"
        "from django.test import RequestFactory\n"
        "django.setup()\n"
        "request = RequestFactory().post('/api/v1/auth/login/?q=search-words',"
        " {'password': 'typed-passphrase'}, HTTP_AUTHORIZATION='Bearer carried-token',"
        " HTTP_COOKIE='metc_refresh=carried-cookie')\n"
        "try:\n"
        "    raise ValueError('the cause')\n"
        "except ValueError:\n"
        "    logging.getLogger('django.request').error("
        "'Internal Server Error: %s', request.path, exc_info=True,"
        " extra={'status_code': 500, 'request': request})\n"
    )
    return subprocess.run(
        [sys.executable, "-c", script],
        cwd=BACKEND,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def test_production_writes_a_server_error_where_the_operator_reads_it() -> None:
    result = _log_a_server_error(DJANGO_SECRET_KEY=LONG_KEY, DJANGO_ALLOWED_HOSTS="example.org")

    assert result.returncode == 0, result.stderr
    assert "Internal Server Error: /api/v1/auth/login/" in result.stderr
    assert "ValueError: the cause" in result.stderr


def test_the_error_log_carries_no_token_cookie_password_or_search_words() -> None:
    result = _log_a_server_error(DJANGO_SECRET_KEY=LONG_KEY, DJANGO_ALLOWED_HOSTS="example.org")

    written = result.stdout + result.stderr
    for secret in ("carried-token", "carried-cookie", "typed-passphrase", "search-words"):
        assert secret not in written


def _backend_environment() -> list[str]:
    """The names compose.yaml hands the backend container, read without a YAML library: the
    lines indented under the backend service's `environment:` until the next key at its level."""
    lines = (BACKEND.parent / "compose.yaml").read_text(encoding="utf-8").splitlines()
    start = lines.index("  backend:")
    names: list[str] = []
    inside = False
    for line in lines[start + 1 :]:
        if line.startswith("  ") and not line.startswith("    "):
            break
        if line.strip() == "environment:":
            inside = True
            continue
        if inside:
            if line.startswith("      ") and ":" in line and not line.lstrip().startswith("#"):
                names.append(line.strip().split(":", 1)[0])
            elif line.strip() and not line.lstrip().startswith("#"):
                inside = False
    return names


def test_every_switch_reaches_the_running_backend() -> None:
    """compose.yaml names the backend's variables one by one, so a FEATURE_* switch left off
    that list cannot be turned on in production: setting it in .env changes nothing. The
    dean's account was merged that way, and turning it on found it."""
    settings_text = (BACKEND / "config" / "settings.py").read_text(encoding="utf-8")
    switches = re.findall(r'env_bool\("(FEATURE_[A-Z_]+)"\)', settings_text)
    example = (BACKEND.parent / ".env.example").read_text(encoding="utf-8")
    assert switches, "settings.py reads no FEATURE_* switch: the pattern above is stale"
    passed = _backend_environment()
    assert "DJANGO_SECRET_KEY" in passed, "the compose.yaml reader above is stale"
    for switch in switches:
        assert switch in passed, f"compose.yaml does not hand {switch} to the backend"
        assert re.search(rf"^{switch}=", example, re.M), f".env.example does not name {switch}"
