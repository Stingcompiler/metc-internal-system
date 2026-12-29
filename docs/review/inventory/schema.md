# جرد الجداول وقيودها ومحفِّزاتها

> هذه الصفحة مولَّدة بـ`docs/review/tools/inventory.py`. لا تُعدَّل باليد، ويُعاد توليدها بعد كل إصلاح.

مقروء من فهرس PostgreSQL نفسه بعد تشغيل الهجرات، لا من النماذج: ما هنا هو ما تفرضه القاعدة فعلاً. فهارس التفرد الجزئية تُعد مع قيود التفرد.

## الخلاصة

| | جداول النظام | جداول الإطار |
|---|---|---|
| الجداول | 77 | 8 |
| قيود التحقق | 240 | 4 |
| قيود وفهارس التفرد | 90 | 6 |
| قيود الاستبعاد | 1 | 0 |
| المفاتيح الأجنبية | 216 | 6 |
| المحفِّزات | 135 | 0 |

## الجداول المالية وما يحرس صفوفها

✓ تعني أن محفِّزاً يعمل عند الحدث، لا أنه يمنعه: بعضها يتحقق من شرط ويترك الباقي. المؤكد هو الغياب: جدول بلا محفِّز عند الحذف لا يمنع حذف صفه إلا مفتاح أجنبي يشير إليه. جدول إعداد بلا محفِّز ليس خطأ بالضرورة. المرحلة 2 تحاول الخرق بأمر SQL على كل جدول.

| الجدول | عند التعديل | عند الحذف | عند الإضافة |
|---|---|---|---|
| `fees_charge` | ✓ | ✓ | ✓ |
| `fees_chargerelief` | ✓ | ✓ | ✓ |
| `fees_creditentry` | ✓ | ✓ | ✓ |
| `fees_creditrelease` | ✓ | ✓ | ✓ |
| `fees_discount` | ✓ | ✓ | ✓ |
| `fees_openingbalance` | ✓ | ✓ | — |
| `payments_allocation` | ✓ | ✓ | ✓ |
| `payments_emergencydecision` | ✓ | ✓ | ✓ |
| `payments_emergencyreceipt` | ✓ | ✓ | ✓ |
| `payments_paidmove` | ✓ | ✓ | ✓ |
| `payments_paidmoveline` | ✓ | ✓ | ✓ |
| `payments_paperbook` | ✓ | ✓ | ✓ |
| `payments_papercount` | ✓ | ✓ | ✓ |
| `payments_papervoid` | ✓ | ✓ | ✓ |
| `payments_priorpayment` | ✓ | ✓ | — |
| `payments_receipt` | ✓ | ✓ | ✓ |
| `payments_receiptchange` | ✓ | ✓ | ✓ |
| `payments_receiptpart` | ✓ | ✓ | ✓ |
| `permits_permit` | ✓ | ✓ | ✓ |
| `permits_permitbatch` | ✓ | ✓ | ✓ |
| `permits_permitbatchrow` | ✓ | ✓ | ✓ |
| `permits_permitline` | ✓ | ✓ | ✓ |
| `treasury_bankaccount` | ✓ | ✓ | — |
| `treasury_bankfee` | ✓ | ✓ | ✓ |
| `treasury_bankreconciliation` | ✓ | ✓ | ✓ |
| `treasury_bankwithdrawal` | ✓ | ✓ | ✓ |
| `treasury_cashcount` | ✓ | ✓ | ✓ |
| `treasury_cashsession` | ✓ | ✓ | ✓ |
| `treasury_currency` | ✓ | ✓ | — |
| `treasury_documentkind` | ✓ | ✓ | — |
| `treasury_exchangerate` | ✓ | ✓ | ✓ |
| `treasury_moneymovement` | ✓ | ✓ | ✓ |
| `treasury_transfer` | ✓ | ✓ | ✓ |
| `expenses_deandecision` | ✓ | ✓ | ✓ |
| `expenses_expenserequest` | ✓ | ✓ | ✓ |
| `expenses_expensetype` | ✓ | ✓ | — |
| `expenses_expensevoucher` | ✓ | ✓ | ✓ |

## `access` الصلاحيات

| الجدول | تحقق | تفرد | استبعاد | مفاتيح أجنبية | محفِّزات |
|---|---|---|---|---|---|
| `access_discountdelegation` | 5 | 0 | 1 | 3 | 1 |
| `access_roleassignment` | 7 | 4 | 0 | 5 | 0 |
| `access_rolegrantrequest` | 4 | 2 | 0 | 4 | 0 |

### `access_discountdelegation`

- `access_delegation_ceiling_is_a_percent`: `CHECK (((max_percent > (0)::numeric) AND (max_percent <= (100)::numeric)))`
- `access_delegation_days_do_not_overlap`: `EXCLUDE USING gist (registrar_id WITH =, daterange(valid_from, valid_to, '[]'::text) WITH &&) WHERE ((revoked_at IS NULL))`
- `access_delegation_ends_after_start`: `CHECK ((valid_to >= valid_from))`
- `access_delegation_has_reference`: `CHECK ((NOT ((reference)::text = ''::text)))`
- `access_delegation_not_to_oneself`: `CHECK ((NOT (registrar_id = granted_by_id)))`
- `access_delegation_revocation_is_whole`: `CHECK (((((revoke_reason)::text = ''::text) AND (revoked_at IS NULL) AND (revoked_by_id IS NULL)) OR ((revoked_at IS NOT NULL) AND (revoked_by_id IS NOT NULL) AND (NOT ((revoke_reason)::text = ''::text)))))`
- محفِّز `access_delegation_no_rewrite_or_delete`: BEFORE UPDATE/DELETE، ينفّذ `access_delegation_is_fixed()`

### `access_roleassignment`

- `access_assignment_department_only_for_scoped_roles`: `CHECK (((department_id IS NULL) OR ((role)::text = ANY ((ARRAY['registrar'::character varying, 'accountant'::character varying])::text[]))))`
- `access_assignment_direct_has_reason`: `CHECK (((granted_by_id IS NULL) OR (NOT ((grant_reason)::text = ''::text))))`
- `access_assignment_direct_not_sensitive`: `CHECK (((granted_by_id IS NULL) OR (NOT ((role)::text = ANY ((ARRAY['system_admin'::character varying, 'role_approver'::character varying])::text[])))))`
- `access_assignment_direct_not_to_self`: `CHECK (((granted_by_id IS NULL) OR (NOT ((granted_by_id = user_id) AND (granted_by_id IS NOT NULL)))))`
- `access_assignment_direct_or_requested`: `CHECK (((granted_by_id IS NULL) OR (grant_id IS NULL)))`
- `access_assignment_ends_after_start`: `CHECK (((ends_at IS NULL) OR (ends_at > starts_at)))`
- `access_assignment_revocation_has_reason`: `CHECK (((revoked_at IS NULL) OR (NOT ((revoke_reason)::text = ''::text))))`
- `access_roleassignment_grant_id_key`: `UNIQUE (grant_id)`
- `access_assignment_one_open_all_departments`: فهرس تفرد على `btree (user_id, role)` حيث `((department_id IS NULL) AND (revoked_at IS NULL))`
- `access_assignment_one_open_office_manager`: فهرس تفرد على `btree (role)` حيث `((revoked_at IS NULL) AND ((role)::text = ANY ((ARRAY['chief_registrar'::character varying, 'finance_manager'::character varying])::text[])))`
- `access_assignment_one_open_per_department`: فهرس تفرد على `btree (user_id, role, department_id)` حيث `((department_id IS NOT NULL) AND (revoked_at IS NULL))`

### `access_rolegrantrequest`

- `access_grant_decision_matches_status`: `CHECK ((((decided_by_id IS NULL) AND ((status)::text = 'pending'::text)) OR ((decided_by_id IS NOT NULL) AND ((status)::text = ANY ((ARRAY['approved'::character varying, 'rejected'::character varying, 'cancelled'::character varying])::text[])))))`
- `access_grant_department_only_for_scoped_roles`: `CHECK (((department_id IS NULL) OR ((role)::text = ANY ((ARRAY['registrar'::character varying, 'accountant'::character varying])::text[]))))`
- `access_grant_not_approved_by_requester`: `CHECK ((((status)::text = 'cancelled'::text) OR (NOT ((decided_by_id = requested_by_id) AND (decided_by_id IS NOT NULL)))))`
- `access_grant_not_decided_by_target`: `CHECK ((((status)::text = 'cancelled'::text) OR (NOT ((decided_by_id = target_user_id) AND (decided_by_id IS NOT NULL)))))`
- `access_grant_one_pending_all_departments`: فهرس تفرد على `btree (target_user_id, role)` حيث `((department_id IS NULL) AND ((status)::text = 'pending'::text))`
- `access_grant_one_pending_per_department`: فهرس تفرد على `btree (target_user_id, role, department_id)` حيث `((department_id IS NOT NULL) AND ((status)::text = 'pending'::text))`

## `audit` التدقيق

| الجدول | تحقق | تفرد | استبعاد | مفاتيح أجنبية | محفِّزات |
|---|---|---|---|---|---|
| `audit_auditevent` | 0 | 0 | 0 | 1 | 1 |
| `audit_documentcounter` | 2 | 1 | 0 | 0 | 0 |
| `audit_idempotencykey` | 1 | 1 | 0 | 1 | 0 |

### `audit_auditevent`

- محفِّز `audit_event_no_update_or_delete`: BEFORE UPDATE/DELETE، ينفّذ `audit_event_is_append_only()`

### `audit_documentcounter`

- `audit_counter_one_per_type_and_scope`: `UNIQUE (document_type, scope)`
- `audit_counter_type_not_blank`: `CHECK ((NOT ((document_type)::text = ''::text)))`
- `audit_documentcounter_last_number_check`: `CHECK ((last_number >= 0))`

### `audit_idempotencykey`

- `audit_idempotency_key_not_blank`: `CHECK (((NOT ((key)::text = ''::text)) AND (NOT ((command)::text = ''::text))))`
- `audit_idempotency_one_per_attempt`: `UNIQUE (actor_id, command, key)`

## `certificates` الشهادات

| الجدول | تحقق | تفرد | استبعاد | مفاتيح أجنبية | محفِّزات |
|---|---|---|---|---|---|
| `certificates_certificaterequest` | 9 | 3 | 0 | 4 | 4 |
| `certificates_certificatetransition` | 1 | 0 | 0 | 2 | 3 |
| `certificates_duesreview` | 1 | 0 | 0 | 3 | 1 |

### `certificates_certificaterequest`

