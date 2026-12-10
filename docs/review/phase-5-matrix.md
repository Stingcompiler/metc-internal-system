# المرحلة 5: جدول كل حالة × كل أمر

> هذه الصفحة مخرجات `docs/review/tools/states.py` كما طبعها، على نسختين من قاعدتَي حِمل عشوائي (`load.py`) شُغّلتا على `main` عند `31a22d8`. لا تُعدَّل باليد.

كل خانة ما أجابت به السجلات المجرَّبة حين نودي الأمر عليها بدور يملكه: `→ x` انتقال إلى الحالة x، `✓` أمر قُبل وبقيت الحالة، `✗ رمز` رفض برمزه، `—` لا شيء يُسأل عنه الأمر في هذا السجل. الرقم بعد `×` عدد السجلات التي أجابت بذلك. كل تجربة أُلغيت بعدها، فلم يُكتب في القاعدة شيء.

قراءة الجدول والحكم على خاناته في [تقرير المرحلة 5](phase-5.md).

---

# القاعدة الأولى: عامان مفتوحان (البذرة 9، 3,000 خطوة)

## ما في القاعدة عند البدء

| الحقل | الحالات وأعدادها |
|---|---|
| الالتحاق | `active` 247، `frozen` 31، `graduated` 13، `transferred` 82، `withdrawn` 28 |
| قرار القيد | `approved` 714، `cancelled` 9، `pending_review` 91، `repeat` 7، `suspended_academic` 13 |
| قرار الحالة | `approved` 275، `awaiting_payment` 4، `cancelled` 14 |
| الإذن | `cancelled` 58، `collected` 546، `issued` 26، `replaced` 63 |
| طلب الشهادة | `academic_review` 1، `cancelled` 3، `cleared` 3، `closed_ineligible` 2، `delivered` 9، `eligible` 1، `finance_review` 11، `returned_to_registrar` 1، `settlement` 2، `submitted` 18 |
| طلب الصرف | `approved` 2، `awaiting_approval` 5، `cancelled` 15، `paid` 14 |
| جلسة الخزينة | `closed` 19، `open` 1 |
| العام | `open` 2 |

## جلسة الخزينة: `treasury.CashSession.status`

| حال الخزينة | `open_session` | `close_session` | `collect (نقداً)` | `pay_expense_request` |
|---|---|---|---|---|
| لا جلسة مفتوحة | → open | — | ✗ NO_OPEN_SESSION | ✗ NO_OPEN_SESSION |
| `open` | ✗ SESSION_ALREADY_OPEN | → closed | ✓ | ✓ |
| `closed` (بيد أمينها أو تلقائياً بعد 24 ساعة) | → open (جلسة جديدة، منذ ٢٠٢٦-١٢-١٠) | ✗ SESSION_CLOSED | ✗ NO_OPEN_SESSION | ✗ NO_OPEN_SESSION |
| `open` ومرّت 24 ساعة | → open (تُقفل تلقائياً أولاً) | ✗ SESSION_RAN_OUT | ✗ NO_OPEN_SESSION | ✗ NO_OPEN_SESSION |

## طلب الصرف: `expenses.ExpenseRequest.status`

| الحالة | العيّنة | `change_expense_request` | `record_paper_approval` | `pay_expense_request` | `cancel_expense_request` |
|---|---|---|---|---|---|
| `awaiting_approval` | 5 | ✓ | → approved | ✗ APPROVAL_REQUIRED | → cancelled |
| `approved` | 2 | → awaiting_approval | ✗ EXPENSE_REQUEST_NOT_AWAITING | → paid | → cancelled |
| `paid` | 6 | ✗ EXPENSE_REQUEST_CLOSED | ✗ EXPENSE_REQUEST_NOT_AWAITING | ✗ EXPENSE_REQUEST_PAID | ✗ EXPENSE_REQUEST_CLOSED |
| `cancelled` | 6 | ✗ EXPENSE_REQUEST_CLOSED | ✗ EXPENSE_REQUEST_NOT_AWAITING | ✗ EXPENSE_REQUEST_CLOSED | ✗ EXPENSE_REQUEST_CLOSED |
| `returned` | 0 | لا عيّنة | لا عيّنة | لا عيّنة | لا عيّنة |
| `rejected` | 0 | لا عيّنة | لا عيّنة | لا عيّنة | لا عيّنة |

## الحالة الإدارية للالتحاق: `students.Enrollment.admin_status` (1 من 2)

