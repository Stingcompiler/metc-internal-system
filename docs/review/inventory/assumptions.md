# جرد الافتراضات والقرارات المفتوحة

> هذه الصفحة مولَّدة بـ`docs/review/tools/inventory.py`. لا تُعدَّل باليد، ويُعاد توليدها بعد كل إصلاح.

كل سطر في القسم 15 من [تصميم النظام](../../01-system-design.md) برقم ثابت يُشار به إليه، وحاله كما يسمّيه التصميم. نص الافتراض نفسه يُقرأ هناك. المرحلة 11 تصنّف كل رقم: يمنع التشغيل، يُحسم في التجربة، أو يحتمل الانتظار.

## الخلاصة

| الحال | العدد |
|---|---|
| مبني على افتراض | 96 |
| حسمه المطوّر | 18 |
| ينتظر قراراً | 9 |
| مبني على الخطة | 7 |
| بلا وسم | 6 |
| مفتوح، غير مبني | 3 |
| **المجموع** | **139** |

## افتراضات التصميم

| الرقم | القرار | أين يظهر في التصميم | الحال |
|---|---|---|---|
| A-001 | موقع الغرامة في ترتيب التخصيص | `payments/collect` الخطوة ١٠ | بلا وسم |
| A-002 | التقريب عند السداد بالعملة الأخرى | القسم ٥، القاعدة ٤ | مبني على افتراض |
| A-003 | عملة الباقي إذا كان الإذن بالدولار | `ReceiptChange.currency` | مبني على افتراض |
| A-004 | الدفع الجزئي لطلب صرف مصدّق | `ExpenseVoucher` | مبني على افتراض |
| A-005 | سند صرف دُفع خطأً | `ExpenseVoucher` | مفتوح، غير مبني |
| A-006 | من يصرف من الخزينة | `pay_expense_request` | مبني على افتراض |
| A-007 | متى يُسجَّل السحب من البنك | `withdraw` | مبني على افتراض |
| A-008 | ربط السحب بطلب صرف | `BankWithdrawal` | مبني على افتراض |
| A-009 | من يعتمد تعيين المديرين والحساب الأول | `RoleGrantRequest` | مبني على افتراض |
| A-010 | من يصرف ومن يحدد أنواع المصروفات | `access.policy.SPENDERS` | مبني على افتراض |
| A-011 | من يسجّل التصديق الورقي ومن يلغي طلب الصرف | `record_paper_approval`، `cancel_expense_request` | مبني على افتراض |
| A-012 | تعديل طلب مصدَّق | `change_expense_request` | مبني على افتراض |
| A-013 | الرد والرفض | `ExpenseRequest.Status`، `decide_as_dean` | حسمه المطوّر |
| A-014 | التصديق الورقي مع حساب العميد | `record_paper_approval` | حسمه المطوّر |
| A-015 | من ينوب عن العميد | `RoleAssignment` | حسمه المطوّر |
| A-016 | إعادة التصديق عند تغير سعر الصرف | `decide_as_dean` | حسمه المطوّر |
| A-017 | العميد على طلب أعدّه | `decide_as_dean` | مبني على افتراض |
| A-018 | مصدر الصرف | `ExpenseRequest.source` | مبني على افتراض |
| A-019 | من يحصّل ومن يقرأ الإيصالات | `access.policy.COLLECTORS` | مبني على افتراض |
| A-020 | تحصيل طالب موقوف أو مجمَّد | `payments.collect` | مبني على افتراض |
| A-021 | إشعار التحويل البنكي | `ReceiptPart.attachment` | مبني على افتراض |
| A-022 | تحويل واحد يسدد إذنين (لأخوين مثلاً) | `payments_transfer_taken_once` | مبني على افتراض |
| A-023 | التحصيل بعملة غير عملة الإذن | `payments.collect` | مبني على افتراض |
| A-024 | الزائد بجانب تحويل بنكي | `payments.collect` | مبني على افتراض |
| A-025 | تاريخ القيد البنكي للإيداع ومطابقته | `Transfer.bank_date` | مبني على افتراض |
| A-026 | الإيداع بعملة غير عملة الحساب | `treasury.deposit` | مبني على افتراض |
| A-027 | كشف الحساب البنكي | `treasury.bank_statement` | مبني على افتراض |
| A-028 | مطابقة الحساب بكشف البنك | `treasury.bank.reconcile` | ينتظر قراراً |
| A-029 | ما يتاح للتحويل من حساب بنكي | `treasury.transfer.between` | مبني على افتراض |
| A-030 | الحساب الموقوف في التحويل | `treasury.transfer.between` | مبني على افتراض |
| A-031 | عمولة البنك | `BankFee` | مبني على افتراض |
| A-032 | التحويل بين عملتين | `Transfer.received_amount` | مبني على افتراض |
| A-033 | ترحيل إيصال الطوارئ الورقي | `payments.post_emergency_receipt` | مبني على افتراض |
| A-034 | عهدة دفاتر الطوارئ ومطابقتها قبل الإقفال | `payments.hand_out_paper_book`، `payments.match_paper_book`، `payments.paper_books_matched` | مبني على الخطة |
| A-035 | ورقة تظهر بعد إقفال معدود | `payments.post_emergency_receipt`، `treasury.lock_count_without_papers` | بلا وسم |
| A-036 | دفتر طوارئ يُسحب قبل أن تنتهي أوراقه | `payments.void_paper` | مفتوح، غير مبني |
| A-037 | حسم الرصيد قيد المراجعة | `payments.decide_emergency_credit`، `fees.credit_held` | مبني على افتراض |
| A-038 | من يفتح الخزينة ويقفلها ومن يقرؤها | `access.policy.TREASURY_KEEPERS` | مبني على افتراض |
| A-039 | متى تُفتح الخزينة وتُقفل | `treasury.models.SESSION_HOURS` | حسمه المطوّر |
| A-040 | إيصال ورقي أُقفلت خزينته تلقائياً قبل ترحيله | `treasury.services.lock_session_on` | حسمه المطوّر |
| A-041 | أي جهاز يحفظ مسودة القبول، وكم تبقى | `src/api/drafts.ts` | مبني على افتراض |
| A-042 | ما يُسمح به قبل استكمال مستند القبول | `Enrollment.docs_status` | مبني على افتراض |
| A-043 | هل يحمل الطالب أكثر من إذن قائم | `permits_permit_one_open_per_enrollment` | مبني على افتراض |
| A-044 | إذن لفصل وعلى الطالب متبقٍّ من فصل سابق | `permits.issue_permit` | مبني على افتراض |
| A-045 | إذن فردي لفصل له مستحقات ولا قيد فيه (سداد مقدم) | `permits.issue_permit` | مبني على افتراض |
| A-046 | رصيد طالب غادر الكلية | `CreditEntry` | بلا وسم |
| A-047 | ترقيم المستندات: متصل عبر السنوات أم يبدأ كل عام | `DocumentCounter.scope` | بلا وسم |
| A-048 | إقفال الفترة المالية والتاريخ الرجعي | `MoneyMovement.business_date` | بلا وسم |
| A-049 | من يحدد تعرفة البرامج | `college.services.set_tariff` | مبني على افتراض |
| A-050 | كيف يدخل الطالب القديم بعد بدء التشغيل | `students.services.open_old_file` | حسمه المطوّر |
| A-051 | القيد من استمارة القبول | `fees.services.admit_student` | حسمه المطوّر |
| A-052 | من أين تأتي رسوم الدراسة عند القبول | `students.services.admit_student` | حسمه المطوّر |
| A-053 | من يحدد رسم الانسحاب | `college.services.set_withdrawal_fee` | مبني على افتراض |
| A-054 | من يحدد رسوم الامتحانات، وعلى أي أساس | `college.services.set_exam_fee` | مبني على افتراض |
| A-055 | أنواع الشهادات ورسومها، ومن يحددها | `college.services.add_certificate_kind` · `set_certificate_fee` | مبني على افتراض |
| A-056 | أي الشهادات تحتاج بيانات الجواز | `CertificateKind.needs_passport` | مبني على افتراض |
| A-057 | من يفتح طلب الشهادة، ولأي طالب | `certificates.services.submit_request` | مبني على افتراض |
| A-058 | إلغاء طلب الشهادة | `certificates.services.cancel_request` | مبني على افتراض |
| A-059 | مسار الطلب بين المكاتب | `certificates.models.CertificateRequest.Status` | مبني على الخطة |
| A-060 | ما يُحسب من المستحقات عند خلو الطرف | `fees.services.owed` | مبني على افتراض |
| A-061 | إذن التسوية لطلب الشهادة | `permits.issue_settlement_permit` | مبني على الخطة |
| A-062 | نتائج قرار الشؤون العلمية | `certificates.services.decide_eligibility` | مبني على افتراض |
| A-063 | ما تقرؤه الشؤون العلمية من الطلب | `certificates.services.requests_for` | مبني على الخطة |
| A-064 | الفصل الذي يُرفع عليه رسم الشهادة | `certificates.services.issue_fee_permit` | مبني على افتراض |
| A-065 | الرصيد الدائن ورسم الشهادة | `permits.issue_certificate_permit` | مبني على افتراض |
| A-066 | من يؤكد سداد رسم الشهادة | `certificates.services.confirm_fee` | مبني على الخطة |
| A-067 | إلغاء إذن رسم الشهادة | `certificates.services.issue_fee_permit` | مبني على افتراض |
| A-068 | توثيق الطباعة والتسليم | `certificates.services.record_print` و`record_delivery` | مبني على الخطة |
| A-069 | تصحيح ما وُثِّق من الطباعة والتسليم | `certificates` (الهجرتان 0002 و0008) | مبني على افتراض |
| A-070 | من يحدد بداية الفصل وحدّه الفاصل | `college.services.set_term_dates` | مبني على افتراض |
| A-071 | من يطّلع على ملفات الطلاب غير التسجيل والمالية | `access.policy.student_files_scope` | مبني على افتراض |
| A-072 | مسارات الالتحاق | `Enrollment.admission_path` | مبني على افتراض |
| A-073 | أنواع الشهادات السابقة | `PriorCertificateType` | مبني على افتراض |
| A-074 | ما يلزم من بيانات ولي الأمر | `Student.guardian_*` | مبني على افتراض |
| A-075 | من يرفع قوائم الطلاب ويرحّلها | `rosters.upload`، `rosters.post_roster` | حسمه المطوّر |
| A-076 | قيد الطالب القديم عند رفع قائمته | `students.open_listed_old_file` | حسمه المطوّر |
| A-077 | «التخصص» في قوائم الكلية | `Roster.program` | حسمه المطوّر |
| A-078 | الفصول السابقة لطالب قائمة القدامى | `students.past_terms_since` | مبني على افتراض |
| A-079 | اعتماد القائمة قبل ترحيلها | `rosters.post_roster` | مبني على افتراض |
| A-080 | رسوم طلاب القائمة ونوع شهادتهم | `Roster.tuition_annual`، `Roster.prior_certificate_type` | مبني على افتراض |
| A-081 | اسم الطالب في القائمة | `rosters.reading` | مبني على افتراض |
| A-082 | مستندات القبول لملف فُتح من قائمة | `students.open_listed_file` | مبني على افتراض |
| A-083 | ما يُمنع عن الملف الناقص | `students.refuse_incomplete` | مبني على افتراض |
| A-084 | إكمال الملف الناقص | `students.complete_file` | مبني على افتراض |
| A-085 | الفصل الدراسي وفصل العام | `students.services.open_registration` | مبني على افتراض |
| A-086 | صيغة رقم النظام | `students.services.admit_student` | مبني على افتراض |
| A-087 | أساس التخفيض وعدده | `fees.discount_tuition` | مبني على افتراض |
| A-088 | تخفيض على فصل صدر له إذن | `fees.discount_tuition` | مبني على افتراض |
| A-089 | الغرامة عند الاستبدال | `permits.replace_permit` | ينتظر قراراً |
| A-090 | إذن الفصلين بمبلغ أصغر | `permits.issue_permit` | مبني على افتراض |
| A-091 | ما يغطيه البديل | `permits.replace_permit` | مبني على افتراض |
| A-092 | تخفيض يجعل المسدَّد أكثر من المستحق | `fees.discount_tuition` | مبني على افتراض |
| A-093 | من يرى تفويضات التخفيض | `access.policy.delegations_for` | مبني على افتراض |
| A-094 | نطاق الترحيل داخل العام ومن يجريه | `fees.promote_within_year` | مبني على افتراض |
| A-095 | القرار الأكاديمي في الترحيل داخل العام | `fees.promote_within_year` | مبني على افتراض |
| A-096 | من بلغ آخر فصل في برنامجه عند الترحيل داخل العام | `fees.promote_within_year` | مبني على افتراض |
| A-097 | نطاق الترحيل بين عامين ومن يجريه | `fees.promote_between_years` | مبني على افتراض |
| A-098 | مستوى الإعادة | `fees.promote_between_years` | ينتظر قراراً |
| A-099 | التعليق الأكاديمي | `students.suspend_academically` | مبني على افتراض |
| A-100 | مراجعة من رُحِّل مباشرة | `TermRegistration.academic_decision` | مبني على افتراض |
| A-101 | توقف الدراسة في الكلية كلها | `college.record_year_not_studied` · `students.past_terms_since` · `fees._studied_year_before` | حسمه المطوّر |
| A-102 | من قُيِّد في الفصل الأول وحده | `fees.promote_between_years` | مبني على افتراض |
| A-103 | أكثر من عام مفتوح في وقت واحد | `AcademicYear.status` | بلا وسم |
| A-104 | إجراء إقفال العام | `permits.close_year` | ينتظر قراراً |
| A-105 | ما يعنيه الممتحن من الخارج في عامه | `students.mark_external_examinee` · `open_registration` · `fees._arrivals` | مبني على افتراض |
| A-106 | الإيقاف المالي عند الإقفال | `permits.close_year` · `students.suspend_for_nonpayment` · `students.unsuspend` | ينتظر قراراً |
| A-107 | مصير الأذونات الصادرة قبل الإقفال | `permits.close_year` | ينتظر قراراً |
| A-108 | إعادة فتح العام | `college_closed_year_is_fixed` | ينتظر قراراً |
| A-109 | الانضمام بعد الإصدار الجماعي | `permits.run_batch` · `permits.issue_permit` | ينتظر قراراً |
| A-110 | وحدة الإصدار الجماعي | `PermitBatch` | مبني على افتراض |
| A-111 | من له إذن قائم عند الإصدار الجماعي | `permits.run_batch` | مبني على افتراض |
| A-112 | تخفيض الدخول في التحويل الداخلي | `students.open_transfer` | مبني على افتراض |
| A-113 | حالة سداد الفصل في الالتحاق المحوَّل منه | `payments.transfer_program` | مبني على افتراض |
| A-114 | رصيد يغطي متبقي الفصل كله عند الإصدار | `permits.issue_permit` · `permits.spend_credit` | مبني على الخطة |
| A-115 | خصم رصيد الطالب من رسم الانسحاب | `permits.request_withdrawal` | حسمه المطوّر |
| A-116 | من ينتظر المراجعة الأكاديمية عند الإصدار الجماعي | `permits.run_batch` | مبني على افتراض |
| A-117 | تشغيل الإصدار الجماعي | `permits.run_batch` | مبني على افتراض |
| A-118 | يوم الحد الفاصل نفسه في رسم الانسحاب | `permits.timing_on` | مبني على افتراض |
| A-119 | من يطلب الانسحاب الاختياري | `permits.request_withdrawal` | مبني على افتراض |
| A-120 | الوفاة والانقطاع لطالب مجمَّد أو له إذن قائم | `permits.request_withdrawal` | مبني على افتراض |
| A-121 | مديونية المنسحب | `permits.request_withdrawal` | مبني على افتراض |
| A-122 | إلغاء طلب لم يُسدَّد | `permits.cancel_request` | مبني على افتراض |
| A-123 | الدراسة التي لا يطالب بها التجميد | `fees.freeze_split` · `ChargeRelief` | حسمه المطوّر |
| A-124 | ديون الأعوام السابقة ودراسة فصل سابق عند التجميد | `fees.freeze_split` | مبني على افتراض |
| A-125 | حالة سداد الفصل المجمَّد | `TermRegistration.payment_status` | مبني على افتراض |
| A-126 | أين يعود المجمَّد بعد الفك | `students.open_registration` · `fees.promote_within_year` · `fees.promote_between_years` | حسمه المطوّر |
| A-127 | العائد من الانسحاب | `students.open_registration` | مبني على افتراض |
| A-128 | من يُوثَّق تخرجه | `students.graduate` | مبني على افتراض |
| A-129 | التخرج من الفصل الأول | `students.graduate` | ينتظر قراراً |
| A-130 | ديون الخريج | `students.graduate` · `permits.issue_permit` · `permits.replace_permit` | مبني على افتراض |
| A-131 | حالة الطالب المستورَد غير النشط | `students.open_imported_file` | مبني على افتراض |
| A-132 | ما يدخل رصيداً افتتاحياً | `fees.open_balance` | مبني على افتراض |
| A-133 | من يعتمد الاستيراد ويرحّله (الخطة §١٤: «اعتماد المسجل والمالية») | `imports.approve` · `imports.post_batch` | مبني على افتراض |
| A-134 | أرصدة البنوك والخزينة في القالب | `imports.differences` | مبني على افتراض |
| A-135 | ما يُقرأ دون اتصال (الخطة §١١: «نسخة محدودة جداً مما سُمح به») | `src/api/kept.ts`، `ConnectionNotice` | حسمه المطوّر |
| A-136 | أي قراءات تُحفظ على الجهاز، وكم تبقى، وعلى أي جهاز | `src/api/kept.ts` (`KEPT`، `KEPT_HOURS`) | مبني على افتراض |
| A-137 | قفل الشاشة والخادم خارج المتناول | `session/device.ts` (`lockOwed`)، `SessionProvider` | حسمه المطوّر |
| A-138 | فتح التطبيق دون اتصال بعد مضي دقائق الخمول والتطبيق مغلق | `SessionProvider.resume` | مبني على افتراض |
| A-139 | الخروج التلقائي بعد الخمول على الهاتف المشترك | القسم ٩، `logout`، مسودة القبول ومحاولة التحصيل المحفوظتان على الجهاز | مفتوح، غير مبني |

