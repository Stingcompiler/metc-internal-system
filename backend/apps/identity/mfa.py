"""The second factor: time-based codes from an authenticator app, with recovery codes.

Setting it up takes two steps so a mistyped secret never locks anyone out: the
device is created unconfirmed, and only becomes the account's second factor
once the employee proves the app produces the right code.
"""

import hashlib
import secrets
from base64 import b32encode

from django.db import transaction
from django.utils import timezone
from django_otp.plugins.otp_totp.models import TOTPDevice

from apps.identity.models import RecoveryCode, User
from apps.identity.signals import security_event
from apps.kernel.errors import Conflict, InvalidInput, InvalidState

RECOVERY_CODE_COUNT = 8
# Letters and digits that are hard to confuse when read from paper.
RECOVERY_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"


def is_enabled(user: User) -> bool:
    return bool(TOTPDevice.objects.filter(user=user, confirmed=True).exists())


def _hash(code: str) -> str:
    normalised = code.replace("-", "").replace(" ", "").upper()
    return hashlib.sha256(normalised.encode()).hexdigest()


def _new_recovery_codes(user: User) -> list[str]:
    RecoveryCode.objects.filter(user=user).delete()
    codes = []
    for _ in range(RECOVERY_CODE_COUNT):
        raw = "".join(secrets.choice(RECOVERY_ALPHABET) for _ in range(10))
        codes.append(f"{raw[:5]}-{raw[5:]}")
    RecoveryCode.objects.bulk_create(
        [RecoveryCode(user=user, code_hash=_hash(code)) for code in codes]
    )
    return codes


@transaction.atomic
def begin_setup(user: User) -> dict[str, str]:
    """Create a pending device and return what the authenticator app needs."""
    if is_enabled(user):
        raise Conflict("MFA_ALREADY_ENABLED", "المصادقة الثنائية مفعّلة على حسابك.")
    TOTPDevice.objects.filter(user=user, confirmed=False).delete()
    device = TOTPDevice.objects.create(user=user, name="authenticator", confirmed=False)
    return {
        "secret": b32encode(device.bin_key).decode(),
        "otpauth_uri": device.config_url,
    }


@transaction.atomic
def confirm_setup(user: User, code: str) -> list[str]:
    """Turn the pending device on. Returns the recovery codes, shown this once."""
    device = TOTPDevice.objects.select_for_update().filter(user=user, confirmed=False).first()
    if device is None:
        raise InvalidState("MFA_SETUP_NOT_STARTED", "ابدأ إعداد المصادقة الثنائية أولاً.")
    if not device.verify_token(code.strip()):
        raise InvalidInput(
            "INVALID_MFA_CODE", "الرمز غير صحيح. تأكد من ساعة هاتفك وأدخل الرمز الظاهر الآن."
        )
    device.confirmed = True
    device.save(update_fields=["confirmed"])
    codes = _new_recovery_codes(user)
    security_event.send(
        sender=User,
        user=user,
        action="auth.mfa_enabled",
        summary=f"فعّل {user.full_name} المصادقة الثنائية",
    )
    return codes


@transaction.atomic
def verify(user: User, code: str) -> bool:
    """Check a sign-in code: the app's six digits, or an unused recovery code."""
    code = code.strip()
    device = TOTPDevice.objects.select_for_update().filter(user=user, confirmed=True).first()
    if device is None:
        return False
    if code.isdigit():
        return bool(device.verify_token(code))

    recovery = (
        RecoveryCode.objects.select_for_update()
        .filter(user=user, code_hash=_hash(code), used_at__isnull=True)
        .first()
    )
    if recovery is None:
        return False
    recovery.used_at = timezone.now()
    recovery.save(update_fields=["used_at"])
    security_event.send(
        sender=User,
        user=user,
        action="auth.recovery_code_used",
        summary=f"دخل {user.full_name} برمز استرداد",
    )
    return True


@transaction.atomic
def remove(user: User) -> None:
    """Drop the second factor and its recovery codes. The caller records who did it and why."""
    TOTPDevice.objects.filter(user=user).delete()
    RecoveryCode.objects.filter(user=user).delete()
