# جرد الأوامر: ما يكتبه كل أمر، وما يقفله، وهل يحمل مفتاح محاولة

> هذه الصفحة مولَّدة بـ`docs/review/tools/inventory.py`. لا تُعدَّل باليد، ويُعاد توليدها بعد كل إصلاح.

مقروء من نص `services.py` في كل وحدة دون تشغيله. الأمر هنا دالة عامة تكتب في جدول، مباشرة أو عبر ما تناديه من دوال الأوامر. الأعمدة تجمع ما في الدالة وما تحتها:

- **معاملة:** على الدالة نفسها `transaction.atomic`. الفارغ لا يعني غيابها: قد تفتحها الدالة المنادية.
- **مفتاح:** تنادي `attempts.claim` هي أو ما تحتها. «معطى» تعني أنها تستقبل `attempt_key`.
- **أقفال:** النماذج التي يُنادى عليها `select_for_update`، و«استشاري» لقفل `pg_advisory`.
- **تدقيق:** تكتب صفاً في `AuditEvent`.
- **يكتب في:** النماذج بأسمائها. **الغامق مالي.** «؟» كتابة لم يُعرف نموذجها من النص (عبر علاقة أو متغير)، وتُقرأ باليد في المرحلة 2.

## الخلاصة

| | العدد |
|---|---|
| الأوامر (دوال عامة تكتب) | 146 |
| منها تكتب في جدول مالي | 66 |
| منها يناديها ملف خارج `services.py` (واجهة أو أمر إدارة) | 108 |
| أوامر مالية يناديها الخارج بلا مفتاح محاولة | 20 |
| أوامر يناديها الخارج وتكتب بلا تدقيق | 6 |
| أوامر يناديها الخارج وتكتب بلا معاملة على الدالة | 13 |

الأسطر الثلاثة الأخيرة **مرشحات للفحص لا ملاحظات**: القراءة بالاسم لا ترى معاملة تفتحها الواجهة، ولا مفتاحاً يُطالَب به في مكان آخر. كل مرشح يُقرأ باليد في المرحلتين 2 و3.

### أوامر مالية يناديها الخارج بلا مفتاح محاولة

- `expenses.add_expense_type` يكتب في ExpenseType
- `expenses.change_expense_type` يكتب في ExpenseType
- `fees.admit_student` يكتب في Charge
- `fees.open_old_file` يكتب في Charge
- `fees.promote_between_years` يكتب في Charge
- `fees.promote_within_year` يكتب في Charge
- `fees.register_for_term` يكتب في Charge
- `imports.post_batch` يكتب في Charge، CreditEntry، OpeningBalance
- `imports.try_batch` يكتب في Charge، CreditEntry، OpeningBalance
- `permits.cancel_permit` يكتب في Permit
- `permits.cancel_request` يكتب في Charge، ChargeRelief
- `permits.run_batch` يكتب في CreditEntry، Permit، PermitBatch، PermitBatchRow، PermitLine
- `reports.cash_counts` يكتب في CashSession
- `rosters.post_roster` يكتب في Charge
- `rosters.upload` يكتب في Charge
- `treasury.close_run_out` يكتب في CashSession
- `treasury.close_session` يكتب في CashCount، CashSession
- `treasury.open_session` يكتب في CashCount، CashSession
- `treasury.sessions_for` يكتب في CashSession
- `treasury.set_rate` يكتب في ExchangeRate

### أوامر يناديها الخارج وتكتب بلا تدقيق

- `identity.end_sessions` يكتب في RotatedRefreshToken
- `identity.rotate_session` يكتب في RotatedRefreshToken
- `identity.set_theme` يكتب في User
- `identity.sign_in` يكتب في LoginAttempt
- `identity.sign_out` يكتب في AccountSession، RotatedRefreshToken
- `identity.unlock_session` يكتب في RotatedRefreshToken

### أوامر يناديها الخارج وتكتب بلا معاملة على الدالة