- `certificates_certificaterequest_fee_charge_id_key`: `UNIQUE (fee_charge_id)`
- `certificates_certificaterequest_number_check`: `CHECK ((number >= 0))`
- `certificates_certificaterequest_number_key`: `UNIQUE (number)`
- `certificates_certificaterequest_version_check`: `CHECK ((version >= 0))`
- `certificates_request_cancel_reason`: `CHECK (((((status)::text = 'cancelled'::text) AND (NOT ((cancel_reason)::text = ''::text))) OR ((NOT ((status)::text = 'cancelled'::text)) AND ((cancel_reason)::text = ''::text))))`
- `certificates_request_delivered_to_someone`: `CHECK ((((delivered_on >= printed_on) AND (delivered_on IS NOT NULL) AND ((status)::text = 'delivered'::text) AND (NOT ((received_by)::text = ''::text)) AND ((received_by)::text = TRIM(BOTH FROM received_by))) OR ((NOT ((status)::text = 'delivered'::text)) AND (delivered_on IS NULL) AND ((received_by)::text = ''::text))))`
- `certificates_request_fee_once_due`: `CHECK ((((fee_charge_id IS NOT NULL) AND ((status)::text = ANY ((ARRAY['fee_due'::character varying, 'ready_to_print'::character varying, 'printed'::character varying, 'delivered'::character varying])::text[]))) OR ((fee_charge_id IS NULL) AND ((status)::text = ANY ((ARRAY['submitted'::character varying, 'finance_review'::character varying, 'settlement'::character varying, 'cleared'::character varying, 'academic_review'::character varying, 'returned_to_registrar'::character varying, 'eligible'::character varying, 'closed_ineligible'::character varying, 'cancelled'::character varying])::text[])))))`
- `certificates_request_printed_once_printed`: `CHECK (((((printed_on IS NOT NULL) AND ((status)::text = ANY ((ARRAY['printed'::character varying, 'delivered'::character varying])::text[]))) OR ((NOT ((status)::text = ANY ((ARRAY['printed'::character varying, 'delivered'::character varying])::text[]))) AND ((print_note)::text = ''::text) AND (printed_on IS NULL))) AND ((print_note)::text = TRIM(BOTH FROM print_note))))`
- `certificates_request_status_known`: `CHECK (((status)::text = ANY ((ARRAY['submitted'::character varying, 'finance_review'::character varying, 'settlement'::character varying, 'cleared'::character varying, 'academic_review'::character varying, 'returned_to_registrar'::character varying, 'eligible'::character varying, 'fee_due'::character varying, 'ready_to_print'::character varying, 'printed'::character varying, 'delivered'::character varying, 'closed_ineligible'::character varying, 'cancelled'::character varying])::text[])))`
- `certificates_request_version`: `CHECK ((version >= 1))`
- `certificates_request_written`: `CHECK (((NOT ((name_ar)::text = ''::text)) AND ((name_ar)::text = TRIM(BOTH FROM name_ar)) AND (NOT ((name_en)::text = ''::text)) AND ((name_en)::text = TRIM(BOTH FROM name_en)) AND (NOT ((specialisation)::text = ''::text)) AND ((specialisation)::text = TRIM(BOTH FROM specialisation)) AND ((passport_no)::text = TRIM(BOTH FROM passport_no))))`
- `certificates_request_one_running`: فهرس تفرد على `btree (enrollment_id, kind_id)` حيث `(NOT ((status)::text = ANY ((ARRAY['delivered'::character varying, 'closed_ineligible'::character varying, 'cancelled'::character varying])::text[])))`
- محفِّز `certificates_print_record_kept`: BEFORE UPDATE، ينفّذ `certificates_print_record_is_kept()`
- محفِّز `certificates_request_fee_kept`: BEFORE UPDATE، ينفّذ `certificates_request_fee_is_kept()`
- محفِّز `certificates_request_kept`: BEFORE UPDATE/DELETE، ينفّذ `certificates_request_is_kept()`
- محفِّز `certificates_request_status_tracked`: AFTER INSERT/UPDATE، ينفّذ `certificates_status_is_tracked()`

### `certificates_certificatetransition`

- `certificates_transition_moves`: `CHECK ((NOT ((from_status)::text = (to_status)::text)))`
- محفِّز `certificates_transition_follows`: BEFORE INSERT، ينفّذ `certificates_transition_follows()`
- محفِّز `certificates_transition_kept`: BEFORE UPDATE/DELETE، ينفّذ `certificates_transition_is_kept()`
- محفِّز `certificates_transition_status_tracked`: AFTER INSERT، ينفّذ `certificates_status_is_tracked()`

### `certificates_duesreview`

- `certificates_dues_outcome_follows_owed`: `CHECK (((((outcome)::text = 'cleared'::text) AND (owed = (0)::numeric)) OR (((outcome)::text = 'settlement'::text) AND (owed > (0)::numeric))))`
- محفِّز `certificates_dues_review_kept`: BEFORE UPDATE/DELETE، ينفّذ `certificates_dues_review_is_kept()`

## `college` الكلية

| الجدول | تحقق | تفرد | استبعاد | مفاتيح أجنبية | محفِّزات |
|---|---|---|---|---|---|
| `college_academicyear` | 4 | 1 | 0 | 2 | 1 |
| `college_certificatekind` | 1 | 1 | 0 | 1 | 1 |
| `college_department` | 3 | 2 | 0 | 0 | 1 |
| `college_feerate` | 4 | 1 | 0 | 4 | 0 |
| `college_program` | 3 | 1 | 0 | 1 | 0 |
| `college_programtariff` | 1 | 1 | 0 | 4 | 0 |
| `college_term` | 2 | 1 | 0 | 1 | 0 |

### `college_academicyear`

- `college_academicyear_start_year_check`: `CHECK ((start_year >= 0))`
- `college_academicyear_start_year_key`: `UNIQUE (start_year)`
- `college_year_closed_with_reference`: `CHECK ((((closed_at IS NOT NULL) AND (closed_by_id IS NOT NULL) AND ((status)::text = 'closed'::text) AND (NOT ((close_reference)::text = ''::text))) OR (((close_reference)::text = ''::text) AND (closed_at IS NULL) AND (closed_by_id IS NULL) AND ((status)::text = 'open'::text))))`
- `college_year_not_studied_is_closed_with_reason`: `CHECK (((((not_studied_reason)::text = ''::text) AND studied) OR (((status)::text = 'closed'::text) AND (NOT studied) AND (NOT ((not_studied_reason)::text = ''::text)))))`
- `college_year_start_in_range`: `CHECK (((start_year >= 2000) AND (start_year <= 2100)))`
- محفِّز `college_closed_year_is_fixed`: BEFORE UPDATE، ينفّذ `college_closed_year_is_fixed()`

### `college_certificatekind`

- `college_certificate_kind_named`: `CHECK (((NOT ((name)::text = ''::text)) AND ((name)::text = TRIM(BOTH FROM name))))`
- `college_certificate_kind_name_once`: فهرس تفرد على `btree (lower((name)::text))`
- محفِّز `college_certificate_kind_no_delete`: BEFORE DELETE، ينفّذ `college_certificate_kind_is_kept()`

### `college_department`

- `college_department_code_key`: `UNIQUE (code)`
- `college_department_code_shape`: `CHECK (((code)::text ~ '^[A-Z][A-Z0-9]{1,7}$'::text))`
- `college_department_code_upper`: `CHECK ((((code)::text = upper((code)::text)) AND (NOT ((code)::text = ''::text))))`
- `college_department_name_key`: `UNIQUE (name)`
- `college_department_name_not_blank`: `CHECK ((NOT ((name)::text = ''::text)))`
- محفِّز `college_department_code_kept`: BEFORE UPDATE، ينفّذ `college_department_code_is_kept()`

### `college_feerate`

- `college_fee_rate_kind_for_certificate_only`: `CHECK ((((certificate_kind_id IS NOT NULL) AND ((fee_type)::text = 'certificate'::text)) OR ((NOT ((fee_type)::text = 'certificate'::text)) AND (certificate_kind_id IS NULL))))`
- `college_fee_rate_one_per_type_kind_year_currency_date`: `UNIQUE NULLS NOT DISTINCT (fee_type, timing, certificate_kind_id, year_id, currency_id, effective_from)`
- `college_fee_rate_positive`: `CHECK ((amount > (0)::numeric))`
- `college_fee_rate_registration_halves_evenly`: `CHECK (((NOT ((fee_type)::text = 'registration'::text)) OR (amount = (round((amount / (2)::numeric), 2) * (2)::numeric))))`
- `college_fee_rate_timing_for_withdrawal_only`: `CHECK (((((fee_type)::text = 'withdrawal'::text) AND ((timing)::text = ANY ((ARRAY['before'::character varying, 'after'::character varying])::text[]))) OR ((NOT ((fee_type)::text = 'withdrawal'::text)) AND ((timing)::text = ''::text))))`

### `college_program`

- `college_program_last_semester_in_range`: `CHECK (((last_semester_no >= 1) AND (last_semester_no <= 10)))`
- `college_program_last_semester_no_check`: `CHECK ((last_semester_no >= 0))`
- `college_program_name_not_blank`: `CHECK ((NOT ((name)::text = ''::text)))`
- `college_program_one_per_department_name_degree`: `UNIQUE (department_id, name, degree_level)`

### `college_programtariff`

- `college_tariff_amount_positive`: `CHECK ((annual_amount > (0)::numeric))`
- `college_tariff_one_per_program_cohort_currency`: `UNIQUE (program_id, cohort_year_id, currency_id)`

### `college_term`

- `college_term_half_check`: `CHECK ((half >= 0))`
- `college_term_half_is_1_or_2`: `CHECK ((half = ANY (ARRAY[1, 2])))`
- `college_term_one_per_half`: `UNIQUE (year_id, half)`

## `expenses` المنصرفات

| الجدول | تحقق | تفرد | استبعاد | مفاتيح أجنبية | محفِّزات |
|---|---|---|---|---|---|
| `expenses_deandecision` | 6 | 2 | 0 | 4 | 3 |
| `expenses_expenserequest` | 9 | 1 | 0 | 5 | 6 |
| `expenses_expensetype` | 1 | 1 | 0 | 1 | 2 |
| `expenses_expensevoucher` | 6 | 2 | 0 | 4 | 3 |

### `expenses_deandecision`

- `expenses_deandecision_number_check`: `CHECK ((number >= 0))`
- `expenses_deandecision_number_key`: `UNIQUE (number)`
- `expenses_deandecision_version_check`: `CHECK ((version >= 0))`
- `expenses_decision_amount_positive`: `CHECK ((amount > (0)::numeric))`
- `expenses_decision_known`: `CHECK (((decision)::text = ANY ((ARRAY['approved'::character varying, 'returned'::character varying, 'rejected'::character varying])::text[])))`
- `expenses_decision_once_per_version`: `UNIQUE (request_id, version)`
- `expenses_decision_reason_when_refused`: `CHECK (((((decision)::text = 'approved'::text) AND ((reason)::text = ''::text)) OR ((NOT ((decision)::text = 'approved'::text)) AND (NOT ((reason)::text = ''::text)) AND ((reason)::text = TRIM(BOTH FROM reason)))))`
- `expenses_decision_version`: `CHECK ((version >= 1))`
- محفِّز `expenses_decision_awaiting_request`: BEFORE INSERT، ينفّذ `expenses_decision_on_awaiting()`
- محفِّز `expenses_decision_carried`: AFTER INSERT، ينفّذ `expenses_decision_is_carried()`
- محفِّز `expenses_decision_kept`: BEFORE UPDATE/DELETE، ينفّذ `expenses_decision_is_kept()`

