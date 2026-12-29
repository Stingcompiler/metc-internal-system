# جرد عمليات الواجهة البرمجية

> هذه الصفحة مولَّدة بـ`docs/review/tools/inventory.py`. لا تُعدَّل باليد، ويُعاد توليدها بعد كل إصلاح.

كل عملية في `docs/openapi.yaml` وأمامها سطرها في `backend/apps/access/matrix.py`. «معرّف» تعني أن المسار يحمل رقم سجل، فهو هدف لمسح الوصول إلى سجل من قسم آخر في المرحلة 4. «نطاق قسم» تعني أن من يستدعيها دور يعمل داخل أقسامه (`registrar` أو `accountant`).

## الخلاصة

| | العدد |
|---|---|
| العمليات | 228 |
| المسارات | 194 |
| عمليات تكتب (غير `GET`) | 116 |
| عمليات تحمل معرّفاً في المسار | 96 |
| منها يستدعيها دور بنطاق قسم | 46 |
| عمليات بلا سطر في المصفوفة | 1 |
| أسطر في المصفوفة بلا عملية في العقد | 1 |

**بلا سطر في المصفوفة:** `POST /api/v1/auth/devices/{id}/revoke/`

**أسطر بلا عملية في العقد:** `auth-device-revoke` POST

| الوحدة | العمليات |
|---|---|
| `access` | 13 |
| `audit` | 3 |
| `auth` | 16 |
| `certificates` | 13 |
| `college` | 27 |
| `expenses` | 13 |
| `fees` | 7 |
| `health` | 1 |
| `identity` | 9 |
| `imports` | 8 |
| `payments` | 19 |
| `permits` | 13 |
| `reports` | 37 |
| `rosters` | 6 |
| `students` | 23 |
| `treasury` | 20 |


## `access`

| الفعل | العملية | اسم المسار | من يستدعيه | معرّف | يكتب | نطاق قسم |
|---|---|---|---|---|---|---|
| قائمة التكليفات | `GET /api/v1/access/assignments/` | `assignments` | كل من دخل |  |  |  |
| إنهاء تكليف | `POST /api/v1/access/assignments/{id}/revoke/` | `assignment-revoke` | `chief_registrar`، `finance_manager`، `role_approver`، `system_admin` | ✓ | ✓ |  |
| منح دور مباشرة دون اعتماد | `POST /api/v1/access/direct-grants/` | `direct-grants` | — |  | ✓ |  |
| قائمة تفويضات التخفيض | `GET /api/v1/access/discount-delegations/` | `discount-delegations` | كل من دخل |  |  |  |
| تفويض مسجل بالتخفيض بسقف ومدة ومرجع قرار | `POST /api/v1/access/discount-delegations/` | `discount-delegations` | `academic_affairs` |  | ✓ |  |
| من يُفوَّض بالتخفيض: كل من يكتب ملفات الطلاب، مع أقسامه | `GET /api/v1/access/discount-delegations/registrars/` | `discount-delegation-registrars` | `academic_affairs` |  |  |  |
| سحب تفويض التخفيض، بسبب مكتوب | `POST /api/v1/access/discount-delegations/{id}/revoke/` | `discount-delegation-revoke` | `academic_affairs` | ✓ | ✓ |  |
| قائمة طلبات المنح | `GET /api/v1/access/grant-requests/` | `grant-requests` | كل من دخل |  |  |  |
| طلب منح دور | `POST /api/v1/access/grant-requests/` | `grant-requests` | `chief_registrar`، `finance_manager`، `system_admin` |  | ✓ |  |
| اعتماد طلب منح | `POST /api/v1/access/grant-requests/{id}/approve/` | `grant-request-approve` | `chief_registrar`، `finance_manager`، `role_approver` | ✓ | ✓ |  |
| إلغاء طلب منح | `POST /api/v1/access/grant-requests/{id}/cancel/` | `grant-request-cancel` | `system_admin` | ✓ | ✓ |  |
| رفض طلب منح | `POST /api/v1/access/grant-requests/{id}/reject/` | `grant-request-reject` | `chief_registrar`، `finance_manager`، `role_approver` | ✓ | ✓ |  |
| دليل الأدوار | `GET /api/v1/access/roles/` | `roles` | كل من دخل |  |  |  |

## `audit`

| الفعل | العملية | اسم المسار | من يستدعيه | معرّف | يكتب | نطاق قسم |
|---|---|---|---|---|---|---|
| سجل تدقيق الحسابات والصلاحيات | `GET /api/v1/audit/access/` | `audit-access` | `system_admin` |  |  |  |
| سجل تدقيق المالية | `GET /api/v1/audit/finance/` | `audit-finance` | `finance_manager` |  |  |  |
| سجل تدقيق مكتب التسجيل | `GET /api/v1/audit/registry/` | `audit-registry` | `chief_registrar` |  |  |  |

## `auth`

| الفعل | العملية | اسم المسار | من يستدعيه | معرّف | يكتب | نطاق قسم |
|---|---|---|---|---|---|---|
| تغيير كلمة مروري | `POST /api/v1/auth/change-password/` | `auth-change-password` | كل من دخل |  | ✓ |  |
| الأجهزة الموثوقة | `GET /api/v1/auth/devices/` | `auth-devices` | كل من دخل |  |  |  |
| — | `POST /api/v1/auth/devices/{id}/revoke/` | — | — | ✓ | ✓ |  |
| قفل الشاشة في كل التبويبات | `POST /api/v1/auth/lock/` | `auth-lock` | بلا دخول |  | ✓ |  |
| تسجيل الدخول | `POST /api/v1/auth/login/` | `auth-login` | بلا دخول |  | ✓ |  |
| تسجيل الخروج | `POST /api/v1/auth/logout/` | `auth-logout` | بلا دخول |  | ✓ |  |
| قراءة حسابي وأدواري | `GET /api/v1/auth/me/` | `auth-me` | كل من دخل |  |  |  |
| اختيار وضع العرض | `PUT /api/v1/auth/me/theme/` | `auth-theme` | كل من دخل |  | ✓ |  |
| تأكيد تفعيل المصادقة الثنائية | `POST /api/v1/auth/mfa/confirm/` | `auth-mfa-confirm` | كل من دخل |  | ✓ |  |
| بدء تفعيل المصادقة الثنائية | `POST /api/v1/auth/mfa/setup/` | `auth-mfa-setup` | كل من دخل |  | ✓ |  |
| حالة رمز الأمان | `GET /api/v1/auth/pin/` | `auth-pin` | كل من دخل |  |  |  |
| اختيار رمز الأمان أو تغييره | `PUT /api/v1/auth/pin/` | `auth-pin` | كل من دخل |  | ✓ |  |
| إلغاء رمز الأمان | `POST /api/v1/auth/pin/remove/` | `auth-pin-remove` | كل من دخل |  | ✓ |  |
| تجديد الجلسة | `POST /api/v1/auth/refresh/` | `auth-refresh` | بلا دخول |  | ✓ |  |
| اختيار كلمة المرور برمز الإعداد | `POST /api/v1/auth/set-password/` | `auth-set-password` | بلا دخول |  | ✓ |  |
| فتح الشاشة المقفلة | `POST /api/v1/auth/unlock/` | `auth-unlock` | بلا دخول |  | ✓ |  |

