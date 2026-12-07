"""Phase 4 one-off checks, each inside a transaction that is rolled back.

An administrator taking over the role approver (F-035), a reactivated account whose old
session cookie works again (F-034), and digit-like query values (F-038).

    createdb -T metc_review_load metc_review_scope
    cd backend && DJANGO_DEBUG=1 DATABASE_URL=postgres:///metc_review_scope \\
        uv run python manage.py shell < ../docs/review/tools/accounts.py
"""

import secrets
from django.db import transaction
from django.test import RequestFactory
from rest_framework.test import APIClient
from apps.identity.models import User
from apps.identity import services as ident, mfa
from apps.access import accounts, policy
from apps.access.models import Role

rf = RequestFactory()
users = list(User.objects.filter(is_active=True))
def holder(code, skip=()):
    return next(u for u in users if policy.has_role(u, code) and u.pk not in skip)

with transaction.atomic():
    admin = holder(Role.SYSTEM_ADMIN)
    approver_code = next(c for c in dir(Role) if "APPROV" in c)
    approver = holder(getattr(Role, approver_code), skip={admin.pk})
    print("S-01 admin", admin.email, "target", approver.email, approver_code, "mfa on:", mfa.is_enabled(approver))
    try:
        code = accounts.issue_password_setup_code(actor=admin, user_id=approver.pk)
    except Exception as refused:
        print("S-01 refused:", getattr(refused, "code", type(refused).__name__))
    else:
        pw_taken = secrets.token_urlsafe(24)
        accounts.set_password_with_code(email=approver.email, code=code, password=pw_taken)
        if mfa.is_enabled(approver):
            accounts.reset_second_factor(actor=admin, user_id=approver.pk, reason="review")
        u, tok = ident.sign_in(email=approver.email, password=pw_taken, request=rf.post("/"))
        print("S-01 TAKEN OVER: signed in as", u.email, "with no second factor")
    pw = secrets.token_urlsafe(24)

    # S-07 reactivation revives a session
    other_admin = holder(Role.SYSTEM_ADMIN, skip={admin.pk}) if sum(policy.has_role(x, Role.SYSTEM_ADMIN) for x in users) > 1 else None
    victim = next(x for x in users if x.pk not in {admin.pk, approver.pk} and not policy.has_role(x, Role.SYSTEM_ADMIN))
    victim.set_password(pw); victim.save()
    for d in list(getattr(victim, "totpdevice_set", [] ).all()) if hasattr(victim, "totpdevice_set") else []: d.delete()
    try:
        if mfa.is_enabled(victim): mfa.remove(victim)
        _, rt = ident.sign_in(email=victim.email, password=pw, request=rf.post("/"))
        raw = str(rt)
        accounts.deactivate_account(actor=admin, user_id=victim.pk, reason="review")
        try: ident.rotate_session(raw); print("S-07 deactivated: rotation ACCEPTED")
        except Exception as e: print("S-07 deactivated: rotation refused", type(e).__name__)
        accounts.activate_account(actor=admin, user_id=victim.pk)
        try: ident.rotate_session(raw); print("S-07 reactivated: old cookie ACCEPTED")
        except Exception as e: print("S-07 reactivated: old cookie refused", type(e).__name__, getattr(e, "code", ""))
    except Exception as e:
        print("S-07 not run:", type(e).__name__, e)

    transaction.set_rollback(True)
print("rolled back")

client = APIClient(raise_request_exception=False, HTTP_HOST="localhost")
client.force_authenticate(next(x for x in User.objects.filter(is_active=True) if x.email.startswith("chief")))
for path in ("/api/v1/students/?department=\u00b2", "/api/v1/access/assignments/?user=\u00b2"):
    print("F-038", path.encode("unicode_escape").decode(), client.get(path).status_code)