`access.approve_grant`، `audit.record`، `identity.end_sessions`، `identity.set_theme`، `identity.sign_in`، `identity.sign_out`، `identity.unlock_session`، `imports.post_batch`، `imports.try_batch`، `permits.run_batch`، `reports.cash_counts`، `rosters.post_roster`، `treasury.sessions_for`

## `access` الصلاحيات

| الأمر | معاملة | مفتاح | أقفال | تدقيق | يناديه الخارج | يكتب في |
|---|---|---|---|---|---|---|
| `approve_grant` |  |  | RoleAssignment، RoleGrantRequest | ✓ | ✓ | AuditEvent، RoleAssignment، ؟ `assignment.save`، `request.save` |
| `cancel_grant` | ✓ |  | RoleGrantRequest | ✓ | ✓ | AuditEvent، ؟ `request.save` |
| `grant_directly` | ✓ |  | RoleAssignment، RoleGrantRequest | ✓ | ✓ | AuditEvent، RoleAssignment، ؟ `assignment.save`، `request.save` |
| `grant_discount_delegation` | ✓ |  | User | ✓ | ✓ | AuditEvent، DiscountDelegation |
| `reject_grant` | ✓ |  | RoleGrantRequest | ✓ | ✓ | AuditEvent، ؟ `request.save` |
| `request_grant` | ✓ |  |  | ✓ | ✓ | AuditEvent، RoleGrantRequest |
| `revoke_assignment` | ✓ |  | RoleAssignment | ✓ | ✓ | AuditEvent، RoleAssignment |
| `revoke_discount_delegation` | ✓ |  | DiscountDelegation | ✓ | ✓ | AuditEvent، DiscountDelegation |

## `audit` التدقيق

| الأمر | معاملة | مفتاح | أقفال | تدقيق | يناديه الخارج | يكتب في |
|---|---|---|---|---|---|---|
| `record` |  |  |  | ✓ | ✓ | AuditEvent |

## `certificates` الشهادات

| الأمر | معاملة | مفتاح | أقفال | تدقيق | يناديه الخارج | يكتب في |
|---|---|---|---|---|---|---|
| `cancel_request` | ✓ | ✓ | ؟ | ✓ | ✓ | AuditEvent، CertificateRequest، CertificateTransition |
| `change_request` | ✓ | ✓ | ؟ | ✓ | ✓ | AuditEvent، ؟ `request.save` |
| `confirm_fee` | ✓ | ✓ | CertificateRequest، Charge | ✓ | ✓ | AuditEvent، CertificateRequest، CertificateTransition |
| `decide_eligibility` | ✓ | ✓ | CertificateRequest | ✓ | ✓ | AuditEvent، CertificateRequest، CertificateTransition |
| `issue_fee_permit` | ✓ | ✓ | AcademicYear، Charge، Enrollment، ؟ | ✓ | ✓ | AuditEvent، CertificateRequest، CertificateTransition، **Charge**، **CreditEntry**، **Permit**، **PermitLine**، TermRegistration، ؟ `charge.save` |
| `record_delivery` | ✓ | ✓ | ؟ | ✓ | ✓ | AuditEvent، CertificateRequest، CertificateTransition |
| `record_print` | ✓ | ✓ | ؟ | ✓ | ✓ | AuditEvent، CertificateRequest، CertificateTransition |
| `refer_to_academic` | ✓ | ✓ | ؟ | ✓ | ✓ | AuditEvent، CertificateRequest، CertificateTransition |
| `refer_to_finance` | ✓ | ✓ | ؟ | ✓ | ✓ | AuditEvent، CertificateRequest، CertificateTransition |
| `review_dues` | ✓ | ✓ | CertificateRequest | ✓ | ✓ | AuditEvent، CertificateRequest، CertificateTransition، DuesReview |
| `submit_request` | ✓ | ✓ | ؟ | ✓ | ✓ | AuditEvent، CertificateRequest، CertificateTransition |

## `college` الكلية

