# جرد آلات الحالة

> هذه الصفحة مولَّدة بـ`docs/review/tools/inventory.py`. لا تُعدَّل باليد، ويُعاد توليدها بعد كل إصلاح.

كل حقل حالة في النماذج، وقيمه، وأين يذكر الكود كل قيمة باسمها خارج تعريفها (دالة أمر، صنف في الواجهة البرمجية، أو جدول في مستوى الوحدة)، وهل للحالة سطر في دليل الحالات `frontend/src/design/status.ts`.

الذكر لا يفرّق بين كتابة الحالة وقراءتها: هذه قائمة الأماكن التي تمر عليها المرحلة 5 حين تبني جدول كل حالة × كل أمر. حالة لا يذكرها شيء لا يبلغها أمر باسمها، وتُفحص أولاً.
## الخلاصة

| | العدد |
|---|---|
| حقول الحالة | 17 |
| الحالات | 69 |
| حالات لا يذكرها شيء خارج تعريفها | 0 |
| حالات لها بادئة في الدليل وليست فيه | 0 |
| مفاتيح في الدليل بلا حقل حالة | 22 |


## الحالة الإدارية للالتحاق: `students.Enrollment.admin_status`

| الحالة | الاسم | أين تُذكر | في دليل الحالات |
|---|---|---|---|
| `active` | نشط | `fees._arrivals`، `fees._promotion`، `payments.suspend_after_promotion`، `payments.transfer_program`، `permits._check_enrollment`، `permits._owing_the_whole_year`، `students.correct_past_terms`، `students.graduate`، `students.mark_external_examinee`، `students.open_registration`، `students.suspend_for_nonpayment`، جدول في `permits/services.py`، جدول في `students/services.py` | ✓ |
| `frozen` | مجمَّد | جدول في `permits/services.py`، جدول في `students/services.py` | ✓ |
| `withdrawn` | منسحب | `permits._record_unpaid_withdrawal`، جدول في `students/services.py` | ✓ |
| `graduated` | متخرج | `permits._check_enrollment`، `permits._left_out`، جدول في `students/services.py` | ✓ |
| `financially_suspended` | موقوف مالياً | جدول في `permits/services.py`، جدول في `students/services.py` | ✓ |
| `transferred` | محوَّل | جدول في `students/services.py` | ✓ |

في دليل الحالات وليست قيمة في الحقل (مشتقة أو من مصدر آخر): `externalExaminee`، `requestPending`

## مستندات القبول: `students.Enrollment.docs_status`

| الحالة | الاسم | أين تُذكر | في دليل الحالات |
|---|---|---|---|
| `complete` | مستندات القبول مكتملة | `permits._check_enrollment`، `students._docs`، `students.open_imported_file`، `students.open_listed_file`، `students.open_listed_old_file` | — |
| `pending` | بانتظار مستند القبول | `reports.pending_documents`، `students._docs` | — |

## القرار الأكاديمي للقيد: `students.TermRegistration.academic_decision`

| الحالة | الاسم | أين تُذكر | في دليل الحالات |
|---|---|---|---|
| `pending_review` | بانتظار المراجعة الأكاديمية | `fees.promote_between_years`، `permits._year_close`، `reports.moves` | ✓ |
| `approved` | معتمد | `fees.promote_between_years`، `students._open_file_with_history`، `students.correct_registration`، `students.open_registration` | ✓ |
| `repeat` | معيد | `fees.promote_between_years`، `reports.moves`، `students.correct_registration` | ✓ |
| `suspended_academic` | معلَّق أكاديمياً | `fees._arrivals`، `reports.moves`، `students.cancel_registration`، `students.suspend_academically` | ✓ |
| `cancelled` | ملغى | `students._taken_back`، `students.cancel_registration`، `students.correct_past_terms`، `students.correct_registration`، `students.decide_suspension_after_move`، `students.open_registration` | ✓ |

## سداد الفصل: `students.TermRegistration.payment_status`

| الحالة | الاسم | أين تُذكر | في دليل الحالات |
|---|---|---|---|
| `unregistered` | غير مسجل | `fees.payment_status`، `reports.student_counts`، `students.listed` | ✓ |
| `registered` | مسجل | `fees.payment_status`، `reports.student_counts`، `students.listed` | ✓ |
| `fully_registered` | تم التسجيل | `fees.payment_status`، `reports.student_counts`، `students.listed` | ✓ |

## قرار الحالة: `students.StatusDecision.state`

| الحالة | الاسم | أين تُذكر | في دليل الحالات |
|---|---|---|---|
| `awaiting_payment` | بانتظار السداد | `permits.cancel_request`، `reports.awaiting_payment`، `students.approve_decision`، `students.awaiting_payment`، `students.pending_decision`، `students.request_decision` | ✓ |
| `approved` | معتمد | `reports._changes_read_by`، `reports._graduations_read_by`، `students.approve_decision`، `students.decide_at_once`، `students.frozen_terms` | ✓ |
| `cancelled` | ملغى | `students.cancel_decision` | ✓ |

## الإذن: `permits.Permit.status`

