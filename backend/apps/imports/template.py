"""The start-up template: its sheets, their columns, and the blank workbook the college fills.

The college hands over one workbook (plan §14, «قالب موحّد»). Each sheet names its
columns in its first line, in Arabic as below; their order does not matter. The
students sheet is the student as the college's records stand: the file, the
program, the last term studied and the credit held. The charges sheet is what
each student owed and had paid, fee by fee and term by term. The banks and cash
sheets are not imported: they are what the system's own bank accounts and first
cash count are matched against.
"""

from dataclasses import dataclass
from io import BytesIO

from openpyxl import Workbook
from openpyxl.styles import Font
from openpyxl.worksheet.datavalidation import DataValidation

from apps.imports.models import ImportRow

TEXT = "text"
DATE = "date"
YEAR = "year"
WHOLE = "whole"
MONEY = "money"


@dataclass(frozen=True)
class Column:
    header: str
    field: str
    kind: str = TEXT
    required: bool = True
    choices: tuple[tuple[str, str], ...] = ()
    """(what the sheet says, what is stored), for a column of a few values."""
    default: str = ""
    note: str = ""


ID_KINDS = (("الرقم الوطني", "national_id"), ("جواز السفر", "passport"))
PATHS = (("قبول جديد", "regular"), ("تحويل", "transfer"), ("تجسير", "bridging"))
HALVES = (("1", "1"), ("2", "2"))
FEES = (("رسوم التسجيل", "registration"), ("رسوم الدراسة", "tuition"))

KEY = Column(
    "المفتاح",
    "key",
    note="رقم الطالب في السجل القديم. واحد لكل طالب، ويربط أسطره في الأوراق، "
    "وبه لا يُرحَّل الطالب مرتين.",
)

STUDENTS: tuple[Column, ...] = (
    KEY,
    Column("رمز القسم", "department", note="كما في النظام، مثل IT."),
    Column("البرنامج", "program", note="اسمه كما في النظام."),
    Column("الاسم بالعربية", "name_ar"),
    Column("الاسم بالإنجليزية", "name_en"),
    Column("تاريخ الميلاد", "birth_date", DATE),
    Column("الجنسية", "nationality"),
    Column("نوع الهوية", "id_document_kind", choices=ID_KINDS),
    Column("رقم الهوية", "id_document_no"),
    Column("الرقم الجامعي", "university_no", required=False),
    Column("الهاتف", "phone"),
    Column("البريد الإلكتروني", "email", required=False),
    Column("ولي الأمر", "guardian_name"),
    Column("هاتف ولي الأمر", "guardian_phone"),
    Column("عنوان ولي الأمر", "guardian_address", required=False),
    Column("مهنة ولي الأمر", "guardian_occupation", required=False),
    Column("نوع الشهادة السابقة", "prior_certificate", note="اسمها كما في النظام."),
    Column("تاريخ الشهادة السابقة", "prior_certificate_date", DATE),
    Column("عام القبول", "admission_year", YEAR, note="سنة بدايته، مثل 2024 للعام 2024-2025."),
    Column("عام بدء الدراسة", "study_start_year", YEAR, required=False, note="عام القبول إن فرغ."),
    Column("مسار الالتحاق", "admission_path", choices=PATHS, required=False, default="regular"),
    Column("المؤهل السابق", "prior_qualification", required=False, note="للمحوَّل والتجسير."),
    Column("مستوى الدخول", "entry_level_no", WHOLE, required=False, default="1"),
    Column("مرجع قرار القبول", "entry_decision_reference", required=False),
    Column("رسوم الدراسة السنوية", "tuition_annual_base", MONEY, note="بعملة الطالب."),
    Column("تخفيض الدخول", "entry_discount", MONEY, required=False, default="0"),
    Column("عام آخر قيد", "last_year", YEAR, note="آخر فصل درسه الطالب."),
    Column("نصف العام", "last_half", choices=HALVES, note="1 للفصل الأول من العام، 2 للثاني."),
    Column("الفصل الدراسي", "last_semester_no", WHOLE, note="من 1 إلى آخر فصل في البرنامج."),
    Column("الرصيد الدائن", "credit", MONEY, required=False, default="0", note="ما للطالب."),
    Column(
        "الحالة",
        "status",
        required=False,
        default="نشط",
        note="كما في السجل القديم. يُستورد الطالب نشطاً، وتُوثَّق غيرها بقرارها بعد الترحيل.",
    ),
)