| الأمر | معاملة | مفتاح | أقفال | تدقيق | يناديه الخارج | يكتب في |
|---|---|---|---|---|---|---|
| `add_certificate_kind` | ✓ |  |  | ✓ | ✓ | AuditEvent، CertificateKind |
| `add_department` | ✓ |  |  | ✓ | ✓ | AuditEvent، Department |
| `change_certificate_kind` | ✓ |  | CertificateKind | ✓ | ✓ | AuditEvent، CertificateKind |
| `change_department` | ✓ |  | Department | ✓ | ✓ | AuditEvent، Department |
| `create_program` | ✓ |  | Department | ✓ | ✓ | AuditEvent، Program |
| `mark_closed` |  |  |  |  |  | AcademicYear |
| `open_year` | ✓ |  |  | ✓ | ✓ | AcademicYear، AuditEvent، FeeRate، Term |
| `record_year_not_studied` | ✓ |  | AcademicYear | ✓ | ✓ | AcademicYear، AuditEvent، Term |
| `set_certificate_fee` | ✓ |  | AcademicYear، FeeRate | ✓ | ✓ | AuditEvent، FeeRate، ؟ `rate.save` |
| `set_exam_fee` | ✓ |  | AcademicYear، FeeRate | ✓ | ✓ | AuditEvent، FeeRate، ؟ `rate.save` |
| `set_registration_fee` | ✓ |  | AcademicYear، FeeRate | ✓ | ✓ | AuditEvent، FeeRate، ؟ `rate.save` |
| `set_tariff` | ✓ |  | Program، ProgramTariff | ✓ | ✓ | AuditEvent، ProgramTariff، ؟ `tariff.save` |
| `set_term_dates` | ✓ |  | AcademicYear، Term | ✓ | ✓ | AuditEvent، ؟ `term.save` |
| `set_withdrawal_fee` | ✓ |  | AcademicYear، FeeRate | ✓ | ✓ | AuditEvent، FeeRate، ؟ `rate.save` |

## `expenses` المنصرفات

| الأمر | معاملة | مفتاح | أقفال | تدقيق | يناديه الخارج | يكتب في |
|---|---|---|---|---|---|---|
| `add_expense_type` | ✓ |  |  | ✓ | ✓ | AuditEvent، **ExpenseType** |
| `cancel_expense_request` | ✓ | ✓ | ExpenseRequest | ✓ | ✓ | AuditEvent، ؟ `request.save` |
| `change_expense_request` | ✓ | ✓ | ExpenseRequest | ✓ | ✓ | AuditEvent، ؟ `request.save` |
| `change_expense_type` | ✓ |  | ExpenseType | ✓ | ✓ | AuditEvent، **ExpenseType** |
| `decide_as_dean` | ✓ | ✓ | ExpenseRequest | ✓ | ✓ | AuditEvent، **DeanDecision**، ؟ `request.save` |
| `pay_expense_request` | ✓ | ✓ | CashSession، ExpenseRequest | ✓ | ✓ | AuditEvent، **ExpenseVoucher**، **MoneyMovement**، ؟ `request.save` |
| `record_paper_approval` | ✓ | ✓ | ExpenseRequest | ✓ | ✓ | AuditEvent، ؟ `request.save` |
| `submit_expense_request` | ✓ | ✓ |  | ✓ | ✓ | AuditEvent، **ExpenseRequest** |

## `fees` الاستحقاق والرصيد