| الحالة | العيّنة | `request_freeze` | `request_withdrawal (اختياري)` | `request_withdrawal (وفاة)` | `unfreeze` | `return_from_withdrawal` | `unsuspend` | `graduate` |
|---|---|---|---|---|---|---|---|---|
| `active` | 6 | → frozen ×3<br>→ active + طلب freeze ×2<br>✗ NOT_LATEST_TERM ×1 | → active + طلب withdrawal ×4<br>→ withdrawn ×2 | → withdrawn | ✗ NOT_FROZEN | ✗ NOT_WITHDRAWN | ✗ NOT_SUSPENDED | ✗ NOT_LAST_SEMESTER |
| `active + طلب بانتظار السداد` | 4 | ✗ DECISION_PENDING | ✗ DECISION_PENDING | ✗ DECISION_PENDING | ✗ NOT_FROZEN | ✗ NOT_WITHDRAWN | ✗ NOT_SUSPENDED | ✗ DECISION_PENDING |
| `active + ممتحن من الخارج` | 6 | — ×3<br>→ frozen + ممتحن من الخارج ×2<br>→ active + طلب freeze + ممتحن من الخارج ×1 | — ×3<br>→ active + طلب withdrawal + ممتحن من الخارج ×3 | → withdrawn + ممتحن من الخارج | ✗ NOT_FROZEN | ✗ NOT_WITHDRAWN | ✗ NOT_SUSPENDED | ✗ NOT_LAST_SEMESTER ×5<br>→ graduated + ممتحن من الخارج ×1 |
| `frozen` | 6 | ✗ ENROLLMENT_NOT_ACTIVE | ✗ ENROLLMENT_NOT_ACTIVE | → withdrawn | → active | ✗ NOT_WITHDRAWN | ✗ NOT_SUSPENDED | ✗ ENROLLMENT_NOT_ACTIVE |
| `withdrawn` | 6 | ✗ ENROLLMENT_NOT_ACTIVE | ✗ ENROLLMENT_NOT_ACTIVE | ✗ ALREADY_WITHDRAWN | ✗ NOT_FROZEN | → active | ✗ NOT_SUSPENDED | ✗ ENROLLMENT_NOT_ACTIVE |
| `graduated` | 6 | ✗ ENROLLMENT_NOT_ACTIVE | ✗ ENROLLMENT_NOT_ACTIVE | → withdrawn ×5<br>✗ PERMIT_OPEN ×1 | ✗ NOT_FROZEN | ✗ NOT_WITHDRAWN | ✗ NOT_SUSPENDED | ✗ ENROLLMENT_NOT_ACTIVE |
| `financially_suspended` | 6 | ✗ ENROLLMENT_NOT_ACTIVE | ✗ ENROLLMENT_NOT_ACTIVE | → withdrawn ×5<br>→ withdrawn + ممتحن من الخارج ×1 | ✗ NOT_FROZEN | ✗ NOT_WITHDRAWN | → active ×5<br>→ active + ممتحن من الخارج ×1 | ✗ ENROLLMENT_NOT_ACTIVE |
| `transferred` | 6 | ✗ ENROLLMENT_NOT_ACTIVE | ✗ ENROLLMENT_NOT_ACTIVE | → withdrawn | ✗ NOT_FROZEN | ✗ NOT_WITHDRAWN | ✗ NOT_SUSPENDED | ✗ ENROLLMENT_NOT_ACTIVE |

## الحالة الإدارية للالتحاق (2 من 2)

| الحالة | العيّنة | `mark_external_examinee` | `register_for_term` | `transfer_program` | `issue_permit` | `issue_settlement_permit` | `spend_credit` | `submit_request (شهادة)` | `set_docs_status` |
|---|---|---|---|---|---|---|---|---|---|
| `active` | 6 | ✗ REGISTERED_IN_YEAR ×3<br>✗ YEAR_BEFORE_STUDY_START ×3 | — ×3<br>✓ ×2<br>✗ SEMESTER_TERM_MISMATCH ×1 | → transferred | ✗ NOTHING_DUE ×4<br>✓ ×2 | ✗ NOTHING_DUE ×3<br>✓ ×3 | ✗ NOTHING_DUE ×4<br>✗ CREDIT_SHORT ×2 | ✓ | ✓ |
| `active + طلب بانتظار السداد` | 4 | ✗ DECISION_PENDING | — ×3<br>✓ ×1 | ✗ DECISION_PENDING | ✗ PERMIT_OPEN | ✗ PERMIT_OPEN | ✗ PERMIT_OPEN | ✓ | ✓ |
| `active + ممتحن من الخارج` | 6 | ✗ EXAMINEE_EXISTS ×5<br>✗ REGISTERED_IN_YEAR ×1 | ✗ EXTERNAL_EXAMINEE ×4<br>— ×2 | — ×3<br>→ transferred + ممتحن من الخارج ×2<br>✗ ENROLLMENT_EXISTS ×1 | — ×3<br>✗ NOTHING_DUE ×2<br>✓ ×1 | ✗ NOTHING_DUE ×4<br>✓ ×2 | — ×3<br>✗ NOTHING_DUE ×2<br>✗ CREDIT_SHORT ×1 | ✓ | ✓ |
| `frozen` | 6 | ✗ ENROLLMENT_NOT_ACTIVE | ✗ ENROLLMENT_NOT_ACTIVE | ✗ ENROLLMENT_NOT_ACTIVE | ✗ ENROLLMENT_NOT_ACTIVE | ✗ NOTHING_DUE | ✗ ENROLLMENT_NOT_ACTIVE | ✓ | ✓ |
| `withdrawn` | 6 | ✗ ENROLLMENT_NOT_ACTIVE | ✗ ENROLLMENT_NOT_ACTIVE ×4<br>— ×2 | ✗ ENROLLMENT_NOT_ACTIVE | ✗ ENROLLMENT_NOT_ACTIVE | ✗ NOTHING_DUE ×3<br>✓ ×3 | ✗ ENROLLMENT_NOT_ACTIVE | ✓ ×5<br>✗ CERTIFICATE_REQUEST_RUNNING ×1 | ✓ |
| `graduated` | 6 | ✗ ENROLLMENT_NOT_ACTIVE | ✗ ENROLLMENT_NOT_ACTIVE | ✗ ENROLLMENT_NOT_ACTIVE | ✗ NOTHING_DUE ×3<br>✗ DOCS_PENDING ×1<br>✓ ×1<br>✗ PERMIT_OPEN ×1 | ✗ NOTHING_DUE ×4<br>✓ ×1<br>✗ PERMIT_OPEN ×1 | ✗ NOTHING_DUE ×3<br>✗ DOCS_PENDING ×1<br>✗ CREDIT_SHORT ×1<br>✗ PERMIT_OPEN ×1 | ✓ | ✓ |
| `financially_suspended` | 6 | ✗ ENROLLMENT_NOT_ACTIVE | ✗ ENROLLMENT_NOT_ACTIVE ×3<br>— ×3 | ✗ ENROLLMENT_NOT_ACTIVE | ✗ ENROLLMENT_NOT_ACTIVE | ✓ ×5<br>✗ NOTHING_DUE ×1 | ✗ ENROLLMENT_NOT_ACTIVE | ✓ | ✓ |
| `transferred` | 6 | ✗ ENROLLMENT_NOT_ACTIVE | ✗ ENROLLMENT_NOT_ACTIVE | ✗ ENROLLMENT_NOT_ACTIVE | ✗ ENROLLMENT_NOT_ACTIVE | ✗ NOTHING_DUE ×4<br>✓ ×2 | ✗ ENROLLMENT_NOT_ACTIVE | ✗ CERTIFICATE_REQUEST_RUNNING ×3<br>✓ ×3 | ✓ |