### `expenses_expenserequest`

- `expenses_expenserequest_number_check`: `CHECK ((number >= 0))`
- `expenses_expenserequest_number_key`: `UNIQUE (number)`
- `expenses_expenserequest_version_check`: `CHECK ((version >= 0))`
- `expenses_request_amount_positive`: `CHECK ((amount > (0)::numeric))`
- `expenses_request_approval_when_approved`: `CHECK (((((status)::text = ANY ((ARRAY['approved'::character varying, 'paid'::character varying, 'cancelled'::character varying])::text[])) AND (NOT ((approval_reference)::text = ''::text)) AND ((approval_reference)::text = TRIM(BOTH FROM approval_reference)) AND (approval_date IS NOT NULL) AND (approval_recorded_by_id IS NOT NULL) AND (approval_recorded_at IS NOT NULL)) OR ((NOT ((status)::text = ANY ((ARRAY['approved'::character varying, 'paid'::character varying])::text[]))) AND ((approval_reference)::text = ''::text) AND (approval_date IS NULL) AND (approval_recorded_by_id IS NULL) AND (approval_recorded_at IS NULL))))`
- `expenses_request_cancel_when_cancelled`: `CHECK (((((status)::text = 'cancelled'::text) AND (NOT ((cancel_reason)::text = ''::text)) AND (cancelled_by_id IS NOT NULL) AND (cancelled_at IS NOT NULL)) OR ((NOT ((status)::text = 'cancelled'::text)) AND ((cancel_reason)::text = ''::text) AND (cancelled_by_id IS NULL) AND (cancelled_at IS NULL))))`
- `expenses_request_named`: `CHECK (((NOT ((payee)::text = ''::text)) AND ((payee)::text = TRIM(BOTH FROM payee)) AND (NOT ((purpose)::text = ''::text)) AND ((purpose)::text = TRIM(BOTH FROM purpose))))`
- `expenses_request_source_known`: `CHECK (((source)::text = 'cash'::text))`
- `expenses_request_status_known`: `CHECK (((status)::text = ANY ((ARRAY['awaiting_approval'::character varying, 'approved'::character varying, 'paid'::character varying, 'cancelled'::character varying, 'returned'::character varying, 'rejected'::character varying])::text[])))`
- `expenses_request_version`: `CHECK ((version >= 1))`
- محفِّز `expenses_request_decided`: BEFORE UPDATE، ينفّذ `expenses_request_decided_by_dean()`
- محفِّز `expenses_request_kept`: BEFORE UPDATE/DELETE، ينفّذ `expenses_request_is_kept()`
- محفِّز `expenses_request_paid`: BEFORE UPDATE، ينفّذ `expenses_request_paid_by_voucher()`
- محفِّز `expenses_request_rejected_final`: BEFORE UPDATE، ينفّذ `expenses_request_rejection_is_final()`
- محفِّز `expenses_request_what_was_approved`: BEFORE UPDATE، ينفّذ `expenses_request_keeps_what_was_approved()`
- محفِّز `expenses_request_written_undecided`: BEFORE INSERT، ينفّذ `expenses_request_written_awaiting_the_dean()`

### `expenses_expensetype`

- `expenses_type_named`: `CHECK (((NOT ((name)::text = ''::text)) AND ((name)::text = TRIM(BOTH FROM name))))`
- `expenses_type_name_once`: فهرس تفرد على `btree (lower((name)::text))`
- محفِّز `expenses_type_no_delete`: BEFORE DELETE، ينفّذ `expenses_type_is_kept()`
- محفِّز `expenses_type_who_added_it`: BEFORE UPDATE، ينفّذ `expenses_type_keeps_who_added_it()`

### `expenses_expensevoucher`

- `expenses_expensevoucher_number_check`: `CHECK ((number >= 0))`
- `expenses_expensevoucher_number_key`: `UNIQUE (number)`
- `expenses_expensevoucher_request_id_key`: `UNIQUE (request_id)`
- `expenses_expensevoucher_version_check`: `CHECK ((version >= 0))`
- `expenses_voucher_amount_positive`: `CHECK ((amount > (0)::numeric))`
- `expenses_voucher_approved`: `CHECK (((NOT ((approval_reference)::text = ''::text)) AND ((approval_reference)::text = TRIM(BOTH FROM approval_reference))))`
- `expenses_voucher_note_trimmed`: `CHECK (((note)::text = TRIM(BOTH FROM note)))`
- `expenses_voucher_payee`: `CHECK (((NOT ((payee)::text = ''::text)) AND ((payee)::text = TRIM(BOTH FROM payee))))`
- محفِّز `expenses_voucher_approved_request`: BEFORE INSERT، ينفّذ `expenses_voucher_pays_approved()`
- محفِّز `expenses_voucher_cash_leaves_once`: AFTER INSERT، ينفّذ `expenses_voucher_cash_leaves_once()`
- محفِّز `expenses_voucher_kept`: BEFORE UPDATE/DELETE، ينفّذ `expenses_voucher_is_kept()`

## `fees` الاستحقاق والرصيد

| الجدول | تحقق | تفرد | استبعاد | مفاتيح أجنبية | محفِّزات |
|---|---|---|---|---|---|
| `fees_charge` | 6 | 2 | 0 | 5 | 6 |
| `fees_chargerelief` | 1 | 1 | 0 | 3 | 2 |
| `fees_creditentry` | 3 | 1 | 0 | 5 | 7 |
| `fees_creditrelease` | 0 | 1 | 0 | 2 | 2 |
| `fees_discount` | 3 | 1 | 0 | 3 | 3 |
| `fees_openingbalance` | 1 | 1 | 0 | 2 | 1 |

### `fees_charge`

- `fees_charge_charging_currency`: `CHECK (((currency_id)::text = ANY ((ARRAY['SDG'::character varying, 'USD'::character varying])::text[])))`
- `fees_charge_net_is_original_less_discount_and_relief`: `CHECK (((original > (0)::numeric) AND (discount >= (0)::numeric) AND (relief >= (0)::numeric) AND (net >= (0)::numeric) AND (net = ((original - discount) - relief))))`
- `fees_charge_opening_names_its_balance`: `CHECK ((((opening_id IS NOT NULL) AND ((origin)::text = 'opening'::text)) OR ((NOT ((origin)::text = 'opening'::text)) AND (opening_id IS NULL))))`
- `fees_charge_paid_within_net`: `CHECK (((paid >= (0)::numeric) AND (paid <= net)))`
- `fees_charge_registration_never_discounted`: `CHECK (((NOT ((fee_type)::text = 'registration'::text)) OR (discount = (0)::numeric)))`
- `fees_charge_relief_on_shares_or_withdrawal`: `CHECK (((relief = (0)::numeric) OR ((fee_type)::text = ANY ((ARRAY['registration'::character varying, 'tuition'::character varying, 'withdrawal'::character varying])::text[]))))`
- `fees_charge_one_exam_fee_per_term`: فهرس تفرد على `btree (enrollment_id, term_id)` حيث `((fee_type)::text = 'exam'::text)`
- `fees_charge_one_share_per_term`: فهرس تفرد على `btree (enrollment_id, term_id, fee_type)` حيث `((fee_type)::text = ANY ((ARRAY['registration'::character varying, 'tuition'::character varying])::text[]))`
- محفِّز `fees_charge_discount_matches_record`: AFTER INSERT/UPDATE، ينفّذ `fees_charge_discount_matches()`
- محفِّز `fees_charge_is_kept`: BEFORE UPDATE/DELETE، ينفّذ `fees_charge_is_kept()`
- محفِّز `fees_charge_opening_of_its_enrollment`: BEFORE INSERT/UPDATE، ينفّذ `fees_opening_of_its_enrollment()`
- محفِّز `fees_charge_relief_matches_record`: AFTER INSERT/UPDATE، ينفّذ `fees_charge_relief_matches()`
- محفِّز `payments_charge_paid_changed`: AFTER UPDATE، ينفّذ `payments_charge_paid_is_documented()`
- محفِّز `payments_charge_written_paid`: AFTER INSERT، ينفّذ `payments_charge_paid_is_documented()`

### `fees_chargerelief`

- `fees_relief_amount_positive`: `CHECK ((amount > (0)::numeric))`
- `fees_relief_once_per_charge_and_decision`: `UNIQUE (charge_id, decision_id)`
- محفِّز `fees_relief_matches_charge`: AFTER INSERT، ينفّذ `fees_charge_relief_matches()`
- محفِّز `fees_relief_rules`: BEFORE INSERT/UPDATE/DELETE، ينفّذ `fees_relief_rules()`

### `fees_creditentry`

- `fees_credit_charging_currency`: `CHECK (((currency_id)::text = ANY ((ARRAY['SDG'::character varying, 'USD'::character varying])::text[])))`
- `fees_credit_in_from_a_document_out_to_a_charge`: `CHECK ((((amount > (0)::numeric) AND (charge_id IS NULL) AND ((source)::text = ANY ((ARRAY['paid_move'::character varying, 'overpaid'::character varying, 'emergency'::character varying, 'opening'::character varying])::text[]))) OR ((amount < (0)::numeric) AND (charge_id IS NOT NULL) AND ((source)::text = 'applied'::text))))`
- `fees_credit_opening_names_its_balance`: `CHECK ((((opening_id IS NOT NULL) AND ((source)::text = 'opening'::text)) OR ((NOT ((source)::text = 'opening'::text)) AND (opening_id IS NULL))))`
- `fees_credit_once_per_opening_balance`: فهرس تفرد على `btree (opening_id)` حيث `((source)::text = 'opening'::text)`
- محفِّز `fees_credit_not_below_zero`: AFTER INSERT، ينفّذ `fees_credit_not_below_zero()`
- محفِّز `fees_credit_opening_of_its_enrollment`: BEFORE INSERT، ينفّذ `fees_opening_of_its_enrollment()`
- محفِّز `fees_credit_rules`: BEFORE INSERT/UPDATE/DELETE، ينفّذ `fees_credit_rules()`
- محفِّز `payments_credit_has_its_move`: AFTER INSERT، ينفّذ `payments_credit_has_its_move()`
- محفِّز `payments_credit_has_its_receipt`: AFTER INSERT، ينفّذ `payments_credit_has_its_receipt()`
- محفِّز `payments_credit_spent_is_in_paid`: AFTER INSERT، ينفّذ `payments_charge_paid_is_documented()`
- محفِّز `payments_emergency_credit_is_named`: AFTER INSERT، ينفّذ `payments_emergency_is_named()`

### `fees_creditrelease`

- `fees_creditrelease_entry_id_key`: `UNIQUE (entry_id)`
- محفِّز `fees_credit_release_rules`: BEFORE INSERT/UPDATE/DELETE، ينفّذ `fees_credit_release_rules()`
- محفِّز `payments_credit_release_is_decided`: AFTER INSERT، ينفّذ `payments_credit_release_is_decided()`

### `fees_discount`

