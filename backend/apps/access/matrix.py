"""The declared access matrix: every endpoint, and who may call it.

This file states the intent on its own; it does not import the policy. Two
things read it. The matrix test calls every endpoint as every kind of user and
compares the outcome with what is declared here, and it fails when a route
exists that has no row. The `access_matrix` command prints it as the document
under `docs/`. Adding an endpoint means adding its row here, in the same change.
"""

from dataclasses import dataclass

from apps.access.models import Role

PUBLIC = "public"
"""No sign-in. The endpoint protects itself by other means, stated in `reach`."""

SIGNED_IN = "signed_in"
"""Anyone signed in, including an account that holds no role."""

ALL_ROLES: frozenset[str] = frozenset(Role.values)

REGISTRY_STAFF: frozenset[str] = frozenset({Role.REGISTRAR.value})
FINANCE_STAFF: frozenset[str] = frozenset({Role.ACCOUNTANT.value, Role.TREASURY_OPERATOR.value})
OTHER_ROLES: frozenset[str] = ALL_ROLES - REGISTRY_STAFF - FINANCE_STAFF

# Whose access records a role may list, beyond its own. ALL_ROLES means everyone's.
SEES_RECORDS_OF: dict[str, frozenset[str]] = {
    Role.SYSTEM_ADMIN.value: ALL_ROLES,
    Role.ROLE_APPROVER.value: ALL_ROLES,
    Role.REVIEWER.value: ALL_ROLES,
    Role.CHIEF_REGISTRAR.value: REGISTRY_STAFF,
    Role.FINANCE_MANAGER.value: FINANCE_STAFF,
}

# Roles that work inside the departments they are assigned to. The rest cover the college.
WORKS_IN_OWN_DEPARTMENTS: frozenset[str] = frozenset({Role.REGISTRAR.value, Role.ACCOUNTANT.value})

# Roles that must set up a second factor before anything else opens to them.
NEEDS_SECOND_FACTOR: frozenset[str] = frozenset(
    {
        Role.SYSTEM_ADMIN.value,
        Role.ROLE_APPROVER.value,
        Role.CHIEF_REGISTRAR.value,
        Role.FINANCE_MANAGER.value,
        Role.DEAN.value,
    }
)

BROWSES_ACCOUNTS: frozenset[str] = frozenset(SEES_RECORDS_OF)
ADMIN_ONLY: frozenset[str] = frozenset({Role.SYSTEM_ADMIN.value})
CHIEF_REGISTRAR_ONLY: frozenset[str] = frozenset({Role.CHIEF_REGISTRAR.value})

# The cash box is one for the college. Finance keeps it; an accountant reads it to collect.
KEEPS_TREASURY: frozenset[str] = frozenset(
    {Role.FINANCE_MANAGER.value, Role.TREASURY_OPERATOR.value}
)
READS_TREASURY: frozenset[str] = KEEPS_TREASURY | {Role.ACCOUNTANT.value}

# The approved rate of a currency: set by the finance manager alone.
FINANCE_MANAGER_ONLY: frozenset[str] = frozenset({Role.FINANCE_MANAGER.value})

# Spending: finance prepares and pays from the box; the finance manager keeps its kinds.
SPENDS: frozenset[str] = KEEPS_TREASURY
# The dean's account (an add-on, off in this table): the dean reads what is asked to be paid.
DEAN_READS = "ويقرؤها العميد حين تُفعَّل إضافة حسابه (FEATURE_DEAN_APPROVAL)"

# Collecting: the finance manager for the college, an accountant within own departments.
COLLECTS: frozenset[str] = frozenset({Role.FINANCE_MANAGER.value, Role.ACCOUNTANT.value})

# Student files: the registry writes them, and finance reads them to collect.
WRITES_STUDENT_FILES: frozenset[str] = frozenset({Role.CHIEF_REGISTRAR.value, Role.REGISTRAR.value})
READS_STUDENT_FILES: frozenset[str] = WRITES_STUDENT_FILES | {
    Role.FINANCE_MANAGER.value,
    Role.ACCOUNTANT.value,
}

# Discounts on tuition: academic affairs delegates them to a registrar.
DELEGATES_DISCOUNTS: frozenset[str] = frozenset({Role.ACADEMIC_AFFAIRS.value})

# The start-up import: the chief registrar uploads, and the finance manager reads beside them.
IMPORTS: frozenset[str] = frozenset({Role.CHIEF_REGISTRAR.value, Role.FINANCE_MANAGER.value})

# Certificates: academic affairs decides eligibility, and reads the requests referred to it.
REVIEWS_ELIGIBILITY: frozenset[str] = frozenset({Role.ACADEMIC_AFFAIRS.value})
READS_CERTIFICATES: frozenset[str] = READS_STUDENT_FILES | REVIEWS_ELIGIBILITY

# Reports (plan §7): the registry's reports are the registry office's, and academic affairs'
# decisions are reported to academic affairs and the registry. Finance reads student files
# to collect, not to report on the registry's work (F-080).
REPORTS_REGISTRY: frozenset[str] = WRITES_STUDENT_FILES
REPORTS_DECISIONS: frozenset[str] = REPORTS_REGISTRY | REVIEWS_ELIGIBILITY


@dataclass(frozen=True)
class Rule:
    route: str
    """The URL name in `config.urls`."""
    method: str
    action: str
    """What the endpoint does, in the words of the document."""
    access: str | frozenset[str]
    """PUBLIC, SIGNED_IN, or the roles that may call it."""
    about: frozenset[str] = frozenset()
    """For an action on a role: the roles this row covers. Empty otherwise."""
    reach: str = ""
    """What the caller reaches or sees, when that is narrower than the action."""
    before_second_factor: bool = False
    """Open to a privileged account that has not set up its second factor yet."""


def _by_role(
    route: str, action: str, always: frozenset[str], others: frozenset[str] = OTHER_ROLES
) -> list[Rule]:
    """An action on a role: some roles act on any role, an office manager on own staff."""
    return [
        Rule(
            route,
            "POST",
            action,
            always | {Role.CHIEF_REGISTRAR.value},
            about=REGISTRY_STAFF,
        ),
        Rule(
            route,
            "POST",
            action,
            always | {Role.FINANCE_MANAGER.value},
            about=FINANCE_STAFF,
        ),
        Rule(route, "POST", action, always, about=others),
    ]