## القرار الأكاديمي للقيد: `students.TermRegistration.academic_decision` (قيود طلاب نشطين في عام مفتوح)

| الحالة | العيّنة | `correct_registration (اعتماد)` | `correct_registration (إعادة)` | `correct_registration (تعليق)` | `suspend_after_promotion` | `issue_permit` | `request_freeze` | `register_for_term (ثانية)` |
|---|---|---|---|---|---|---|---|---|
| `pending_review` | 6 | ✗ REGISTRATION_NOT_LATEST | ✗ REGISTRATION_NOT_LATEST | ✗ REGISTRATION_NOT_LATEST | ✗ REGISTRATION_NOT_LATEST | ✗ NOTHING_DUE ×4<br>✗ DOCS_PENDING ×1<br>✓ ×1 | ✗ NOT_LATEST_TERM | ✗ REGISTRATION_EXISTS |
| `approved` | 6 | ✗ REGISTRATION_NOT_LATEST ×3<br>✗ NOTHING_TO_CORRECT ×3 | ✗ REGISTRATION_NOT_LATEST ×3<br>✗ SEMESTER_TERM_MISMATCH ×2<br>→ repeat/repeat/فصل 1 ×1 | ✗ REGISTRATION_NOT_LATEST ×3<br>✗ NOTHING_TO_CORRECT ×3 | ✗ REGISTRATION_NOT_LATEST ×3<br>✗ NOT_A_MOVE_BETWEEN_YEARS ×2<br>→ regular/cancelled/فصل 3 ×1 | ✗ NOTHING_DUE ×4<br>✓ ×2 | ✗ NOT_LATEST_TERM ×3<br>✓ ×3 | ✗ REGISTRATION_EXISTS |
| `repeat` | 4 | → regular/approved/فصل 3 ×3<br>✗ REGISTRATION_NOT_LATEST ×1 | ✗ NOTHING_TO_CORRECT ×3<br>✗ REGISTRATION_NOT_LATEST ×1 | → regular/approved/فصل 3 ×3<br>✗ REGISTRATION_NOT_LATEST ×1 | ✗ NOT_A_MOVE_BETWEEN_YEARS ×3<br>✗ REGISTRATION_NOT_LATEST ×1 | ✓ ×2<br>✗ NOTHING_DUE ×1<br>✗ PERMIT_OPEN ×1 | ✓ ×2<br>✗ NOT_LATEST_TERM ×1<br>✗ PERMIT_OPEN ×1 | ✗ REGISTRATION_EXISTS |
| `suspended_academic` | 6 | ✗ REGISTRATION_NOT_LATEST ×5<br>→ regular/approved/فصل 2 ×1 | ✗ REGISTRATION_NOT_LATEST ×5<br>✗ SEMESTER_TERM_MISMATCH ×1 | ✗ REGISTRATION_NOT_LATEST ×5<br>→ regular/approved/فصل 2 ×1 | ✗ REGISTRATION_NOT_LATEST ×5<br>✗ NOT_A_MOVE_BETWEEN_YEARS ×1 | ✗ NOTHING_DUE ×5<br>✓ ×1 | ✗ NOT_LATEST_TERM ×5<br>✓ ×1 | ✗ REGISTRATION_EXISTS |
| `cancelled` | 4 | ✗ REGISTRATION_CANCELLED | ✗ REGISTRATION_CANCELLED | ✗ REGISTRATION_CANCELLED | ✗ REGISTRATION_CANCELLED | ✗ NOT_REGISTERED_IN_TERM | ✗ NOT_REGISTERED_IN_TERM | ✗ REGISTRATION_EXISTS |
| `approved في عام مغلق` | 0 | لا عيّنة | لا عيّنة | لا عيّنة | لا عيّنة | لا عيّنة | لا عيّنة | لا عيّنة |

## الإذن: `permits.Permit.status`، ومعه قرار الحالة `students.StatusDecision.state`