- `fees_discount_amount_positive`: `CHECK ((amount > (0)::numeric))`
- `fees_discount_charge_id_key`: `UNIQUE (charge_id)`
- `fees_discount_has_reason`: `CHECK ((NOT ((reason)::text = ''::text)))`
- `fees_discount_is_a_percent`: `CHECK (((percent > (0)::numeric) AND (percent <= (100)::numeric)))`
- محفِّز `fees_discount_matches_charge`: AFTER INSERT، ينفّذ `fees_charge_discount_matches()`
- محفِّز `fees_discount_no_update_or_delete`: BEFORE UPDATE/DELETE، ينفّذ `fees_discount_is_fixed()`
- محفِّز `fees_discount_within_its_delegation`: BEFORE INSERT، ينفّذ `fees_discount_within_its_delegation()`

### `fees_openingbalance`

- `fees_opening_balance_has_reference`: `CHECK ((NOT ((reference)::text = ''::text)))`
- `fees_openingbalance_enrollment_id_key`: `UNIQUE (enrollment_id)`
- محفِّز `fees_opening_balance_is_fixed`: BEFORE UPDATE/DELETE، ينفّذ `fees_opening_balance_is_fixed()`

## `identity` الهوية

| الجدول | تحقق | تفرد | استبعاد | مفاتيح أجنبية | محفِّزات |
|---|---|---|---|---|---|
| `identity_accountsession` | 1 | 0 | 0 | 2 | 0 |
| `identity_loginattempt` | 0 | 0 | 0 | 0 | 0 |
| `identity_recoverycode` | 0 | 1 | 0 | 1 | 0 |
| `identity_rotatedrefreshtoken` | 0 | 1 | 0 | 1 | 0 |
| `identity_securitypin` | 2 | 1 | 0 | 1 | 0 |
| `identity_sessionpolicy` | 5 | 0 | 0 | 0 | 0 |
| `identity_trusteddevice` | 0 | 0 | 0 | 1 | 0 |
| `identity_user` | 2 | 1 | 0 | 0 | 0 |
| `identity_user_groups` | 0 | 1 | 0 | 2 | 0 |
| `identity_user_user_permissions` | 0 | 1 | 0 | 2 | 0 |

### `identity_accountsession`

- `identity_accountsession_pin_failures_check`: `CHECK ((pin_failures >= 0))`

### `identity_recoverycode`

- `identity_recoverycode_code_hash_key`: `UNIQUE (code_hash)`

### `identity_rotatedrefreshtoken`

- `identity_rotatedrefreshtoken_jti_key`: `UNIQUE (jti)`

### `identity_securitypin`

- `identity_pin_length_6_or_8`: `CHECK ((length = ANY (ARRAY[6, 8])))`
- `identity_securitypin_length_check`: `CHECK ((length >= 0))`
- `identity_securitypin_user_id_key`: `UNIQUE (user_id)`

### `identity_sessionpolicy`

- `identity_policy_hours_range`: `CHECK (((session_hours >= 1) AND (session_hours <= 24)))`
- `identity_policy_idle_range`: `CHECK (((idle_lock_minutes >= 1) AND (idle_lock_minutes <= 120)))`
- `identity_policy_single_row`: `CHECK ((id = 1))`
- `identity_sessionpolicy_idle_lock_minutes_check`: `CHECK ((idle_lock_minutes >= 0))`
- `identity_sessionpolicy_session_hours_check`: `CHECK ((session_hours >= 0))`

### `identity_user`

- `identity_user_email_key`: `UNIQUE (email)`
- `identity_user_email_lowercase`: `CHECK (((email)::text = lower((email)::text)))`
- `identity_user_full_name_not_blank`: `CHECK ((NOT ((full_name)::text = ''::text)))`

### `identity_user_groups`

- `identity_user_groups_user_id_group_id_ece29599_uniq`: `UNIQUE (user_id, group_id)`

### `identity_user_user_permissions`

- `identity_user_user_permi_user_id_permission_id_1becc26c_uniq`: `UNIQUE (user_id, permission_id)`

## `imports` الاستيراد

| الجدول | تحقق | تفرد | استبعاد | مفاتيح أجنبية | محفِّزات |
|---|---|---|---|---|---|
| `imports_importbatch` | 7 | 0 | 0 | 4 | 0 |
| `imports_importedstudent` | 2 | 2 | 0 | 4 | 2 |
| `imports_importrow` | 1 | 1 | 0 | 1 | 0 |

### `imports_importbatch`

- `imports_batch_finance_approves_a_trial`: `CHECK ((((finance_approved_at IS NULL) AND (finance_approved_by_id IS NULL)) OR ((finance_approved_at IS NOT NULL) AND (finance_approved_by_id IS NOT NULL) AND (tried_at IS NOT NULL))))`
- `imports_batch_has_reference`: `CHECK ((NOT ((reference)::text = ''::text)))`
- `imports_batch_posted_by_someone`: `CHECK ((((posted_at IS NOT NULL) AND (posted_by_id IS NOT NULL) AND ((status)::text = 'posted'::text)) OR ((NOT ((status)::text = 'posted'::text)) AND (posted_at IS NULL) AND (posted_by_id IS NULL))))`
- `imports_batch_registry_approves_a_trial`: `CHECK ((((registry_approved_at IS NULL) AND (registry_approved_by_id IS NULL)) OR ((registry_approved_at IS NOT NULL) AND (registry_approved_by_id IS NOT NULL) AND (tried_at IS NOT NULL))))`
- `imports_batch_sha256_is_hex`: `CHECK (((file_sha256)::text ~ '^[0-9a-f]{64}$'::text))`
- `imports_batch_status_follows_its_steps`: `CHECK (((((status)::text = ANY ((ARRAY['problems'::character varying, 'ready'::character varying])::text[])) AND (tried_at IS NULL)) OR (((status)::text = 'problems'::text) AND (tried_at IS NOT NULL)) OR ((finance_approved_at IS NULL) AND (registry_approved_at IS NULL) AND ((status)::text = 'tried'::text) AND (tried_at IS NOT NULL)) OR ((finance_approved_at IS NOT NULL) AND (registry_approved_at IS NULL) AND ((status)::text = 'tried'::text) AND (tried_at IS NOT NULL)) OR ((finance_approved_at IS NULL) AND (registry_approved_at IS NOT NULL) AND ((status)::text = 'tried'::text) AND (tried_at IS NOT NULL)) OR ((finance_approved_at IS NOT NULL) AND (registry_approved_at IS NOT NULL) AND ((status)::text = ANY ((ARRAY['approved'::character varying, 'posted'::character varying])::text[])))))`
- `imports_batch_two_approvers`: `CHECK ((NOT ((registry_approved_by_id = finance_approved_by_id) AND (registry_approved_by_id IS NOT NULL) AND (finance_approved_by_id IS NOT NULL))))`

### `imports_importedstudent`

- `imports_imported_has_key`: `CHECK ((NOT ((key)::text = ''::text)))`
- `imports_imported_sha256_is_hex`: `CHECK (((values_sha256)::text ~ '^[0-9a-f]{64}$'::text))`
- `imports_importedstudent_enrollment_id_key`: `UNIQUE (enrollment_id)`
- `imports_importedstudent_key_key`: `UNIQUE (key)`
- محفِّز `imports_imported_from_its_batch`: BEFORE INSERT، ينفّذ `imports_imported_from_its_batch()`
- محفِّز `imports_imported_student_is_fixed`: BEFORE UPDATE/DELETE، ينفّذ `imports_imported_student_is_fixed()`

### `imports_importrow`

- `imports_importrow_row_no_check`: `CHECK ((row_no >= 0))`
- `imports_row_one_per_line`: `UNIQUE (batch_id, sheet, row_no)`

## `payments` التحصيل

| الجدول | تحقق | تفرد | استبعاد | مفاتيح أجنبية | محفِّزات |
|---|---|---|---|---|---|
| `payments_allocation` | 1 | 1 | 0 | 2 | 3 |
| `payments_emergencydecision` | 2 | 2 | 0 | 3 | 2 |
| `payments_emergencyreceipt` | 6 | 3 | 0 | 8 | 4 |
| `payments_paidmove` | 1 | 1 | 0 | 4 | 3 |
| `payments_paidmoveline` | 2 | 2 | 0 | 3 | 2 |
| `payments_paperbook` | 7 | 0 | 0 | 2 | 2 |
| `payments_papercount` | 1 | 0 | 0 | 3 | 2 |
| `payments_papervoid` | 2 | 1 | 0 | 2 | 2 |
| `payments_priorpayment` | 4 | 2 | 0 | 5 | 1 |
| `payments_receipt` | 4 | 3 | 0 | 6 | 5 |
| `payments_receiptchange` | 2 | 1 | 0 | 3 | 3 |
| `payments_receiptpart` | 3 | 2 | 0 | 4 | 3 |

### `payments_allocation`

- `payments_allocation_amount_positive`: `CHECK ((amount > (0)::numeric))`
- `payments_allocation_one_per_charge`: `UNIQUE (receipt_id, charge_id)`
- محفِّز `payments_allocation_adds_up`: AFTER INSERT، ينفّذ `payments_receipt_adds_up()`
- محفِّز `payments_allocation_is_in_paid`: AFTER INSERT، ينفّذ `payments_charge_paid_is_documented()`
- محفِّز `payments_allocation_no_update_or_delete`: BEFORE UPDATE/DELETE، ينفّذ `payments_row_is_fixed()`

### `payments_emergencydecision`

- `payments_emergency_decision_release_holds`: `CHECK (((((outcome)::text = 'released'::text) AND (release_id IS NOT NULL)) OR (((outcome)::text = 'rejected'::text) AND (release_id IS NULL))))`
- `payments_emergency_decision_says_why`: `CHECK ((NOT (note = ''::text)))`
- `payments_emergencydecision_release_id_key`: `UNIQUE (release_id)`
- `payments_emergency_released_once`: فهرس تفرد على `btree (paper_id)` حيث `((outcome)::text = 'released'::text)`
- محفِّز `payments_emergency_decision_rules`: BEFORE INSERT، ينفّذ `payments_emergency_decision_rules()`
- محفِّز `payments_emergencydecision_no_update_or_delete`: BEFORE UPDATE/DELETE، ينفّذ `payments_row_is_fixed()`

### `payments_emergencyreceipt`