| الحالة | الاسم | أين تُذكر | في دليل الحالات |
|---|---|---|---|
| `issued` | صادر | `payments._not_collectable_on`، `payments._refuse_held_permit`، `payments.suspend_after_promotion`، `payments.transfer_program`، `permits._issue_in_batch`، `permits._refuse_open_permit`، `permits._year_close`، `permits.batch_preview`، `permits.cancel_permit`، `permits.cancel_request`، `permits.in_state`، `permits.issue_exam_permit`، `permits.issue_permit`، `permits.issue_settlement_permit`، `permits.mark_collected`، `permits.replace_permit`، `reports._live_share_permits`، `reports.awaiting_payment` | ✓ |
| `collected` | محصَّل | `payments._not_collectable_on`، `payments._refuse_closed`، `permits.mark_collected` | ✓ |
| `cancelled` | ملغى | `payments._not_collectable_on`، `payments._refuse_closed`، `permits.cancel_permit`، `permits.cancel_request` | ✓ |
| `replaced` | مستبدل | `payments._not_collectable_on`، `payments._refuse_closed`، `permits.replace_permit` | ✓ |

في دليل الحالات وليست قيمة في الحقل (مشتقة أو من مصدر آخر): `expired`

## الإصدار الجماعي: `permits.PermitBatch.status`

| الحالة | الاسم | أين تُذكر | في دليل الحالات |
|---|---|---|---|
| `running` | جارٍ | `permits._year_close`، `permits/api.py:PermitBatchListView` | ✓ |
| `done` | اكتمل | `permits._report`، `permits._work_on`، `permits.run_batch`، `permits.start_batch` | ✓ |

## إيصال الطوارئ: `payments.EmergencyReceipt.outcome`

| الحالة | الاسم | أين تُذكر | في دليل الحالات |
|---|---|---|---|
| `allocated` | خُصص للإذن | `payments.post_emergency_receipt`، `payments.unsettled` | ✓ |
| `credited` | رصيد للطالب قيد المراجعة | `payments.decide_emergency_credit`، `payments.post_emergency_receipt` | ✓ |
| `held` | قيد التعريف | `payments.post_emergency_receipt` | ✓ |

في دليل الحالات وليست قيمة في الحقل (مشتقة أو من مصدر آخر): `rejected`، `released`

## جلسة الخزينة: `treasury.CashSession.status`

| الحالة | الاسم | أين تُذكر | في دليل الحالات |
|---|---|---|---|
| `open` | مفتوحة | `access/volume.py:fill`، `payments.paper_book_states`، `treasury.close_run_out`، `treasury.lock_open_session`، `treasury.open_session` | ✓ |
| `closed` | مقفلة | `treasury._last_closing`، `treasury.close_run_out`، `treasury.close_session`، `treasury.lock_session_on` | ✓ |

## العام: `college.AcademicYear.status`

| الحالة | الاسم | أين تُذكر | في دليل الحالات |
|---|---|---|---|
| `open` | مفتوح | `college.record_year_not_studied`، `permits.issue_settlement_permit`، `students.open_old_file`، `students.past_terms_since` | ✓ |
| `closed` | مغلق | `college.mark_closed`، `college.record_year_not_studied`، `students.past_terms_since` | ✓ |

في دليل الحالات وليست قيمة في الحقل (مشتقة أو من مصدر آخر): `notStudied`

## طلب الصرف: `expenses.ExpenseRequest.status`

| الحالة | الاسم | أين تُذكر | في دليل الحالات |
|---|---|---|---|
| `awaiting_approval` | بانتظار التصديق | `expenses._refuse_unapproved`، `expenses.change_expense_request`، `expenses.decide_as_dean`، `expenses.record_paper_approval`، `expenses.submit_expense_request`، جدول في `expenses/services.py` | ✓ |
| `approved` | مصدّق وبانتظار الصرف | `expenses._refuse_unapproved`، `expenses.change_expense_request`، `expenses.decide_as_dean`، `expenses.record_paper_approval`، جدول في `expenses/services.py` | ✓ |
| `paid` | مدفوع | `expenses._refuse_unapproved`، `expenses.pay_expense_request` | ✓ |
| `cancelled` | ملغى | `expenses.cancel_expense_request` | ✓ |
| `returned` | مُعاد | `expenses.change_expense_request`، `expenses.decide_as_dean`، جدول في `expenses/services.py` | ✓ |
| `rejected` | مرفوض | `expenses.decide_as_dean` | ✓ |

## طلب الشهادة: `certificates.CertificateRequest.status`

