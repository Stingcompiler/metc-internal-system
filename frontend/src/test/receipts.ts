/** A synthetic receipt as the API sends it: the permit in src/test/permits, collected whole in cash. */

import { PERMIT } from "./permits";

export const RECEIPT = {
  id: 51,
  number: 1,
  permit_id: PERMIT.id,
  permit_number: PERMIT.number,
  enrollment_id: PERMIT.enrollment_id,
  student: PERMIT.student,
  program_name: PERMIT.program_name,
  department_name: PERMIT.department_name,
  currency: "SDG",
  total: "350000.00",
  business_date: "2026-12-02",
  posted_at: "2026-12-02T09:30:00Z",
  source: "direct",
  source_label: "مباشر",
  session_id: 8,
  received_by: "موظف الحسابات التجريبي",
  // The second term is still owed in full.
  remaining_now: "350000.00",
  credited: "0.00",
  change: null,
  parts: [
    {
      method: "cash",
      method_label: "نقد",
      currency: "SDG",
      amount: "350000.00",
      bank_account_id: null,
      bank_account: null,
      reference: "",
      rate_id: null,
      rate: null,
      equivalent: null,
    },
  ],
  allocations: PERMIT.lines.map((line) => ({
    charge_id: line.charge_id,
    fee_type: line.fee_type,
    fee_label: line.fee_label,
    term: line.term,
    amount: line.amount,
  })),
};
