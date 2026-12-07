"""Time what the plan names on a college-size dataset: searching students, opening a file and its
statement, and the reports, each over HTTP as the web app asks for it (plan §14)."""

import statistics
import time
from typing import Any

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError, CommandParser
from django.db import connection
from django.test.utils import CaptureQueriesContext
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import RefreshToken

from apps.college.models import Term
from apps.identity.models import User
from apps.students.models import Enrollment


def _client(email: str) -> APIClient:
    client = APIClient(SERVER_NAME="localhost")
    token = RefreshToken.for_user(User.objects.get(email=email)).access_token
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
    return client


class Command(BaseCommand):
    help = (
        "يقيس زمن البحث في الطلاب وفتح الملف والكشف والتقارير على البيانات الموجودة، "
        "بطلبات HTTP كما ترسلها الواجهة. للتطوير وبيئة التجربة فقط."
    )

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--rounds", type=int, default=10)

    def handle(self, *args: Any, **options: Any) -> None:
        if not settings.DEBUG:
            raise CommandError("هذا الأمر للتطوير فقط، ولا يعمل دون DJANGO_DEBUG.")
        enrollment = Enrollment.objects.order_by("-id").first()
        term = Term.objects.order_by("-year__start_year", "half").first()
        if enrollment is None or term is None:
            raise CommandError("لا طلاب لقياسهم. شغّل make seed أولاً.")
        registrar, chief = _client("registrar.it@demo.metc"), _client("chief@demo.metc")
        finance = _client("finance@demo.metc")
        students = Enrollment.objects.count()
        # What the list asks beside its first page: fifty enrollments at once.
        page = Enrollment.objects.order_by("student_id").values_list("pk", flat=True)[:50]
        owed = "&".join(f"enrollment={pk}" for pk in page)
        cases: list[tuple[str, APIClient, str]] = [
            ("البحث بالاسم (مسجل قسم)", registrar, "/api/v1/students/?q=محمد الطيب"),
            ("البحث بالاسم (كبير المسجلين)", chief, "/api/v1/students/?q=اسراء"),
            (
                "البحث برقم الهوية",
                chief,
                f"/api/v1/students/?q={enrollment.student.id_document_no}",
            ),
            ("قائمة الطلاب، الصفحة الأولى", chief, "/api/v1/students/"),
            ("المتبقي على صفحة من الطلاب", chief, f"/api/v1/fees/owed/?{owed}"),
            ("ملف الطالب", chief, f"/api/v1/students/{enrollment.student_id}/"),
            ("كشف الحساب", chief, f"/api/v1/fees/enrollments/{enrollment.pk}/statement/"),
            ("تقرير الطلاب", chief, f"/api/v1/reports/students/?term={term.pk}"),
            ("تقرير المتأخرات", finance, "/api/v1/reports/arrears/"),
            ("تقرير التحصيل", finance, "/api/v1/reports/collection/"),
            ("تقرير الأذونات", finance, "/api/v1/reports/permits/"),
            ("الأذونات بانتظار السداد", chief, "/api/v1/reports/awaiting-payment/"),
            ("تقرير الأرصدة", finance, "/api/v1/reports/credits/"),
        ]
        self.stdout.write(f"الطلاب {students}، والجولات {options['rounds']} لكل طلب.")
        self.stdout.write("الطلب | الحالة | الوسيط م.ث | الأبطأ م.ث | الاستعلامات")
        for name, client, path in cases:
            status, times, queries = self._time(client, path, options["rounds"])
            self.stdout.write(
                f"{name} | {status} | {statistics.median(times):.0f} | {max(times):.0f} | {queries}"
            )

    def _time(self, client: APIClient, path: str, rounds: int) -> tuple[int, list[float], int]:
        client.get(path)  # the first answer warms the caches and is not counted
        times = []
        status = 0
        queries = 0
        for _ in range(rounds):
            # Counts the answer's queries and leaves the connection as it found it.
            with CaptureQueriesContext(connection) as captured:
                started = time.perf_counter()
                status = client.get(path).status_code
                times.append((time.perf_counter() - started) * 1000)
            queries = len(captured)
        return status, times, queries
