"""Print the current second-factor code of a seeded account, for manual trials."""

import time
from typing import Any

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError, CommandParser
from django_otp.oath import TOTP
from django_otp.plugins.otp_totp.models import TOTPDevice


class Command(BaseCommand):
    help = "يطبع رمز المصادقة الحالي لحساب تجريبي. يعمل في وضع التطوير فقط."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("email")

    def handle(self, *args: Any, **options: Any) -> None:
        if not settings.DEBUG:
            raise CommandError("هذا الأمر للتطوير فقط، ولا يعمل دون DJANGO_DEBUG.")
        device = TOTPDevice.objects.filter(user__email=options["email"], confirmed=True).first()
        if device is None:
            raise CommandError("لا عامل ثانٍ مفعّلاً لهذا الحساب.")
        totp = TOTP(device.bin_key, device.step, device.t0, device.digits, device.drift)
        totp.time = time.time()
        # A code is accepted once, so offer the first step not used yet.
        while totp.t() <= device.last_t:
            totp.time += device.step
        self.stdout.write(str(totp.token()).zfill(device.digits))