| الحالة | العيّنة | `cancel_permit` | `replace_permit` | `collect (نقداً كاملاً)` | `cancel_request` |
|---|---|---|---|---|---|
| `issued (دراسة أو تسوية)` | 6 | → cancelled | → replaced | → collected ×4<br>✗ CHARGE_CHANGED ×2 | — |
| `issued (يحمل طلب تجميد أو انسحاب)` | 3 | ✗ PERMIT_OF_A_REQUEST | → replaced + الطلب awaiting_payment ×2<br>✗ CREDIT_COVERS_DUE ×1 | → collected + الطلب approved | → cancelled + الطلب cancelled |
| `issued (رسم شهادة)` | 0 | لا عيّنة | لا عيّنة | لا عيّنة | لا عيّنة |
| `issued وانتهى يومه` | 4 | → cancelled ×3<br>✗ PERMIT_OF_A_REQUEST ×1 | → replaced ×3<br>→ replaced + الطلب awaiting_payment ×1 | ✗ PERMIT_EXPIRED | — ×3<br>→ cancelled + الطلب cancelled ×1 |
| `collected` | 6 | ✗ PERMIT_NOT_OPEN | ✗ PERMIT_NOT_OPEN | ✗ PERMIT_COLLECTED | — ×5<br>✗ DECISION_NOT_PENDING ×1 |
| `cancelled` | 6 | ✗ PERMIT_NOT_OPEN | ✗ PERMIT_NOT_OPEN | ✗ PERMIT_CANCELLED | — ×5<br>✗ DECISION_NOT_PENDING ×1 |
| `replaced` | 6 | ✗ PERMIT_NOT_OPEN | ✗ PERMIT_NOT_OPEN | ✗ PERMIT_REPLACED | — |

## قرار الحالة: `students.StatusDecision.state`

| الحالة | العيّنة | `cancel_request` | `collect (إذنه)` |
|---|---|---|---|
| `awaiting_payment` | 4 | → cancelled (الطالب active) | → approved (الطالب frozen) ×2<br>✗ PERMIT_EXPIRED ×1<br>→ approved (الطالب withdrawn) ×1 |
| `approved` | 6 | ✗ DECISION_NOT_PENDING | — |
| `cancelled` | 6 | ✗ DECISION_NOT_PENDING | — |

## طلب الشهادة: `certificates.CertificateRequest.status` (1 من 2)

| الحالة | العيّنة | `change_request` | `refer_to_finance` | `review_dues` | `refer_to_academic` | `decide (مؤهل)` | `decide (استكمال)` |
|---|---|---|---|---|---|---|---|
| `submitted` | 4 | ✓ | → finance_review | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_NOT_FOUND | ✗ CERTIFICATE_REQUEST_NOT_FOUND |
| `finance_review` | 4 | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | → cleared | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_NOT_FOUND | ✗ CERTIFICATE_REQUEST_NOT_FOUND |
| `settlement` | 2 | ✗ CERTIFICATE_REQUEST_STATE | → finance_review | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_NOT_FOUND | ✗ CERTIFICATE_REQUEST_NOT_FOUND |
| `cleared` | 3 | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | → academic_review | ✗ CERTIFICATE_REQUEST_NOT_FOUND | ✗ CERTIFICATE_REQUEST_NOT_FOUND |
| `academic_review` | 3 | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | → eligible | → returned_to_registrar |
| `returned_to_registrar` | 3 | ✓ | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | → academic_review | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE |
| `eligible` | 3 | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE |
| `fee_due` | 3 | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE |
| `ready_to_print` | 3 | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE |
| `printed` | 3 | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE |
| `delivered` | 4 | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE |
| `closed_ineligible` | 3 | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE |
| `cancelled` | 3 | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE ×2<br>✗ CERTIFICATE_REQUEST_NOT_FOUND ×1 | ✗ CERTIFICATE_REQUEST_STATE ×2<br>✗ CERTIFICATE_REQUEST_NOT_FOUND ×1 |

## طلب الشهادة (2 من 2)

| الحالة | العيّنة | `decide (غير مؤهل)` | `issue_fee_permit` | `confirm_fee` | `record_print` | `record_delivery` | `cancel_request` |
|---|---|---|---|---|---|---|---|
| `submitted` | 4 | ✗ CERTIFICATE_REQUEST_NOT_FOUND | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | → cancelled |
| `finance_review` | 4 | ✗ CERTIFICATE_REQUEST_NOT_FOUND | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | → cancelled |
| `settlement` | 2 | ✗ CERTIFICATE_REQUEST_NOT_FOUND | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | → cancelled |
| `cleared` | 3 | ✗ CERTIFICATE_REQUEST_NOT_FOUND | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | → cancelled |
| `academic_review` | 3 | → closed_ineligible | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | → cancelled |
| `returned_to_registrar` | 3 | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | → cancelled |
| `eligible` | 3 | ✗ CERTIFICATE_REQUEST_STATE | → fee_due | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | → cancelled |
| `fee_due` | 3 | ✗ CERTIFICATE_REQUEST_STATE | ✗ PERMIT_OPEN ×2<br>✗ NOTHING_DUE ×1 | ✗ FEE_NOT_PAID ×2<br>→ ready_to_print ×1 | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE |
| `ready_to_print` | 3 | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | → printed | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE |
| `printed` | 3 | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | → delivered | ✗ CERTIFICATE_REQUEST_STATE |
| `delivered` | 4 | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE |
| `closed_ineligible` | 3 | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE |
| `cancelled` | 3 | ✗ CERTIFICATE_REQUEST_STATE ×2<br>✗ CERTIFICATE_REQUEST_NOT_FOUND ×1 | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE |

## العام: `college.AcademicYear.status` (1 من 2)

| الحالة | العيّنة | `close_year` | `set_registration_fee` | `set_exam_fee` | `set_withdrawal_fee` | `set_certificate_fee` | `set_tariff` | `set_term_dates` | `register_for_term` |
|---|---|---|---|---|---|---|---|---|---|
| `open (2026)` | 1 | ✗ OPEN_PERMITS | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✗ FROZEN_SEMESTER_AGAIN |
| `open (2027)` | 1 | ✗ OPEN_PERMITS | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✗ SEMESTER_TERM_MISMATCH |

