# المرحلة 3 من المراجعة: التزامن وإعادة الإرسال

**7 ديسمبر 2026 · المراجَع: `main` على `7593e1c`.**

المرحلة 3 في [خطة المراجعة](../05-review-plan.md) تسأل: هل يبقى المال صحيحاً حين يصل أمران معاً، أو يصل الأمر نفسه مرتين، أو تموت العملية في منتصفه؟

## 1. ما سُلِّم مقابل شرط الاكتمال

| الشرط في الخطة | الحال |
|---|---|
| لا مستند مكرر في أي تجربة | **تحقق.** 27 تجربة بعمليات حقيقية، ولم يُكتب مستند مرتين في أيٍّ منها |
| لا تعارض أقفال غير معالج | **لا عند المراجعة.** تعارض واحد ثبت بالتجربة ([F-025](findings.md#f-025)، أُصلح في #195: صفر من ست بعده)، وأي تعارض يصل إلى الموظف خطأ خادم ([F-026](findings.md#f-026)) |
| إعادة الحساب مطابقة بعد كل تجربة | **تحقق**، عدا فرق واحد كان في القاعدة قبل التجربة وهو [F-018](findings.md#f-018) |

## 2. كيف جُرّب

`docs/review/tools/race.py`. كل تجربة تبدأ من نسخة جديدة من قاعدة حِمل (`load.py`، 2,000 خطوة)، وتشغّل أوامرها في عمليات نظام تشغيل منفصلة، كل عملية باتصالها، تنتظر كلها إشارة واحدة ثم تنطلق معاً. بعدها تُفحص المستندات، ثم تُشغَّل إعادة الحساب المستقلة (`recompute.py`، 62 فحصاً) على ما تركته التجربة.

```bash
createdb metc_review_race
cd backend && DJANGO_DEBUG=1 DATABASE_URL=postgres:///metc_review_race \
    uv run python ../docs/review/tools/race.py --template metc_review_load \
    --batch-template metc_review_race_load --recompute
```

`--batch-template` قاعدة حِمل أصغر (البذرة 3، 350 خطوة) بقي فيها عام وفصل بلا إصدار جماعي.

**الأوامر تُنادى في طبقة الأوامر لا عبر HTTP.** الأقفال ومفاتيح المحاولة وفحوص الحالة كلها هناك، وعملية لكل منادٍ هي ما يفعله عامل gunicorn. ما لا تغطيه هذه الطريقة في القسم 7.

**هل للأداة أسنان؟** أول تشغيل ماتت فيه العمليات قبل أن تنفّذ شيئاً، وثلاث تجارب قالت «سليم». صار اختفاء أي عملية بلا نتيجة مشكلة تُعدّ. والتعارض F-025 كشفته الأداة نفسها قبل أي إصلاح.

## 3. النتائج

| التجربة | ما انتهت إليه العمليات | الحكم | فروق إعادة الحساب |
|---|---|---|---|
| `one_permit_many_keys` | 1 × ok, 49 × refused PERMIT_COLLECTED | سليم | 0 |
| `one_key_many_times` | 50 × ok | سليم | 0 |
| `one_key_two_bodies` | 10 × ok, 10 × refused ATTEMPT_KEY_REUSED | سليم | 0 |
| `one_key_two_permits` | 5 × ok, 5 × refused ATTEMPT_KEY_REUSED | سليم | 0 |
| `two_cashiers` | 20 × ok, 4 × refused PERMIT_COLLECTED<br>receipt numbers 356–375, 20 different | سليم | 0 |
| `collect_or_cancel` | 8 × ok, 4 × refused PERMIT_CANCELLED, 4 × refused PERMIT_NOT_OPEN<br>the permits ended: {'collected': 4, 'cancelled': 4} | سليم | 0 |
| `collect_or_replace` | 8 × ok, 6 × refused PERMIT_NOT_OPEN, 2 × refused PERMIT_REPLACED | سليم | 0 |
| `issue_at_once` | 6 × ok, 18 × refused PERMIT_OPEN | سليم | 0 |
| `open_box_at_once` | 1 × ok, 9 × refused SESSION_ALREADY_OPEN | سليم | 0 |
| `close_while_collecting` | 1 × ok, 15 × refused NO_OPEN_SESSION<br>the session ended closed<br>closing SDG: expected 19893872.00, movements 19893872.00, counted 19893872.00<br>closing USD: expected 300484.43, movements 300484.43, counted 300484.43 | سليم | 0 |
| `drain_the_box` | 3 × ok, 7 × refused CASH_SHORT<br>the box held 19893872.00, each deposit asked 5968161.60, it holds 1989387.20 | سليم | 0 |
| `one_reference_many_deposits` | 1 × ok, 9 × refused DEPOSIT_REFERENCE_TAKEN | سليم | 0 |
| `one_reference_many_receipts` | 1 × ok, 7 × refused TRANSFER_TAKEN | سليم | 0 |
| `drain_an_account` | 3 × ok, 7 × refused BANK_BALANCE_SHORT<br>the account held 203154206.56, each withdrawal asked 60946261.97, it holds 20315420.65 | سليم | 0 |
| `moves_both_ways` | 24 × ok | سليم | 0 |
| `reconcile_at_once` | 1 × ok, 7 × refused RECONCILED_ALREADY | سليم | 0 |
| `keyless_at_once` | one rate 8 times: 1 × ok, 7 × refused RATE_UNCHANGED<br>promotion within 2 years, 4 times each: 8 × ok<br>41 registrations were opened<br>one close 6 times: 1 × ok, 5 × refused SESSION_CLOSED | سليم | 0 |
| `revoke_delegation_while_discounting` | 1 × ok, 8 × refused NO_DELEGATION<br>0 discounts were written, the withdrawal ended ok | سليم | 0 |
| `revoke_delegation_inside_a_discount` | the withdrawal did not wait for the discount<br>1 × ok, 1 × refused NO_DELEGATION<br>the discount ended refused, the withdrawal ok | سليم | 0 |
| `pay_at_once` | one request: 1 × ok, 9 × refused EXPENSE_REQUEST_PAID<br>three requests of 60% of the box: 1 × ok, 2 × refused CASH_SHORT<br>the box held 19893862.00, each asked 11936317.20, it holds 7957544.80 | سليم | 0 |
| `lost_response` | collect: 1 × gone, 3 × ok<br>deposit: 1 × gone, 3 × ok<br>withdraw: 1 × gone, 3 × ok | سليم | 0 |
| `killed_in_the_middle` | after the kill: 0 receipts, 0 keys kept<br>sent again: 1 × ok | سليم | 0 |
| `revoke_while_collecting` | 7 × ok<br>6 receipts, 6 of them posted after the assignment ended<br>the same collections afterwards: 6 × refused ROLE_REQUIRED | سليم | 0 |
| `batch_at_once` | start: 1 × ok, 3 × refused BATCH_EXISTS<br>run: 4 × ok<br>15 rows, 10 issued | سليم | 1 (كانت قبل التجربة) |
| `batch_while_issuing` | 1 × broke: deadlock detected<br>3 issues beside the batch; it wrote 15 rows | **[F-025](findings.md#f-025)** | 1 (كانت قبل التجربة) |
| `post_at_once` | 4 × ok<br>the batch ended posted with 4 students | سليم | 0 |
| `two_batches_one_student` | 4 × ok<br>the batches ended ['posted', 'posted']; 4 students were opened | سليم | 0 |

ما تفعله كل تجربة مكتوب في أول دالتها في `race.py`. «refused» رفض واضح من طبقة الأوامر برمزه، و«broke» خطأ لم يُعالَج، و«gone» عملية خرجت عمداً بلا رد (تجربة الرد الضائع).

## 4. مفتاح المحاولة

- **المفتاح نفسه 50 مرة معاً:** إيصال واحد، والخمسون كلها أُجيبت به.
- **المفتاح نفسه بجسمين مختلفين:** إيصال واحد للجسم الذي وصل أولاً، والآخر رُفض `ATTEMPT_KEY_REUSED`. ومثله مفتاح واحد لإذنين مختلفين.
- **ضاع الرد بعد التثبيت** (العملية تخرج بلا كلمة بعد أن يعود الأمر)، ثم أُرسل الطلب نفسه ثلاث مرات: التحصيل والإيداع والسحب، مستند واحد في كلٍّ منها والإعادات أُجيبت به.
- **قُتلت العملية داخل الأمر قبل التثبيت** (`SIGKILL` وهي تنتظر قفلاً بعد أن حجزت مفتاحها): لا إيصال، ولا مفتاح محجوز، والإذن ما زال مفتوحاً. أُرسل الطلب نفسه بالمفتاح نفسه فنُفّذ مرة واحدة.
- **الأوامر المالية الثلاثة عشر التي بلا مفتاح** في [جرد الأوامر](inventory/commands.md): كل واحد منها يقول في نصه إنه لا يكتب مستنداً مالياً جديداً ويعتمد على فحص الحالة. جُرّب منها بالسباق سبعة: `cancel_permit`، `run_batch`، `post_batch`، `open_session`، `close_session`، `set_rate`، `promote_within_year`. في كلٍّ منها نجح واحد ورُفض الباقي أو لم يكتب شيئاً. **لم يُجرَّب بالسباق:** `add_expense_type`، `change_expense_type`، `promote_between_years`، `register_for_term`، `try_batch`، `cancel_request`.

## 5. ترتيب الأقفال

قرأه مراجع مستقل من الكود (القراءة فقط)، سطراً سطراً. الترتيب الذي تشترك فيه الأوامر كلها تقريباً:

**العام ← الالتحاق ← الإذن ← العملة (قفل مشاركة) ← البنود ← جلسة الخزينة ← الحسابات البنكية ← عدّاد أرقام المستند**

| الأمر | الأقفال بترتيبها |
|---|---|
| `payments.collect` | المفتاح، الالتحاق، الإذن، البنود (بالرقم)، جلسة اليوم، الحسابات (بالرقم)، عدّاد الإيصال |
| `payments.post_emergency_receipt` | المفتاح، قفل استشاري برقم الورقة، الالتحاق، الإذن، البنود، جلسة يوم الورقة، عدّاد الإيصال |
| `payments.transfer_program`، `suspend_after_promotion` | المفتاح، العام، الالتحاق، ثم البنود واحداً واحداً |
| `permits.issue_permit` وأخواتها، `replace_permit`، `spend_credit`، `request_freeze`، `request_withdrawal` | المفتاح، العام (أو الأعوام بالرقم في إذن التسوية)، الالتحاق، الإذن الأصلي إن وُجد، البنود، عدّاد الإذن |
| `permits.cancel_permit`، `cancel_request` | الالتحاق، ثم الإذن أو الطلب |
| `permits.run_batch` | العام، الدفعة (ومعها العام والفصل)، ثم لكل طالب: الالتحاق، البنود، عدّاد الإذن. **العدّاد يبقى ممسوكاً والطالب التالي يُقفل بعده: F-025** |
| `permits.close_year` | العام، الالتحاقات بالرقم |
| `fees.discount_tuition` | المفتاح، العام، الالتحاق، البند، التفويض |
| `fees.promote_within_year`، `promote_between_years` | العام، ثم الالتحاقات بترتيب القسم ورقم القيد |
| `treasury.deposit`، `withdraw` | المفتاح، جلسة اليوم، الحساب |
| `treasury.move_between_accounts` | المفتاح، الحسابان بالرقم |
| `treasury.reconcile` | المفتاح، الحساب |
| `treasury.close_session` | الجلسة |
| `treasury.open_session` | لا قفل: قيد الفرادة على يوم العمل وعلى «جلسة مفتوحة واحدة» |
| `expenses.pay_expense_request` | المفتاح، الطلب، جلسة اليوم، عدّاد السند |
| `imports.post_batch` | قفل استشاري عام، الدفعة، ثم عدّاد أرقام الطلاب لكل صف |
| `certificates.issue_fee_permit` | المفتاح، طلب الشهادة، العام، الالتحاق، البند، عدّاد الإذن |
| `access.revoke_assignment`، `deactivate_account` | كانا يقفلان التكليف أو الحساب ثم حاملي الدور الأساسي **بلا ترتيب**. بعد #197: الإنهاء يقفل الحاملين بالرقم ثم تكليفه، والتعطيل يقفل الحساب ثم الحاملين بالرقم |

**ما في القاعدة لا في الكود:** محفِّز `treasury/0018` يقفل جلسة الخزينة عند كل حركة نقد خارجة، وكل من يكتبها يمسك الجلسة أصلاً. لا مهمة خلفية ولا `on_commit` في الخادم كله: كل ما يفعله الأمر داخل معاملته.

**كل كتابة مالية تقع وصاحبها مقفول:** البند والتخصيص والإيصال والإذن والرصيد تحت قفل الالتحاق، وحركة المال تحت قفل الجلسة أو الحساب، وسند الصرف تحت قفل طلبه. وخلف كل فحص تكرار قيد فرادة في القاعدة.

**الأزواج المتعاكسة:** ثمانية أخرجتها القراءة. الأول ثبت بالتجربة ([F-025](findings.md#f-025)). الثاني (سحب تفويض التخفيض) جُرّب مرحلياً ولم يقع. زوج حاملي الدور الأساسي ثبت باختبار وأُصلح في #197. الخمسة الباقية في [F-027](findings.md#f-027) استنتاج لم يُجرَّب.

## 6. الملاحظات

| الرقم | الخطورة | الملاحظة | الحال |
|---|---|---|---|
| [F-025](findings.md#f-025) | عالية | الإصدار الجماعي وإذن عام آخر للطالب نفسه ينتظر كلٌّ منهما الآخر | أُصلحت في #195 |
| [F-026](findings.md#f-026) | متوسطة | التعارض يصل إلى الموظف خطأ خادم، ولا مهلة لانتظار قفل | الرسالة أُصلحت في #196. المهلة تنتظر قراراً |
| [F-027](findings.md#f-027) | منخفضة | ستة أزواج متعاكسة من القراءة | زوج حاملي الدور ثبت وأُصلح في #197. خمسة لم تُجرَّب |
| [F-028](findings.md#f-028) | منخفضة | أمر بدأ قبل إنهاء تكليف صاحبه يكتمل بعده | تحتاج قراراً |
| [F-029](findings.md#f-029) | متوسطة | الاستيراد يقبل دراسة مسدَّدة ورسم تسجيل مستحقاً بلا تنبيه (ليست تزامناً) | تحتاج قرار الكلية |
| [F-016](findings.md#f-016) | متوسطة | القفل الاستشاري للترحيل: جُرّب، والنتيجة صحيحة به وبدونه | لا اختبار يحرسه |
| [F-018](findings.md#f-018) | متوسطة | شاهدان جديدان على نصف القرش | تنتظر قرار المالية |

## 7. ما لم يُغطَّ

- **طبقة HTTP.** لم تُشغَّل gunicorn ولم تُرسل الطلبات عبر الشبكة. ما بين الواجهة والأمر (التسلسل، المصادقة، تجديد الجلسة) لم يدخل السباق. الاختبارات الشاملة تغطي «الرد الضائع» عبر المتصفح لمسار واحد.
- **القتل في لحظة واحدة فقط:** بعد حجز المفتاح وقبل قفل الالتحاق. لحظات أخرى داخل الأمر (بعد كتابة الإيصال وقبل التثبيت) تحميها ذرّية المعاملة في PostgreSQL، ولم تُجرَّب واحدة واحدة.
- **«بعد التثبيت وقبل المهمة الخلفية»** من الخطة: لا مهام خلفية في النظام، فلا شيء يُجرَّب.
- **سحب التكليف** جُرّب مع التحصيل وحده.
- **ستة من الأوامر التي بلا مفتاح** لم تدخل السباق (القسم 4)، وستة أزواج أقفال (F-027).
- **السباق حرّ لا مرحلي** في أغلب التجارب: نجاح تجربة مرة لا ينفي نافذة ضيقة لم تُصَب. التجارب المرحلية ثلاث: القتل، وسحب التفويض، واختبار F-025.
- **الإصدار الجماعي** جُرّب على 15 قيداً. جزء من 500 طالب يمسك أقفاله أطول، ولم يُقَس.