- `payments_emergency_amount_positive`: `CHECK ((amount > (0)::numeric))`
- `payments_emergency_counted_is_not_allocated`: `CHECK (((counted_in_id IS NULL) OR (NOT ((outcome)::text = 'allocated'::text))))`
- `payments_emergency_names_its_paper`: `CHECK ((NOT ((paper_number)::text = ''::text)))`
- `payments_emergency_names_who_paid`: `CHECK (((written_permit IS NOT NULL) OR (NOT ((written_student_no)::text = ''::text)) OR (NOT ((written_name)::text = ''::text))))`
- `payments_emergency_outcome_holds`: `CHECK ((((credit_id IS NULL) AND (enrollment_id IS NOT NULL) AND ((outcome)::text = 'allocated'::text) AND (permit_id IS NOT NULL) AND ((reason)::text = ''::text) AND (receipt_id IS NOT NULL)) OR ((credit_id IS NOT NULL) AND (enrollment_id IS NOT NULL) AND ((outcome)::text = 'credited'::text) AND (receipt_id IS NULL) AND (NOT ((reason)::text = ''::text))) OR ((credit_id IS NULL) AND ((outcome)::text = 'held'::text) AND (receipt_id IS NULL) AND (NOT ((reason)::text = ''::text)))))`
- `payments_emergencyreceipt_credit_id_key`: `UNIQUE (credit_id)`
- `payments_emergencyreceipt_paper_number_key`: `UNIQUE (paper_number)`
- `payments_emergencyreceipt_receipt_id_key`: `UNIQUE (receipt_id)`
- `payments_emergencyreceipt_written_permit_check`: `CHECK ((written_permit >= 0))`
- محفِّز `payments_emergency_holds`: AFTER INSERT، ينفّذ `payments_emergency_holds()`
- محفِّز `payments_emergencyreceipt_no_update_or_delete`: BEFORE UPDATE/DELETE، ينفّذ `payments_row_is_fixed()`
- محفِّز `payments_paper_after_count_rules`: BEFORE INSERT، ينفّذ `payments_paper_after_count_rules()`
- محفِّز `payments_paper_is_not_void`: BEFORE INSERT، ينفّذ `payments_paper_is_not_void()`

### `payments_paidmove`

- `payments_move_amount_positive`: `CHECK ((amount > (0)::numeric))`
- `payments_paidmove_credit_id_key`: `UNIQUE (credit_id)`
- محفِّز `payments_move_adds_up`: AFTER INSERT، ينفّذ `payments_move_adds_up()`
- محفِّز `payments_move_is_out_of_paid`: AFTER INSERT، ينفّذ `payments_charge_paid_is_documented()`
- محفِّز `payments_move_no_update_or_delete`: BEFORE UPDATE/DELETE، ينفّذ `payments_row_is_fixed()`

### `payments_paidmoveline`

- `payments_move_line_amount_positive`: `CHECK ((amount > (0)::numeric))`
- `payments_move_line_one_per_allocation`: `UNIQUE (move_id, allocation_id)`
- `payments_move_line_one_per_credit`: `UNIQUE (move_id, applied_id)`
- `payments_move_line_one_source`: `CHECK ((((allocation_id IS NOT NULL) AND (applied_id IS NULL)) OR ((allocation_id IS NULL) AND (applied_id IS NOT NULL))))`
- محفِّز `payments_move_line_adds_up`: AFTER INSERT، ينفّذ `payments_move_adds_up()`
- محفِّز `payments_move_line_no_update_or_delete`: BEFORE UPDATE/DELETE، ينفّذ `payments_row_is_fixed()`

### `payments_paperbook`

- `payments_paper_book_digits_hold`: `CHECK (((digits >= 1) AND (digits <= 9)))`
- `payments_paper_book_is_a_book`: `CHECK ((last_number < (first_number + 1000)))`
- `payments_paper_book_prefix_ends_before_the_number`: `CHECK ((NOT ((prefix)::text ~ '[0-9]$'::text)))`
- `payments_paper_book_range_holds`: `CHECK ((first_number <= last_number))`
- `payments_paperbook_digits_check`: `CHECK ((digits >= 0))`
- `payments_paperbook_first_number_check`: `CHECK ((first_number >= 0))`
- `payments_paperbook_last_number_check`: `CHECK ((last_number >= 0))`
- محفِّز `payments_paper_book_rules`: BEFORE INSERT، ينفّذ `payments_paper_book_rules()`
- محفِّز `payments_paperbook_no_update_or_delete`: BEFORE UPDATE/DELETE، ينفّذ `payments_row_is_fixed()`

### `payments_papercount`

- `payments_papercount_last_used_check`: `CHECK ((last_used >= 0))`
- محفِّز `payments_paper_count_rules`: BEFORE INSERT، ينفّذ `payments_paper_count_rules()`
- محفِّز `payments_papercount_no_update_or_delete`: BEFORE UPDATE/DELETE، ينفّذ `payments_row_is_fixed()`

### `payments_papervoid`

- `payments_paper_void_once`: `UNIQUE (book_id, number)`
- `payments_paper_void_says_why`: `CHECK ((NOT (reason = ''::text)))`
- `payments_papervoid_number_check`: `CHECK ((number >= 0))`
- محفِّز `payments_paper_void_rules`: BEFORE INSERT، ينفّذ `payments_paper_void_rules()`
- محفِّز `payments_papervoid_no_update_or_delete`: BEFORE UPDATE/DELETE، ينفّذ `payments_row_is_fixed()`

### `payments_priorpayment`

- `payments_prior_amount_positive`: `CHECK ((amount > (0)::numeric))`
- `payments_prior_decided_by_another`: `CHECK ((NOT ((decided_by_id = recorded_by_id) AND (decided_by_id IS NOT NULL))))`
- `payments_prior_names_its_paper`: `CHECK ((NOT ((reference)::text = ''::text)))`
- `payments_prior_status_holds`: `CHECK ((((decided_at IS NULL) AND (decided_by_id IS NULL) AND ((decision_note)::text = ''::text) AND (opening_id IS NULL) AND ((status)::text = 'awaiting'::text)) OR ((decided_at IS NOT NULL) AND (decided_by_id IS NOT NULL) AND ((decision_note)::text = ''::text) AND (opening_id IS NOT NULL) AND ((status)::text = 'approved'::text)) OR ((decided_at IS NOT NULL) AND (decided_by_id IS NOT NULL) AND (opening_id IS NULL) AND ((status)::text = 'rejected'::text) AND (NOT ((decision_note)::text = ''::text)))))`
- `payments_priorpayment_opening_id_key`: `UNIQUE (opening_id)`
- `payments_prior_one_standing`: فهرس تفرد على `btree (enrollment_id)` حيث `((status)::text = ANY ((ARRAY['awaiting'::character varying, 'approved'::character varying])::text[]))`
- محفِّز `payments_prior_payment_is_decided_once`: BEFORE UPDATE/DELETE، ينفّذ `payments_prior_payment_is_decided_once()`

### `payments_receipt`

- `payments_receipt_charging_currency`: `CHECK (((currency_id)::text = ANY ((ARRAY['SDG'::character varying, 'USD'::character varying])::text[])))`
- `payments_receipt_credit_id_key`: `UNIQUE (credit_id)`
- `payments_receipt_credit_names_its_row`: `CHECK ((((credit_id IS NULL) AND (credited = (0)::numeric)) OR ((credit_id IS NOT NULL) AND (credited > (0)::numeric))))`
- `payments_receipt_number_check`: `CHECK ((number >= 0))`
- `payments_receipt_number_key`: `UNIQUE (number)`
- `payments_receipt_permit_id_key`: `UNIQUE (permit_id)`
- `payments_receipt_total_positive`: `CHECK ((total > (0)::numeric))`
- محفِّز `payments_counter_receipt_in_an_open_box`: BEFORE INSERT، ينفّذ `payments_counter_receipt_in_an_open_box()`
- محفِّز `payments_emergency_receipt_is_named`: AFTER INSERT، ينفّذ `payments_emergency_is_named()`
- محفِّز `payments_receipt_adds_up`: AFTER INSERT، ينفّذ `payments_receipt_adds_up()`
- محفِّز `payments_receipt_moves_once`: AFTER INSERT، ينفّذ `payments_receipt_moves_once()`
- محفِّز `payments_receipt_no_update_or_delete`: BEFORE UPDATE/DELETE، ينفّذ `payments_row_is_fixed()`

### `payments_receiptchange`

- `payments_change_positive`: `CHECK (((amount > (0)::numeric) AND (equivalent > (0)::numeric)))`
- `payments_change_rate_with_its_value`: `CHECK ((((rate_id IS NULL) AND (rate_value IS NULL)) OR ((rate_id IS NOT NULL) AND (rate_value > (0)::numeric))))`
- `payments_receiptchange_receipt_id_key`: `UNIQUE (receipt_id)`
- محفِّز `payments_change_adds_up`: AFTER INSERT، ينفّذ `payments_receipt_adds_up()`
- محفِّز `payments_change_moves_once`: AFTER INSERT، ينفّذ `payments_receipt_moves_once()`
- محفِّز `payments_change_no_update_or_delete`: BEFORE UPDATE/DELETE، ينفّذ `payments_row_is_fixed()`

### `payments_receiptpart`

- `payments_part_amount_positive`: `CHECK ((amount > (0)::numeric))`
- `payments_part_cash_or_named_transfer`: `CHECK ((((bank_account_id IS NULL) AND ((bank_reference)::text = ''::text) AND ((method)::text = 'cash'::text)) OR ((bank_account_id IS NOT NULL) AND ((method)::text = 'bank'::text) AND (NOT ((bank_reference)::text = ''::text)))))`
- `payments_part_converted_at_a_rate`: `CHECK ((((equivalent IS NULL) AND (rate_id IS NULL) AND (rate_value IS NULL)) OR ((equivalent > (0)::numeric) AND (rate_id IS NOT NULL) AND (rate_value > (0)::numeric))))`
- `payments_part_once_per_method`: `UNIQUE (receipt_id, method, currency_id)`
- `payments_transfer_taken_once`: فهرس تفرد على `btree (bank_account_id, bank_reference)` حيث `((method)::text = 'bank'::text)`
- محفِّز `payments_part_adds_up`: AFTER INSERT، ينفّذ `payments_receipt_adds_up()`
- محفِّز `payments_part_moves_once`: AFTER INSERT، ينفّذ `payments_receipt_moves_once()`
- محفِّز `payments_part_no_update_or_delete`: BEFORE UPDATE/DELETE، ينفّذ `payments_row_is_fixed()`

## `permits` الأذونات

| الجدول | تحقق | تفرد | استبعاد | مفاتيح أجنبية | محفِّزات |
|---|---|---|---|---|---|
| `permits_permit` | 6 | 3 | 0 | 7 | 6 |
| `permits_permitbatch` | 3 | 1 | 0 | 3 | 1 |
| `permits_permitbatchrow` | 1 | 2 | 0 | 3 | 1 |
| `permits_permitline` | 1 | 1 | 0 | 2 | 2 |

### `permits_permit`