## العام (2 من 2)

| الحالة | العيّنة | `promote_within_year` | `promote_between_years` | `issue_permit` | `start_batch` | `request_freeze` | `mark_external_examinee` | `correct_registration` |
|---|---|---|---|---|---|---|---|---|
| `open (2026)` | 1 | ✓ | ✗ PREVIOUS_YEAR_NOT_FOUND | ✗ NOTHING_DUE | ✗ BATCH_EXISTS | ✗ NOT_LATEST_TERM | ✗ REGISTERED_IN_YEAR | ✗ REGISTRATION_NOT_LATEST |
| `open (2027)` | 1 | ✓ | ✓ | ✗ NOTHING_DUE | ✗ BATCH_EXISTS | ✓ | ✗ REGISTERED_IN_YEAR | ✗ NOTHING_TO_CORRECT |

أوامر انكسرت بغير رفض: 0

---

# القاعدة الثانية: عام مغلق وعام مفتوح (البذرة 5، 3,000 خطوة، مع إقفال العام الأول)

## ما في القاعدة عند البدء

| الحقل | الحالات وأعدادها |
|---|---|
| الالتحاق | `active` 180، `financially_suspended` 10، `frozen` 42، `graduated` 17، `transferred` 64، `withdrawn` 46 |
| قرار القيد | `approved` 622، `cancelled` 11، `pending_review` 62، `repeat` 4، `suspended_academic` 13 |
| قرار الحالة | `approved` 306، `cancelled` 11 |
| الإذن | `cancelled` 57، `collected` 505، `issued` 5، `replaced` 75 |
| طلب الشهادة | `cancelled` 4، `closed_ineligible` 3، `delivered` 8، `finance_review` 20، `submitted` 40 |
| طلب الصرف | `approved` 3، `awaiting_approval` 3، `cancelled` 17، `paid` 17 |
| جلسة الخزينة | `closed` 19، `open` 1 |
| العام | `closed` 1، `open` 1 |

## جلسة الخزينة: `treasury.CashSession.status`

| حال الخزينة | `open_session` | `close_session` | `collect (نقداً)` | `pay_expense_request` |
|---|---|---|---|---|
| لا جلسة مفتوحة | → open | — | ✗ NO_OPEN_SESSION | ✗ NO_OPEN_SESSION |
| `open` | ✗ SESSION_ALREADY_OPEN | → closed | ✓ | ✓ |
| `closed` (بيد أمينها أو تلقائياً بعد 24 ساعة) | → open (جلسة جديدة، منذ ٢٠٢٦-١٢-١٠) | ✗ SESSION_CLOSED | ✗ NO_OPEN_SESSION | ✗ NO_OPEN_SESSION |
| `open` ومرّت 24 ساعة | → open (تُقفل تلقائياً أولاً) | ✗ SESSION_RAN_OUT | ✗ NO_OPEN_SESSION | ✗ NO_OPEN_SESSION |

## طلب الصرف: `expenses.ExpenseRequest.status`

| الحالة | العيّنة | `change_expense_request` | `record_paper_approval` | `pay_expense_request` | `cancel_expense_request` |
|---|---|---|---|---|---|
| `awaiting_approval` | 3 | ✓ | → approved | ✗ APPROVAL_REQUIRED | → cancelled |
| `approved` | 3 | → awaiting_approval | ✗ EXPENSE_REQUEST_NOT_AWAITING | → paid ×2<br>✗ CASH_SHORT ×1 | → cancelled |
| `paid` | 6 | ✗ EXPENSE_REQUEST_CLOSED | ✗ EXPENSE_REQUEST_NOT_AWAITING | ✗ EXPENSE_REQUEST_PAID | ✗ EXPENSE_REQUEST_CLOSED |
| `cancelled` | 6 | ✗ EXPENSE_REQUEST_CLOSED | ✗ EXPENSE_REQUEST_NOT_AWAITING | ✗ EXPENSE_REQUEST_CLOSED | ✗ EXPENSE_REQUEST_CLOSED |
| `returned` | 0 | لا عيّنة | لا عيّنة | لا عيّنة | لا عيّنة |
| `rejected` | 0 | لا عيّنة | لا عيّنة | لا عيّنة | لا عيّنة |

## الحالة الإدارية للالتحاق: `students.Enrollment.admin_status` (1 من 2)