## القرارات التي تسبق الاعتماد في خطة البناء

القسم 15 من [خطة البناء](../../../METC-Build-Plan.md). كل قرار هنا تتفرع عنه افتراضات أعلاه.

| الرقم | القرار | من يحسمه |
|---|---|---|
| P-01 | متأخرات سنة مغلقة وأذوناتها السابقة | التسجيل والمالية |
| P-02 | الانضمام بعد الإصدار الجماعي | كبير المسجلين |
| P-03 | سياسة نهاية العام ومدة البرامج | التسجيل والشؤون العلمية |
| P-04 | مصدر دفع المصروف والتسويات | المدير المالي والعميد |
| P-05 | العملة والتصديق | المدير المالي والعميد |
| P-06 | الموازنة | إدارة الكلية |
| P-07 | الانقطاع والتشغيل | مسؤولو المكاتب والمطور |
| P-08 | النطاق والسعر | إدارة الكلية والمطور |
| P-09 | دليل الرسوم والغرامة | كبير المسجلين والمدير المالي |
| P-10 | مستندات القبول | كبير المسجلين |
| P-11 | رصيد طالب غادر الكلية | المدير المالي |
| P-12 | منح الأدوار والمراجعة | إدارة الكلية |
| P-13 | الإقفال والمطابقة | كبير المسجلين والمدير المالي |
| P-14 | وثيقة سياسة التسجيل | المطور والمسجل |