RULES: tuple[Rule, ...] = (
    # Without sign-in.
    Rule("health", "GET", "فحص صحة الخادم", PUBLIC, reach="لا يعرض بيانات"),
    Rule("auth-login", "POST", "تسجيل الدخول", PUBLIC, reach="قفل بعد خمس محاولات فاشلة"),
    Rule("auth-refresh", "POST", "تجديد الجلسة", PUBLIC, reach="بكوكي الجلسة وحدها"),
    Rule("auth-logout", "POST", "تسجيل الخروج", PUBLIC, reach="بكوكي الجلسة وحدها"),
    Rule("auth-lock", "POST", "قفل الشاشة في كل التبويبات", PUBLIC, reach="بكوكي الجلسة وحدها"),
    Rule(
        "auth-unlock",
        "POST",
        "فتح الشاشة المقفلة",
        PUBLIC,
        reach="بكوكي الجلسة، وبرمز الأمان على جهاز موثوق أو بكلمة المرور",
    ),
    Rule(
        "auth-set-password",
        "POST",
        "اختيار كلمة المرور برمز الإعداد",
        PUBLIC,
        reach="برمز يصلح مرة واحدة ويوماً واحداً",
    ),
    # Own account.
    Rule(
        "auth-me",
        "GET",
        "قراءة حسابي وأدواري",
        SIGNED_IN,
        reach="حسابه فقط",
        before_second_factor=True,
    ),
    Rule(
        "auth-theme",
        "PUT",
        "اختيار وضع العرض",
        SIGNED_IN,
        reach="حسابه فقط",
        before_second_factor=True,
    ),
    Rule(
        "auth-change-password",
        "POST",
        "تغيير كلمة مروري",
        SIGNED_IN,
        reach="حسابه فقط",
        before_second_factor=True,
    ),
    Rule(
        "auth-mfa-setup",
        "POST",
        "بدء تفعيل المصادقة الثنائية",
        SIGNED_IN,
        reach="حسابه فقط",
        before_second_factor=True,
    ),
    Rule(
        "auth-mfa-confirm",
        "POST",
        "تأكيد تفعيل المصادقة الثنائية",
        SIGNED_IN,
        reach="حسابه فقط",
        before_second_factor=True,
    ),
    Rule("auth-pin", "GET", "حالة رمز الأمان", SIGNED_IN, reach="حسابه فقط"),
    Rule("auth-pin", "PUT", "اختيار رمز الأمان أو تغييره", SIGNED_IN, reach="حسابه، بكلمة المرور"),
    Rule("auth-pin-remove", "POST", "إلغاء رمز الأمان", SIGNED_IN, reach="حسابه، بكلمة المرور"),
    Rule("auth-devices", "GET", "الأجهزة الموثوقة", SIGNED_IN, reach="أجهزته فقط"),
    Rule("auth-device-revoke", "POST", "إلغاء الثقة بجهاز", SIGNED_IN, reach="أجهزته فقط"),
    # College structure.
    Rule("departments", "GET", "قائمة الأقسام", SIGNED_IN, reach="أقسامه فقط"),
    Rule(
        "department",
        "GET",
        "قراءة قسم",
        SIGNED_IN,
        reach="أقسامه فقط، وغيرها يُجاب كأنه غير موجود",
    ),
    Rule("programs", "GET", "قائمة البرامج", SIGNED_IN, reach="برامج أقسامه فقط"),
    Rule(
        "program",
        "GET",
        "قراءة برنامج",
        SIGNED_IN,
        reach="برامج أقسامه فقط، وغيرها يُجاب كأنه غير موجود",
    ),
    Rule(
        "program-tariffs",
        "GET",
        "تعرفة برنامج",
        SIGNED_IN,
        reach="برامج أقسامه فقط، وغيرها يُجاب كأنه غير موجود",
    ),
    Rule("years", "GET", "قائمة الأعوام وفصولها ورسم تسجيلها", SIGNED_IN, reach="مشتركة للكلية"),
    Rule(
        "certificate-kinds",
        "GET",
        "أنواع الشهادات التي تصدرها الكلية، ما يُستعمل منها أولاً",
        SIGNED_IN,
        reach="مشتركة للكلية",
    ),
    Rule("currencies", "GET", "قائمة العملات", SIGNED_IN, reach="مشتركة للكلية"),
    Rule(
        "cash-sessions",
        "GET",
        "جلسات الخزينة بمعدودها وحركتها بكل عملة",
        READS_TREASURY,
        reach="خزينة الكلية الواحدة، أياً كان قسم المحاسب",
    ),
    Rule("cash-session", "GET", "قراءة جلسة خزينة", READS_TREASURY, reach="خزينة الكلية الواحدة"),
    Rule(
        "cash-sessions",
        "POST",
        "فتح خزينة اليوم بالمعدود بكل عملة",
        KEEPS_TREASURY,
        reach="خزينة الكلية الواحدة",
    ),
    Rule(
        "cash-session-close",
        "POST",
        "جرد الخزينة وإقفال الجلسة",
        KEEPS_TREASURY,
        reach="خزينة الكلية الواحدة",
    ),
    Rule(
        "money-movements",
        "GET",
        "دفتر حركة الأموال",
        READS_TREASURY,
        reach="كل الحركات",
    ),
    Rule(
        "exchange-rates",
        "GET",
        "السعر المعتمد النافذ لكل عملة وما قبله",
        READS_TREASURY,
        reach="مشتركة للكلية",
    ),
    Rule(
        "bank-accounts",
        "GET",
        "الحسابات البنكية برصيد حركات النظام",
        READS_TREASURY,
        reach="مشتركة للكلية",
    ),
    Rule(
        "bank-accounts",
        "POST",
        "إضافة حساب بنكي برصيده الافتتاحي",
        FINANCE_MANAGER_ONLY,
        reach="مشتركة للكلية",
    ),
    Rule(
        "bank-statement",
        "GET",
        "كشف حساب بنكي لفترة: رصيده أولها وكل حركة برصيده بعدها",
        READS_TREASURY,
        reach="مشتركة للكلية",
    ),
    Rule(
        "bank-reconciliations",
        "GET",
        "مطابقات حساب بنكي بكشف البنك",
        READS_TREASURY,
        reach="مشتركة للكلية",
    ),
    Rule(
        "bank-reconciliations",
        "POST",
        "مطابقة حساب بنكي برصيد كشف البنك في يوم مضى، وتفسير الفرق",
        FINANCE_MANAGER_ONLY,
        reach="مشتركة للكلية",
    ),
    Rule(
        "deposits",
        "POST",
        "إيداع نقد من خزينة اليوم في حساب بنكي بعملته",
        KEEPS_TREASURY,
        reach="خزينة الكلية الواحدة وحساباتها",
    ),
    Rule(
        "treasury-transfers",
        "GET",
        "التحويلات بين حسابات الكلية، ومنها الإيداع في البنك",
        READS_TREASURY,
        reach="كل التحويلات",
    ),
    Rule(
        "treasury-transfers",
        "POST",
        "تحويل بين حسابين بنكيين للكلية، بعمولته إن وُجدت",
        KEEPS_TREASURY,
        reach="حسابات الكلية المشتركة",
    ),
    Rule(
        "treasury-transfer",
        "GET",
        "قراءة تحويل بين حسابات الكلية",
        READS_TREASURY,
        reach="كل التحويلات",
    ),
    Rule(
        "treasury-withdrawals",
        "GET",
        "النقد المسحوب من البنك إلى الخزينة",
        READS_TREASURY,
        reach="كل السحوبات",
    ),
    Rule(
        "treasury-withdrawals",
        "POST",
        "تسجيل نقد سُحب من حساب بنكي ووصل خزينة اليوم، بمرجع البنك ومرجع التصديق",
        KEEPS_TREASURY,
        reach="خزينة الكلية الواحدة وحساباتها",
    ),
    Rule(
        "treasury-withdrawal",
        "GET",
        "قراءة سحب من البنك إلى الخزينة",
        READS_TREASURY,
        reach="كل السحوبات",
    ),
    Rule(
        "exchange-rates",
        "POST",
        "اعتماد سعر عملة من الآن",
        FINANCE_MANAGER_ONLY,
        reach="مشتركة للكلية",
    ),
    Rule("departments", "POST", "إضافة قسم", CHIEF_REGISTRAR_ONLY),
    Rule("department", "PATCH", "تعديل قسم أو تصحيح رمزه أو إيقافه", CHIEF_REGISTRAR_ONLY),
    Rule(
        "department-directory",
        "GET",
        "دليل الأقسام كلها مع الموقوفة وعدد برامج كل قسم",
        CHIEF_REGISTRAR_ONLY,
    ),
    Rule("programs", "POST", "إضافة برنامج", CHIEF_REGISTRAR_ONLY),
    Rule("program-tariffs", "POST", "تحديد تعرفة برنامج لدفعة", CHIEF_REGISTRAR_ONLY),
    Rule("years", "POST", "فتح عام دراسي", CHIEF_REGISTRAR_ONLY),
    Rule(
        "years-not-studied",
        "POST",
        "تسجيل عام توقفت فيه الدراسة في الكلية كلها، مغلقاً من أوله",
        CHIEF_REGISTRAR_ONLY,
    ),
    Rule(
        "year-registration-fee",
        "POST",
        "تعديل رسم التسجيل لعام مفتوح",
        CHIEF_REGISTRAR_ONLY,
    ),
    Rule(
        "year-withdrawal-fee",
        "POST",
        "تحديد رسم الانسحاب المقطوع لعام مفتوح، قبل الحد الفاصل وبعده",
        CHIEF_REGISTRAR_ONLY,
    ),
    Rule("year-exam-fee", "POST", "تحديد رسم الامتحانات لعام مفتوح", CHIEF_REGISTRAR_ONLY),
    Rule(
        "year-certificate-fee",
        "POST",
        "تحديد رسم نوع شهادة لعام مفتوح",
        CHIEF_REGISTRAR_ONLY,
    ),
    Rule("term-dates", "POST", "تحديد بداية الفصل وحدّه الفاصل", CHIEF_REGISTRAR_ONLY),
    Rule(
        "certificate-kinds",
        "POST",
        "إضافة نوع من الشهادات التي تصدرها الكلية",
        CHIEF_REGISTRAR_ONLY,
    ),
    Rule(
        "certificate-kind",
        "PATCH",
        "تسمية نوع شهادة من جديد، أو تغيير حاجته إلى بيانات الجواز، أو إيقاف استعماله أو إعادته",
        CHIEF_REGISTRAR_ONLY,
    ),
    # Student files.
    Rule(
        "certificate-types",
        "GET",
        "أنواع الشهادات السابقة وعملة كل نوع",
        SIGNED_IN,
        reach="مشتركة للكلية",
    ),
    Rule(
        "students",
        "GET",
        "قائمة الطلاب والبحث فيها",
        READS_STUDENT_FILES,
        reach="طلاب أقسامه، والتحاقاتهم في أقسامه فقط",
    ),
    Rule(
        "student",
        "GET",
        "قراءة ملف طالب",
        READS_STUDENT_FILES,
        reach="طلاب أقسامه، وغيرهم يُجاب كأنه غير موجود",
    ),
    Rule(
        "students",
        "POST",
        "فتح ملف طالب جديد وقبوله في برنامج",
        WRITES_STUDENT_FILES,
        reach="برامج أقسامه فقط",
    ),
    Rule(
        "student-old",
        "POST",
        "فتح ملف طالب قديم بفصوله السابقة مغلقة بلا رسوم، وقيده في فصله الحالي إن اختير",
        WRITES_STUDENT_FILES,
        reach="برامج أقسامه فقط",
    ),
    Rule(
        "student-contact",
        "POST",
        "تعديل بيانات الاتصال بالطالب وولي أمره",
        WRITES_STUDENT_FILES,
        reach="طلاب أقسامه فقط",
    ),
    Rule(
        "student-correction",
        "POST",
        "تصحيح موثّق لبيانات هوية الطالب",
        WRITES_STUDENT_FILES,
        reach="طلاب أقسامه فقط",
    ),
    Rule(
        "student-completion",
        "POST",
        "إكمال بيانات ملف فُتح من قائمة بالاسم والرقم الجامعي",
        WRITES_STUDENT_FILES,
        reach="طلاب أقسامه فقط",
    ),
    Rule(
        "enrollment-docs-status",
        "POST",
        "تحديث حالة مستندات القبول",
        WRITES_STUDENT_FILES,
        reach="التحاقات أقسامه فقط",
    ),
    Rule(
        "enrollment-registrations",
        "POST",
        "قيد الطالب في فصل وإنشاء مستحقاته",
        WRITES_STUDENT_FILES,
        reach="التحاقات أقسامه فقط",
    ),
    Rule(
        "enrollment-decisions",
        "GET",
        "قرارات الحالة للالتحاق: التجميد والانسحاب والعودة",
        READS_STUDENT_FILES,
        reach="التحاقات أقسامه، وغيرها يُجاب كأنه غير موجود",
    ),
    Rule(
        "enrollment-withdrawal",
        "POST",
        "طلب انسحاب بإذن رسمه، أو توثيق الوفاة والانقطاع بمرجع",
        WRITES_STUDENT_FILES,
        reach="التحاقات أقسامه فقط",
    ),
    Rule(
        "enrollment-return",
        "POST",
        "عودة الطالب المنسحب على ملفه بمرجع",
        WRITES_STUDENT_FILES,
        reach="التحاقات أقسامه فقط",
    ),
    Rule(
        "enrollment-freeze",
        "POST",
        "طلب تجميد بإذن ما يطلبه، أو اعتماده في الحال إن لم يبقَ ما يُسدَّد",
        WRITES_STUDENT_FILES,
        reach="التحاقات أقسامه فقط",
    ),
    Rule(
        "enrollment-unfreeze",
        "POST",
        "فك تجميد الطالب على ملفه بمرجع",
        WRITES_STUDENT_FILES,
        reach="التحاقات أقسامه فقط",
    ),
    Rule(
        "enrollment-unsuspend",
        "POST",
        "رفع الإيقاف المالي عن الطالب على ملفه بمرجع",
        WRITES_STUDENT_FILES,
        reach="التحاقات أقسامه فقط",
    ),
    Rule(
        "enrollment-graduate",
        "POST",
        "توثيق تخرج الطالب من آخر فصل في برنامجه بمرجع أكاديمي معتمد",
        WRITES_STUDENT_FILES,
        reach="التحاقات أقسامه فقط",
    ),
    Rule(
        "enrollment-external-examinee",
        "POST",
        "تسجيل الطالب ممتحناً من الخارج في عام مفتوح بمرجع",
        WRITES_STUDENT_FILES,
        reach="التحاقات أقسامه فقط",
    ),
    Rule(
        "external-examinee-end",
        "POST",
        "إنهاء صفة الممتحن من الخارج قبل إقفال عامها، بسبب",
        WRITES_STUDENT_FILES,
        reach="التحاقات أقسامه فقط",
    ),
    Rule(
        "enrollment-tuition-correct",
        "POST",
        "تصحيح الرسوم الدراسية السنوية للفصول التي لم تُنشأ بنودها، بسبب",
        WRITES_STUDENT_FILES,
        reach="التحاقات أقسامه فقط",
    ),
    Rule(
        "enrollment-past-terms-correct",
        "POST",
        "تصحيح الفصل الحالي لطالب قديم بإلغاء فصوله السابقة الزائدة، بسبب ومرجع",
        WRITES_STUDENT_FILES,
        reach="التحاقات أقسامه فقط",
    ),
    Rule(
        "registration-correct",
        "POST",
        "تصحيح أحدث قيد للطالب باعتماد ترحيله أو إعادة المستوى، بسبب ومرجع كشف",
        WRITES_STUDENT_FILES,
        reach="التحاقات أقسامه فقط",
    ),
    Rule(
        "decision-cancel",
        "POST",
        "إلغاء طلب بانتظار السداد مع إذنه وما أنشأه",
        WRITES_STUDENT_FILES,
        reach="طلبات طلاب أقسامه فقط",
    ),
    Rule(
        "enrollments-owed",
        "GET",
        "المتبقي على عدة التحاقات دفعة واحدة",
        READS_STUDENT_FILES,
        reach="التحاقات أقسامه، وغيرها يُترك بلا ذكر",
    ),
    Rule(
        "students-by-owed",
        "GET",
        "قائمة الطلاب مضيَّقة بالمتبقي أو مرتبة به",
        READS_STUDENT_FILES,
        reach="طلاب أقسامه، والتحاقاتهم في أقسامه فقط",
    ),
    Rule(
        "students-export",
        "GET",
        "قائمة الطلاب كلها بفلاترها ملف Excel، ويُسجَّل التصدير",
        READS_STUDENT_FILES,
        reach="طلاب أقسامه، والتحاقاتهم في أقسامه فقط",
    ),
    Rule(
        "students-print",
        "GET",
        "قائمة الطلاب كلها بفلاترها للطباعة أو الحفظ PDF، ويُسجَّل الطلب",
        READS_STUDENT_FILES,
        reach="طلاب أقسامه، والتحاقاتهم في أقسامه فقط",
    ),
    Rule(
        "students-owed-total",
        "GET",
        "مجموع المتبقي على قائمة الطلاب كلها، بكل عملة",
        READS_STUDENT_FILES,
        reach="التحاقات أقسامه فقط",
    ),
    Rule(
        "enrollment-statement",
        "GET",
        "كشف مستحقات الالتحاق وما سُدِّد منها",
        READS_STUDENT_FILES,
        reach="التحاقات أقسامه، وغيرها يُجاب كأنه غير موجود",
    ),
    Rule(
        "year-promotion",
        "GET",
        "معاينة ترحيل الطلاب من الفصل الأول إلى الثاني",
        CHIEF_REGISTRAR_ONLY,
        reach="كل الأقسام",
    ),
    Rule(
        "year-promotion",
        "POST",
        "ترحيل الطلاب النشطين من الفصل الأول إلى الثاني",
        CHIEF_REGISTRAR_ONLY,
        reach="كل الأقسام، في عام مفتوح",
    ),
    Rule(
        "year-promotion-between",
        "GET",
        "معاينة ترحيل طلاب العام السابق إلى العام: الوجهتان وأسباب الاستبعاد",
        CHIEF_REGISTRAR_ONLY,
        reach="كل الأقسام",
    ),
    Rule(
        "year-promotion-between",
        "POST",
        "ترحيل طلاب العام السابق مباشرة أو بعد المراجعة، مع المعيدين والمعلّقين",
        CHIEF_REGISTRAR_ONLY,
        reach="كل الأقسام، إلى عام مفتوح",
    ),
    Rule(
        "year-close",
        "GET",
        "معاينة إقفال العام: الأذونات المفتوحة ومن ينتظر المراجعة والدفعات المقدمة",
        CHIEF_REGISTRAR_ONLY,
        reach="كل الأقسام",
    ),
    Rule(
        "year-close",
        "POST",
        "إقفال العام بمرجع بعد تحصيل أذوناته أو إلغائها",
        CHIEF_REGISTRAR_ONLY,
        reach="كل الأقسام، في عام مفتوح",
    ),
    Rule(
        "charge-discount",
        "POST",
        "تخفيض دراسة فصل بنسبة منها، مع السبب",
        WRITES_STUDENT_FILES,
        reach="فصول العام المفتوح في أقسامه، بتفويض نافذ له وضمن سقفه",
    ),
    # Payment permits: the registry issues them, and finance reads them to collect.
    Rule(
        "permits",
        "GET",
        "قائمة أذونات التوريد والبحث فيها",
        READS_STUDENT_FILES,
        reach="أذونات طلاب أقسامه",
    ),
    Rule(
        "permit",
        "GET",
        "قراءة إذن توريد",
        READS_STUDENT_FILES,
        reach="أذونات طلاب أقسامه، وغيرها يُجاب كأنه غير موجود",
    ),
    Rule(
        "permits",
        "POST",
        "إصدار إذن توريد فردي لفصل مقيَّد فيه الطالب، أو لفصلي العام مقدماً",
        WRITES_STUDENT_FILES,
        reach="التحاقات أقسامه فقط",
    ),
    Rule(
        "permit-exam",
        "POST",
        "إصدار إذن الامتحانات لممتحن من الخارج عن فصل من عامه",
        WRITES_STUDENT_FILES,
        reach="التحاقات أقسامه فقط",
    ),
    Rule(
        "permit-settlement",
        "POST",
        "إصدار إذن التسوية بكامل ما على الطالب في الأعوام المفتوحة، أياً كانت حالته",
        WRITES_STUDENT_FILES,
        reach="التحاقات أقسامه فقط",
    ),
    Rule(
        "permit-credit",
        "POST",
        "تسديد متبقي فصل من رصيد الطالب بلا إذن، حين يغطيه الرصيد كله",
        WRITES_STUDENT_FILES,
        reach="التحاقات أقسامه فقط",
    ),
    Rule(
        "permit-cancel",
        "POST",
        "إلغاء إذن لم يُحصَّل، بسبب مكتوب",
        WRITES_STUDENT_FILES,
        reach="أذونات طلاب أقسامه فقط",
    ),
    Rule(
        "permit-replace",
        "POST",
        "استبدال إذن لم يُحصَّل ببديل يشير إليه، بسبب مكتوب",
        WRITES_STUDENT_FILES,
        reach="أذونات طلاب أقسامه في العام المفتوح فقط",
    ),
    # Issuing a semester's permits at once: the chief registrar, for the college.
    Rule(
        "permit-batches",
        "GET",
        "قائمة الإصدارات الجماعية وأعدادها",
        CHIEF_REGISTRAR_ONLY,
        reach="كل الأقسام",
    ),
    Rule(
        "permit-batches",
        "POST",
        "إصدار أذونات فصل دراسي من عام مرة واحدة، مع تقرير من صدر له ومن استُبعد ولماذا",
        CHIEF_REGISTRAR_ONLY,
        reach="كل الأقسام، في عام مفتوح",
    ),
    Rule(
        "permit-batch-preview",
        "GET",
        "معاينة الإصدار الجماعي: من يصدر له إذن ومن يُستبعد ولماذا",
        CHIEF_REGISTRAR_ONLY,
        reach="كل الأقسام",
    ),
    Rule(
        "permit-batch",
        "GET",
        "تقرير تنفيذ إصدار جماعي",
        CHIEF_REGISTRAR_ONLY,
        reach="كل الأقسام",
    ),
    Rule(
        "permit-batch-resume",
        "POST",
        "استئناف إصدار جماعي انقطع، دون تكرار ما صدر",
        CHIEF_REGISTRAR_ONLY,
        reach="كل الأقسام، في عام مفتوح",
    ),
    # Collecting a permit and its receipt.
    Rule(
        "permit-quote",
        "GET",
        "ما يساويه الإذن بعملة أخرى بالسعر المعتمد النافذ، قبل القبض بها",
        COLLECTS,
        reach="أذونات طلاب أقسامه، وغيرها يُجاب كأنه غير موجود",
    ),
    Rule(
        "receipts",
        "GET",
        "قائمة الإيصالات والبحث فيها",
        COLLECTS,
        reach="إيصالات طلاب أقسامه",
    ),
    Rule(
        "receipt",
        "GET",
        "قراءة إيصال، مع ما بقي على الطالب",
        COLLECTS,
        reach="إيصالات طلاب أقسامه، وغيرها يُجاب كأنه غير موجود",
    ),
    Rule(
        "receipts",
        "POST",
        "تحصيل إذن كاملاً نقداً أو بتحويل، بعملته أو بالأخرى بسعرها، وترحيل إيصاله",
        COLLECTS,
        reach="أذونات طلاب أقسامه؛ النقد في خزينة اليوم المفتوحة",
    ),
    # Paper receipts written while the system was out of reach, posted later.
    Rule(
        "emergency-receipts",
        "GET",
        "قائمة الإيصالات الورقية المرحَّلة، وما لم يُخصَّص منها لإذنه",
        COLLECTS,
        reach="إيصالات طلاب أقسامه، وما لم يُعرف طالبه",
    ),
    Rule(
        "emergency-receipt",
        "GET",
        "قراءة إيصال ورقي مرحَّل وما انتهى إليه",
        COLLECTS,
        reach="إيصالات طلاب أقسامه وما لم يُعرف طالبه، وغيرها يُجاب كأنه غير موجود",
    ),
    Rule(
        "emergency-receipts",
        "POST",
        "ترحيل إيصال ورقي: نقده في خزينة يومه مرة واحدة، ثم يُحصِّل إذنه أو يصير رصيداً أو يُحتجز",
        COLLECTS,
        reach="أذونات طلاب أقسامه وطلابها؛ خزينة يوم الإيصال مفتوحة بعد",
    ),
    Rule(
        "emergency-receipt-decision",
        "POST",
        "حسم رصيد قيد المراجعة أدخله إيصال ورقي: إجازته ليُخصم، أو رفضه فيبقى محتجزاً",
        FINANCE_MANAGER_ONLY,
        reach="ما رحّله غيره",
    ),
    # Paper books: custody of the numbered emergency receipts, matched before the box closes.
    Rule(
        "paper-books",
        "GET",
        "دفاتر إيصالات الطوارئ وحال أوراق كل دفتر",
        READS_TREASURY,
        reach="كل الدفاتر",
    ),
    Rule(
        "paper-books",
        "POST",
        "تسليم دفتر إيصالات طوارئ مرقّم لمحصّل",
        FINANCE_MANAGER_ONLY,
        reach="لمن يحصّل، بأرقام لم يُسلَّم منها شيء",
    ),
    Rule(
        "paper-book-holders",
        "GET",
        "من يجوز أن يُسلَّم دفتر طوارئ: من يحصّل الآن",
        FINANCE_MANAGER_ONLY,
    ),
    Rule(
        "paper-book-voids",
        "POST",
        "تسجيل ورقة ملغاة من دفتر طوارئ، بسببها",
        COLLECTS,
        reach="دفتر في عهدته؛ المدير المالي كل الدفاتر",
    ),
    Rule(
        "paper-book-match",
        "POST",
        "مطابقة دفتر طوارئ للخزينة المفتوحة قبل إقفالها",
        COLLECTS,
        reach="دفتر في عهدته؛ المدير المالي كل الدفاتر",
    ),
    # What a student paid on paper before the system, for charges the system raised.
    Rule(
        "prior-payments",
        "GET",
        "قائمة ما سُجِّل من سداد قبل النظام وحالته",
        READS_STUDENT_FILES,
        reach="طلاب أقسامه",
    ),
    Rule(
        "prior-payments",
        "POST",
        "تسجيل ما سدده الطالب قبل النظام بمرجعه، بانتظار اعتماد المدير المالي",
        WRITES_STUDENT_FILES,
        reach="طلاب أقسامه؛ لا يزيد على المتبقي من رسوم التسجيل والدراسة",
    ),
    Rule(
        "prior-payment-approval",
        "POST",
        "اعتماد سداد قبل النظام: يُسدَّد به المستحق بلا قبض في خزينة ولا إيراد",
        FINANCE_MANAGER_ONLY,
        reach="ما سجّله غيره",
    ),
    Rule(
        "prior-payment-rejection",
        "POST",
        "رفض سداد قبل النظام بسبب",
        FINANCE_MANAGER_ONLY,
        reach="ما سجّله غيره",
    ),
    # The start-up import.
    Rule("import-template", "GET", "تنزيل قالب بيانات بدء التشغيل", IMPORTS),
    Rule("import-batches", "GET", "دفعات الاستيراد المرفوعة، الأحدث أولاً", IMPORTS),
    Rule(
        "import-batch",
        "GET",
        "قراءة دفعة استيراد: أعداد أوراقها وطلابها لكل قسم، وأسطرها التي فيها خطأ أو تنبيه",
        IMPORTS,
    ),
    Rule(
        "import-batches",
        "POST",
        "رفع قالب بيانات بدء التشغيل وفحصه، دون كتابة في ملف طالب",
        CHIEF_REGISTRAR_ONLY,
    ),
    Rule(
        "import-batch-try",
        "POST",
        "تجربة دفعة جاهزة: كل طالب يُكتب بأوامر القبول والمالية ويُقاس ثم يُتراجع عنه",
        CHIEF_REGISTRAR_ONLY,
    ),
    Rule(
        "import-batch-approve",
        "POST",
        "اعتماد دفعة جُرِّبت: الأعداد لكبير المسجلين والأرصدة للمدير المالي، وهما شخصان",
        IMPORTS,
    ),
    Rule(
        "import-batch-post",
        "POST",
        "ترحيل دفعة معتمدة: ملف كل طالب ورصيده الافتتاحي، ومفتاح كل طالب مرة واحدة",
        CHIEF_REGISTRAR_ONLY,
    ),
    Rule(
        "import-batch-differences",
        "GET",
        "تقرير الفروق: الملف بجانب ما كتبته التجربة أو الترحيل، والبنوك والخزينة بجانب أرصدتها",
        IMPORTS,
    ),
    # Lists of students.
    Rule(
        "roster-template",
        "GET",
        "تنزيل قائمة طلاب فارغة بعمودي الاسم والرقم الجامعي",
        WRITES_STUDENT_FILES,
    ),
    Rule(
        "rosters",
        "GET",
        "قوائم الطلاب المرفوعة، الأحدث أولاً",
        WRITES_STUDENT_FILES,
        reach="قوائم برامج أقسامه فقط",
    ),
    Rule(
        "rosters",
        "POST",
        "رفع قائمة طلاب جدد لبرنامج ودفعة قبول وفحصها دون فتح ملف",
        WRITES_STUDENT_FILES,
        reach="برامج أقسامه فقط",
    ),
    Rule(
        "roster",
        "GET",
        "قائمة طلاب بأعدادها والسطور التي فيها خطأ أو لم يُفتح لها ملف",
        WRITES_STUDENT_FILES,
        reach="قوائم برامج أقسامه فقط",
    ),
    Rule(
        "roster-post",
        "POST",
        "ترحيل قائمة سليمة: ملف ناقص لكل طالب وقيده في الفصل الأول من عام القبول",
        WRITES_STUDENT_FILES,
        reach="قوائم برامج أقسامه فقط",
    ),
    Rule(
        "roster-semester-corrections",
        "POST",
        "تصحيح الفصل الحالي لطلاب قدامى من ملف: عرض ما سيُصحَّح، ثم تنفيذه كله أو لا شيء",
        WRITES_STUDENT_FILES,
        reach="طلاب أقسامه فقط",
    ),
    # Certificates.
    Rule(
        "certificate-requests",
        "GET",
        "طلبات الشهادات، الأحدث أولاً أو الأطول انتظاراً، بتصفية الحالة والالتحاق والنوع والقسم"
        " وقرار الشؤون العلمية",
        READS_CERTIFICATES,
        reach="طلبات طلاب أقسامه فقط؛ والشؤون العلمية ما أُحيل إليها من كل الأقسام",
    ),
    Rule(
        "report-certificates",
        "GET",
        "متابعة الشهادات: عدد الطلبات في كل حالة، ومن تنتظره، ومنذ متى أقدمها",
        READS_CERTIFICATES,
        reach="ما يقرؤه من الطلبات فقط: طلبات أقسامه، والشؤون العلمية ما أُحيل إليها",
    ),
    Rule(
        "report-certificate-decisions",
        "GET",
        "قرارات الشؤون العلمية حسب نوع الشهادة والقسم، وكل إعادة بسببها وتاريخها",
        REPORTS_DECISIONS,
        reach="قرارات ما يقرؤه من الطلبات فقط: طلبات أقسامه، والشؤون العلمية ما أُحيل إليها",
    ),
    Rule(
        "report-students",
        "GET",
        "أعداد الطلاب في فصل حسب القسم والبرنامج والمستوى والفصل الدراسي، وموقف تسجيل كلٍّ",
        REPORTS_REGISTRY,
        reach="طلاب أقسامه فقط، والطالب مرة واحدة في المجموع وإن تعدد التحاقه",
    ),
    Rule(
        "report-student-registrations",
        "GET",
        "القيود التي يتكوّن منها رقم من تقارير التسجيل، بالاسم",
        REPORTS_REGISTRY,
        reach="قيود طلاب أقسامه فقط",
    ),
    Rule(
        "report-moves",
        "GET",
        "الترحيل والإعادة والمعلّقون في عام: من رُحِّل ومن يعيد ومن ينتظر المراجعة ومن عُلِّق",
        REPORTS_REGISTRY,
        reach="قيود طلاب أقسامه فقط",
    ),
    Rule(
        "report-status-changes",
        "GET",
        "التجميد والانسحاب بأسبابه والعودة، المعتمدة في أيام، لكل برنامج",
        REPORTS_REGISTRY,
        reach="قرارات طلاب أقسامه فقط",
    ),
    Rule(
        "report-status-change-decisions",
        "GET",
        "قرارات التجميد والانسحاب التي يتكوّن منها رقم، بالسبب والمرجع",
        REPORTS_REGISTRY,
        reach="قرارات طلاب أقسامه فقط",
    ),
    Rule(
        "report-awaiting-payment",
        "GET",
        "طلبات التجميد والانسحاب بانتظار السداد، الأطول انتظاراً أولاً، بإذن كل منها",
        REPORTS_REGISTRY,
        reach="طلبات طلاب أقسامه فقط",
    ),
    Rule(
        "report-permits",
        "GET",
        "أذونات العام لكل برنامج بحالتها اليوم، ومن استبعدتهم الإصدارات الجماعية وأسبابهم",
        REPORTS_REGISTRY,
        reach="أذونات طلاب أقسامه فقط",
    ),
    Rule(
        "report-permits-list",
        "GET",
        "الأذونات خلف رقم من تقرير الأذونات، الأحدث أولاً",
        REPORTS_REGISTRY,
        reach="أذونات طلاب أقسامه فقط",
    ),
    Rule(
        "report-permits-excluded",
        "GET",
        "من استبعدهم الإصدار الجماعي لسبب واحد، مع ملاحظة الاستبعاد",
        REPORTS_REGISTRY,
        reach="قيود طلاب أقسامه فقط",
    ),
    Rule(
        "report-pending-documents",
        "GET",
        "الملفات بانتظار مستند القبول، الأقدم قبولاً أولاً، بالمستند الناقص",
        REPORTS_REGISTRY,
        reach="ملفات طلاب أقسامه فقط",
    ),
    Rule(
        "report-graduates",
        "GET",
        "خريجو العام حسب البرنامج، ومن ما زال عليه دين منهم",
        REPORTS_REGISTRY,
        reach="ملفات طلاب أقسامه فقط",
    ),
    Rule(
        "report-graduates-list",
        "GET",
        "الخريجون خلف رقم في تقرير الخريجين، بما بقي على كلٍّ اليوم",
        REPORTS_REGISTRY,
        reach="ملفات طلاب أقسامه فقط",
    ),
    Rule(
        "report-collection",
        "GET",
        "تحصيل الأيام حسب الموظف والرسم، والتوزيع النقدي والبنكي، لكل عملة",
        COLLECTS,
        reach="إيصالات طلاب أقسامه",
    ),
    Rule(
        "report-collection-receipts",
        "GET",
        "الإيصالات خلف رقم في تقرير التحصيل أو في مقارنته بالأعوام",
        COLLECTS,
        reach="إيصالات طلاب أقسامه",
    ),
    Rule(
        "report-collection-comparison",
        "GET",
        "مقارنة التحصيل بالأعوام والأقسام، لكل عملة وبالجنيه بسعر وقت الترحيل",
        COLLECTS,
        reach="إيصالات طلاب أقسامه",
    ),
    Rule(
        "report-receipts",
        "GET",
        "الإيصالات المحصّلة في فترة: مجموعها لكل عملة، ويوماً بيوم أو شهراً بشهر",
        COLLECTS,
        reach="إيصالات طلاب أقسامه",
    ),
    Rule(
        "report-receipts-list",
        "GET",
        "إيصالات الفترة واحداً واحداً، بما سدّده كلٌّ وكيف دخل",
        COLLECTS,
        reach="إيصالات طلاب أقسامه",
    ),
    Rule(
        "report-cash-counts",
        "GET",
        "جرد الخزينة يوماً يوماً بكل عملة: الفتح والحركة والمتوقع والإقفال وفروقها",
        READS_TREASURY,
        reach="خزينة الكلية الواحدة، أياً كان قسم المحاسب",
    ),
    Rule(
        "report-transfers",
        "GET",
        "المطابقة والتحويلات: ما انتقل بين الخزينة والبنوك، ومطابقة كل حساب بكشف البنك",
        READS_TREASURY,
        reach="خزينة الكلية وحساباتها البنكية، أياً كان قسم المحاسب",
    ),
    Rule(
        "report-transfers-list",
        "GET",
        "المستندات خلف رقم في تقرير المطابقة والتحويلات",
        READS_TREASURY,
        reach="خزينة الكلية وحساباتها البنكية، أياً كان قسم المحاسب",
    ),
    Rule(
        "report-unsettled-receipts",
        "GET",
        "إيصالات الطوارئ غير المخصَّصة: رصيد قيد المراجعة وقيد التعريف، بعمر كلٍّ ومن رحّله",
        COLLECTS,
        reach="إيصالات طلاب أقسامه، وما لم يُعرف طالبه",
    ),
    Rule(
        "report-budget",
        "GET",
        "الموازنة الشهرية: الإيرادات حسب الرسم والمنصرفات حسب النوع، لكل عملة وبالجنيه",
        FINANCE_MANAGER_ONLY,
        reach="الكلية كلها",
    ),
    Rule(
        "report-budget-vouchers",
        "GET",
        "سندات الصرف خلف رقم من منصرفات الشهر",
        FINANCE_MANAGER_ONLY,
        reach="الكلية كلها",
    ),
    Rule(
        "report-clearance",
        "GET",
        "خلو الطرف ورسوم الشهادات: مراجعات المستحقات بنتيجتها، والرسوم بمرحلتها، لكل عملة",
        COLLECTS,
        reach="طلبات طلاب أقسامه",
    ),
    Rule(
        "report-clearance-reviews",
        "GET",
        "مراجعات المستحقات خلف رقم في تقرير خلو الطرف",
        COLLECTS,
        reach="طلبات طلاب أقسامه",
    ),
    Rule(
        "report-clearance-fees",
        "GET",
        "طلبات الشهادات خلف رقم من رسومها في تقرير خلو الطرف",
        COLLECTS,
        reach="طلبات طلاب أقسامه",
    ),
    Rule(
        "report-instalments",
        "GET",
        "الأقساط والدفعات المقدمة: الأذونات الحية لنصيبي الفصل بموعد آخر يومها، وما دُفع قبل القيد",
        COLLECTS,
        reach="طلاب أقسامه",
    ),
    Rule(
        "report-instalments-permits",
        "GET",
        "الأذونات خلف رقم في تقرير الأقساط",
        COLLECTS,
        reach="طلاب أقسامه",
    ),
    Rule(
        "report-instalments-advance",
        "GET",
        "الطلاب خلف رقم في الدفعات المقدمة",
        COLLECTS,
        reach="طلاب أقسامه",
    ),
    Rule(
        "report-arrears",
        "GET",
        "متأخرات الطلاب اليوم حسب الرسم، لكل عملة، بفلتر وضع الطالب",
        COLLECTS,
        reach="طلاب أقسامه",
    ),
    Rule(
        "report-arrears-students",
        "GET",
        "الطلاب خلف رقم في تقرير المتأخرات",
        COLLECTS,
        reach="طلاب أقسامه",
    ),
    Rule(
        "report-credits",
        "GET",
        "أرصدة الطلاب الدائنة اليوم حسب وضع الطالب، لكل عملة",
        COLLECTS,
        reach="طلاب أقسامه",
    ),
    Rule(
        "report-credits-students",
        "GET",
        "الطلاب خلف رقم في تقرير الأرصدة الدائنة",
        COLLECTS,
        reach="طلاب أقسامه",
    ),
    Rule(
        "report-discount-delegations",
        "GET",
        "تفويضات التخفيض وما استُخدم من كل منها: عدد التخفيضات ومجموعها بكل عملة وأعلى نسبة",
        SIGNED_IN,
        reach="الشؤون العلمية وكبير المسجلين يرون الكل، وغيرهما تفويضاته فقط",
    ),
    Rule(
        "report-discount-delegation-discounts",
        "GET",
        "التخفيضات الممنوحة بتفويض واحد: الطالب والفصل والنسبة والمبلغ والسبب",
        SIGNED_IN,
        reach="تفويض يراه فقط، وغيره يُجاب كأنه غير موجود",
    ),
    Rule(
        "certificate-requests",
        "POST",
        "فتح طلب شهادة بما سيُطبع فيها",
        WRITES_STUDENT_FILES,
        reach="طلاب أقسامه فقط؛ طلب جارٍ واحد لكل نوع وطالب",
    ),
    Rule(
        "certificate-request",
        "GET",
        "قراءة طلب شهادة وسجل تتبعه وفصول الطالب",
        READS_CERTIFICATES,
        reach=(
            "طلبات طلاب أقسامه، والشؤون العلمية ما أُحيل إليها بلا مبالغ، وغيرها يُجاب كأنه غير موجود"
        ),
    ),
    Rule(
        "certificate-request",
        "PATCH",
        "تصحيح ما سيُطبع في الشهادة ما دام الطلب عند المسجل",
        WRITES_STUDENT_FILES,
        reach="طلبات طلاب أقسامه، وغيرها يُجاب كأنه غير موجود",
    ),
    Rule(
        "certificate-request-refer-to-finance",
        "POST",
        "إحالة طلب الشهادة إلى المالية لخلو الطرف",
        WRITES_STUDENT_FILES,
        reach="طلبات طلاب أقسامه، وغيرها يُجاب كأنه غير موجود",
    ),
    Rule(
        "certificate-request-review-dues",
        "POST",
        "مراجعة مستحقات صاحب طلب الشهادة: خلو طرف، أو إعادته للتسوية بكامل ما عليه",
        COLLECTS,
        reach="طلبات طلاب أقسامه المحالة إلى المالية",
    ),
    Rule(
        "certificate-request-refer-to-academic",
        "POST",
        "إحالة طلب الشهادة الخالي الطرف إلى الشؤون العلمية، أو إعادته إليها بعد الاستكمال",
        WRITES_STUDENT_FILES,
        reach="طلبات طلاب أقسامه، وغيرها يُجاب كأنه غير موجود",
    ),
    Rule(
        "certificate-request-decide",
        "POST",
        "قرار الأهلية لطلب الشهادة: مؤهل، أو يحتاج استكمالاً، أو غير مؤهل",
        REVIEWS_ELIGIBILITY,
        reach="ما أُحيل إليها من كل الأقسام",
    ),
    Rule(
        "certificate-request-fee-permit",
        "POST",
        "إذن رسم الشهادة للطلب المؤهل، أو سداده من رصيد يغطيه كله، أو إعادة إصدار إذن أُلغي",
        WRITES_STUDENT_FILES,
        reach="طلبات طلاب أقسامه، وغيرها يُجاب كأنه غير موجود؛ الفصل في عام مفتوح",
    ),
    Rule(
        "certificate-request-confirm-fee",
        "POST",
        "تأكيد سداد رسم الشهادة كاملاً، فيصير الطلب جاهزاً للطباعة",
        COLLECTS,
        reach="طلبات طلاب أقسامه التي تنتظر سداد رسمها",
    ),
    Rule(
        "certificate-request-record-print",
        "POST",
        "توثيق طباعة الشهادة خارجياً ويومها، بعد تأكيد سداد رسمها",
        WRITES_STUDENT_FILES,
        reach="طلبات طلاب أقسامه، وغيرها يُجاب كأنه غير موجود",
    ),
    Rule(
        "certificate-request-deliver",
        "POST",
        "توثيق تسليم الشهادة المطبوعة: اسم المستلم ويوم التسليم",
        WRITES_STUDENT_FILES,
        reach="طلبات طلاب أقسامه، وغيرها يُجاب كأنه غير موجود",
    ),
    Rule(
        "certificate-request-cancel",
        "POST",
        "إلغاء طلب شهادة بسبب، قبل صدور إذن رسمها",
        WRITES_STUDENT_FILES,
        reach="طلبات طلاب أقسامه، وغيرها يُجاب كأنه غير موجود",
    ),
    # Spending.
    Rule(
        "expense-types",
        "GET",
        "أنواع المصروفات، ما يُستعمل منها أولاً",
        SPENDS,
        reach="مشتركة للكلية",
    ),
    Rule(
        "expense-types",
        "POST",
        "إضافة نوع مصروف",
        FINANCE_MANAGER_ONLY,
        reach="مشتركة للكلية",
    ),
    Rule(
        "expense-type",
        "PATCH",
        "تسمية نوع مصروف من جديد، أو إيقاف استعماله أو إعادته",
        FINANCE_MANAGER_ONLY,
        reach="مشتركة للكلية",
    ),
    Rule(
        "expense-requests",
        "GET",
        "طلبات الصرف، الأحدث أولاً، بقرارات العميد عليها",
        SPENDS,
        reach=f"مشتركة للكلية. {DEAN_READS}",
    ),
    Rule(
        "expense-requests",
        "POST",
        "إعداد طلب صرف بانتظار التصديق الورقي",
        SPENDS,
        reach="بنوع قيد الاستعمال",
    ),
    Rule(
        "expense-request",
        "GET",
        "قراءة طلب صرف بقرارات العميد عليه",
        SPENDS,
        reach=f"مشتركة للكلية. {DEAN_READS}",
    ),
    Rule(
        "expense-request",
        "PATCH",
        "تعديل طلب صرف لم يُدفع، بنسخة جديدة يبطل بها تصديقه",
        SPENDS,
        reach="ما لم يُدفع ولم يُلغَ",
    ),
    Rule(
        "expense-request-approval",
        "POST",
        "تسجيل التصديق الورقي بمرجعه وتاريخه لنسخة الطلب",
        FINANCE_MANAGER_ONLY,
        reach="طلب بانتظار التصديق",
    ),
    Rule(
        "expense-request-decision",
        "POST",
        "قرار العميد على نسخة الطلب: تصديق أو إعادة للتعديل أو رفض",
        frozenset(),
        reach=(
            "لا أحد حتى تُفعَّل إضافة حساب العميد (FEATURE_DEAN_APPROVAL). مفعّلاً: العميد ومن "
            "يُمنح دوره لمدة، على طلب بانتظار التصديق لم يعدّه"
        ),
    ),
    Rule(
        "expense-request-cancel",
        "POST",
        "إلغاء طلب صرف لم يُدفع، بسببه",
        FINANCE_MANAGER_ONLY,
        reach="ما لم يُدفع ولم يُلغَ",
    ),
    Rule(
        "expense-request-pay",
        "POST",
        "صرف طلب مصدَّق نقداً من خزينة اليوم بسند صرف",
        SPENDS,
        reach="طلب مصدَّق، والمتاح في الخزينة بعملته يكفيه",
    ),
    Rule("expense-vouchers", "GET", "سندات الصرف، الأحدث أولاً", SPENDS, reach=DEAN_READS),
    Rule("expense-voucher", "GET", "سند صرف واحد كما صُرف", SPENDS, reach=DEAN_READS),
    # Moving a student to another program.
    Rule(
        "transfers",
        "POST",
        "تحويل طالب إلى برنامج آخر من فصل يدرسه، ونقل مدفوعه رصيداً للالتحاق الجديد",
        WRITES_STUDENT_FILES,
        reach="التحاقات أقسامه إلى برامج أقسامه فقط، في عام مفتوح",
    ),
    # An academic suspension that takes back a move between years.
    Rule(
        "registration-suspend",
        "POST",
        "إلغاء قيد فتحه الترحيل بين عامين بالتعليق الأكاديمي، ونقل مدفوع العام رصيداً للطالب",
        WRITES_STUDENT_FILES,
        reach="التحاقات أقسامه فقط، في عام مفتوح",
    ),
    # Discount delegations.
    Rule(
        "discount-delegations",
        "GET",
        "قائمة تفويضات التخفيض",
        SIGNED_IN,
        reach="الشؤون العلمية وكبير المسجلين يرون الكل، وغيرهما تفويضاته فقط",
    ),
    Rule(
        "discount-delegations",
        "POST",
        "تفويض مسجل بالتخفيض بسقف ومدة ومرجع قرار",
        DELEGATES_DISCOUNTS,
        reach="لمن يحمل دور المسجل، ولا يفوّض أحد نفسه",
    ),
    Rule(
        "discount-delegation-registrars",
        "GET",
        "من يُفوَّض بالتخفيض: كل من يكتب ملفات الطلاب، مع أقسامه",
        DELEGATES_DISCOUNTS,
        reach="غير السائل نفسه، والأمر يتحقق من الدور عند المنح",
    ),
    Rule(
        "discount-delegation-revoke",
        "POST",
        "سحب تفويض التخفيض، بسبب مكتوب",
        DELEGATES_DISCOUNTS,
        reach="ما مُنح من التخفيض قبل السحب يبقى",
    ),
    # Roles and assignments.
    Rule("roles", "GET", "دليل الأدوار", SIGNED_IN, reach="مع ما يملكه السائل في كل دور"),
    Rule(
        "assignments",
        "GET",
        "قائمة التكليفات",
        SIGNED_IN,
        reach="تكليفاته، وما يشرف عليه (الجدول أدناه)",
    ),
    Rule(
        "grant-requests",
        "GET",
        "قائمة طلبات المنح",
        SIGNED_IN,
        reach="ما يخصه، وما يشرف عليه (الجدول أدناه)",
    ),
    *_by_role("grant-requests", "طلب منح دور", ADMIN_ONLY, others=OTHER_ROLES - {Role.DEAN.value}),
    Rule(
        "grant-requests",
        "POST",
        "طلب منح دور",
        frozenset(),
        about=frozenset({Role.DEAN.value}),
        reach="لا أحد حتى تُفعَّل إضافة حساب العميد (FEATURE_DEAN_APPROVAL)",
    ),
    Rule(
        "direct-grants",
        "POST",
        "منح دور مباشرة دون اعتماد",
        frozenset(),
        reach=(
            "لا أحد حتى يُفعَّل المنح المباشر (FEATURE_DIRECT_GRANTS). مفعّلاً: مدير النظام "
            "لكل دور عدا مدير النظام ومعتمِد الأدوار، ويُعلَّق اعتماد معتمِد الأدوار ورفضه وإنهاؤه"
        ),
    ),
    *_by_role("grant-request-approve", "اعتماد طلب منح", frozenset({Role.ROLE_APPROVER.value})),
    *_by_role("grant-request-reject", "رفض طلب منح", frozenset({Role.ROLE_APPROVER.value})),
    Rule(
        "grant-request-cancel",
        "POST",
        "إلغاء طلب منح",
        ADMIN_ONLY,
        reach="وصاحب الطلب يلغي طلبه أيّاً كان دوره",
    ),
    *_by_role(
        "assignment-revoke",
        "إنهاء تكليف",
        frozenset({Role.SYSTEM_ADMIN.value, Role.ROLE_APPROVER.value}),
    ),
    # The audit trail.
    Rule(
        "audit-registry",
        "GET",
        "سجل تدقيق مكتب التسجيل",
        CHIEF_REGISTRAR_ONLY,
        reach="ما فعله موظفو مكتب التسجيل وهم في أدوارهم",
    ),
    Rule(
        "audit-finance",
        "GET",
        "سجل تدقيق المالية",
        FINANCE_MANAGER_ONLY,
        reach="ما فعله موظفو المالية وهم في أدوارهم",
    ),
    Rule(
        "audit-access",
        "GET",
        "سجل تدقيق الحسابات والصلاحيات",
        ADMIN_ONLY,
        reach="أحداث الحسابات والأدوار والدخول وحدها، أياً كان فاعلها",
    ),
    # Accounts.
    Rule("accounts", "GET", "قائمة الحسابات", BROWSES_ACCOUNTS),
    Rule("account", "GET", "قراءة حساب", BROWSES_ACCOUNTS),
    Rule("accounts", "POST", "إنشاء حساب", ADMIN_ONLY),
    Rule("session-policy", "GET", "قراءة مدة قفل الشاشة والجلسة", ADMIN_ONLY),
    Rule("session-policy", "PUT", "ضبط مدة قفل الشاشة والجلسة", ADMIN_ONLY),
    Rule("account-password-setup", "POST", "إصدار رمز إعداد كلمة المرور", ADMIN_ONLY),
    Rule("account-deactivate", "POST", "تعطيل حساب", ADMIN_ONLY),
    Rule("account-activate", "POST", "تفعيل حساب", ADMIN_ONLY),
    Rule(
        "account-reset-second-factor",
        "POST",
        "إعادة ضبط المصادقة الثنائية لحساب",
        ADMIN_ONLY,
    ),
)