| الأمر | معاملة | مفتاح | أقفال | تدقيق | يناديه الخارج | يكتب في |
|---|---|---|---|---|---|---|
| `add_credit` |  |  |  |  |  | **CreditEntry** |
| `admit_listed_student` | ✓ |  | AcademicYear، ؟ | ✓ |  | AuditEvent، **Charge**، Enrollment، Student، TermRegistration |
| `admit_student` | ✓ |  | AcademicYear، ؟ | ✓ | ✓ | AuditEvent، **Charge**، Enrollment، Student، TermRegistration |
| `apply_credit` |  |  |  |  |  | **CreditEntry**، TermRegistration، ؟ `charge.save` |
| `bring_prior_payment` |  |  | Charge |  |  | **Charge**، **CreditEntry**، **OpeningBalance**، TermRegistration، ؟ `charge.save` |
| `discount_tuition` | ✓ | ✓ | AcademicYear، Charge، DiscountDelegation، Enrollment | ✓ | ✓ | AuditEvent، **Charge**، **Discount**، TermRegistration |
| `open_balance` |  |  |  |  |  | **Charge**، **CreditEntry**، **OpeningBalance**، TermRegistration، ؟ `charge.save` |
| `open_old_file` | ✓ |  | AcademicYear، ؟ | ✓ | ✓ | AuditEvent، **Charge**، Enrollment، Student، TermRegistration |
| `promote_between_years` | ✓ |  | AcademicYear، Enrollment، ؟ | ✓ | ✓ | AuditEvent، **Charge**، PromotionDecision، TermRegistration |
| `promote_within_year` | ✓ |  | AcademicYear، ؟ | ✓ | ✓ | AuditEvent، **Charge**، PromotionDecision، TermRegistration |
| `raise_certificate_charge` |  |  |  |  |  | **Charge** |
| `raise_exam_charge` |  |  |  |  |  | **Charge** |
| `raise_withdrawal_charge` |  |  |  |  |  | **Charge** |
| `register_for_term` | ✓ |  | AcademicYear، ؟ | ✓ | ✓ | AuditEvent، **Charge**، TermRegistration |
| `release_credit` |  |  |  |  |  | **CreditRelease** |
| `relieve` |  |  | Charge |  |  | **Charge**، **ChargeRelief**، TermRegistration |
| `settle` |  |  | Charge |  |  | TermRegistration، ؟ `charge.save` |
| `take_paid` |  |  |  |  |  | **Charge**، TermRegistration |

## `identity` الهوية

| الأمر | معاملة | مفتاح | أقفال | تدقيق | يناديه الخارج | يكتب في |
|---|---|---|---|---|---|---|
| `end_sessions` |  |  |  |  | ✓ | RotatedRefreshToken، ؟ `BlacklistedToken.objects.bulk_create` |
| `rotate_session` | ✓ |  |  |  | ✓ | RotatedRefreshToken |
| `set_theme` |  |  |  |  | ✓ | User |
| `sign_in` |  |  |  |  | ✓ | LoginAttempt، ؟ `user.save` |
| `sign_out` |  |  |  |  | ✓ | AccountSession، RotatedRefreshToken |
| `unlock_session` |  |  |  |  | ✓ | RotatedRefreshToken |

## `imports` الاستيراد

| الأمر | معاملة | مفتاح | أقفال | تدقيق | يناديه الخارج | يكتب في |
|---|---|---|---|---|---|---|
| `approve` | ✓ | ✓ | ImportBatch | ✓ | ✓ | AuditEvent، ؟ `batch.save` |
| `post_batch` |  |  | ImportBatch، استشاري | ✓ | ✓ | AuditEvent، **Charge**، **CreditEntry**، Enrollment، ImportBatch، ImportRow، ImportedStudent، **OpeningBalance**، Student، TermRegistration، ؟ `charge.save`، SQL مباشر |
| `try_batch` |  |  | ImportBatch | ✓ | ✓ | AuditEvent، **Charge**، **CreditEntry**، Enrollment، ImportBatch، ImportRow، **OpeningBalance**، Student، TermRegistration، ؟ `charge.save` |
| `upload` | ✓ |  |  | ✓ | ✓ | AuditEvent، ImportBatch، ImportRow |

## `payments` التحصيل