## `certificates`

| الفعل | العملية | اسم المسار | من يستدعيه | معرّف | يكتب | نطاق قسم |
|---|---|---|---|---|---|---|
| طلبات الشهادات، الأحدث أولاً أو الأطول انتظاراً، بتصفية الحالة والالتحاق والنوع والقسم وقرار الشؤون العلمية | `GET /api/v1/certificates/requests/` | `certificate-requests` | `academic_affairs`، `accountant`، `chief_registrar`، `finance_manager`، `registrar` |  |  | ✓ |
| فتح طلب شهادة بما سيُطبع فيها | `POST /api/v1/certificates/requests/` | `certificate-requests` | `chief_registrar`، `registrar` |  | ✓ | ✓ |
| قراءة طلب شهادة وسجل تتبعه وفصول الطالب | `GET /api/v1/certificates/requests/{id}/` | `certificate-request` | `academic_affairs`، `accountant`، `chief_registrar`، `finance_manager`، `registrar` | ✓ |  | ✓ |
| تصحيح ما سيُطبع في الشهادة ما دام الطلب عند المسجل | `PATCH /api/v1/certificates/requests/{id}/` | `certificate-request` | `chief_registrar`، `registrar` | ✓ | ✓ | ✓ |
| إلغاء طلب شهادة بسبب، قبل صدور إذن رسمها | `POST /api/v1/certificates/requests/{id}/cancel/` | `certificate-request-cancel` | `chief_registrar`، `registrar` | ✓ | ✓ | ✓ |
| تأكيد سداد رسم الشهادة كاملاً، فيصير الطلب جاهزاً للطباعة | `POST /api/v1/certificates/requests/{id}/confirm-fee/` | `certificate-request-confirm-fee` | `accountant`، `finance_manager` | ✓ | ✓ | ✓ |
| قرار الأهلية لطلب الشهادة: مؤهل، أو يحتاج استكمالاً، أو غير مؤهل | `POST /api/v1/certificates/requests/{id}/decide/` | `certificate-request-decide` | `academic_affairs` | ✓ | ✓ |  |
| توثيق تسليم الشهادة المطبوعة: اسم المستلم ويوم التسليم | `POST /api/v1/certificates/requests/{id}/deliver/` | `certificate-request-deliver` | `chief_registrar`، `registrar` | ✓ | ✓ | ✓ |
| إذن رسم الشهادة للطلب المؤهل، أو سداده من رصيد يغطيه كله، أو إعادة إصدار إذن أُلغي | `POST /api/v1/certificates/requests/{id}/fee-permit/` | `certificate-request-fee-permit` | `chief_registrar`، `registrar` | ✓ | ✓ | ✓ |
| توثيق طباعة الشهادة خارجياً ويومها، بعد تأكيد سداد رسمها | `POST /api/v1/certificates/requests/{id}/record-print/` | `certificate-request-record-print` | `chief_registrar`، `registrar` | ✓ | ✓ | ✓ |
| إحالة طلب الشهادة الخالي الطرف إلى الشؤون العلمية، أو إعادته إليها بعد الاستكمال | `POST /api/v1/certificates/requests/{id}/refer-to-academic/` | `certificate-request-refer-to-academic` | `chief_registrar`، `registrar` | ✓ | ✓ | ✓ |
| إحالة طلب الشهادة إلى المالية لخلو الطرف | `POST /api/v1/certificates/requests/{id}/refer-to-finance/` | `certificate-request-refer-to-finance` | `chief_registrar`، `registrar` | ✓ | ✓ | ✓ |
| مراجعة مستحقات صاحب طلب الشهادة: خلو طرف، أو إعادته للتسوية بكامل ما عليه | `POST /api/v1/certificates/requests/{id}/review-dues/` | `certificate-request-review-dues` | `accountant`، `finance_manager` | ✓ | ✓ | ✓ |

## `college`