def allowed(rule: Rule, role: str | None) -> bool:
    """Whether a signed-in user holding this one role (or none) may call the endpoint."""
    if rule.access in (PUBLIC, SIGNED_IN):
        return True
    return role is not None and role in rule.access


# The document.

_ROLE_ORDER: tuple[str, ...] = tuple(Role.values)
_YES = "✓"
_NO = "—"


def _label(role: str) -> str:
    return str(Role(role).label)


def _labels(roles: frozenset[str]) -> str:
    if roles == ALL_ROLES:
        return "كل الأدوار"
    return "، ".join(_label(role) for role in _ROLE_ORDER if role in roles)


def _about(rule: Rule) -> str:
    if not rule.about:
        return ""
    if rule.about == OTHER_ROLES:
        return "سائر الأدوار"
    return _labels(rule.about)


def _path(rule: Rule) -> str:
    """The method and path as a caller writes them, read from the URL configuration."""
    from config.urls import api_v1

    pattern = next(str(entry.pattern) for entry in api_v1 if entry.name == rule.route)
    return f"`{rule.method} /api/v1/{pattern.replace('<int:pk>', '{id}')}`"


def _records_seen(role: str) -> str:
    seen = SEES_RECORDS_OF.get(role)
    if seen is None:
        return "ما يخصه فقط"
    if seen == ALL_ROLES:
        return "الكل"
    return "ما يخصه، وما يخص: " + _labels(seen)