| الأمر | معاملة | مفتاح | أقفال | تدقيق | يناديه الخارج | يكتب في |
|---|---|---|---|---|---|---|
| `approve_prior_payment` | ✓ | ✓ | Charge، Enrollment، PriorPayment | ✓ | ✓ | AuditEvent، **Charge**، **CreditEntry**، **OpeningBalance**، TermRegistration، ؟ `charge.save`، `prior.save` |
| `collect` | ✓ | ✓ | BankAccount، CashSession، Charge، Enrollment، Permit، StatusDecision | ✓ | ✓ | **Allocation**، AuditEvent، **Charge**، **ChargeRelief**، **CreditEntry**، Enrollment، **MoneyMovement**، **Permit**، **Receipt**، **ReceiptChange**، **ReceiptPart**، StatusDecision، TermRegistration، ؟ `charge.save`، SQL مباشر |
| `decide_emergency_credit` | ✓ | ✓ | Enrollment، ؟ | ✓ | ✓ | AuditEvent، **CreditRelease**، **EmergencyDecision** |
| `hand_out_paper_book` | ✓ | ✓ | استشاري | ✓ | ✓ | AuditEvent، **PaperBook**، SQL مباشر |
| `match_paper_book` | ✓ | ✓ | CashSession، PaperBook | ✓ | ✓ | AuditEvent، **PaperCount** |
| `move_paid` |  |  | Charge |  |  | **Charge**، **CreditEntry**، **PaidMove**، **PaidMoveLine**، TermRegistration |
| `post_emergency_receipt` | ✓ | ✓ | CashCount، CashSession، Charge، Enrollment، Permit، StatusDecision، استشاري | ✓ | ✓ | **Allocation**، AuditEvent، **CashSession**، **Charge**، **ChargeRelief**، **CreditEntry**، **EmergencyReceipt**، Enrollment، **MoneyMovement**، **Permit**، **Receipt**، **ReceiptChange**، **ReceiptPart**، StatusDecision، TermRegistration، ؟ `charge.save`، SQL مباشر |
| `quote` |  |  |  |  | ✓ | SQL مباشر |
| `record_prior_payment` | ✓ | ✓ | Charge، ؟ | ✓ | ✓ | AuditEvent، **PriorPayment** |
| `reject_prior_payment` | ✓ |  | PriorPayment | ✓ | ✓ | AuditEvent، ؟ `prior.save` |
| `suspend_after_promotion` | ✓ | ✓ | AcademicYear، Charge، Enrollment، Permit | ✓ | ✓ | AuditEvent، **Charge**، **ChargeRelief**، **CreditEntry**، Enrollment، **PaidMove**، **PaidMoveLine**، **Permit**، RegistrationCorrection، StatusDecision، TermRegistration |
| `transfer_program` | ✓ | ✓ | AcademicYear، Charge، ؟ | ✓ | ✓ | AuditEvent، **Charge**، **ChargeRelief**، **CreditEntry**، Enrollment، **PaidMove**، **PaidMoveLine**، StatusDecision، TermRegistration، ؟ `charge.save` |
| `void_paper` | ✓ | ✓ | استشاري | ✓ | ✓ | AuditEvent، **PaperVoid**، SQL مباشر |

## `permits` الأذونات

