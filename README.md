# النظام الداخلي لكلية الشرق الأوسط التكنولوجية

التسجيل، مالية الطلاب، الخزينة، المنصرفات، وطلبات الشهادات.

- [خطة البناء](METC-Build-Plan.md): ماذا يفعل النظام، وهي المرجع عند أي تعارض.
- [تصميم النظام](docs/01-system-design.md) · [نظام التصميم](docs/02-design-system.md) · [الأدوات](docs/03-tooling.md)
- [تعليمات العمل](CLAUDE.md): دورة البناء والفحص والدمج لكل مرحلة.

## التشغيل محلياً

المتطلبات: PostgreSQL تعمل محلياً، و`uv` و`pnpm`. نسختا Python وNode في `.python-version` و`.node-version`.

| الأمر | ما يفعله |
|---|---|
| `make setup` | يثبّت الاعتماديات وينشئ قاعدة `metc_dev` ويطبّق الهجرات |
| `make dev` | يشغّل الخادم على المنفذ 8000 والواجهة على 5173 |
| `make check` | التنسيق والفحص والأنواع والهجرات وإعدادات الإنتاج |
| `make test` | اختبارات الخادم والواجهة |
| `make build` | يبني الواجهة للإنتاج |
| `make openapi` | يعيد توليد عقد الواجهة البرمجية `docs/openapi.yaml` بعد تغيير أي مسار |

**حسابا البداية.** بعد `make setup` لأول مرة:

```bash
cd backend && uv run python manage.py bootstrap_access --admin-email <بريد> --admin-name "<اسم>" --approver-email <بريد> --approver-name "<اسم>"
```

ثم يضع كلٌّ منهما كلمة مروره بـ`uv run python manage.py changepassword <بريده>`.

قاعدة البيانات تُحدَّد بالمتغير `DATABASE_URL`، وافتراضها محلياً `postgres:///metc_dev`.