| الحالة | العيّنة | `request_freeze` | `request_withdrawal (اختياري)` | `request_withdrawal (وفاة)` | `unfreeze` | `return_from_withdrawal` | `unsuspend` | `graduate` |
|---|---|---|---|---|---|---|---|---|
| `active` | 6 | → active + طلب freeze ×4<br>→ frozen ×2 | → active + طلب withdrawal | → withdrawn | ✗ NOT_FROZEN | ✗ NOT_WITHDRAWN | ✗ NOT_SUSPENDED | ✗ NOT_LAST_SEMESTER |
| `active + طلب بانتظار السداد` | 0 | لا عيّنة | لا عيّنة | لا عيّنة | لا عيّنة | لا عيّنة | لا عيّنة | لا عيّنة |
| `active + ممتحن من الخارج` | 2 | ✗ YEAR_CLOSED ×1<br>— ×1 | ✗ YEAR_CLOSED ×1<br>— ×1 | → withdrawn + ممتحن من الخارج | ✗ NOT_FROZEN | ✗ NOT_WITHDRAWN | ✗ NOT_SUSPENDED | ✗ NOT_LAST_SEMESTER |
| `frozen` | 6 | ✗ YEAR_CLOSED ×4<br>✗ ENROLLMENT_NOT_ACTIVE ×2 | ✗ YEAR_CLOSED ×4<br>✗ ENROLLMENT_NOT_ACTIVE ×2 | → withdrawn | → active | ✗ NOT_WITHDRAWN | ✗ NOT_SUSPENDED | ✗ ENROLLMENT_NOT_ACTIVE |
| `withdrawn` | 6 | ✗ YEAR_CLOSED ×5<br>✗ ENROLLMENT_NOT_ACTIVE ×1 | ✗ YEAR_CLOSED ×5<br>✗ ENROLLMENT_NOT_ACTIVE ×1 | ✗ ALREADY_WITHDRAWN | ✗ NOT_FROZEN | → active | ✗ NOT_SUSPENDED | ✗ ENROLLMENT_NOT_ACTIVE |
| `graduated` | 6 | ✗ YEAR_CLOSED ×5<br>✗ ENROLLMENT_NOT_ACTIVE ×1 | ✗ YEAR_CLOSED ×5<br>✗ ENROLLMENT_NOT_ACTIVE ×1 | → withdrawn | ✗ NOT_FROZEN | ✗ NOT_WITHDRAWN | ✗ NOT_SUSPENDED | ✗ ENROLLMENT_NOT_ACTIVE |
| `financially_suspended` | 6 | ✗ ENROLLMENT_NOT_ACTIVE ×5<br>✗ YEAR_CLOSED ×1 | ✗ ENROLLMENT_NOT_ACTIVE ×5<br>✗ YEAR_CLOSED ×1 | → withdrawn ×5<br>✗ PERMIT_OPEN ×1 | ✗ NOT_FROZEN | ✗ NOT_WITHDRAWN | → active | ✗ ENROLLMENT_NOT_ACTIVE |
| `transferred` | 6 | ✗ YEAR_CLOSED ×5<br>✗ ENROLLMENT_NOT_ACTIVE ×1 | ✗ YEAR_CLOSED ×5<br>✗ ENROLLMENT_NOT_ACTIVE ×1 | → withdrawn | ✗ NOT_FROZEN | ✗ NOT_WITHDRAWN | ✗ NOT_SUSPENDED | ✗ ENROLLMENT_NOT_ACTIVE |

## الحالة الإدارية للالتحاق (2 من 2)

| الحالة | العيّنة | `mark_external_examinee` | `register_for_term` | `transfer_program` | `issue_permit` | `issue_settlement_permit` | `spend_credit` | `submit_request (شهادة)` | `set_docs_status` |
|---|---|---|---|---|---|---|---|---|---|
| `active` | 6 | ✗ REGISTERED_IN_YEAR | — ×3<br>✓ ×2<br>✗ FROZEN_SEMESTER_AGAIN ×1 | → transferred | ✓ ×4<br>✗ NOTHING_DUE ×2 | ✓ ×4<br>✗ NOTHING_DUE ×2 | ✗ CREDIT_SHORT ×4<br>✗ NOTHING_DUE ×2 | ✓ | ✓ |
| `active + طلب بانتظار السداد` | 0 | لا عيّنة | لا عيّنة | لا عيّنة | لا عيّنة | لا عيّنة | لا عيّنة | لا عيّنة | لا عيّنة |
| `active + ممتحن من الخارج` | 2 | ✗ EXAMINEE_EXISTS | ✗ EXTERNAL_EXAMINEE | ✗ YEAR_CLOSED ×1<br>— ×1 | ✗ YEAR_CLOSED ×1<br>— ×1 | ✗ NOTHING_DUE | ✗ YEAR_CLOSED ×1<br>— ×1 | ✓ | ✓ |
| `frozen` | 6 | ✗ ENROLLMENT_NOT_ACTIVE | ✗ ENROLLMENT_NOT_ACTIVE ×5<br>— ×1 | ✗ YEAR_CLOSED ×4<br>✗ ENROLLMENT_NOT_ACTIVE ×2 | ✗ YEAR_CLOSED ×4<br>✗ ENROLLMENT_NOT_ACTIVE ×2 | ✗ NOTHING_DUE ×5<br>✓ ×1 | ✗ YEAR_CLOSED ×4<br>✗ ENROLLMENT_NOT_ACTIVE ×2 | ✓ ×5<br>✗ CERTIFICATE_REQUEST_RUNNING ×1 | ✓ |
| `withdrawn` | 6 | ✗ ENROLLMENT_NOT_ACTIVE | ✗ ENROLLMENT_NOT_ACTIVE ×5<br>— ×1 | ✗ YEAR_CLOSED ×5<br>✗ ENROLLMENT_NOT_ACTIVE ×1 | ✗ YEAR_CLOSED ×5<br>✗ ENROLLMENT_NOT_ACTIVE ×1 | ✗ NOTHING_DUE ×5<br>✓ ×1 | ✗ YEAR_CLOSED ×5<br>✗ ENROLLMENT_NOT_ACTIVE ×1 | ✓ ×4<br>✗ CERTIFICATE_REQUEST_RUNNING ×2 | ✓ |
| `graduated` | 6 | ✗ ENROLLMENT_NOT_ACTIVE | ✗ ENROLLMENT_NOT_ACTIVE ×5<br>— ×1 | ✗ YEAR_CLOSED ×5<br>✗ ENROLLMENT_NOT_ACTIVE ×1 | ✗ YEAR_CLOSED ×5<br>✓ ×1 | ✗ NOTHING_DUE ×5<br>✓ ×1 | ✗ YEAR_CLOSED ×5<br>✗ CREDIT_SHORT ×1 | ✓ | ✓ |
| `financially_suspended` | 6 | ✗ ENROLLMENT_NOT_ACTIVE | — ×4<br>✗ ENROLLMENT_NOT_ACTIVE ×2 | ✗ ENROLLMENT_NOT_ACTIVE ×5<br>✗ YEAR_CLOSED ×1 | ✗ ENROLLMENT_NOT_ACTIVE ×5<br>✗ YEAR_CLOSED ×1 | ✓ ×3<br>✗ NOTHING_DUE ×2<br>✗ PERMIT_OPEN ×1 | ✗ ENROLLMENT_NOT_ACTIVE ×5<br>✗ YEAR_CLOSED ×1 | ✓ ×5<br>✗ CERTIFICATE_REQUEST_RUNNING ×1 | ✓ |
| `transferred` | 6 | ✗ ENROLLMENT_NOT_ACTIVE | ✗ ENROLLMENT_NOT_ACTIVE ×5<br>— ×1 | ✗ YEAR_CLOSED ×5<br>✗ ENROLLMENT_NOT_ACTIVE ×1 | ✗ YEAR_CLOSED ×5<br>✗ ENROLLMENT_NOT_ACTIVE ×1 | ✗ NOTHING_DUE | ✗ YEAR_CLOSED ×5<br>✗ ENROLLMENT_NOT_ACTIVE ×1 | ✓ | ✓ |