| الأمر | معاملة | مفتاح | أقفال | تدقيق | يناديه الخارج | يكتب في |
|---|---|---|---|---|---|---|
| `cancel_permit` | ✓ |  | Enrollment، Permit | ✓ | ✓ | AuditEvent، **Permit** |
| `cancel_request` | ✓ |  | Charge، Permit، StatusDecision، ؟ | ✓ | ✓ | AuditEvent، **Charge**، **ChargeRelief**، StatusDecision، TermRegistration، ؟ `permit.save` |
| `close_year` | ✓ |  | AcademicYear، Enrollment، ExternalExaminee | ✓ | ✓ | AcademicYear، AuditEvent، Enrollment، ExternalExaminee، StatusDecision |
| `issue_certificate_permit` |  |  | AcademicYear، Charge، Enrollment | ✓ |  | AuditEvent، **Charge**، **CreditEntry**، **Permit**، **PermitLine**، TermRegistration، ؟ `charge.save` |
| `issue_exam_permit` | ✓ | ✓ | AcademicYear، Charge، ؟ | ✓ | ✓ | AuditEvent، **Charge**، **CreditEntry**، **Permit**، **PermitLine**، TermRegistration، ؟ `charge.save` |
| `issue_permit` | ✓ | ✓ | AcademicYear، Charge، ؟ | ✓ | ✓ | AuditEvent، **CreditEntry**، **Permit**، **PermitLine**، TermRegistration، ؟ `charge.save` |
| `issue_settlement_permit` | ✓ | ✓ | AcademicYear، Charge، ؟ | ✓ | ✓ | AuditEvent، **CreditEntry**، **Permit**، **PermitLine**، TermRegistration، ؟ `charge.save` |
| `mark_collected` |  |  | Charge، StatusDecision |  |  | **Charge**، **ChargeRelief**، Enrollment، **Permit**، StatusDecision، TermRegistration |
| `replace_permit` | ✓ | ✓ | AcademicYear، Charge، Enrollment، Permit | ✓ | ✓ | AuditEvent، **CreditEntry**، **Permit**، **PermitLine**، TermRegistration، ؟ `charge.save` |
| `request_freeze` | ✓ | ✓ | AcademicYear، Charge، ؟ | ✓ | ✓ | AuditEvent، **Charge**، **ChargeRelief**، **CreditEntry**، Enrollment، **Permit**، **PermitLine**، StatusDecision، TermRegistration، ؟ `charge.save` |
| `request_withdrawal` | ✓ | ✓ | AcademicYear، Charge، ؟ | ✓ | ✓ | AuditEvent، **Charge**، **CreditEntry**، Enrollment، **Permit**، **PermitLine**، StatusDecision، TermRegistration، ؟ `charge.save` |
| `run_batch` |  |  | AcademicYear، Charge، Enrollment، PermitBatch | ✓ | ✓ | AuditEvent، **CreditEntry**، **Permit**، **PermitBatch**، **PermitBatchRow**، **PermitLine**، TermRegistration، ؟ `charge.save` |
| `spend_credit` | ✓ | ✓ | AcademicYear، Charge، ؟ | ✓ | ✓ | AuditEvent، **Charge**، **CreditEntry**، TermRegistration، ؟ `charge.save` |
| `start_batch` | ✓ | ✓ | AcademicYear | ✓ | ✓ | AuditEvent، **PermitBatch** |

## `reports` التقارير

| الأمر | معاملة | مفتاح | أقفال | تدقيق | يناديه الخارج | يكتب في |
|---|---|---|---|---|---|---|
| `cash_counts` |  |  | CashSession | ✓ | ✓ | AuditEvent، **CashSession** |

## `rosters` قوائم الطلاب

| الأمر | معاملة | مفتاح | أقفال | تدقيق | يناديه الخارج | يكتب في |
|---|---|---|---|---|---|---|
| `post_roster` |  |  | AcademicYear، Roster، ؟، استشاري | ✓ | ✓ | AuditEvent، **Charge**، Enrollment، Roster، RosterRow، Student، TermRegistration، SQL مباشر |
| `upload` | ✓ |  | AcademicYear، ؟ | ✓ | ✓ | AuditEvent، **Charge**، Enrollment، Roster، RosterRow، Student، TermRegistration |

## `students` الطلاب