CHARGES: tuple[Column, ...] = (
    KEY,
    Column("العام", "year", YEAR),
    Column("نصف العام", "half", choices=HALVES),
    Column("الفصل الدراسي", "semester_no", WHOLE, note="الذي درسه الطالب في ذلك الفصل."),
    Column("نوع الرسوم", "fee_type", choices=FEES),
    Column("المستحق", "owed", MONEY, note="بعد التخفيض، بعملة الطالب."),
    Column("المسدد", "paid", MONEY, required=False, default="0", note="ما دُفع منه قبل النظام."),
)

BANKS: tuple[Column, ...] = (
    Column("البنك", "bank_name"),
    Column("رقم الحساب", "account_no"),
    Column("العملة", "currency", note="SDG أو USD."),
    Column("الرصيد", "balance", MONEY),
)

CASH: tuple[Column, ...] = (
    Column("العملة", "currency", note="SDG أو USD."),
    Column("الرصيد", "balance", MONEY),
)

SHEETS: dict[str, tuple[str, tuple[Column, ...]]] = {
    ImportRow.Sheet.STUDENTS.value: ("الطلاب", STUDENTS),
    ImportRow.Sheet.CHARGES.value: ("المستحقات", CHARGES),
    ImportRow.Sheet.BANKS.value: ("البنوك", BANKS),
    ImportRow.Sheet.CASH.value: ("الخزينة", CASH),
}

GUIDE = "الإرشادات"
GUIDE_LINES: tuple[str, ...] = (
    "قالب بيانات بدء التشغيل لنظام كلية الشرق الأوسط التكنولوجية.",
    "كل ورقة سطرها الأول عناوين أعمدتها كما هي، وترتيب الأعمدة لا يهم.",
    "الطلاب: سطر لكل طالب كما يقف سجله اليوم.",
    "المستحقات: سطر لكل نوع رسوم من كل فصل عليه شيء أو دُفع منه شيء، بعملة الطالب.",
    "البنوك والخزينة: لا تُستورد. تُطابق بها أرصدة الحسابات البنكية وأول جرد في النظام.",
    "التواريخ يوم/شهر/سنة أو سنة-شهر-يوم. المبالغ بخانتين عشريتين على الأكثر.",
    "يُرفع الملف كاملاً في كل مرة. ما رُحِّل من قبل بمفتاحه لا يُرحَّل ثانية.",
)


def build() -> bytes:
    """The blank template, with a guide sheet and every column described under its header."""
    book = Workbook()
    guide = book.create_sheet(GUIDE, 0)
    book.remove(book.worksheets[1])  # the blank sheet a new workbook starts with
    guide.sheet_view.rightToLeft = True
    for line in GUIDE_LINES:
        guide.append([line])
    guide.column_dimensions["A"].width = 100
    for title, columns in SHEETS.values():
        sheet = book.create_sheet(title)
        sheet.sheet_view.rightToLeft = True
        sheet.append([column.header for column in columns])
        for cell in sheet[1]:
            cell.font = Font(bold=True)
        for index, column in enumerate(columns, start=1):
            letter = sheet.cell(row=1, column=index).column_letter
            sheet.column_dimensions[letter].width = max(14, len(column.header) + 4)
            if column.choices:
                allowed = ",".join(shown for shown, _ in column.choices)
                rule = DataValidation(type="list", formula1=f'"{allowed}"', allow_blank=True)
                sheet.add_data_validation(rule)
                rule.add(f"{letter}2:{letter}10000")
        guide.append([])
        guide.append([title])
        for column in columns:
            needed = "لازم" if column.required else "اختياري"
            guide.append([f"{column.header} ({needed}): {column.note}".rstrip(": ")])
    out = BytesIO()
    book.save(out)
    return out.getvalue()