- `permits_permit_charging_currency`: `CHECK (((currency_id)::text = ANY ((ARRAY['SDG'::character varying, 'USD'::character varying])::text[])))`
- `permits_permit_decision_for_its_kind`: `CHECK ((((decision_id IS NOT NULL) AND ((kind)::text = ANY ((ARRAY['withdrawal'::character varying, 'freeze'::character varying])::text[]))) OR ((NOT ((kind)::text = ANY ((ARRAY['withdrawal'::character varying, 'freeze'::character varying])::text[]))) AND (decision_id IS NULL))))`
- `permits_permit_ended_with_reason`: `CHECK (((((status)::text = ANY ((ARRAY['cancelled'::character varying, 'replaced'::character varying])::text[])) AND (NOT (cancel_reason = ''::text)) AND (cancelled_by_id IS NOT NULL) AND (cancelled_at IS NOT NULL)) OR ((NOT ((status)::text = ANY ((ARRAY['cancelled'::character varying, 'replaced'::character varying])::text[]))) AND (cancel_reason = ''::text) AND (cancelled_by_id IS NULL) AND (cancelled_at IS NULL))))`
- `permits_permit_number_check`: `CHECK ((number >= 0))`
- `permits_permit_number_key`: `UNIQUE (number)`
- `permits_permit_replaces_id_key`: `UNIQUE (replaces_id)`
- `permits_permit_status_known`: `CHECK (((status)::text = ANY ((ARRAY['issued'::character varying, 'collected'::character varying, 'cancelled'::character varying, 'replaced'::character varying])::text[])))`
- `permits_permit_total_positive`: `CHECK ((total > (0)::numeric))`
- `permits_permit_one_open_per_enrollment`: فهرس تفرد على `btree (enrollment_id)` حيث `((status)::text = 'issued'::text)`
- محفِّز `payments_collected_permit_has_its_receipt`: AFTER INSERT/UPDATE، ينفّذ `payments_collected_permit_has_its_receipt()`
- محفِّز `permits_permit_decision_rules`: BEFORE INSERT، ينفّذ `permits_permit_decision_rules()`
- محفِّز `permits_permit_no_rewrite_or_delete`: BEFORE UPDATE/DELETE، ينفّذ `permits_permit_is_fixed()`
- محفِّز `permits_permit_total_matches_lines`: AFTER INSERT، ينفّذ `permits_total_matches_lines()`
- محفِّز `permits_replaced_has_replacement`: AFTER INSERT/UPDATE، ينفّذ `permits_replaced_has_replacement()`
- محفِّز `permits_replacement_follows_original`: BEFORE INSERT، ينفّذ `permits_replacement_follows_original()`

### `permits_permitbatch`

- `permits_batch_finished_when_done`: `CHECK (((((status)::text = 'done'::text) AND (finished_at IS NOT NULL)) OR (((status)::text = 'running'::text) AND (finished_at IS NULL))))`
- `permits_batch_once_per_semester`: `UNIQUE (year_id, semester_no)`
- `permits_batch_semester_positive`: `CHECK ((semester_no >= 1))`
- `permits_permitbatch_semester_no_check`: `CHECK ((semester_no >= 0))`
- محفِّز `permits_batch_rules`: BEFORE INSERT/UPDATE/DELETE، ينفّذ `permits_batch_rules()`

### `permits_permitbatchrow`

- `permits_batch_row_once_per_registration`: `UNIQUE (batch_id, registration_id)`
- `permits_batch_row_permit_or_reason`: `CHECK (((((outcome)::text = 'issued'::text) AND (permit_id IS NOT NULL) AND ((reason)::text = ''::text) AND (note = ''::text)) OR (((outcome)::text = 'excluded'::text) AND (permit_id IS NULL) AND (NOT ((reason)::text = ''::text)) AND (NOT (note = ''::text)))))`
- `permits_permitbatchrow_permit_id_key`: `UNIQUE (permit_id)`
- محفِّز `permits_batch_row_rules`: BEFORE INSERT/UPDATE/DELETE، ينفّذ `permits_batch_row_rules()`

### `permits_permitline`

- `permits_line_amount_positive`: `CHECK ((amount > (0)::numeric))`
- `permits_line_one_per_charge`: `UNIQUE (permit_id, charge_id)`
- محفِّز `permits_line_no_update_or_delete`: BEFORE UPDATE/DELETE، ينفّذ `permits_line_is_fixed()`
- محفِّز `permits_line_total_matches_lines`: AFTER INSERT، ينفّذ `permits_total_matches_lines()`

## `rosters` قوائم الطلاب

| الجدول | تحقق | تفرد | استبعاد | مفاتيح أجنبية | محفِّزات |
|---|---|---|---|---|---|
| `rosters_roster` | 5 | 0 | 0 | 8 | 1 |
| `rosters_rosterrow` | 6 | 1 | 0 | 2 | 1 |

### `rosters_roster`

- `rosters_roster_kind_with_its_year`: `CHECK (((((kind)::text = 'new'::text) AND (study_start_year_id IS NULL) AND (term_id IS NOT NULL)) OR (((kind)::text = 'old'::text) AND (study_start_year_id IS NOT NULL) AND (term_id IS NULL))))`
- `rosters_roster_posted_by_someone`: `CHECK ((((posted_at IS NOT NULL) AND (posted_by_id IS NOT NULL) AND ((status)::text = 'posted'::text)) OR ((NOT ((status)::text = 'posted'::text)) AND (posted_at IS NULL) AND (posted_by_id IS NULL))))`
- `rosters_roster_sha256_is_hex`: `CHECK (((file_sha256)::text ~ '^[0-9a-f]{64}$'::text))`
- `rosters_roster_status_known`: `CHECK (((status)::text = ANY ((ARRAY['problems'::character varying, 'ready'::character varying, 'posted'::character varying])::text[])))`
- `rosters_roster_tuition_positive`: `CHECK ((tuition_annual > (0)::numeric))`
- محفِّز `rosters_posted_list_is_kept`: BEFORE UPDATE/DELETE، ينفّذ `rosters_posted_list_is_kept()`

### `rosters_rosterrow`

- `rosters_rosterrow_current_semester_check`: `CHECK ((current_semester >= 0))`
- `rosters_rosterrow_row_no_check`: `CHECK ((row_no >= 0))`
- `rosters_row_current_semester_in_range`: `CHECK (((current_semester IS NULL) OR ((current_semester >= 1) AND (current_semester <= 10))))`
- `rosters_row_names_its_file`: `CHECK (((((outcome)::text = ANY ((ARRAY['opened'::character varying, 'on_file'::character varying])::text[])) AND (student_id IS NOT NULL)) OR (((outcome)::text = ANY ((ARRAY[''::character varying, 'refused'::character varying])::text[])) AND (student_id IS NULL))))`
- `rosters_row_once_in_its_roster`: `UNIQUE (roster_id, row_no)`
- `rosters_row_outcome_known`: `CHECK (((outcome)::text = ANY ((ARRAY[''::character varying, 'opened'::character varying, 'on_file'::character varying, 'refused'::character varying])::text[])))`
- `rosters_row_refusal_with_its_outcome`: `CHECK ((((outcome)::text = 'refused'::text) OR (refusal = '{}'::jsonb)))`
- محفِّز `rosters_line_outcome_is_kept`: BEFORE UPDATE/DELETE، ينفّذ `rosters_line_outcome_is_kept()`

## `students` الطلاب

| الجدول | تحقق | تفرد | استبعاد | مفاتيح أجنبية | محفِّزات |
|---|---|---|---|---|---|
| `students_enrollment` | 10 | 2 | 0 | 7 | 2 |
| `students_externalexaminee` | 2 | 1 | 0 | 4 | 1 |
| `students_priorcertificatetype` | 2 | 2 | 0 | 1 | 0 |
| `students_promotiondecision` | 1 | 1 | 0 | 3 | 2 |
| `students_registrationcorrection` | 6 | 0 | 0 | 2 | 1 |
| `students_statusdecision` | 10 | 1 | 0 | 4 | 1 |
| `students_student` | 4 | 3 | 0 | 2 | 1 |
| `students_termregistration` | 9 | 1 | 0 | 3 | 2 |
| `students_tuitioncorrection` | 4 | 0 | 0 | 2 | 1 |

### `students_enrollment`

- `students_enrollment_admin_status_known`: `CHECK (((admin_status)::text = ANY ((ARRAY['active'::character varying, 'frozen'::character varying, 'withdrawn'::character varying, 'graduated'::character varying, 'financially_suspended'::character varying, 'transferred'::character varying])::text[])))`
- `students_enrollment_admission_path_known`: `CHECK (((admission_path)::text = ANY ((ARRAY['regular'::character varying, 'transfer'::character varying, 'bridging'::character varying])::text[])))`
- `students_enrollment_charging_currency`: `CHECK (((currency_id)::text = ANY ((ARRAY['SDG'::character varying, 'USD'::character varying])::text[])))`
- `students_enrollment_docs_status_known`: `CHECK (((docs_status)::text = ANY ((ARRAY['complete'::character varying, 'pending'::character varying])::text[])))`
- `students_enrollment_entry_level_in_range`: `CHECK (((entry_level_no >= 1) AND (entry_level_no <= 5)))`
- `students_enrollment_entry_level_no_check`: `CHECK ((entry_level_no >= 0))`
- `students_enrollment_net_is_base_less_discount`: `CHECK (((tuition_annual_base > (0)::numeric) AND (entry_discount >= (0)::numeric) AND (tuition_annual_net >= (0)::numeric) AND (tuition_annual_net = (tuition_annual_base - entry_discount))))`
- `students_enrollment_one_per_program_and_year`: `UNIQUE (student_id, program_id, admission_year_id)`
- `students_enrollment_pending_names_the_document`: `CHECK (((((docs_note)::text = ''::text) AND ((docs_status)::text = 'complete'::text)) OR (((docs_status)::text = 'pending'::text) AND (NOT ((docs_note)::text = ''::text)))))`
- `students_enrollment_transfer_is_documented`: `CHECK (((((admission_path)::text = 'regular'::text) AND (entry_level_no = 1)) OR ((NOT ((admission_path)::text = 'regular'::text)) AND (NOT ((prior_qualification)::text = ''::text)) AND (NOT ((entry_decision_reference)::text = ''::text)))))`
- `students_enrollment_transferred_from_id_key`: `UNIQUE (transferred_from_id)`
- `students_enrollment_transferred_on_the_transfer_path`: `CHECK (((transferred_from_id IS NULL) OR ((admission_path)::text = 'transfer'::text)))`
- محفِّز `students_enrollment_kept`: BEFORE UPDATE، ينفّذ `students_enrollment_is_kept()`
- محفِّز `students_transfer_rules`: BEFORE INSERT/UPDATE، ينفّذ `students_transfer_rules()`

### `students_externalexaminee`

- `students_examinee_end_has_its_fields`: `CHECK (((((end_reason)::text = ''::text) AND (ended_by_id IS NULL) AND (ends_on IS NULL)) OR ((ended_by_id IS NOT NULL) AND (ends_on IS NOT NULL) AND (NOT ((end_reason)::text = ''::text)))))`
- `students_examinee_on_reference`: `CHECK (((NOT ((reason)::text = ''::text)) AND (NOT ((reference)::text = ''::text))))`
- `students_examinee_once_per_year`: `UNIQUE (enrollment_id, year_id)`
- محفِّز `students_examinee_rules`: BEFORE UPDATE/DELETE، ينفّذ `students_examinee_rules()`

### `students_priorcertificatetype`

