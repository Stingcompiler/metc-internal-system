/** A synthetic student file, its enrollment and its statement, as the API sends them. */

export const IT = { id: 1, code: "IT", name: "تقانة المعلومات" };
export const BA = { id: 2, code: "BA", name: "إدارة الأعمال" };

export const YEAR = {
  id: 5,
  start_year: 2026,
  name: "2026-2027",
  status: "open",
  status_label: "مفتوح",
  opened_at: "2026-08-01T08:00:00Z",
  studied: true,
  not_studied_reason: "",
  terms: [],
  registration_fee: [],
  withdrawal_fee: { before: [], after: [] },
  exam_fee: [],
  certificate_fees: [],
};
export const CLOSED = { ...YEAR, id: 4, start_year: 2025, name: "2025-2026", status: "closed" };
export const COHORT = { id: 5, start_year: 2026, name: "2026-2027", status: "open", studied: true };
export const PROGRAM = {
  id: 7,
  department: IT,
  name: "علوم الحاسوب",
  degree_level: "bachelor",
  degree_label: "بكالوريوس",
  last_semester_no: 8,
  is_active: true,
};
export const RETIRED = { ...PROGRAM, id: 8, name: "برنامج موقوف", is_active: false };
export const SUDANESE = { id: 1, code: "sudanese", name: "شهادة سودانية", currency: "SDG" };
export const FOREIGN = { id: 2, code: "foreign", name: "شهادة غير سودانية", currency: "USD" };
export const TARIFFS = [
  { id: 1, cohort_year: COHORT, currency: "SDG", annual_amount: "600000.00" },
  { id: 2, cohort_year: COHORT, currency: "USD", annual_amount: "600.50" },
];

export const ENROLLMENT = {
  id: 9,
  program: PROGRAM,
  admission_year: COHORT,
  study_start_year: COHORT,
  admission_path: "regular",
  admission_path_label: "قبول جديد",
  prior_qualification: "",
  entry_level_no: 1,
  entry_decision_reference: "",
  currency: "SDG",
  tuition_annual_base: "600000.00",
  entry_discount: "0.00",
  tuition_annual_net: "600000.00",
  tuition_now_base: "600000.00",
  tuition_now_net: "600000.00",
  tuition_corrections: [],
  docs_status: "complete",
  docs_status_label: "مستندات القبول مكتملة",
  docs_note: "",
  admin_status: "active",
  admin_status_label: "نشط",
  examinee_years: [],
  transferred_from: null,
  transferred_to: null,
  created_at: "2026-09-02T08:00:00Z",
};
export const STUDENT = {
  id: 3,
  system_no: "IT-00001",
  university_no: "",
  name_ar: "منى أحمد علي",
  name_en: "Mona Ahmed Ali",
  birth_date: "2007-03-15",
  nationality: "سودانية",
  id_document_kind: "national_id",
  id_document_kind_label: "الرقم الوطني",
  id_document_no: "A1234567",
  phone: "0912345678",
  email: "",
  guardian_name: "أحمد علي",
  guardian_phone: "0912000000",
  guardian_address: "",
  guardian_occupation: "",
  prior_certificate_type: SUDANESE,
  prior_certificate_date: "2025-07-01",
  enrollments: [ENROLLMENT],
  identity_shown: true,
  incomplete: false,
  created_at: "2026-09-02T08:00:00Z",
};
/** A file opened from a list: a name, a university number and the certificate chosen for it. */
export const LISTED = {
  ...STUDENT,
  university_no: "U-2026-0041",
  name_en: "",
  birth_date: null,
  nationality: "",
  id_document_kind: "",
  id_document_kind_label: "",
  id_document_no: "",
  phone: "",
  guardian_name: "",
  guardian_phone: "",
  prior_certificate_date: null,
  incomplete: true,
};
export const BRIEF = {
  id: 3,
  system_no: "IT-00001",
  university_no: "",
  name_ar: "منى أحمد علي",
  name_en: "Mona Ahmed Ali",
  incomplete: false,
  enrollments: [
    {
      id: 9,
      program_name: "علوم الحاسوب",
      department_code: "IT",
      admission_year_name: "2026-2027",
      currency: "SDG",
      docs_status: "complete",
      admin_status: "active",
      current: null as null | {
        id: number;
        year_name: string;
        term_half: number;
        level_no: number;
        semester_no: number;
        payment_status: string;
      },
    },
  ],
};

export function charge(id: number, fee: [string, string], net: string, paid: string, left: string) {
  return {
    id,
    fee_type: fee[0],
    fee_label: fee[1],
    currency: "SDG",
    original: net,
    discount: "0.00",
    discount_given: null,
    relief: "0.00",
    net,
    paid,
    remaining: left,
  };
}
export const REGISTRATION_FEE: [string, string] = ["registration", "رسوم التسجيل"];
export const TUITION: [string, string] = ["tuition", "الرسوم الدراسية"];
export const TERM_1 = { id: 11, year_id: 5, year_name: "2026-2027", half: 1, half_label: "الفصل الأول" };
export const TERM_2 = { id: 12, year_id: 5, year_name: "2026-2027", half: 2, half_label: "الفصل الثاني" };
export const STATEMENT = {
  enrollment_id: 9,
  student: { id: 3, system_no: "IT-00001", name_ar: "منى أحمد علي" },
  currency: "SDG",
  terms: [
    {
      term: TERM_1,
      registration: {
        id: 21,
        level_no: 2,
        semester_no: 3,
        kind: "regular",
        kind_label: "عادي",
        academic_decision: "approved",
        academic_decision_label: "معتمد",
        payment_status: "registered",
        payment_status_label: "مسجل",
        created_at: "2026-09-03T08:00:00Z",
      },
      charges: [
        charge(31, REGISTRATION_FEE, "50000.00", "50000.00", "0.00"),
        charge(32, TUITION, "300000.00", "100000.00", "200000.00"),
      ],
      net: "350000.00",
      paid: "150000.00",
      remaining: "200000.00",
    },
    {
      term: TERM_2,
      registration: null,
      charges: [
        charge(33, REGISTRATION_FEE, "50000.00", "0.00", "50000.00"),
        charge(34, TUITION, "300000.00", "0.00", "300000.00"),
      ],
      net: "350000.00",
      paid: "0.00",
      remaining: "350000.00",
    },
  ],
  net: "700000.00",
  paid: "150000.00",
  remaining: "550000.00",
  credit: "0.00",
  credit_held: "0.00",
  credit_available: "0.00",
};
/** The year after the cohort's, and a student sitting its exams from outside. */
export const NEXT = { id: 6, start_year: 2027, name: "2027-2028", status: "open", studied: true };
export const EXAMINEE = {
  id: 41,
  year: NEXT,
  reason: "يجلس لامتحان مادتين",
  reference: "طلب اصطناعي 4",
  created_by: { id: 4, full_name: "مسجل تقانة المعلومات" },
  created_at: "2027-09-02T08:00:00Z",
  ends_on: null,
  end_reason: "",
  ended_by: null,
};
export const EXAMINEE_ENDED = {
  ...EXAMINEE,
  id: 40,
  year: COHORT,
  ends_on: "2026-12-01",
  end_reason: "عدل عن الامتحان",
  ended_by: { id: 2, full_name: "كبير المسجلين" },
};

export const NOTHING_OWED ={ ...STATEMENT, terms: [], net: "0.00", paid: "0.00", remaining: "0.00" };