| الفعل | العملية | اسم المسار | من يستدعيه | معرّف | يكتب | نطاق قسم |
|---|---|---|---|---|---|---|
| أنواع الشهادات التي تصدرها الكلية، ما يُستعمل منها أولاً | `GET /api/v1/college/certificate-kinds/` | `certificate-kinds` | كل من دخل |  |  |  |
| إضافة نوع من الشهادات التي تصدرها الكلية | `POST /api/v1/college/certificate-kinds/` | `certificate-kinds` | `chief_registrar` |  | ✓ |  |
| تسمية نوع شهادة من جديد، أو تغيير حاجته إلى بيانات الجواز، أو إيقاف استعماله أو إعادته | `PATCH /api/v1/college/certificate-kinds/{id}/` | `certificate-kind` | `chief_registrar` | ✓ | ✓ |  |
| قائمة الأقسام | `GET /api/v1/college/departments/` | `departments` | كل من دخل |  |  |  |
| إضافة قسم | `POST /api/v1/college/departments/` | `departments` | `chief_registrar` |  | ✓ |  |
| دليل الأقسام كلها مع الموقوفة وعدد برامج كل قسم | `GET /api/v1/college/departments/directory/` | `department-directory` | `chief_registrar` |  |  |  |
| قراءة قسم | `GET /api/v1/college/departments/{id}/` | `department` | كل من دخل | ✓ |  |  |
| تعديل قسم أو تصحيح رمزه أو إيقافه | `PATCH /api/v1/college/departments/{id}/` | `department` | `chief_registrar` | ✓ | ✓ |  |
| قائمة البرامج | `GET /api/v1/college/programs/` | `programs` | كل من دخل |  |  |  |
| إضافة برنامج | `POST /api/v1/college/programs/` | `programs` | `chief_registrar` |  | ✓ |  |
| قراءة برنامج | `GET /api/v1/college/programs/{id}/` | `program` | كل من دخل | ✓ |  |  |
| تعرفة برنامج | `GET /api/v1/college/programs/{id}/tariffs/` | `program-tariffs` | كل من دخل | ✓ |  |  |
| تحديد تعرفة برنامج لدفعة | `POST /api/v1/college/programs/{id}/tariffs/` | `program-tariffs` | `chief_registrar` | ✓ | ✓ |  |
| تحديد بداية الفصل وحدّه الفاصل | `POST /api/v1/college/terms/{id}/dates/` | `term-dates` | `chief_registrar` | ✓ | ✓ |  |
| قائمة الأعوام وفصولها ورسم تسجيلها | `GET /api/v1/college/years/` | `years` | كل من دخل |  |  |  |
| فتح عام دراسي | `POST /api/v1/college/years/` | `years` | `chief_registrar` |  | ✓ |  |
| تسجيل عام توقفت فيه الدراسة في الكلية كلها، مغلقاً من أوله | `POST /api/v1/college/years/not-studied/` | `years-not-studied` | `chief_registrar` |  | ✓ |  |
| تحديد رسم نوع شهادة لعام مفتوح | `POST /api/v1/college/years/{id}/certificate-fee/` | `year-certificate-fee` | `chief_registrar` | ✓ | ✓ |  |
| معاينة إقفال العام: الأذونات المفتوحة ومن ينتظر المراجعة والدفعات المقدمة | `GET /api/v1/college/years/{id}/close/` | `year-close` | `chief_registrar` | ✓ |  |  |
| إقفال العام بمرجع بعد تحصيل أذوناته أو إلغائها | `POST /api/v1/college/years/{id}/close/` | `year-close` | `chief_registrar` | ✓ | ✓ |  |
| تحديد رسم الامتحانات لعام مفتوح | `POST /api/v1/college/years/{id}/exam-fee/` | `year-exam-fee` | `chief_registrar` | ✓ | ✓ |  |
| معاينة ترحيل طلاب العام السابق إلى العام: الوجهتان وأسباب الاستبعاد | `GET /api/v1/college/years/{id}/promotion-between/` | `year-promotion-between` | `chief_registrar` | ✓ |  |  |
| ترحيل طلاب العام السابق مباشرة أو بعد المراجعة، مع المعيدين والمعلّقين | `POST /api/v1/college/years/{id}/promotion-between/` | `year-promotion-between` | `chief_registrar` | ✓ | ✓ |  |
| معاينة ترحيل الطلاب من الفصل الأول إلى الثاني | `GET /api/v1/college/years/{id}/promotion/` | `year-promotion` | `chief_registrar` | ✓ |  |  |
| ترحيل الطلاب النشطين من الفصل الأول إلى الثاني | `POST /api/v1/college/years/{id}/promotion/` | `year-promotion` | `chief_registrar` | ✓ | ✓ |  |
| تعديل رسم التسجيل لعام مفتوح | `POST /api/v1/college/years/{id}/registration-fee/` | `year-registration-fee` | `chief_registrar` | ✓ | ✓ |  |
| تحديد رسم الانسحاب المقطوع لعام مفتوح، قبل الحد الفاصل وبعده | `POST /api/v1/college/years/{id}/withdrawal-fee/` | `year-withdrawal-fee` | `chief_registrar` | ✓ | ✓ |  |

## `expenses`

| الفعل | العملية | اسم المسار | من يستدعيه | معرّف | يكتب | نطاق قسم |
|---|---|---|---|---|---|---|
| طلبات الصرف، الأحدث أولاً، بقرارات العميد عليها | `GET /api/v1/expenses/requests/` | `expense-requests` | `finance_manager`، `treasury_operator` |  |  |  |
| إعداد طلب صرف بانتظار التصديق الورقي | `POST /api/v1/expenses/requests/` | `expense-requests` | `finance_manager`، `treasury_operator` |  | ✓ |  |
| قراءة طلب صرف بقرارات العميد عليه | `GET /api/v1/expenses/requests/{id}/` | `expense-request` | `finance_manager`، `treasury_operator` | ✓ |  |  |
| تعديل طلب صرف لم يُدفع، بنسخة جديدة يبطل بها تصديقه | `PATCH /api/v1/expenses/requests/{id}/` | `expense-request` | `finance_manager`، `treasury_operator` | ✓ | ✓ |  |
| تسجيل التصديق الورقي بمرجعه وتاريخه لنسخة الطلب | `POST /api/v1/expenses/requests/{id}/approval/` | `expense-request-approval` | `finance_manager` | ✓ | ✓ |  |
| إلغاء طلب صرف لم يُدفع، بسببه | `POST /api/v1/expenses/requests/{id}/cancel/` | `expense-request-cancel` | `finance_manager` | ✓ | ✓ |  |
| قرار العميد على نسخة الطلب: تصديق أو إعادة للتعديل أو رفض | `POST /api/v1/expenses/requests/{id}/decision/` | `expense-request-decision` | — | ✓ | ✓ |  |
| صرف طلب مصدَّق نقداً من خزينة اليوم بسند صرف | `POST /api/v1/expenses/requests/{id}/pay/` | `expense-request-pay` | `finance_manager`، `treasury_operator` | ✓ | ✓ |  |
| أنواع المصروفات، ما يُستعمل منها أولاً | `GET /api/v1/expenses/types/` | `expense-types` | `finance_manager`، `treasury_operator` |  |  |  |
| إضافة نوع مصروف | `POST /api/v1/expenses/types/` | `expense-types` | `finance_manager` |  | ✓ |  |
| تسمية نوع مصروف من جديد، أو إيقاف استعماله أو إعادته | `PATCH /api/v1/expenses/types/{id}/` | `expense-type` | `finance_manager` | ✓ | ✓ |  |
| سندات الصرف، الأحدث أولاً | `GET /api/v1/expenses/vouchers/` | `expense-vouchers` | `finance_manager`، `treasury_operator` |  |  |  |
| سند صرف واحد كما صُرف | `GET /api/v1/expenses/vouchers/{id}/` | `expense-voucher` | `finance_manager`، `treasury_operator` | ✓ |  |  |

## `fees`

| الفعل | العملية | اسم المسار | من يستدعيه | معرّف | يكتب | نطاق قسم |
|---|---|---|---|---|---|---|
| تخفيض دراسة فصل بنسبة منها، مع السبب | `POST /api/v1/fees/charges/{id}/discount/` | `charge-discount` | `chief_registrar`، `registrar` | ✓ | ✓ | ✓ |
| كشف مستحقات الالتحاق وما سُدِّد منها | `GET /api/v1/fees/enrollments/{id}/statement/` | `enrollment-statement` | `accountant`، `chief_registrar`، `finance_manager`، `registrar` | ✓ |  | ✓ |
| المتبقي على عدة التحاقات دفعة واحدة | `GET /api/v1/fees/owed/` | `enrollments-owed` | `accountant`، `chief_registrar`، `finance_manager`، `registrar` |  |  | ✓ |
| قائمة الطلاب مضيَّقة بالمتبقي أو مرتبة به | `GET /api/v1/fees/students/` | `students-by-owed` | `accountant`، `chief_registrar`، `finance_manager`، `registrar` |  |  | ✓ |
| قائمة الطلاب كلها بفلاترها ملف Excel، ويُسجَّل التصدير | `GET /api/v1/fees/students/export/` | `students-export` | `accountant`، `chief_registrar`، `finance_manager`، `registrar` |  |  | ✓ |
| مجموع المتبقي على قائمة الطلاب كلها، بكل عملة | `GET /api/v1/fees/students/owed-total/` | `students-owed-total` | `accountant`، `chief_registrar`، `finance_manager`، `registrar` |  |  | ✓ |
| قائمة الطلاب كلها بفلاترها للطباعة أو الحفظ PDF، ويُسجَّل الطلب | `GET /api/v1/fees/students/print/` | `students-print` | `accountant`، `chief_registrar`، `finance_manager`، `registrar` |  |  | ✓ |

