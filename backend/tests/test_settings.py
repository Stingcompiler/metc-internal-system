"""The settings module must fail closed: a misconfigured server does not start."""

import os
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


def test_refuses_a_database_that_is_not_postgresql() -> None:
    result = load_settings(DJANGO_DEBUG="1", DATABASE_URL="sqlite:///local.db")

    assert result.returncode != 0
    assert "PostgreSQL" in result.stderr
