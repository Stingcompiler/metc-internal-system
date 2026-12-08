"""The server's request time is long enough for the work that runs inside one request."""

import runpy
from pathlib import Path

CONFIG = Path(__file__).resolve().parent.parent / "gunicorn.conf.py"

# The permit batch for 3,000 students took 36 s on a developer's machine (phase 8). The
# server may be slower: a request gets three times that before its worker is killed.
BATCH_AT_COLLEGE_SIZE = 36


def test_a_request_outlasts_the_permit_batch_at_the_college_s_size() -> None:
    settings = runpy.run_path(str(CONFIG))
    assert settings["timeout"] >= 3 * BATCH_AT_COLLEGE_SIZE
    assert settings["bind"] == "0.0.0.0:8000"


def test_the_access_log_keeps_no_search_text() -> None:
    """F-042: a list's search is a student's name or number; the log keeps neither."""
    settings = runpy.run_path(str(CONFIG))
    # Gunicorn's own format logs the whole request line, query and all: it must be replaced.
    line = settings["access_log_format"]
    # %(r)s is the request line with its query, %(q)s the query, %(f)s the page it came from.
    for atom in ("%(r)s", "%(q)s", "%(f)s", "%({"):
        assert atom not in line
    assert "%(U)s" in line, "The path is still logged, without its query."