## `health`

| الفعل | العملية | اسم المسار | من يستدعيه | معرّف | يكتب | نطاق قسم |
|---|---|---|---|---|---|---|
| فحص صحة الخادم | `GET /api/v1/health/` | `health` | بلا دخول |  |  |  |

## `identity`

| الفعل | العملية | اسم المسار | من يستدعيه | معرّف | يكتب | نطاق قسم |
|---|---|---|---|---|---|---|
| قراءة مدة قفل الشاشة والجلسة | `GET /api/v1/identity/session-policy/` | `session-policy` | `system_admin` |  |  |  |
| ضبط مدة قفل الشاشة والجلسة | `PUT /api/v1/identity/session-policy/` | `session-policy` | `system_admin` |  | ✓ |  |
| قائمة الحسابات | `GET /api/v1/identity/users/` | `accounts` | `chief_registrar`، `finance_manager`، `reviewer`، `role_approver`، `system_admin` |  |  |  |
| إنشاء حساب | `POST /api/v1/identity/users/` | `accounts` | `system_admin` |  | ✓ |  |
| قراءة حساب | `GET /api/v1/identity/users/{id}/` | `account` | `chief_registrar`، `finance_manager`، `reviewer`، `role_approver`، `system_admin` | ✓ |  |  |
| تفعيل حساب | `POST /api/v1/identity/users/{id}/activate/` | `account-activate` | `system_admin` | ✓ | ✓ |  |
| تعطيل حساب | `POST /api/v1/identity/users/{id}/deactivate/` | `account-deactivate` | `system_admin` | ✓ | ✓ |  |
| إصدار رمز إعداد كلمة المرور | `POST /api/v1/identity/users/{id}/password-setup/` | `account-password-setup` | `system_admin` | ✓ | ✓ |  |
| إعادة ضبط المصادقة الثنائية لحساب | `POST /api/v1/identity/users/{id}/reset-second-factor/` | `account-reset-second-factor` | `system_admin` | ✓ | ✓ |  |

## `imports`

| الفعل | العملية | اسم المسار | من يستدعيه | معرّف | يكتب | نطاق قسم |
|---|---|---|---|---|---|---|
| دفعات الاستيراد المرفوعة، الأحدث أولاً | `GET /api/v1/imports/` | `import-batches` | `chief_registrar`، `finance_manager` |  |  |  |
| رفع قالب بيانات بدء التشغيل وفحصه، دون كتابة في ملف طالب | `POST /api/v1/imports/` | `import-batches` | `chief_registrar` |  | ✓ |  |
| تنزيل قالب بيانات بدء التشغيل | `GET /api/v1/imports/template/` | `import-template` | `chief_registrar`، `finance_manager` |  |  |  |
| قراءة دفعة استيراد: أعداد أوراقها وطلابها لكل قسم، وأسطرها التي فيها خطأ أو تنبيه | `GET /api/v1/imports/{id}/` | `import-batch` | `chief_registrar`، `finance_manager` | ✓ |  |  |
| اعتماد دفعة جُرِّبت: الأعداد لكبير المسجلين والأرصدة للمدير المالي، وهما شخصان | `POST /api/v1/imports/{id}/approve/` | `import-batch-approve` | `chief_registrar`، `finance_manager` | ✓ | ✓ |  |
| تقرير الفروق: الملف بجانب ما كتبته التجربة أو الترحيل، والبنوك والخزينة بجانب أرصدتها | `GET /api/v1/imports/{id}/differences/` | `import-batch-differences` | `chief_registrar`، `finance_manager` | ✓ |  |  |
| ترحيل دفعة معتمدة: ملف كل طالب ورصيده الافتتاحي، ومفتاح كل طالب مرة واحدة | `POST /api/v1/imports/{id}/post/` | `import-batch-post` | `chief_registrar` | ✓ | ✓ |  |
| تجربة دفعة جاهزة: كل طالب يُكتب بأوامر القبول والمالية ويُقاس ثم يُتراجع عنه | `POST /api/v1/imports/{id}/try/` | `import-batch-try` | `chief_registrar` | ✓ | ✓ |  |

## `payments`

