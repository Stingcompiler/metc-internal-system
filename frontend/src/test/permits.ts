/** A synthetic permit as the API sends it: the first term of the student in src/test/students. */

import { TERM_1 } from "./students";

export const PERMIT = {
  id: 21,
  number: 4,
  kind: "individual",
  kind_label: "فردي",
  state: "issued",
  state_label: "صادر",
  currency: "SDG",
  total: "350000.00",
  expires_on: "2026-12-09",
  enrollment_id: 9,
  student: { id: 3, system_no: "IT-00001", university_no: "", name_ar: "منى أحمد علي" },
  program_name: "علوم الحاسوب",
  department_name: "تقانة المعلومات",
  issued_at: "2026-12-02T08:00:00Z",
  issued_by: "مسجل تقانة المعلومات",
  cancel_reason: "",
  cancelled_at: null,
  cancelled_by: null,
  replaces: null,
  replaced_by: null,
  lines: [
    {
      charge_id: 31,
      fee_type: "registration",
      fee_label: "رسوم التسجيل",
      term: TERM_1,
      amount: "50000.00",
    },
    {
      charge_id: 32,
      fee_type: "tuition",
      fee_label: "الرسوم الدراسية",
      term: TERM_1,
      amount: "300000.00",
    },
  ],
};

export const CANCELLED = {
  ...PERMIT,
  state: "cancelled",
  state_label: "ملغى",
  cancel_reason: "مبلغ خاطئ",
  cancelled_at: "2026-12-02T09:00:00Z",
  cancelled_by: "مسجل تقانة المعلومات",
};

/** The permit above, replaced by an instalment of it. */
export const REPLACED = {
  ...PERMIT,
  state: "replaced",
  state_label: "مستبدل",
  cancel_reason: "طلب الطالب السداد على قسطين",
  cancelled_at: "2026-12-02T09:00:00Z",
  cancelled_by: "مسجل تقانة المعلومات",
  replaced_by: { id: 22, number: 5 },
};

export const REPLACEMENT = {
  ...PERMIT,
  id: 22,
  number: 5,
  total: "200000.00",
  replaces: { id: 21, number: 4 },
  lines: [{ ...PERMIT.lines[0] }, { ...PERMIT.lines[1], amount: "150000.00" }],
};