| الحالة | الاسم | أين تُذكر | في دليل الحالات |
|---|---|---|---|
| `submitted` | قيد إعداد المسجل | `certificates.refer_to_finance`، `certificates.submit_request`، جدول في `certificates/services.py` | ✓ |
| `finance_review` | بانتظار خلو الطرف | `certificates.refer_to_finance`، `certificates.review_dues`، جدول في `certificates/services.py` | ✓ |
| `settlement` | عليه مستحقات | `certificates.refer_to_finance`، `certificates.review_dues`، جدول في `certificates/services.py` | ✓ |
| `cleared` | خالي الطرف | `certificates.refer_to_academic`، `certificates.review_dues`، جدول في `certificates/services.py` | ✓ |
| `academic_review` | بانتظار الاعتماد العلمي | `certificates._referred_to_academic`، `certificates.decide_eligibility`، `certificates.refer_to_academic`، جدول في `certificates/services.py` | ✓ |
| `returned_to_registrar` | أُعيد للاستكمال | `certificates.refer_to_academic`، `reports.academic_decisions`، جدول في `certificates/services.py` | ✓ |
| `eligible` | مؤهل | `certificates.issue_fee_permit`، جدول في `certificates/services.py` | ✓ |
| `fee_due` | بانتظار سداد الرسوم | `certificates.confirm_fee`، `certificates.issue_fee_permit`، `reports._fees`، `reports.clearance_fees`، جدول في `certificates/services.py` | ✓ |
| `ready_to_print` | جاهز للطباعة | `certificates._ready_on`، `certificates.confirm_fee`، `certificates.record_print`، `reports._fees`، `reports.clearance_fees`، جدول في `certificates/services.py` | ✓ |
| `printed` | طُبعت | `certificates.record_delivery`، `certificates.record_print`، جدول في `certificates/services.py` | ✓ |
| `delivered` | سُلِّمت | `certificates.record_delivery`، جدول في `certificates/services.py` | ✓ |
| `closed_ineligible` | غير مؤهل | جدول في `certificates/services.py` | ✓ |
| `cancelled` | ملغى | `certificates.cancel_request`، `reports._permit_states`، جدول في `certificates/services.py` | ✓ |

## دفعة الاستيراد: `imports.ImportBatch.status`

| الحالة | الاسم | أين تُذكر | في دليل الحالات |
|---|---|---|---|
| `problems` | فيه أخطاء | `imports._close_trial`، `imports.upload` | ✓ |
| `ready` | جاهز للتجربة | `imports._try_some`، `imports.try_batch`، `imports.upload` | ✓ |
| `tried` | ينتظر الاعتماد | `imports._close_trial`، `imports.approve` | ✓ |
| `approved` | معتمد للترحيل | `imports._post_some`، `imports.approve`، `imports.post_batch` | ✓ |
| `posted` | رُحِّل | `imports._close_posting`، `imports.differences`، `imports.post_batch` | ✓ |

## قائمة الطلاب: `rosters.Roster.status`

| الحالة | الاسم | أين تُذكر | في دليل الحالات |
|---|---|---|---|
| `problems` | فيها أخطاء | `rosters.upload` | ✓ |
| `ready` | جاهزة للترحيل | `rosters._post_some`، `rosters.post_roster`، `rosters.upload` | ✓ |
| `posted` | رُحِّلت | `rosters._close`، `rosters.post_roster`، `rosters.summary` | ✓ |

## سطر قائمة الطلاب: `rosters.RosterRow.outcome`

| الحالة | الاسم | أين تُذكر | في دليل الحالات |
|---|---|---|---|
| `opened` | فُتح ملفه | `rosters._post_some`، `rosters.flagged`، `rosters.summary` | ✓ |
| `on_file` | له ملف من قبل | `rosters._post_some`، `rosters.summary` | ✓ |
| `refused` | رُفض | `rosters._post_some`، `rosters.summary` | ✓ |

## طلب التكليف: `access.RoleGrantRequest.status`

| الحالة | الاسم | أين تُذكر | في دليل الحالات |
|---|---|---|---|
| `pending` | بانتظار الاعتماد | `access._require_pending`، `access.grant_directly` | ✓ |
| `approved` | معتمد | `access._approve_grant` | ✓ |
| `rejected` | مرفوض | `access.reject_grant` | ✓ |
| `cancelled` | ملغى | `access.cancel_grant`، `access.grant_directly` | ✓ |

## السداد السابق للنظام: `payments.PriorPayment.status`

| الحالة | الاسم | أين تُذكر | في دليل الحالات |
|---|---|---|---|
| `awaiting` | بانتظار اعتماد المدير المالي | `payments._awaiting_prior`، `payments._refuse_no_room`، `payments/api.py:PriorPaymentSerializer` | ✓ |
| `approved` | معتمد | `payments._refuse_no_room`، `payments.approve_prior_payment` | ✓ |
| `rejected` | مرفوض | `payments.reject_prior_payment` | ✓ |

## في دليل الحالات ولا حقل حالة يقابلها

حالات يشتقها الخادم أو الواجهة من حقول أخرى (حساب نشط، تفويض نافذ، وما يماثلهما).

`account.active`، `account.inactive`، `account.mfaOn`، `account.noPassword`، `admission.docsPending`، `certificateKind.inactive`، `delegation.ended`، `delegation.in_force`، `delegation.revoked`، `delegation.upcoming`، `department.inactive`، `expenseType.inactive`، `paperBook.finished`، `paperBook.matched`، `paperBook.unmatched`، `program.inactive`، `semesterLine.blank`، `semesterLine.correct`، `semesterLine.problem`، `semesterLine.same`، `student.incomplete`، `transfer.pending`