| الفعل | العملية | اسم المسار | من يستدعيه | معرّف | يكتب | نطاق قسم |
|---|---|---|---|---|---|---|
| قائمة الإيصالات الورقية المرحَّلة، وما لم يُخصَّص منها لإذنه | `GET /api/v1/payments/emergency-receipts/` | `emergency-receipts` | `accountant`، `finance_manager` |  |  | ✓ |
| ترحيل إيصال ورقي: نقده في خزينة يومه مرة واحدة، ثم يُحصِّل إذنه أو يصير رصيداً أو يُحتجز | `POST /api/v1/payments/emergency-receipts/` | `emergency-receipts` | `accountant`، `finance_manager` |  | ✓ | ✓ |
| قراءة إيصال ورقي مرحَّل وما انتهى إليه | `GET /api/v1/payments/emergency-receipts/{id}/` | `emergency-receipt` | `accountant`، `finance_manager` | ✓ |  | ✓ |
| حسم رصيد قيد المراجعة أدخله إيصال ورقي: إجازته ليُخصم، أو رفضه فيبقى محتجزاً | `POST /api/v1/payments/emergency-receipts/{id}/decision/` | `emergency-receipt-decision` | `finance_manager` | ✓ | ✓ |  |
| دفاتر إيصالات الطوارئ وحال أوراق كل دفتر | `GET /api/v1/payments/paper-books/` | `paper-books` | `accountant`، `finance_manager`، `treasury_operator` |  |  | ✓ |
| تسليم دفتر إيصالات طوارئ مرقّم لمحصّل | `POST /api/v1/payments/paper-books/` | `paper-books` | `finance_manager` |  | ✓ |  |
| من يجوز أن يُسلَّم دفتر طوارئ: من يحصّل الآن | `GET /api/v1/payments/paper-books/holders/` | `paper-book-holders` | `finance_manager` |  |  |  |
| تسجيل ورقة ملغاة من دفتر طوارئ، بسببها | `POST /api/v1/payments/paper-books/voids/` | `paper-book-voids` | `accountant`، `finance_manager` |  | ✓ | ✓ |
| مطابقة دفتر طوارئ للخزينة المفتوحة قبل إقفالها | `POST /api/v1/payments/paper-books/{id}/match/` | `paper-book-match` | `accountant`، `finance_manager` | ✓ | ✓ | ✓ |
| ما يساويه الإذن بعملة أخرى بالسعر المعتمد النافذ، قبل القبض بها | `GET /api/v1/payments/permits/{id}/quote/` | `permit-quote` | `accountant`، `finance_manager` | ✓ |  | ✓ |
| قائمة ما سُجِّل من سداد قبل النظام وحالته | `GET /api/v1/payments/prior-payments/` | `prior-payments` | `accountant`، `chief_registrar`، `finance_manager`، `registrar` |  |  | ✓ |
| تسجيل ما سدده الطالب قبل النظام بمرجعه، بانتظار اعتماد المدير المالي | `POST /api/v1/payments/prior-payments/` | `prior-payments` | `chief_registrar`، `registrar` |  | ✓ | ✓ |
| اعتماد سداد قبل النظام: يُسدَّد به المستحق بلا قبض في خزينة ولا إيراد | `POST /api/v1/payments/prior-payments/{id}/approval/` | `prior-payment-approval` | `finance_manager` | ✓ | ✓ |  |
| رفض سداد قبل النظام بسبب | `POST /api/v1/payments/prior-payments/{id}/rejection/` | `prior-payment-rejection` | `finance_manager` | ✓ | ✓ |  |
| قائمة الإيصالات والبحث فيها | `GET /api/v1/payments/receipts/` | `receipts` | `accountant`، `finance_manager` |  |  | ✓ |
| تحصيل إذن كاملاً نقداً أو بتحويل، بعملته أو بالأخرى بسعرها، وترحيل إيصاله | `POST /api/v1/payments/receipts/` | `receipts` | `accountant`، `finance_manager` |  | ✓ | ✓ |
| قراءة إيصال، مع ما بقي على الطالب | `GET /api/v1/payments/receipts/{id}/` | `receipt` | `accountant`، `finance_manager` | ✓ |  | ✓ |
| إلغاء قيد فتحه الترحيل بين عامين بالتعليق الأكاديمي، ونقل مدفوع العام رصيداً للطالب | `POST /api/v1/payments/registrations/{id}/suspend/` | `registration-suspend` | `chief_registrar`، `registrar` | ✓ | ✓ | ✓ |
| تحويل طالب إلى برنامج آخر من فصل يدرسه، ونقل مدفوعه رصيداً للالتحاق الجديد | `POST /api/v1/payments/transfers/` | `transfers` | `chief_registrar`، `registrar` |  | ✓ | ✓ |

## `permits`

| الفعل | العملية | اسم المسار | من يستدعيه | معرّف | يكتب | نطاق قسم |
|---|---|---|---|---|---|---|
| قائمة أذونات التوريد والبحث فيها | `GET /api/v1/permits/` | `permits` | `accountant`، `chief_registrar`، `finance_manager`، `registrar` |  |  | ✓ |
| إصدار إذن توريد فردي لفصل مقيَّد فيه الطالب، أو لفصلي العام مقدماً | `POST /api/v1/permits/` | `permits` | `chief_registrar`، `registrar` |  | ✓ | ✓ |
| قائمة الإصدارات الجماعية وأعدادها | `GET /api/v1/permits/batches/` | `permit-batches` | `chief_registrar` |  |  |  |
| إصدار أذونات فصل دراسي من عام مرة واحدة، مع تقرير من صدر له ومن استُبعد ولماذا | `POST /api/v1/permits/batches/` | `permit-batches` | `chief_registrar` |  | ✓ |  |
| معاينة الإصدار الجماعي: من يصدر له إذن ومن يُستبعد ولماذا | `GET /api/v1/permits/batches/preview/` | `permit-batch-preview` | `chief_registrar` |  |  |  |
| تقرير تنفيذ إصدار جماعي | `GET /api/v1/permits/batches/{id}/` | `permit-batch` | `chief_registrar` | ✓ |  |  |
| استئناف إصدار جماعي انقطع، دون تكرار ما صدر | `POST /api/v1/permits/batches/{id}/resume/` | `permit-batch-resume` | `chief_registrar` | ✓ | ✓ |  |
| تسديد متبقي فصل من رصيد الطالب بلا إذن، حين يغطيه الرصيد كله | `POST /api/v1/permits/credit/` | `permit-credit` | `chief_registrar`، `registrar` |  | ✓ | ✓ |
| إصدار إذن الامتحانات لممتحن من الخارج عن فصل من عامه | `POST /api/v1/permits/exam/` | `permit-exam` | `chief_registrar`، `registrar` |  | ✓ | ✓ |
| إصدار إذن التسوية بكامل ما على الطالب في الأعوام المفتوحة، أياً كانت حالته | `POST /api/v1/permits/settlement/` | `permit-settlement` | `chief_registrar`، `registrar` |  | ✓ | ✓ |
| قراءة إذن توريد | `GET /api/v1/permits/{id}/` | `permit` | `accountant`، `chief_registrar`، `finance_manager`، `registrar` | ✓ |  | ✓ |
| إلغاء إذن لم يُحصَّل، بسبب مكتوب | `POST /api/v1/permits/{id}/cancel/` | `permit-cancel` | `chief_registrar`، `registrar` | ✓ | ✓ | ✓ |
| استبدال إذن لم يُحصَّل ببديل يشير إليه، بسبب مكتوب | `POST /api/v1/permits/{id}/replace/` | `permit-replace` | `chief_registrar`، `registrar` | ✓ | ✓ | ✓ |

## `reports`

