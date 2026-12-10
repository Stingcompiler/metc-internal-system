/** Synthetic cash box sessions as the API sends them. */

export const CURRENCIES = [
  { code: "SDG", name: "جنيه سوداني", is_base: true },
  { code: "USD", name: "دولار أمريكي", is_base: false },
];

function figures(currency: string, overrides: Record<string, unknown> = {}) {
  return {
    currency,
    opening_expected: "0.00",
    opening_counted: "0.00",
    opening_difference: "0.00",
    opening_explanation: "",
    cash_in: "0.00",
    cash_out: "0.00",
    flows: [] as unknown[],
    expected: "0.00",
    closing_counted: null,
    closing_difference: null,
    closing_explanation: "",
    ...overrides,
  };
}

/** Yesterday's box, closed on 1,500 pounds and no dollars. */
export const LAST_CLOSED = {
  id: 7,
  business_date: "2026-12-01",
  status: "closed",
  status_label: "مقفلة",
  opened_by: "المدير المالي التجريبي",
  opened_at: "2026-12-01T06:00:00Z",
  closed_by: "موظف الخزينة",
  closed_at: "2026-12-01T14:00:00Z",
  figures: [
    figures("SDG", {
      opening_counted: "1500.00",
      opening_expected: "1500.00",
      expected: "1500.00",
      closing_counted: "1500.00",
      closing_difference: "0.00",
    }),
    figures("USD", { closing_counted: "0.00", closing_difference: "0.00" }),
  ],
};

/** Today's box: opened with twenty dollars nobody expected, and one permit taken in pounds. */
export const OPEN_SESSION = {
  id: 8,
  business_date: "2026-12-02",
  status: "open",
  status_label: "مفتوحة",
  opened_by: "المدير المالي التجريبي",
  opened_at: "2026-12-02T06:00:00Z",
  closed_by: null,
  closed_at: null,
  closes_at: "2026-12-03T06:00:00Z",
  closed_automatically: false,
  figures: [
    figures("SDG", {
      opening_expected: "1500.00",
      opening_counted: "1500.00",
      cash_in: "350000.00",
      flows: [{ document_type: "payments.receipt", direction: "in", documents: 1, total: "350000.00" }],
      expected: "351500.00",
    }),
    figures("USD", {
      opening_counted: "20.00",
      opening_difference: "20.00",
      opening_explanation: "ورقة وُجدت في الدرج",
      expected: "20.00",
    }),
  ],
};

export const CLOSED_TODAY = {
  ...OPEN_SESSION,
  status: "closed",
  status_label: "مقفلة",
  closed_by: "موظف الخزينة",
  closed_at: "2026-12-02T14:00:00Z",
  figures: OPEN_SESSION.figures.map((row) => ({
    ...row,
    closing_counted: row.expected,
    closing_difference: "0.00",
  })),
};

export const MOVEMENT = {
  id: 41,
  document_type: "payments.receipt",
  document_id: 1,
  account_kind: "cash",
  account_label: "نقد",
  direction: "in",
  direction_label: "داخل",
  currency: "SDG",
  amount: "350000.00",
  business_date: "2026-12-02",
  session_id: 8,
  created_by: "موظف الحسابات التجريبي",
  created_at: "2026-12-02T09:30:00Z",
};
