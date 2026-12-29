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
from apps.students.models import Enrollment, Student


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
        enrollment = Enrollment.objects.select_related("student").order_by("-id").first()
        term = Term.objects.order_by("-year__start_year", "half").first()
        if enrollment is None or term is None:
            raise CommandError("لا طلاب لقياسهم. شغّل make seed أولاً.")
        registrar, chief = _client("registrar.it@demo.metc"), _client("chief@demo.metc")
        finance = _client("finance@demo.metc")
        student = enrollment.student
        # A student the department's registrar may read, and one who has a university number.
        in_it = (
            Student.objects.filter(enrollments__program__department__code="IT")
            .order_by("-id")
            .first()
        )
        numbered = Student.objects.exclude(university_no="").order_by("-id").first()
        # What the list asks beside its first page: fifty enrollments at once.
        page = Enrollment.objects.order_by("student_id").values_list("pk", flat=True)[:50]
        owed = "&".join(f"enrollment={pk}" for pk in page)
        # A search is asked as the list asks it, by a name or by either number, and names the
        # student it must find: an answer without that student measured nothing.
        cases: list[tuple[str, APIClient, str, int | None]] = [
            (
                "البحث بالاسم (كبير المسجلين)",
                chief,
                f"/api/v1/students/?q={student.name_ar}",
                student.pk,
            ),
            (
                "البحث برقم النظام",
                chief,
                f"/api/v1/students/?q={student.system_no}",
                student.pk,
            ),
            ("قائمة الطلاب، الصفحة الأولى", chief, "/api/v1/students/", None),
            ("المتبقي على صفحة من الطلاب", chief, f"/api/v1/fees/owed/?{owed}", None),
            ("ملف الطالب", chief, f"/api/v1/students/{enrollment.student_id}/", None),
            (
                "كشف الحساب",
                chief,
                f"/api/v1/fees/enrollments/{enrollment.pk}/statement/",
                None,
            ),
            ("تقرير الطلاب", chief, f"/api/v1/reports/students/?term={term.pk}", None),
            ("تقرير المتأخرات", finance, "/api/v1/reports/arrears/", None),
            ("تقرير التحصيل", finance, "/api/v1/reports/collection/", None),
            ("تقرير الأذونات", chief, "/api/v1/reports/permits/", None),
            ("الأذونات بانتظار السداد", chief, "/api/v1/reports/awaiting-payment/", None),
            ("تقرير الأرصدة", finance, "/api/v1/reports/credits/", None),
        ]
        if numbered is not None:
            cases.insert(
                2,
                (
                    "البحث بالرقم الجامعي",
                    chief,
                    f"/api/v1/students/?q={numbered.university_no}",
                    numbered.pk,
                ),
            )
        if in_it is not None:
            cases.insert(
                0,
                (
                    "البحث بالاسم (مسجل قسم)",
                    registrar,
                    f"/api/v1/students/?q={in_it.name_ar}",
                    in_it.pk,
                ),
            )
        # A student with two enrollments is one student: the two are counted apart.
        self.stdout.write(
            f"الطلاب {Student.objects.count()}، والالتحاقات {Enrollment.objects.count()}، "
            f"والجولات {options['rounds']} لكل طلب."
        )
        if numbered is None:
            self.stdout.write("لا طالب له رقم جامعي: البحث بالرقم الجامعي لم يُقَس.")
        if in_it is None:
            self.stdout.write("لا طالب في قسم التقانة: بحث مسجل القسم لم يُقَس.")
        self.stdout.write("الطلب | الحالة | الوسيط م.ث | الأبطأ م.ث | الاستعلامات")
        for name, client, path, sought in cases:
            if sought is not None:
                self._found(name, client, path, sought)
            status, times, queries = self._time(client, path, options["rounds"])
            self.stdout.write(
                f"{name} | {status} | {statistics.median(times):.0f} | {max(times):.0f} | {queries}"
            )

    def _found(self, name: str, client: APIClient, path: str, student_id: int) -> None:
        """Stop unless the search answers with the student it was asked for."""
        offset, step = 0, 50
        while True:
            answer = client.get(f"{path}&limit={step}&offset={offset}")
            if answer.status_code != 200:
                raise CommandError(f"«{name}» أجاب بالحالة {answer.status_code}، فلا يُقاس.")
            listing = answer.json()
            if any(row["id"] == student_id for row in listing["results"]):
                return
            offset += step
            if offset >= listing["count"]:
                raise CommandError(
                    f"«{name}» لم يجد الطالب المقصود ({listing['count']} نتيجة): "
                    "زمن إجابة ليس فيها الطالب لا يُحتسب."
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