| الأمر | معاملة | مفتاح | أقفال | تدقيق | يناديه الخارج | يكتب في |
|---|---|---|---|---|---|---|
| `admit_student` | ✓ |  | AcademicYear | ✓ | ✓ | AuditEvent، Enrollment، Student |
| `approve_decision` |  |  | StatusDecision |  |  | Enrollment، StatusDecision |
| `cancel_decision` |  |  |  |  |  | StatusDecision |
| `cancel_registration` |  |  |  |  |  | RegistrationCorrection، TermRegistration |
| `complete_file` | ✓ |  | ؟ | ✓ | ✓ | AuditEvent، ؟ `student.save` |
| `correct_past_terms` | ✓ |  | ؟ | ✓ | ✓ | AuditEvent، RegistrationCorrection، ؟ `row.save` |
| `correct_registration` | ✓ |  | AcademicYear، Enrollment | ✓ | ✓ | AuditEvent، RegistrationCorrection، ؟ `registration.save` |
| `correct_student` | ✓ |  | ؟ | ✓ | ✓ | AuditEvent، ؟ `student.save` |
| `correct_tuition` | ✓ |  | ؟ | ✓ | ✓ | AuditEvent، TuitionCorrection |
| `decide_at_once` |  |  |  |  |  | Enrollment، StatusDecision |
| `decide_suspension_after_move` |  |  |  |  |  | Enrollment، StatusDecision |
| `end_examinees_at_close` |  |  | ExternalExaminee |  |  | ExternalExaminee |
| `end_external_examinee` | ✓ |  | AcademicYear، Enrollment، ExternalExaminee | ✓ | ✓ | AuditEvent، ExternalExaminee |
| `graduate` | ✓ |  | ؟ | ✓ | ✓ | AuditEvent، Enrollment، StatusDecision |
| `mark_external_examinee` | ✓ |  | AcademicYear، ؟ | ✓ | ✓ | AuditEvent، ExternalExaminee |
| `open_imported_file` |  |  |  | ✓ |  | AuditEvent، Enrollment، Student، TermRegistration |
| `open_listed_file` |  |  | AcademicYear | ✓ |  | AuditEvent، Enrollment، Student |
| `open_listed_old_file` | ✓ |  |  | ✓ |  | AuditEvent، Enrollment، Student، TermRegistration |
| `open_old_file` | ✓ |  |  | ✓ |  | AuditEvent، Enrollment، Student، TermRegistration |
| `open_registration` | ✓ |  | AcademicYear، ؟ | ✓ |  | AuditEvent، TermRegistration |
| `open_transfer` |  |  |  |  |  | Enrollment، StatusDecision |
| `record_promotion` |  |  |  |  |  | PromotionDecision |
| `request_decision` |  |  |  |  |  | StatusDecision |
| `return_from_withdrawal` | ✓ |  | ؟ | ✓ | ✓ | AuditEvent، Enrollment، StatusDecision |
| `set_docs_status` | ✓ |  | ؟ | ✓ | ✓ | AuditEvent، ؟ `enrollment.save` |
| `set_payment_status` |  |  |  |  |  | TermRegistration |
| `suspend_academically` |  |  | Enrollment |  |  | TermRegistration |
| `suspend_for_nonpayment` |  |  | Enrollment | ✓ |  | AuditEvent، Enrollment، StatusDecision |
| `unfreeze` | ✓ |  | ؟ | ✓ | ✓ | AuditEvent، Enrollment، StatusDecision |
| `unsuspend` | ✓ |  | ؟ | ✓ | ✓ | AuditEvent، Enrollment، StatusDecision |
| `update_contact` | ✓ |  | ؟ | ✓ | ✓ | AuditEvent، ؟ `student.save` |

## `treasury` الخزينة والبنوك