- `students_certificate_type_charging_currency`: `CHECK (((currency_id)::text = ANY ((ARRAY['SDG'::character varying, 'USD'::character varying])::text[])))`
- `students_certificate_type_named`: `CHECK (((NOT ((code)::text = ''::text)) AND (NOT ((name)::text = ''::text))))`
- `students_priorcertificatetype_code_key`: `UNIQUE (code)`
- `students_priorcertificatetype_name_key`: `UNIQUE (name)`

### `students_promotiondecision`

- `students_promotion_moves_somewhere`: `CHECK ((NOT (source_id = target_id)))`
- `students_promotiondecision_target_id_key`: `UNIQUE (target_id)`
- محفِّز `students_promotion_forward`: BEFORE INSERT، ينفّذ `students_promotion_moves_forward()`
- محفِّز `students_promotion_no_update_or_delete`: BEFORE UPDATE/DELETE، ينفّذ `students_promotion_is_fixed()`

### `students_registrationcorrection`

- `students_correction_changes_something`: `CHECK ((NOT (((from_academic_decision)::text = (to_academic_decision)::text) AND ((from_kind)::text = (to_kind)::text) AND (from_semester_no = to_semester_no))))`
- `students_correction_on_reference`: `CHECK (((NOT ((reason)::text = ''::text)) AND (NOT ((reference)::text = ''::text))))`
- `students_registrationcorrection_from_level_no_check`: `CHECK ((from_level_no >= 0))`
- `students_registrationcorrection_from_semester_no_check`: `CHECK ((from_semester_no >= 0))`
- `students_registrationcorrection_to_level_no_check`: `CHECK ((to_level_no >= 0))`
- `students_registrationcorrection_to_semester_no_check`: `CHECK ((to_semester_no >= 0))`
- محفِّز `students_correction_no_update_or_delete`: BEFORE UPDATE/DELETE، ينفّذ `students_correction_is_fixed()`

### `students_statusdecision`

- `students_decision_academic_suspension_on_reference`: `CHECK (((NOT ((kind)::text = 'academic_suspension'::text)) OR ((NOT ((reference)::text = ''::text)) AND ((state)::text = 'approved'::text) AND (term_id IS NOT NULL))))`
- `students_decision_cause_for_withdrawal_only`: `CHECK (((((cause)::text = ANY (ARRAY[('voluntary'::character varying)::text, ('death'::character varying)::text, ('dropout'::character varying)::text])) AND ((kind)::text = 'withdrawal'::text)) OR ((NOT ((kind)::text = 'withdrawal'::text)) AND ((cause)::text = ''::text))))`
- `students_decision_graduation_on_reference`: `CHECK (((NOT ((kind)::text = 'graduation'::text)) OR ((NOT ((reference)::text = ''::text)) AND ((state)::text = 'approved'::text) AND (term_id IS NOT NULL))))`
- `students_decision_has_reason`: `CHECK ((NOT ((reason)::text = ''::text)))`
- `students_decision_only_paid_kinds_wait`: `CHECK (((NOT ((state)::text = 'awaiting_payment'::text)) OR ((kind)::text = 'freeze'::text) OR (((cause)::text = 'voluntary'::text) AND ((kind)::text = 'withdrawal'::text))))`
- `students_decision_paid_kinds_have_term_and_timing`: `CHECK (((((cause)::text = 'voluntary'::text) AND (term_id IS NOT NULL) AND ((timing)::text = ANY (ARRAY[('before'::character varying)::text, ('after'::character varying)::text]))) OR ((NOT ((cause)::text = 'voluntary'::text)) AND (NOT ((kind)::text = 'freeze'::text)) AND ((timing)::text = ''::text)) OR (((kind)::text = 'freeze'::text) AND (term_id IS NOT NULL) AND ((timing)::text = ANY (ARRAY[('before'::character varying)::text, ('after'::character varying)::text])))))`
- `students_decision_state_has_its_fields`: `CHECK ((((approved_at IS NULL) AND ((cancel_reason)::text = ''::text) AND (cancelled_at IS NULL) AND (cancelled_by_id IS NULL) AND ((state)::text = 'awaiting_payment'::text)) OR ((approved_at IS NOT NULL) AND ((cancel_reason)::text = ''::text) AND (cancelled_at IS NULL) AND (cancelled_by_id IS NULL) AND ((state)::text = 'approved'::text)) OR ((approved_at IS NULL) AND (cancelled_at IS NOT NULL) AND (cancelled_by_id IS NOT NULL) AND ((state)::text = 'cancelled'::text) AND (NOT ((cancel_reason)::text = ''::text)))))`
- `students_decision_suspension_on_close`: `CHECK (((NOT ((kind)::text = 'suspension'::text)) OR ((NOT ((reference)::text = ''::text)) AND ((state)::text = 'approved'::text) AND (term_id IS NOT NULL))))`
- `students_decision_transfer_on_reference`: `CHECK (((NOT ((kind)::text = 'transfer'::text)) OR ((NOT ((reference)::text = ''::text)) AND ((state)::text = 'approved'::text) AND (term_id IS NOT NULL))))`
- `students_decision_unpaid_withdrawal_on_reference`: `CHECK (((NOT ((cause)::text = ANY ((ARRAY['death'::character varying, 'dropout'::character varying])::text[]))) OR ((NOT ((reference)::text = ''::text)) AND ((state)::text = 'approved'::text))))`
- `students_decision_one_pending_per_enrollment`: فهرس تفرد على `btree (enrollment_id)` حيث `((state)::text = 'awaiting_payment'::text)`
- محفِّز `students_decision_rules`: BEFORE UPDATE/DELETE، ينفّذ `students_decision_rules()`

### `students_student`

- `students_student_complete_or_marked`: `CHECK (((incomplete AND (NOT ((university_no)::text = ''::text))) OR ((NOT incomplete) AND (NOT ((name_en)::text = ''::text)) AND (NOT ((id_document_no)::text = ''::text)) AND (NOT ((nationality)::text = ''::text)) AND (NOT ((phone)::text = ''::text)) AND (NOT ((guardian_name)::text = ''::text)) AND (NOT ((guardian_phone)::text = ''::text)) AND ((id_document_kind)::text = ANY ((ARRAY['national_id'::character varying, 'passport'::character varying])::text[])) AND (birth_date IS NOT NULL) AND (prior_certificate_date IS NOT NULL))))`
- `students_student_id_document_kind_or_none`: `CHECK (((id_document_kind)::text = ANY ((ARRAY[''::character varying, 'national_id'::character varying, 'passport'::character varying])::text[])))`
- `students_student_named`: `CHECK (((NOT ((system_no)::text = ''::text)) AND (NOT ((name_ar)::text = ''::text)) AND (NOT ((name_search)::text = ''::text))))`
- `students_student_numbers_upper`: `CHECK ((((id_document_no)::text = upper((id_document_no)::text)) AND ((university_no)::text = upper((university_no)::text))))`
- `students_student_system_no_key`: `UNIQUE (system_no)`
- `students_student_id_document_no_unique`: فهرس تفرد على `btree (id_document_no)` حيث `(NOT ((id_document_no)::text = ''::text))`
- `students_student_university_no_unique`: فهرس تفرد على `btree (university_no)` حيث `(NOT ((university_no)::text = ''::text))`
- محفِّز `students_student_kept`: BEFORE UPDATE، ينفّذ `students_student_is_kept()`

### `students_termregistration`

- `students_registration_academic_decision_known`: `CHECK (((academic_decision)::text = ANY ((ARRAY['pending_review'::character varying, 'approved'::character varying, 'repeat'::character varying, 'suspended_academic'::character varying, 'cancelled'::character varying])::text[])))`
- `students_registration_cancelled_is_unpaid`: `CHECK (((NOT ((academic_decision)::text = 'cancelled'::text)) OR ((payment_status)::text = 'unregistered'::text)))`
- `students_registration_kind_known`: `CHECK (((kind)::text = ANY ((ARRAY['regular'::character varying, 'repeat'::character varying, 'historical'::character varying])::text[])))`
- `students_registration_level_matches_semester`: `CHECK (((semester_no = (level_no * 2)) OR (semester_no = ((level_no * 2) - 1))))`
- `students_registration_one_per_term`: `UNIQUE (enrollment_id, term_id)`
- `students_registration_payment_status_known`: `CHECK (((payment_status)::text = ANY ((ARRAY['unregistered'::character varying, 'registered'::character varying, 'fully_registered'::character varying])::text[])))`
- `students_registration_repeat_is_a_repeater`: `CHECK (((((academic_decision)::text = 'repeat'::text) AND ((kind)::text = 'repeat'::text)) OR ((NOT ((kind)::text = 'repeat'::text)) AND (NOT ((academic_decision)::text = 'repeat'::text)))))`
- `students_registration_semester_in_range`: `CHECK (((semester_no >= 1) AND (semester_no <= 10)))`
- `students_termregistration_level_no_check`: `CHECK ((level_no >= 0))`
- `students_termregistration_semester_no_check`: `CHECK ((semester_no >= 0))`
- محفِّز `students_registration_in_a_studied_year`: BEFORE INSERT/UPDATE، ينفّذ `students_registration_in_a_studied_year()`
- محفِّز `students_registration_kept`: BEFORE UPDATE، ينفّذ `students_registration_is_kept()`

### `students_tuitioncorrection`

- `students_tuition_correction_amounts`: `CHECK (((tuition_annual_base > (0)::numeric) AND (tuition_annual_net >= (0)::numeric) AND (from_base > (0)::numeric) AND (from_net >= (0)::numeric)))`
- `students_tuition_correction_changes_the_amount`: `CHECK ((NOT (tuition_annual_base = from_base)))`
- `students_tuition_correction_has_reason`: `CHECK ((NOT ((reason)::text = ''::text)))`
- `students_tuition_correction_keeps_the_discount`: `CHECK ((tuition_annual_net = ((tuition_annual_base - from_base) + from_net)))`
- محفِّز `students_tuition_correction_no_update_or_delete`: BEFORE UPDATE/DELETE، ينفّذ `students_tuition_correction_is_fixed()`

## `treasury` الخزينة والبنوك

| الجدول | تحقق | تفرد | استبعاد | مفاتيح أجنبية | محفِّزات |
|---|---|---|---|---|---|
| `treasury_bankaccount` | 1 | 1 | 0 | 2 | 1 |
| `treasury_bankfee` | 1 | 1 | 0 | 4 | 2 |
| `treasury_bankreconciliation` | 4 | 1 | 0 | 2 | 2 |
| `treasury_bankwithdrawal` | 4 | 1 | 0 | 4 | 2 |
| `treasury_cashcount` | 3 | 1 | 0 | 2 | 2 |
| `treasury_cashsession` | 1 | 1 | 0 | 2 | 3 |
| `treasury_currency` | 2 | 3 | 0 | 0 | 1 |
| `treasury_documentkind` | 0 | 0 | 0 | 0 | 1 |
| `treasury_exchangerate` | 1 | 1 | 0 | 2 | 2 |
| `treasury_moneymovement` | 7 | 1 | 0 | 5 | 12 |
| `treasury_transfer` | 7 | 1 | 0 | 6 | 2 |

### `treasury_bankaccount`

