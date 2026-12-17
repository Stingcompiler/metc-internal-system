"""Checks a running stack from outside, as a browser sees it, after a deploy or in CI.

    python3 ops/smoke.py https://internal-access.metc.edu.sd
    python3 ops/smoke.py https://localhost --insecure     (Caddy's own certificate, in CI)

Standard library only. Exits non-zero with every problem named.
"""

import json
import ssl
import sys
import urllib.error
import urllib.request
from pathlib import Path

HEADERS = json.loads((Path(__file__).parent / "security-headers.json").read_text(encoding="utf-8"))


def main(base: str, *, insecure: bool) -> list[str]:
    context = ssl.create_default_context()
    if insecure:
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
    problems: list[str] = []

    def ask(
        path: str, *, data: bytes | None = None, origin: bool = False
    ) -> tuple[int, dict[str, str], bytes]:
        # The address is the operator's, and https:// only (checked below).
        request = urllib.request.Request(base + path, data=data)  # noqa: S310
        if data is not None:
            request.add_header("Content-Type", "application/json")
            request.add_header("X-Requested-With", "XMLHttpRequest")
        if origin:
            request.add_header("Origin", base)
        try:
            with urllib.request.urlopen(request, context=context, timeout=10) as answer:  # noqa: S310
                return answer.status, dict(answer.headers), answer.read()
        except urllib.error.HTTPError as answer:
            return answer.code, dict(answer.headers), answer.read()

    status, _, body = ask("/api/v1/health/")
    if status != 200 or json.loads(body).get("database") != "ok":
        problems.append(f"health: {status} {body[:200]!r}")

    for path in ("/", "/students"):
        status, headers, body = ask(path)
        if status != 200 or b'<div id="root">' not in body:
            problems.append(f"{path}: {status}, not the interface")
        for name, value in HEADERS.items():
            if headers.get(name) != value:
                problems.append(f"{path}: {name} is {headers.get(name)!r}, not {value!r}")
        if headers.get("Cache-Control") != "no-cache":
            problems.append(f"{path}: Cache-Control is {headers.get('Cache-Control')!r}")
        if "Server" in headers:
            problems.append(f"{path}: names its server, {headers['Server']!r}")

    status, headers, body = ask("/api/v1/auth/me/")
    if status != 401 or not headers.get("Content-Type", "").startswith("application/json"):
        problems.append(f"/api/v1/auth/me/ without a session: {status} {body[:200]!r}")

    # A sign-in from the page itself reaches the password check: no CSRF or host refusal.
    wrong = json.dumps({"email": "nobody@example.org", "password": "not-a-password"}).encode()
    status, _, body = ask("/api/v1/auth/login/", data=wrong, origin=True)
    if status not in (400, 401):
        problems.append(f"sign-in with a wrong password: {status} {body[:200]!r}")
    return problems


if __name__ == "__main__":
    address = sys.argv[1].rstrip("/")
    if not address.startswith("https://"):
        sys.exit("smoke: the address is https://<domain>")
    found = main(address, insecure="--insecure" in sys.argv[2:])
    for problem in found:
        sys.stderr.write(f"smoke: {problem}\n")
    sys.stdout.write("smoke: passed\n" if not found else f"smoke: {len(found)} problems\n")
    sys.exit(1 if found else 0)
