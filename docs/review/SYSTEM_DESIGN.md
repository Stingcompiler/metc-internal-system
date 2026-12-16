# تصميم النظام كما هو الآن

مراجعة آلية بتاريخ 2026-12-16 على `bb36777`. هذه الوثيقة تصف ما هو مبني وتشغَّل فعلاً، ثم نقاط ضعفه.

التصميم المقصود وأسبابه في [تصميم النظام](../01-system-design.md)، وهو المرجع عند أي فرق.

## ١. المكوّنات

```mermaid
flowchart LR
  subgraph Device["جهاز الموظف"]
    PWA["الواجهة: React 19 + Vite\nتطبيق ويب قابل للتثبيت\nنسخة على الجهاز للقراءة دون اتصال\nومسودات"]
  end
  subgraph Server["خادم الكلية (VPS) — compose.yaml"]
    Caddy["web: Caddy\nHTTPS، رؤوس الأمان،\nالملفات الثابتة"]
    API["backend: Django 5.2 + DRF\ngunicorn، 3 عمّال، مهلة 120 ثانية"]
    DB[("db: PostgreSQL\nقيود ومحفِّزات تحرس المال")]
    Mig["migrate: تُشغَّل مرة عند كل نشر"]
    Bak["backup: restic\nمؤقت systemd يومياً 02:30"]
  end
  R2[("تخزين خارجي للنسخ\nCloudflare R2")]
  PWA -- "HTTPS /api/v1/ (جلسة + CSRF)" --> Caddy
  Caddy --> API
  API --> DB
  Mig --> DB
  Bak --> DB
  Bak --> R2
```

- **النشر:** `ops/deploy.sh` على الخادم. يسحب `main`، ويبني الصورتين، ويشغّل الهجرات، ويعيد التشغيل، ثم يفحص السلامة بـ`ops/smoke.py`.
- **التراجع:** موثَّق في `ops/DEPLOY.md`.
- **خط البناء:** `.github/workflows/ci.yml` يشغّل الخادم والواجهة والاختبارات الشاملة وعدّة النشر. ويفحص `audit.yml` الاعتماديات.
- **لا مهام خلفية ولا طوابير.** ما يجب أن يحدث في وقته يحدث عند أول أمر بعده. مثال ذلك إقفال الخزينة بعد 24 ساعة: `treasury/services.py:216` `close_run_out`، يناديها كل أمر خزينة.

## ٢. الوحدات وحدودها

ست عشرة وحدة في `backend/apps`. الاعتماد من الأسفل إلى الأعلى، ولا تكتب وحدة في جداول أخرى إلا بأوامرها. يحرس ذلك اختبار حدود الوحدات وجرد «الكتابة خارج طبقة الأوامر» في [جرد الأوامر](inventory/commands.md).

```mermaid
flowchart BT
  kernel --> identity --> access --> audit
  audit --> college --> students
  students --> fees --> permits --> payments --> treasury
  treasury --> expenses
  students --> certificates
  payments --> imports
  students --> rosters
  fees --> reports
  payments --> reports
```

كل وحدة فيها ثلاث طبقات:

- `services.py`: الأوامر والاستعلامات، ومنطق العمل كله.
- `api.py`: مسارات رقيقة تتحقق من المُدخل وتنادي الأمر.
- `models.py`: الجداول وقيودها.

وفي النظام 222 مساراً تحت `/api/v1/`، لكلٍّ منها سطر في `access/matrix.py`.

## ٣. نموذج البيانات (الجوهر)

69 نموذجاً. الجرد الكامل بقيوده ومحفِّزاته في [جرد الجداول](inventory/schema.md). هذا جوهره:

```mermaid
erDiagram
  Student ||--o{ Enrollment : "يلتحق"
  Program ||--o{ Enrollment : ""
  Department ||--o{ Program : ""
  Enrollment ||--o{ TermRegistration : "قيد فصلي"
  Enrollment ||--o{ Charge : "بنود مستحقة"
  Enrollment ||--o{ Permit : "أذونات"
  Permit ||--o{ PermitLine : "بنود الإذن"
  Permit ||--o{ Receipt : "تحصيل"
  Receipt ||--o{ ReceiptPart : "أجزاء بعملاتها"
  Receipt ||--o{ Allocation : "توزيع على البنود"
  Allocation }o--|| Charge : ""
  Receipt ||--o{ MoneyMovement : "حركة خزينة أو بنك"
  CashSession ||--o{ MoneyMovement : ""
  ExpenseRequest ||--o| ExpenseVoucher : "صرف"
  ExpenseVoucher ||--o{ MoneyMovement : ""
  AuditEvent }o--|| User : "من فعل"
```

## ٤. التدفقات الرئيسية

### التحصيل (أهم مسار مالي)

```mermaid
sequenceDiagram
  participant R as المسجل
  participant A as المحاسب
  participant S as الخادم
  participant D as PostgreSQL
  R->>S: إصدار إذن (مفتاح محاولة)
  S->>D: قفل الالتحاق، حساب المتبقي بعد الرصيد، كتابة الإذن + تدقيق
  A->>S: تحصيل الإذن (مفتاح محاولة)
  S->>D: قفل الإذن والخزينة، تحقق الحالة، كتابة الإيصال وأجزائه والتوزيع والحركة + تدقيق
  D-->>S: تثبيت المعاملة أو رفضها كلها
  S-->>A: الإيصال، أو الإيصال نفسه عند إعادة الإرسال بالمفتاح نفسه
```

### العمل دون اتصال

```mermaid
flowchart LR
  Q["قراءة"] -->|ناجحة| K["نسخة على الجهاز"]
  Q -->|الخادم لا يرد| O["وضع الانقطاع"]
  O --> K
  O --> Dr["مسودة قيد أو قائمة طلاب\nبلا أي كتابة مالية"]
  Dr -->|عاد الخادم| Sub["يرسلها الموظف بنفسه\nبمفتاح محاولة"]
```

## ٥. نقاط الضعف

تُكتب بعد اكتمال المراجعة في [تقرير المراجعة](REVIEW_REPORT.md)، المستوى الثاني.