def _departments_seen(role: str) -> str:
    return "أقسام تكليفه" if role in WORKS_IN_OWN_DEPARTMENTS else "كل الأقسام"


def _table(header: list[str], rows: list[list[str]]) -> list[str]:
    lines = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    lines += ["| " + " | ".join(row) + " |" for row in rows]
    return lines


def render() -> str:
    """The matrix as the Markdown document kept under docs/."""
    public = [rule for rule in RULES if rule.access == PUBLIC]
    signed_in = [rule for rule in RULES if rule.access == SIGNED_IN]
    by_role = [rule for rule in RULES if isinstance(rule.access, frozenset)]

    lines: list[str] = [
        "# مصفوفة الصلاحيات",
        "",
        "> هذه الصفحة مولَّدة من `backend/apps/access/matrix.py` بالأمر `make matrix`."
        " لا تُعدَّل باليد.",
        "",
        "كل مسار في الواجهة البرمجية له سطر هنا: من يستدعيه، وماذا يطال."
        " اختبار المصفوفة يستدعي كل مسار بكل دور ويقارن الرد بما في هذه الصفحة،"
        " ويفشل إذا وُجد مسار بلا سطر. الصفحة تغطي ما بُني حتى الآن،"
        " وكل مسار جديد يضيف سطره في التغيير نفسه.",
        "",
        "الصلاحية تُقرأ من التكليفات في قاعدة البيانات عند كل طلب، فسحب التكليف يسري فوراً."
        " من يحمل أكثر من دور له مجموع ما لأدواره.",
        "",
        "## ١. مسارات بلا تسجيل دخول",
        "",
        *_table(
            ["الفعل", "المسار", "ما يحميه"],
            [[rule.action, _path(rule), rule.reach] for rule in public],
        ),
        "",
        "## ٢. لكل من سجّل دخوله",
        "",
        "تشمل الحساب الذي لا يحمل أي دور."
        " عمود «قبل المصادقة الثنائية» يعني أن المسار مفتوح لصاحب دور يتطلبها ولم يفعّلها بعد.",
        "",
        *_table(
            ["الفعل", "المسار", "ما يطاله", "قبل المصادقة الثنائية"],
            [
                [
                    rule.action,
                    _path(rule),
                    rule.reach,
                    _YES if rule.before_second_factor else _NO,
                ]
                for rule in signed_in
            ],
        ),
        "",
        "## ٣. مسارات مقيّدة بالدور",
        "",
        "عمود «يخص» يظهر حين يتوقف الجواب على الدور موضوع الطلب:"
        " مدير المكتب يتصرف في أدوار موظفيه فقط.",
        "",
        *_table(
            ["الفعل", "المسار", "يخص", *[_label(role) for role in _ROLE_ORDER], "ملاحظة"],
            [
                [
                    rule.action,
                    _path(rule),
                    _about(rule),
                    *[_YES if role in rule.access else _NO for role in _ROLE_ORDER],
                    rule.reach,
                ]
                for rule in by_role
            ],
        ),
        "",
        "حساب بلا دور لا يستدعي شيئاً من هذا الجدول. ولا يعتمد أحد طلباً أعدّه هو أو طلباً لنفسه،"
        " مهما كان دوره.",
        "",
        "## ٤. ما يراه كل دور في القوائم",
        "",
        *_table(
            ["الدور", "التكليفات وطلبات المنح", "الأقسام", "ملفات الطلاب"],
            [
                [
                    _label(role),
                    _records_seen(role),
                    _departments_seen(role),
                    _departments_seen(role) if role in READS_STUDENT_FILES else _NO,
                ]
                for role in _ROLE_ORDER
            ],
        ),
        "",
        "حساب بلا دور يرى ما يخصه من طلبات المنح، ولا يرى قسماً ولا ملف طالب.",
        "",
        "## ٥. المصادقة الثنائية",
        "",
        f"تُلزم بها الأدوار: {_labels(NEEDS_SECOND_FACTOR)}."
        " صاحب أحد هذه الأدوار لا يفتح له قبل تفعيلها إلا ما وُسم في القسم ٢.",
        "",
    ]
    return "\n".join(lines)
