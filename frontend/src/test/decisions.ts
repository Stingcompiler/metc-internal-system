/** Synthetic status decisions of the enrollment in src/test/students, as the API sends them. */

import { TERM_1 } from "./students";

const REGISTRAR = { id: 2, full_name: "مسجل تقانة المعلومات" };

/** A freeze asked after the cutoff, waiting for its permit to be collected. */
export const FREEZE_WAITING = {
  id: 41,
  enrollment_id: 9,
  kind: "freeze",
  kind_label: "تجميد",
  cause: "",
  // The server names a blank choice with a dash.
  cause_label: "—",
  state: "awaiting_payment",
  state_label: "بانتظار السداد",
  term: TERM_1,
  timing: "after",
  timing_label: "بعد الحد الفاصل",
  reason: "ظروف أسرية",
  reference: "",
  requested_by: REGISTRAR,
  requested_at: "2026-12-02T08:00:00Z",
  approved_at: null,
  cancelled_by: null,
  cancelled_at: null,
  cancel_reason: "",
  permits: [
    {
      id: 22,
      number: 5,
      currency: "SDG",
      total: "250000.00",
      expires_on: "2026-12-09",
      state: "issued",
      state_label: "صادر",
    },
  ],
};

export const FREEZE_CANCELLED = {
  ...FREEZE_WAITING,
  state: "cancelled",
  state_label: "ملغى",
  cancelled_by: REGISTRAR,
  cancelled_at: "2026-12-02T09:00:00Z",
  cancel_reason: "عدل الطالب عن التجميد",
  permits: [{ ...FREEZE_WAITING.permits[0], state: "cancelled", state_label: "ملغى" }],
};

/** A withdrawal on death, recorded on its reference and approved at once. */
export const DEATH = {
  ...FREEZE_WAITING,
  id: 42,
  kind: "withdrawal",
  kind_label: "انسحاب",
  cause: "death",
  cause_label: "وفاة",
  state: "approved",
  state_label: "معتمد",
  term: null,
  timing: "",
  timing_label: "—",
  reason: "توفي الطالب",
  reference: "خطاب الأسرة 12",
  approved_at: "2026-12-02T08:00:00Z",
  permits: [],
};