## القرار الأكاديمي للقيد: `students.TermRegistration.academic_decision` (قيود طلاب نشطين في عام مفتوح)

| الحالة | العيّنة | `correct_registration (اعتماد)` | `correct_registration (إعادة)` | `correct_registration (تعليق)` | `suspend_after_promotion` | `issue_permit` | `request_freeze` | `register_for_term (ثانية)` |
|---|---|---|---|---|---|---|---|---|
| `pending_review` | 6 | ✗ REGISTRATION_NOT_LATEST | ✗ REGISTRATION_NOT_LATEST | ✗ REGISTRATION_NOT_LATEST | ✗ REGISTRATION_NOT_LATEST | ✗ NOTHING_DUE ×5<br>✓ ×1 | ✗ NOT_LATEST_TERM | ✗ REGISTRATION_EXISTS |
| `approved` | 6 | ✗ NOTHING_TO_CORRECT ×3<br>✗ REGISTRATION_NOT_LATEST ×2<br>✗ NOTHING_BEFORE ×1 | ✗ SEMESTER_TERM_MISMATCH ×3<br>✗ REGISTRATION_NOT_LATEST ×2<br>✗ NOTHING_BEFORE ×1 | ✗ NOTHING_TO_CORRECT ×3<br>✗ REGISTRATION_NOT_LATEST ×2<br>✗ NOTHING_BEFORE ×1 | ✗ NOT_A_MOVE_BETWEEN_YEARS ×4<br>✗ REGISTRATION_NOT_LATEST ×2 | ✗ NOTHING_DUE ×4<br>✓ ×2 | ✓ ×4<br>✗ NOT_LATEST_TERM ×2 | ✗ REGISTRATION_EXISTS |
| `repeat` | 2 | → regular/approved/فصل 3 | ✗ NOTHING_TO_CORRECT | → regular/approved/فصل 3 | ✗ NOT_A_MOVE_BETWEEN_YEARS | ✓ ×1<br>✗ NOTHING_DUE ×1 | ✓ | ✗ REGISTRATION_EXISTS |
| `suspended_academic` | 0 | لا عيّنة | لا عيّنة | لا عيّنة | لا عيّنة | لا عيّنة | لا عيّنة | لا عيّنة |
| `cancelled` | 5 | ✗ REGISTRATION_CANCELLED | ✗ REGISTRATION_CANCELLED | ✗ REGISTRATION_CANCELLED | ✗ REGISTRATION_CANCELLED | ✗ NOT_REGISTERED_IN_TERM | ✗ NOT_REGISTERED_IN_TERM | ✗ REGISTRATION_EXISTS |
| `approved في عام مغلق` | 6 | ✗ YEAR_CLOSED | ✗ YEAR_CLOSED | ✗ YEAR_CLOSED | ✗ YEAR_CLOSED | ✗ YEAR_CLOSED | ✗ YEAR_CLOSED | ✗ YEAR_CLOSED |

## الإذن: `permits.Permit.status`، ومعه قرار الحالة `students.StatusDecision.state`

| الحالة | العيّنة | `cancel_permit` | `replace_permit` | `collect (نقداً كاملاً)` | `cancel_request` |
|---|---|---|---|---|---|
| `issued (دراسة أو تسوية)` | 5 | → cancelled | → replaced ×3<br>✗ ENROLLMENT_NOT_ACTIVE ×2 | → collected ×3<br>✗ CHARGE_CHANGED ×2 | — |
| `issued (يحمل طلب تجميد أو انسحاب)` | 0 | لا عيّنة | لا عيّنة | لا عيّنة | لا عيّنة |
| `issued (رسم شهادة)` | 0 | لا عيّنة | لا عيّنة | لا عيّنة | لا عيّنة |
| `issued وانتهى يومه` | 0 | لا عيّنة | لا عيّنة | لا عيّنة | لا عيّنة |
| `collected` | 6 | ✗ PERMIT_NOT_OPEN | ✗ YEAR_CLOSED ×5<br>✗ PERMIT_NOT_OPEN ×1 | ✗ PERMIT_COLLECTED | — |
| `cancelled` | 6 | ✗ PERMIT_NOT_OPEN | ✗ YEAR_CLOSED ×5<br>✗ PERMIT_NOT_OPEN ×1 | ✗ PERMIT_CANCELLED | — |
| `replaced` | 6 | ✗ PERMIT_NOT_OPEN | ✗ YEAR_CLOSED ×5<br>✗ PERMIT_NOT_OPEN ×1 | ✗ PERMIT_REPLACED | — |