| الأمر | معاملة | مفتاح | أقفال | تدقيق | يناديه الخارج | يكتب في |
|---|---|---|---|---|---|---|
| `close_run_out` | ✓ |  | CashSession | ✓ | ✓ | AuditEvent، **CashSession** |
| `close_session` | ✓ |  | CashSession | ✓ | ✓ | AuditEvent، **CashCount**، **CashSession** |
| `deposit` | ✓ | ✓ | BankAccount، CashSession | ✓ | ✓ | AuditEvent، **MoneyMovement**، **Transfer** |
| `lock_session_on` |  |  | CashSession | ✓ |  | AuditEvent، **CashSession** |
| `move_between_accounts` | ✓ | ✓ | BankAccount | ✓ | ✓ | AuditEvent، **BankFee**، **MoneyMovement**، **Transfer**، SQL مباشر |
| `open_bank_account` | ✓ | ✓ |  | ✓ | ✓ | AuditEvent، **BankAccount**، **MoneyMovement** |
| `open_session` | ✓ |  | CashSession | ✓ | ✓ | AuditEvent، **CashCount**، **CashSession** |
| `rate_between` |  |  |  |  |  | SQL مباشر |
| `reconcile` | ✓ | ✓ | BankAccount | ✓ | ✓ | AuditEvent، **BankReconciliation** |
| `sessions_for` |  |  | CashSession | ✓ | ✓ | AuditEvent، **CashSession** |
| `set_rate` | ✓ |  | Currency | ✓ | ✓ | AuditEvent، **ExchangeRate** |
| `take_cash` |  |  |  |  |  | **MoneyMovement** |
| `take_into_bank` |  |  |  |  |  | **MoneyMovement** |
| `take_out_of_bank` |  |  |  |  |  | **MoneyMovement** |
| `withdraw` | ✓ | ✓ | BankAccount، CashSession | ✓ | ✓ | AuditEvent، **BankWithdrawal**، **MoneyMovement** |

## كتابة خارج طبقة الأوامر

كل كتابة في نموذج تقع في ملف غير `services.py` (عدا الاختبارات والهجرات). القاعدة: لا كتابة في جداول مالية خارج `services`. الغامق مالي، ويُقرأ كل سطر منه في المرحلة 2: بعضه بذر بيانات اصطناعية أو أمر إدارة، وهذا مقبول إن لم يبلغه مسار.

| الملف | الدالة | يكتب |
|---|---|---|
| `apps/access/accounts.py` | `set_password_with_code` | User.save |
| `apps/access/management/commands/bootstrap_access.py` | `Command.handle` | RoleAssignment.create |
| `apps/access/seed.py` | `seed` | Department.create، RoleAssignment.create |
| `apps/audit/attempts.py` | `claim` | SQL مباشر |
| `apps/audit/management/commands/app_db_role.py` | `Command.handle` | SQL مباشر |
| `apps/audit/management/commands/backup_dump.py` | `Command.handle` | SQL مباشر |
| `apps/audit/manifest.py` | `_tables` | SQL مباشر |
| `apps/audit/manifest.py` | `_digest` | SQL مباشر |
| `apps/audit/manifest.py` | `build` | SQL مباشر |
| `apps/audit/numbering.py` | `next_number` | SQL مباشر |
| `apps/audit/pgtools.py` | `server_major` | SQL مباشر |
| `apps/identity/mfa.py` | `_new_recovery_codes` | RecoveryCode.bulk_create، RecoveryCode.delete |
| `apps/identity/mfa.py` | `verify` | RecoveryCode.save |
| `apps/identity/mfa.py` | `remove` | RecoveryCode.delete |
| `apps/identity/sessions.py` | `open_session` | AccountSession.create، TrustedDevice.create، TrustedDevice.save |
| `apps/identity/sessions.py` | `end` | AccountSession.save |
| `apps/identity/sessions.py` | `end_all` | AccountSession.update |
| `apps/identity/sessions.py` | `lock` | AccountSession.update |
| `apps/identity/sessions.py` | `_try_unlock` | AccountSession.save، LoginAttempt.create |
| `apps/identity/sessions.py` | `set_pin` | AccountSession.update، SecurityPin.update_or_create |
| `apps/identity/sessions.py` | `remove_pin` | SecurityPin.delete |
| `apps/identity/sessions.py` | `revoke_device` | TrustedDevice.save |
| `apps/identity/sessions.py` | `set_policy` | SessionPolicy.save |
| `apps/students/reference.py` | `ensure_certificate_types` | PriorCertificateType.get_or_create |
| `apps/treasury/reference.py` | `ensure_base_currencies` | **Currency.get_or_create** |
| `apps/treasury/reference.py` | `ensure_document_kinds` | **DocumentKind.bulk_create** |