| الفعل | العملية | اسم المسار | من يستدعيه | معرّف | يكتب | نطاق قسم |
|---|---|---|---|---|---|---|
| متأخرات الطلاب اليوم حسب الرسم، لكل عملة، بفلتر وضع الطالب | `GET /api/v1/reports/arrears/` | `report-arrears` | `accountant`، `finance_manager` |  |  | ✓ |
| الطلاب خلف رقم في تقرير المتأخرات | `GET /api/v1/reports/arrears/students/` | `report-arrears-students` | `accountant`، `finance_manager` |  |  | ✓ |
| طلبات التجميد والانسحاب بانتظار السداد، الأطول انتظاراً أولاً، بإذن كل منها | `GET /api/v1/reports/awaiting-payment/` | `report-awaiting-payment` | `chief_registrar`، `registrar` |  |  | ✓ |
| الموازنة الشهرية: الإيرادات حسب الرسم والمنصرفات حسب النوع، لكل عملة وبالجنيه | `GET /api/v1/reports/budget/` | `report-budget` | `finance_manager` |  |  |  |
| سندات الصرف خلف رقم من منصرفات الشهر | `GET /api/v1/reports/budget/vouchers/` | `report-budget-vouchers` | `finance_manager` |  |  |  |
| جرد الخزينة يوماً يوماً بكل عملة: الفتح والحركة والمتوقع والإقفال وفروقها | `GET /api/v1/reports/cash-counts/` | `report-cash-counts` | `accountant`، `finance_manager`، `treasury_operator` |  |  | ✓ |
| قرارات الشؤون العلمية حسب نوع الشهادة والقسم، وكل إعادة بسببها وتاريخها | `GET /api/v1/reports/certificate-decisions/` | `report-certificate-decisions` | `academic_affairs`، `chief_registrar`، `registrar` |  |  | ✓ |
| متابعة الشهادات: عدد الطلبات في كل حالة، ومن تنتظره، ومنذ متى أقدمها | `GET /api/v1/reports/certificates/` | `report-certificates` | `academic_affairs`، `accountant`، `chief_registrar`، `finance_manager`، `registrar` |  |  | ✓ |
| خلو الطرف ورسوم الشهادات: مراجعات المستحقات بنتيجتها، والرسوم بمرحلتها، لكل عملة | `GET /api/v1/reports/clearance/` | `report-clearance` | `accountant`، `finance_manager` |  |  | ✓ |
| طلبات الشهادات خلف رقم من رسومها في تقرير خلو الطرف | `GET /api/v1/reports/clearance/fees/` | `report-clearance-fees` | `accountant`، `finance_manager` |  |  | ✓ |
| مراجعات المستحقات خلف رقم في تقرير خلو الطرف | `GET /api/v1/reports/clearance/reviews/` | `report-clearance-reviews` | `accountant`، `finance_manager` |  |  | ✓ |
| تحصيل الأيام حسب الموظف والرسم، والتوزيع النقدي والبنكي، لكل عملة | `GET /api/v1/reports/collection/` | `report-collection` | `accountant`، `finance_manager` |  |  | ✓ |
| مقارنة التحصيل بالأعوام والأقسام، لكل عملة وبالجنيه بسعر وقت الترحيل | `GET /api/v1/reports/collection/comparison/` | `report-collection-comparison` | `accountant`، `finance_manager` |  |  | ✓ |
| الإيصالات خلف رقم في تقرير التحصيل أو في مقارنته بالأعوام | `GET /api/v1/reports/collection/receipts/` | `report-collection-receipts` | `accountant`، `finance_manager` |  |  | ✓ |
| أرصدة الطلاب الدائنة اليوم حسب وضع الطالب، لكل عملة | `GET /api/v1/reports/credits/` | `report-credits` | `accountant`، `finance_manager` |  |  | ✓ |
| الطلاب خلف رقم في تقرير الأرصدة الدائنة | `GET /api/v1/reports/credits/students/` | `report-credits-students` | `accountant`، `finance_manager` |  |  | ✓ |
| تفويضات التخفيض وما استُخدم من كل منها: عدد التخفيضات ومجموعها بكل عملة وأعلى نسبة | `GET /api/v1/reports/discount-delegations/` | `report-discount-delegations` | كل من دخل |  |  |  |
| التخفيضات الممنوحة بتفويض واحد: الطالب والفصل والنسبة والمبلغ والسبب | `GET /api/v1/reports/discount-delegations/{id}/discounts/` | `report-discount-delegation-discounts` | كل من دخل | ✓ |  |  |
| خريجو العام حسب البرنامج، ومن ما زال عليه دين منهم | `GET /api/v1/reports/graduates/` | `report-graduates` | `chief_registrar`، `registrar` |  |  | ✓ |
| الخريجون خلف رقم في تقرير الخريجين، بما بقي على كلٍّ اليوم | `GET /api/v1/reports/graduates/list/` | `report-graduates-list` | `chief_registrar`، `registrar` |  |  | ✓ |
| الأقساط والدفعات المقدمة: الأذونات الحية لنصيبي الفصل بموعد آخر يومها، وما دُفع قبل القيد | `GET /api/v1/reports/instalments/` | `report-instalments` | `accountant`، `finance_manager` |  |  | ✓ |
| الطلاب خلف رقم في الدفعات المقدمة | `GET /api/v1/reports/instalments/advance/` | `report-instalments-advance` | `accountant`، `finance_manager` |  |  | ✓ |
| الأذونات خلف رقم في تقرير الأقساط | `GET /api/v1/reports/instalments/permits/` | `report-instalments-permits` | `accountant`، `finance_manager` |  |  | ✓ |
| الترحيل والإعادة والمعلّقون في عام: من رُحِّل ومن يعيد ومن ينتظر المراجعة ومن عُلِّق | `GET /api/v1/reports/moves/` | `report-moves` | `chief_registrar`، `registrar` |  |  | ✓ |
| الملفات بانتظار مستند القبول، الأقدم قبولاً أولاً، بالمستند الناقص | `GET /api/v1/reports/pending-documents/` | `report-pending-documents` | `chief_registrar`، `registrar` |  |  | ✓ |
| أذونات العام لكل برنامج بحالتها اليوم، ومن استبعدتهم الإصدارات الجماعية وأسبابهم | `GET /api/v1/reports/permits/` | `report-permits` | `chief_registrar`، `registrar` |  |  | ✓ |
| من استبعدهم الإصدار الجماعي لسبب واحد، مع ملاحظة الاستبعاد | `GET /api/v1/reports/permits/excluded/` | `report-permits-excluded` | `chief_registrar`، `registrar` |  |  | ✓ |
| الأذونات خلف رقم من تقرير الأذونات، الأحدث أولاً | `GET /api/v1/reports/permits/list/` | `report-permits-list` | `chief_registrar`، `registrar` |  |  | ✓ |
| الإيصالات المحصّلة في فترة: مجموعها لكل عملة، ويوماً بيوم أو شهراً بشهر | `GET /api/v1/reports/receipts/` | `report-receipts` | `accountant`، `finance_manager` |  |  | ✓ |
| إيصالات الفترة واحداً واحداً، بما سدّده كلٌّ وكيف دخل | `GET /api/v1/reports/receipts/list/` | `report-receipts-list` | `accountant`، `finance_manager` |  |  | ✓ |
| التجميد والانسحاب بأسبابه والعودة، المعتمدة في أيام، لكل برنامج | `GET /api/v1/reports/status-changes/` | `report-status-changes` | `chief_registrar`، `registrar` |  |  | ✓ |
| قرارات التجميد والانسحاب التي يتكوّن منها رقم، بالسبب والمرجع | `GET /api/v1/reports/status-changes/decisions/` | `report-status-change-decisions` | `chief_registrar`، `registrar` |  |  | ✓ |
| أعداد الطلاب في فصل حسب القسم والبرنامج والمستوى والفصل الدراسي، وموقف تسجيل كلٍّ | `GET /api/v1/reports/students/` | `report-students` | `chief_registrar`، `registrar` |  |  | ✓ |
| القيود التي يتكوّن منها رقم من تقارير التسجيل، بالاسم | `GET /api/v1/reports/students/registrations/` | `report-student-registrations` | `chief_registrar`، `registrar` |  |  | ✓ |
| المطابقة والتحويلات: ما انتقل بين الخزينة والبنوك، ومطابقة كل حساب بكشف البنك | `GET /api/v1/reports/transfers/` | `report-transfers` | `accountant`، `finance_manager`، `treasury_operator` |  |  | ✓ |
| المستندات خلف رقم في تقرير المطابقة والتحويلات | `GET /api/v1/reports/transfers/list/` | `report-transfers-list` | `accountant`، `finance_manager`، `treasury_operator` |  |  | ✓ |
| إيصالات الطوارئ غير المخصَّصة: رصيد قيد المراجعة وقيد التعريف، بعمر كلٍّ ومن رحّله | `GET /api/v1/reports/unsettled-receipts/` | `report-unsettled-receipts` | `accountant`، `finance_manager` |  |  | ✓ |