## قرار الحالة: `students.StatusDecision.state`

| الحالة | العيّنة | `cancel_request` | `collect (إذنه)` |
|---|---|---|---|
| `awaiting_payment` | 0 | لا عيّنة | لا عيّنة |
| `approved` | 6 | ✗ DECISION_NOT_PENDING | — |
| `cancelled` | 6 | ✗ DECISION_NOT_PENDING | — |

## طلب الشهادة: `certificates.CertificateRequest.status` (1 من 2)

| الحالة | العيّنة | `change_request` | `refer_to_finance` | `review_dues` | `refer_to_academic` | `decide (مؤهل)` | `decide (استكمال)` |
|---|---|---|---|---|---|---|---|
| `submitted` | 4 | ✓ | → finance_review | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_NOT_FOUND | ✗ CERTIFICATE_REQUEST_NOT_FOUND |
| `finance_review` | 4 | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | → cleared | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_NOT_FOUND | ✗ CERTIFICATE_REQUEST_NOT_FOUND |
| `settlement` | 0 | لا عيّنة | لا عيّنة | لا عيّنة | لا عيّنة | لا عيّنة | لا عيّنة |
| `cleared` | 3 | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | → academic_review | ✗ CERTIFICATE_REQUEST_NOT_FOUND | ✗ CERTIFICATE_REQUEST_NOT_FOUND |
| `academic_review` | 3 | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | → eligible | → returned_to_registrar |
| `returned_to_registrar` | 3 | ✓ | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | → academic_review | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE |
| `eligible` | 3 | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE |
| `fee_due` | 3 | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE |
| `ready_to_print` | 3 | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE |
| `printed` | 3 | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE |
| `delivered` | 4 | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE |
| `closed_ineligible` | 3 | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE |
| `cancelled` | 4 | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE ×3<br>✗ CERTIFICATE_REQUEST_NOT_FOUND ×1 | ✗ CERTIFICATE_REQUEST_STATE ×3<br>✗ CERTIFICATE_REQUEST_NOT_FOUND ×1 |

## طلب الشهادة (2 من 2)

| الحالة | العيّنة | `decide (غير مؤهل)` | `issue_fee_permit` | `confirm_fee` | `record_print` | `record_delivery` | `cancel_request` |
|---|---|---|---|---|---|---|---|
| `submitted` | 4 | ✗ CERTIFICATE_REQUEST_NOT_FOUND | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | → cancelled |
| `finance_review` | 4 | ✗ CERTIFICATE_REQUEST_NOT_FOUND | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | → cancelled |
| `settlement` | 0 | لا عيّنة | لا عيّنة | لا عيّنة | لا عيّنة | لا عيّنة | لا عيّنة |
| `cleared` | 3 | ✗ CERTIFICATE_REQUEST_NOT_FOUND | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | → cancelled |
| `academic_review` | 3 | → closed_ineligible | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | → cancelled |
| `returned_to_registrar` | 3 | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | → cancelled |
| `eligible` | 3 | ✗ CERTIFICATE_REQUEST_STATE | → fee_due | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | → cancelled |
| `fee_due` | 3 | ✗ CERTIFICATE_REQUEST_STATE | ✗ PERMIT_OPEN | ✗ FEE_NOT_PAID | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE |
| `ready_to_print` | 3 | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | → printed | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE |
| `printed` | 3 | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | → delivered | ✗ CERTIFICATE_REQUEST_STATE |
| `delivered` | 4 | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE |
| `closed_ineligible` | 3 | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE |
| `cancelled` | 4 | ✗ CERTIFICATE_REQUEST_STATE ×3<br>✗ CERTIFICATE_REQUEST_NOT_FOUND ×1 | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE | ✗ CERTIFICATE_REQUEST_STATE |

## العام: `college.AcademicYear.status` (1 من 2)

| الحالة | العيّنة | `close_year` | `set_registration_fee` | `set_exam_fee` | `set_withdrawal_fee` | `set_certificate_fee` | `set_tariff` | `set_term_dates` | `register_for_term` |
|---|---|---|---|---|---|---|---|---|---|
| `closed (2026)` | 1 | ✗ YEAR_ALREADY_CLOSED | ✗ YEAR_CLOSED | ✗ YEAR_CLOSED | ✗ YEAR_CLOSED | ✗ YEAR_CLOSED | ✓ | ✗ YEAR_CLOSED | ✗ YEAR_CLOSED |
| `open (2027)` | 1 | ✗ OPEN_PERMITS | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |

## العام (2 من 2)

| الحالة | العيّنة | `promote_within_year` | `promote_between_years` | `issue_permit` | `start_batch` | `request_freeze` | `mark_external_examinee` | `correct_registration` |
|---|---|---|---|---|---|---|---|---|
| `closed (2026)` | 1 | ✗ YEAR_CLOSED | ✗ YEAR_CLOSED | ✗ YEAR_CLOSED | ✗ YEAR_CLOSED | ✗ YEAR_CLOSED | ✗ YEAR_CLOSED | ✗ YEAR_CLOSED |
| `open (2027)` | 1 | ✓ | ✓ | ✗ NOTHING_DUE | ✗ BATCH_EXISTS | ✓ | ✗ REGISTERED_IN_YEAR | ✗ NOTHING_TO_CORRECT |

أوامر انكسرت بغير رفض: 0