- `treasury_bank_account_named`: `CHECK (((NOT ((bank_name)::text = ''::text)) AND (NOT ((account_name)::text = ''::text)) AND (NOT ((account_no)::text = ''::text))))`
- `treasury_bank_account_once_per_bank`: `UNIQUE (bank_name, account_no)`
- محفِّز `treasury_bank_account_no_rewrite_or_delete`: BEFORE UPDATE/DELETE، ينفّذ `treasury_bank_account_is_kept()`

### `treasury_bankfee`

- `treasury_fee_amount_positive`: `CHECK ((amount > (0)::numeric))`
- `treasury_fee_once_per_side`: `UNIQUE (transfer_id, bank_account_id)`
- محفِّز `treasury_bankfee_no_update_or_delete`: BEFORE UPDATE/DELETE، ينفّذ `treasury_row_is_fixed()`
- محفِّز `treasury_fee_is_charged_once`: AFTER INSERT، ينفّذ `treasury_fee_is_charged_once()`

### `treasury_bankreconciliation`

- `treasury_reconciliation_balance_not_negative`: `CHECK ((bank_balance >= (0)::numeric))`
- `treasury_reconciliation_difference_adds_up`: `CHECK ((difference = (bank_balance - ledger_balance)))`
- `treasury_reconciliation_difference_explained`: `CHECK (((difference = (0)::numeric) OR (NOT (explanation = ''::text))))`
- `treasury_reconciliation_names_its_statement`: `CHECK ((NOT ((reference)::text = ''::text)))`
- `treasury_reconciliation_once_a_day`: `UNIQUE (bank_account_id, statement_date)`
- محفِّز `treasury_bankreconciliation_no_update_or_delete`: BEFORE UPDATE/DELETE، ينفّذ `treasury_row_is_fixed()`
- محفِّز `treasury_reconciliation_follows_the_ledger`: BEFORE INSERT، ينفّذ `treasury_reconciliation_follows_the_ledger()`

### `treasury_bankwithdrawal`

- `treasury_withdrawal_amount_positive`: `CHECK ((amount > (0)::numeric))`
- `treasury_withdrawal_approved`: `CHECK (((NOT ((approval_reference)::text = ''::text)) AND ((approval_reference)::text = TRIM(BOTH FROM approval_reference))))`
- `treasury_withdrawal_names_its_reference`: `CHECK (((NOT ((reference)::text = ''::text)) AND ((reference)::text = TRIM(BOTH FROM reference))))`
- `treasury_withdrawal_note_trimmed`: `CHECK (((note)::text = TRIM(BOTH FROM note)))`
- `treasury_withdrawal_reference_once_per_account`: `UNIQUE (from_account_id, reference)`
- محفِّز `treasury_bankwithdrawal_no_update_or_delete`: BEFORE UPDATE/DELETE، ينفّذ `treasury_row_is_fixed()`
- محفِّز `treasury_withdrawal_moves_both_ways`: AFTER INSERT، ينفّذ `treasury_withdrawal_moves_both_ways()`

### `treasury_cashcount`

- `treasury_count_counted_not_negative`: `CHECK ((counted >= (0)::numeric))`
- `treasury_count_difference_explained`: `CHECK (((difference = (0)::numeric) OR (NOT (explanation = ''::text))))`
- `treasury_count_difference_is_counted_less_expected`: `CHECK ((difference = (counted - expected)))`
- `treasury_count_once_per_currency`: `UNIQUE (session_id, currency_id, kind)`
- محفِّز `treasury_closing_count_expects_the_ledger`: BEFORE INSERT، ينفّذ `treasury_closing_count_expects_the_ledger()`
- محفِّز `treasury_count_no_update_or_delete`: BEFORE UPDATE/DELETE، ينفّذ `treasury_row_is_fixed()`

### `treasury_cashsession`

- `treasury_session_closed_by_someone_or_on_its_own`: `CHECK ((((closed_at IS NOT NULL) AND (NOT closed_automatically) AND (closed_by_id IS NOT NULL) AND ((status)::text = 'closed'::text)) OR ((closed_at IS NOT NULL) AND closed_automatically AND (closed_by_id IS NULL) AND ((status)::text = 'closed'::text)) OR ((closed_at IS NULL) AND (NOT closed_automatically) AND (closed_by_id IS NULL) AND ((status)::text = 'open'::text))))`
- `treasury_session_single_open`: فهرس تفرد على `btree (status)` حيث `((status)::text = 'open'::text)`
- محفِّز `payments_books_matched_before_close`: BEFORE UPDATE، ينفّذ `payments_books_matched_before_close()`
- محفِّز `treasury_session_closes_counted`: BEFORE INSERT/UPDATE، ينفّذ `treasury_session_closes_counted()`
- محفِّز `treasury_session_no_rewrite_or_delete`: BEFORE UPDATE/DELETE، ينفّذ `treasury_session_is_fixed()`

### `treasury_currency`

- `treasury_currency_code_key`: `UNIQUE (code)`
- `treasury_currency_code_three_capitals`: `CHECK ((((code)::text = upper((code)::text)) AND ((code)::text ~ '^[A-Z]{3}$'::text)))`
- `treasury_currency_name_key`: `UNIQUE (name)`
- `treasury_currency_name_not_blank`: `CHECK ((NOT ((name)::text = ''::text)))`
- `treasury_currency_single_base`: فهرس تفرد على `btree (is_base)` حيث `is_base`
- محفِّز `treasury_currency_kept`: BEFORE UPDATE/DELETE، ينفّذ `treasury_currency_is_kept()`

### `treasury_documentkind`

- محفِّز `treasury_document_kind_kept`: BEFORE UPDATE/DELETE، ينفّذ `treasury_document_kind_is_kept()`

### `treasury_exchangerate`

- `treasury_rate_one_per_moment`: `UNIQUE (currency_id, effective_at)`
- `treasury_rate_positive`: `CHECK ((rate > (0)::numeric))`
- محفِّز `treasury_rate_no_update_or_delete`: BEFORE UPDATE/DELETE، ينفّذ `treasury_row_is_fixed()`
- محفِّز `treasury_rate_not_for_the_base`: BEFORE INSERT، ينفّذ `treasury_rate_not_for_the_base()`

### `treasury_moneymovement`

- `treasury_moneymovement_document_id_check`: `CHECK ((document_id >= 0))`
- `treasury_movement_amount_positive`: `CHECK ((amount > (0)::numeric))`
- `treasury_movement_bank_names_its_account`: `CHECK (((((account_kind)::text = 'cash'::text) AND (bank_account_id IS NULL)) OR (((account_kind)::text = 'bank'::text) AND (bank_account_id IS NOT NULL) AND (session_id IS NULL))))`
- `treasury_movement_cash_has_a_session`: `CHECK (((NOT ((account_kind)::text = 'cash'::text)) OR (session_id IS NOT NULL)))`
- `treasury_movement_in_or_out`: `CHECK (((direction)::text = ANY ((ARRAY['in'::character varying, 'out'::character varying])::text[])))`
- `treasury_movement_names_its_document`: `CHECK ((NOT ((document_type)::text = ''::text)))`
- `treasury_movement_opening_into_its_account`: `CHECK (((NOT ((document_type)::text = 'treasury.bankaccount'::text)) OR (((account_kind)::text = 'bank'::text) AND (bank_account_id = document_id) AND ((direction)::text = 'in'::text))))`
- `treasury_movement_one_opening_per_account`: فهرس تفرد على `btree (document_id)` حيث `((document_type)::text = 'treasury.bankaccount'::text)`
- محفِّز `expenses_voucher_row_leaves_once`: AFTER INSERT، ينفّذ `expenses_voucher_cash_leaves_once()`
- محفِّز `payments_emergency_cash_holds`: AFTER INSERT، ينفّذ `payments_emergency_holds()`
- محفِّز `payments_receipt_row_moves_once`: AFTER INSERT، ينفّذ `payments_receipt_moves_once()`
- محفِّز `treasury_bank_movement_in_its_currency`: BEFORE INSERT، ينفّذ `treasury_bank_movement_in_its_currency()`
- محفِّز `treasury_box_holds_what_leaves`: BEFORE INSERT، ينفّذ `treasury_box_holds_what_leaves()`
- محفِّز `treasury_fee_rows_add_up`: AFTER INSERT، ينفّذ `treasury_fee_is_charged_once()`
- محفِّز `treasury_movement_in_an_open_session`: BEFORE INSERT، ينفّذ `treasury_cash_moves_in_an_open_session()`
- محفِّز `treasury_movement_no_update_or_delete`: BEFORE UPDATE/DELETE، ينفّذ `treasury_row_is_fixed()`
- محفِّز `treasury_opening_on_its_day`: BEFORE INSERT، ينفّذ `treasury_opening_on_its_day()`
- محفِّز `treasury_reconciled_day_is_closed`: BEFORE INSERT، ينفّذ `treasury_reconciled_day_is_closed()`
- محفِّز `treasury_transfer_rows_add_up`: AFTER INSERT، ينفّذ `treasury_transfer_moves_both_ways()`
- محفِّز `treasury_withdrawal_rows_add_up`: AFTER INSERT، ينفّذ `treasury_withdrawal_moves_both_ways()`

### `treasury_transfer`

- `treasury_between_two_accounts`: `CHECK (((NOT ((kind)::text = 'between'::text)) OR ((from_account_id IS NOT NULL) AND (received_amount > (0)::numeric) AND (received_amount IS NOT NULL) AND (session_id IS NULL) AND (NOT ((from_account_id = to_account_id) AND (from_account_id IS NOT NULL))))))`
- `treasury_deposit_from_the_box_only`: `CHECK (((NOT ((kind)::text = 'deposit'::text)) OR ((from_account_id IS NULL) AND (rate_id IS NULL) AND (received_amount IS NULL))))`
- `treasury_deposit_leaves_a_session`: `CHECK (((NOT ((kind)::text = 'deposit'::text)) OR (session_id IS NOT NULL)))`
- `treasury_transfer_amount_positive`: `CHECK ((amount > (0)::numeric))`
- `treasury_transfer_bank_date_near`: `CHECK (((bank_date >= business_date) AND (bank_date <= (business_date + '14 days'::interval))))`
- `treasury_transfer_kind_known`: `CHECK (((kind)::text = ANY ((ARRAY['deposit'::character varying, 'between'::character varying])::text[])))`
- `treasury_transfer_names_its_reference`: `CHECK ((NOT ((reference)::text = ''::text)))`
- `treasury_transfer_reference_once_per_account`: `UNIQUE (to_account_id, reference)`
- محفِّز `treasury_transfer_moves_both_ways`: AFTER INSERT، ينفّذ `treasury_transfer_moves_both_ways()`
- محفِّز `treasury_transfer_no_update_or_delete`: BEFORE UPDATE/DELETE، ينفّذ `treasury_row_is_fixed()`

## جداول الإطار

- `auth_group`
- `auth_group_permissions`
- `auth_permission`
- `django_content_type`
- `django_migrations`
- `otp_totp_totpdevice`
- `token_blacklist_blacklistedtoken`
- `token_blacklist_outstandingtoken`