## `rosters`

| الفعل | العملية | اسم المسار | من يستدعيه | معرّف | يكتب | نطاق قسم |
|---|---|---|---|---|---|---|
| قوائم الطلاب المرفوعة، الأحدث أولاً | `GET /api/v1/rosters/` | `rosters` | `chief_registrar`، `registrar` |  |  | ✓ |
| رفع قائمة طلاب جدد لبرنامج ودفعة قبول وفحصها دون فتح ملف | `POST /api/v1/rosters/` | `rosters` | `chief_registrar`، `registrar` |  | ✓ | ✓ |
| تصحيح الفصل الحالي لطلاب قدامى من ملف: عرض ما سيُصحَّح، ثم تنفيذه كله أو لا شيء | `POST /api/v1/rosters/semester-corrections/` | `roster-semester-corrections` | `chief_registrar`، `registrar` |  | ✓ | ✓ |
| تنزيل قائمة طلاب فارغة بعمودي الاسم والرقم الجامعي | `GET /api/v1/rosters/template/` | `roster-template` | `chief_registrar`، `registrar` |  |  | ✓ |
| قائمة طلاب بأعدادها والسطور التي فيها خطأ أو لم يُفتح لها ملف | `GET /api/v1/rosters/{id}/` | `roster` | `chief_registrar`، `registrar` | ✓ |  | ✓ |
| ترحيل قائمة سليمة: ملف ناقص لكل طالب وقيده في الفصل الأول من عام القبول | `POST /api/v1/rosters/{id}/post/` | `roster-post` | `chief_registrar`، `registrar` | ✓ | ✓ | ✓ |

## `students`

| الفعل | العملية | اسم المسار | من يستدعيه | معرّف | يكتب | نطاق قسم |
|---|---|---|---|---|---|---|
| قائمة الطلاب والبحث فيها | `GET /api/v1/students/` | `students` | `accountant`، `chief_registrar`، `finance_manager`، `registrar` |  |  | ✓ |
| فتح ملف طالب جديد وقبوله في برنامج | `POST /api/v1/students/` | `students` | `chief_registrar`، `registrar` |  | ✓ | ✓ |
| أنواع الشهادات السابقة وعملة كل نوع | `GET /api/v1/students/certificate-types/` | `certificate-types` | كل من دخل |  |  |  |
| إلغاء طلب بانتظار السداد مع إذنه وما أنشأه | `POST /api/v1/students/decisions/{id}/cancel/` | `decision-cancel` | `chief_registrar`، `registrar` | ✓ | ✓ | ✓ |
| قرارات الحالة للالتحاق: التجميد والانسحاب والعودة | `GET /api/v1/students/enrollments/{id}/decisions/` | `enrollment-decisions` | `accountant`، `chief_registrar`، `finance_manager`، `registrar` | ✓ |  | ✓ |
| تحديث حالة مستندات القبول | `POST /api/v1/students/enrollments/{id}/docs-status/` | `enrollment-docs-status` | `chief_registrar`، `registrar` | ✓ | ✓ | ✓ |
| تسجيل الطالب ممتحناً من الخارج في عام مفتوح بمرجع | `POST /api/v1/students/enrollments/{id}/external-examinee/` | `enrollment-external-examinee` | `chief_registrar`، `registrar` | ✓ | ✓ | ✓ |
| طلب تجميد بإذن ما يطلبه، أو اعتماده في الحال إن لم يبقَ ما يُسدَّد | `POST /api/v1/students/enrollments/{id}/freeze/` | `enrollment-freeze` | `chief_registrar`، `registrar` | ✓ | ✓ | ✓ |
| توثيق تخرج الطالب من آخر فصل في برنامجه بمرجع أكاديمي معتمد | `POST /api/v1/students/enrollments/{id}/graduate/` | `enrollment-graduate` | `chief_registrar`، `registrar` | ✓ | ✓ | ✓ |
| تصحيح الفصل الحالي لطالب قديم بإلغاء فصوله السابقة الزائدة، بسبب ومرجع | `POST /api/v1/students/enrollments/{id}/past-terms/correct/` | `enrollment-past-terms-correct` | `chief_registrar`، `registrar` | ✓ | ✓ | ✓ |
| قيد الطالب في فصل وإنشاء مستحقاته | `POST /api/v1/students/enrollments/{id}/registrations/` | `enrollment-registrations` | `chief_registrar`، `registrar` | ✓ | ✓ | ✓ |
| عودة الطالب المنسحب على ملفه بمرجع | `POST /api/v1/students/enrollments/{id}/return/` | `enrollment-return` | `chief_registrar`، `registrar` | ✓ | ✓ | ✓ |
| تصحيح الرسوم الدراسية السنوية للفصول التي لم تُنشأ بنودها، بسبب | `POST /api/v1/students/enrollments/{id}/tuition/` | `enrollment-tuition-correct` | `chief_registrar`، `registrar` | ✓ | ✓ | ✓ |
| فك تجميد الطالب على ملفه بمرجع | `POST /api/v1/students/enrollments/{id}/unfreeze/` | `enrollment-unfreeze` | `chief_registrar`، `registrar` | ✓ | ✓ | ✓ |
| رفع الإيقاف المالي عن الطالب على ملفه بمرجع | `POST /api/v1/students/enrollments/{id}/unsuspend/` | `enrollment-unsuspend` | `chief_registrar`، `registrar` | ✓ | ✓ | ✓ |
| طلب انسحاب بإذن رسمه، أو توثيق الوفاة والانقطاع بمرجع | `POST /api/v1/students/enrollments/{id}/withdrawal/` | `enrollment-withdrawal` | `chief_registrar`، `registrar` | ✓ | ✓ | ✓ |
| إنهاء صفة الممتحن من الخارج قبل إقفال عامها، بسبب | `POST /api/v1/students/external-examinees/{id}/end/` | `external-examinee-end` | `chief_registrar`، `registrar` | ✓ | ✓ | ✓ |
| فتح ملف طالب قديم بفصوله السابقة مغلقة بلا رسوم، وقيده في فصله الحالي إن اختير | `POST /api/v1/students/old/` | `student-old` | `chief_registrar`، `registrar` |  | ✓ | ✓ |
| تصحيح أحدث قيد للطالب باعتماد ترحيله أو إعادة المستوى، بسبب ومرجع كشف | `POST /api/v1/students/registrations/{id}/correct/` | `registration-correct` | `chief_registrar`، `registrar` | ✓ | ✓ | ✓ |
| قراءة ملف طالب | `GET /api/v1/students/{id}/` | `student` | `accountant`، `chief_registrar`، `finance_manager`، `registrar` | ✓ |  | ✓ |
| إكمال بيانات ملف فُتح من قائمة بالاسم والرقم الجامعي | `POST /api/v1/students/{id}/completion/` | `student-completion` | `chief_registrar`، `registrar` | ✓ | ✓ | ✓ |
| تعديل بيانات الاتصال بالطالب وولي أمره | `POST /api/v1/students/{id}/contact/` | `student-contact` | `chief_registrar`، `registrar` | ✓ | ✓ | ✓ |
| تصحيح موثّق لبيانات هوية الطالب | `POST /api/v1/students/{id}/correction/` | `student-correction` | `chief_registrar`، `registrar` | ✓ | ✓ | ✓ |

## `treasury`

| الفعل | العملية | اسم المسار | من يستدعيه | معرّف | يكتب | نطاق قسم |
|---|---|---|---|---|---|---|
| الحسابات البنكية برصيد حركات النظام | `GET /api/v1/treasury/banks/` | `bank-accounts` | `accountant`، `finance_manager`، `treasury_operator` |  |  | ✓ |
| إضافة حساب بنكي برصيده الافتتاحي | `POST /api/v1/treasury/banks/` | `bank-accounts` | `finance_manager` |  | ✓ |  |
| مطابقات حساب بنكي بكشف البنك | `GET /api/v1/treasury/banks/{id}/reconciliations/` | `bank-reconciliations` | `accountant`، `finance_manager`، `treasury_operator` | ✓ |  | ✓ |
| مطابقة حساب بنكي برصيد كشف البنك في يوم مضى، وتفسير الفرق | `POST /api/v1/treasury/banks/{id}/reconciliations/` | `bank-reconciliations` | `finance_manager` | ✓ | ✓ |  |
| كشف حساب بنكي لفترة: رصيده أولها وكل حركة برصيده بعدها | `GET /api/v1/treasury/banks/{id}/statement/` | `bank-statement` | `accountant`، `finance_manager`، `treasury_operator` | ✓ |  | ✓ |
| قائمة العملات | `GET /api/v1/treasury/currencies/` | `currencies` | كل من دخل |  |  |  |
| إيداع نقد من خزينة اليوم في حساب بنكي بعملته | `POST /api/v1/treasury/deposits/` | `deposits` | `finance_manager`، `treasury_operator` |  | ✓ |  |
| دفتر حركة الأموال | `GET /api/v1/treasury/movements/` | `money-movements` | `accountant`، `finance_manager`، `treasury_operator` |  |  | ✓ |
| السعر المعتمد النافذ لكل عملة وما قبله | `GET /api/v1/treasury/rates/` | `exchange-rates` | `accountant`، `finance_manager`، `treasury_operator` |  |  | ✓ |
| اعتماد سعر عملة من الآن | `POST /api/v1/treasury/rates/` | `exchange-rates` | `finance_manager` |  | ✓ |  |
| جلسات الخزينة بمعدودها وحركتها بكل عملة | `GET /api/v1/treasury/sessions/` | `cash-sessions` | `accountant`، `finance_manager`، `treasury_operator` |  |  | ✓ |
| فتح خزينة اليوم بالمعدود بكل عملة | `POST /api/v1/treasury/sessions/` | `cash-sessions` | `finance_manager`، `treasury_operator` |  | ✓ |  |
| قراءة جلسة خزينة | `GET /api/v1/treasury/sessions/{id}/` | `cash-session` | `accountant`، `finance_manager`، `treasury_operator` | ✓ |  | ✓ |
| جرد الخزينة وإقفال الجلسة | `POST /api/v1/treasury/sessions/{id}/close/` | `cash-session-close` | `finance_manager`، `treasury_operator` | ✓ | ✓ |  |
| التحويلات بين حسابات الكلية، ومنها الإيداع في البنك | `GET /api/v1/treasury/transfers/` | `treasury-transfers` | `accountant`، `finance_manager`، `treasury_operator` |  |  | ✓ |
| تحويل بين حسابين بنكيين للكلية، بعمولته إن وُجدت | `POST /api/v1/treasury/transfers/` | `treasury-transfers` | `finance_manager`، `treasury_operator` |  | ✓ |  |
| قراءة تحويل بين حسابات الكلية | `GET /api/v1/treasury/transfers/{id}/` | `treasury-transfer` | `accountant`، `finance_manager`، `treasury_operator` | ✓ |  | ✓ |
| النقد المسحوب من البنك إلى الخزينة | `GET /api/v1/treasury/withdrawals/` | `treasury-withdrawals` | `accountant`، `finance_manager`، `treasury_operator` |  |  | ✓ |
| تسجيل نقد سُحب من حساب بنكي ووصل خزينة اليوم، بمرجع البنك ومرجع التصديق | `POST /api/v1/treasury/withdrawals/` | `treasury-withdrawals` | `finance_manager`، `treasury_operator` |  | ✓ |  |
| قراءة سحب من البنك إلى الخزينة | `GET /api/v1/treasury/withdrawals/{id}/` | `treasury-withdrawal` | `accountant`، `finance_manager`، `treasury_operator` | ✓ |  | ✓ |
