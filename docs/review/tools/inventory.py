"""The review's inventories, generated from the code and a migrated database.

Phase 0 of docs/05-review-plan.md asks for complete lists that the later phases walk:
every operation and its matrix row, every command and what it locks and writes, every
table with its constraints and triggers, and every state with the commands that set it.
They are generated, so they can be made again after a fix and compared.

    cd backend && DATABASE_URL=postgres:///<a migrated database> \
        uv run python ../docs/review/tools/inventory.py

It reads and writes nothing in the database but its catalogue. The command list is read
from the source by name, without running it: it finds what the code says outright, and
says so where it cannot tell (a write through a related manager, a model held in a variable).
"""

import ast
import os
import re
import sys
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
BACKEND = ROOT / "backend"
OUT = ROOT / "docs" / "review" / "inventory"
sys.path.insert(0, str(BACKEND))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
os.environ.setdefault("DJANGO_DEBUG", "1")

import django  # noqa: E402

django.setup()

import yaml  # noqa: E402
from django.apps import apps as registry  # noqa: E402
from django.db import connection  # noqa: E402
from django.urls import Resolver404, resolve  # noqa: E402

from apps.access import matrix  # noqa: E402

GENERATED = (
    "> هذه الصفحة مولَّدة بـ`docs/review/tools/inventory.py`. لا تُعدَّل باليد، "
    "ويُعاد توليدها بعد كل إصلاح.\n"
)

# The modules whose tables hold money: a write to them is a financial command.
FINANCIAL = ("fees", "payments", "permits", "treasury", "expenses")

APP_NAMES = {
    "access": "الصلاحيات",
    "audit": "التدقيق",
    "certificates": "الشهادات",
    "college": "الكلية",
    "expenses": "المنصرفات",
    "fees": "الاستحقاق والرصيد",
    "identity": "الهوية",
    "imports": "الاستيراد",
    "kernel": "المشترك",
    "payments": "التحصيل",
    "permits": "الأذونات",
    "reports": "التقارير",
    "rosters": "قوائم الطلاب",
    "students": "الطلاب",
    "treasury": "الخزينة والبنوك",
}

PROJECT_MODELS = {
    model.__name__: model for model in registry.get_models() if model.__module__.startswith("apps.")
}


def app_of(model_name: str) -> str:
    return PROJECT_MODELS[model_name]._meta.app_label


def write(name: str, lines: list[str]) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / name).write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")


def cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")


# --------------------------------------------------------------------- operations


def operations() -> dict[str, int]:
    spec = yaml.safe_load((ROOT / "docs" / "openapi.yaml").read_text(encoding="utf-8"))
    rules: dict[tuple[str, str], list[matrix.Rule]] = defaultdict(list)
    for rule in matrix.RULES:
        rules[(rule.route, rule.method)].append(rule)

    rows: list[tuple[str, str, str, str, str, str, str, str]] = []
    by_module: dict[str, int] = defaultdict(int)
    missing: list[str] = []
    writes = with_id = scoped_with_id = 0
    seen: set[tuple[str, str]] = set()
    for path, item in sorted(spec["paths"].items()):
        for method in ("get", "post", "put", "patch", "delete"):
            if method not in item:
                continue
            verb = method.upper()
            module = path.removeprefix("/api/v1/").split("/")[0]
            by_module[module] += 1
            try:
                route = resolve(re.sub(r"{\w+}", "1", path)).url_name or ""
            except Resolver404:
                route = ""
            found = rules.get((route, verb), [])
            seen.add((route, verb))
            if not found:
                missing.append(f"`{verb} {path}`")
            roles: set[str] = set()
            kinds: set[str] = set()
            for rule in found:
                if isinstance(rule.access, str):
                    kinds.add(rule.access)
                else:
                    roles |= rule.access
            if matrix.PUBLIC in kinds:
                who = "بلا دخول"
            elif matrix.SIGNED_IN in kinds:
                who = "كل من دخل"
            else:
                who = "، ".join(f"`{role}`" for role in sorted(roles)) or "—"
            has_id = "{" in path
            scoped = bool(roles & matrix.WORKS_IN_OWN_DEPARTMENTS)
            writes += verb != "GET"
            with_id += has_id
            scoped_with_id += has_id and scoped
            rows.append(
                (
                    module,
                    cell(found[0].action) if found else "—",
                    f"`{verb} {path}`",
                    f"`{route}`" if route else "—",
                    who,
                    "✓" if has_id else "",
                    "✓" if verb != "GET" else "",
                    "✓" if scoped else "",
                )
            )
    unused = sorted(
        f"`{route}` {method}" for (route, method) in rules if (route, method) not in seen
    )

    lines = [
        "# جرد عمليات الواجهة البرمجية",
        "",
        GENERATED,
        "كل عملية في `docs/openapi.yaml` وأمامها سطرها في `backend/apps/access/matrix.py`. "
        "«معرّف» تعني أن المسار يحمل رقم سجل، فهو هدف لمسح الوصول إلى سجل من قسم آخر في المرحلة 4. "
        "«نطاق قسم» تعني أن من يستدعيها دور يعمل داخل أقسامه (`registrar` أو `accountant`).",
        "",
        "## الخلاصة",
        "",
        "| | العدد |",
        "|---|---|",
        f"| العمليات | {len(rows)} |",
        f"| المسارات | {len(spec['paths'])} |",
        f"| عمليات تكتب (غير `GET`) | {writes} |",
        f"| عمليات تحمل معرّفاً في المسار | {with_id} |",
        f"| منها يستدعيها دور بنطاق قسم | {scoped_with_id} |",
        f"| عمليات بلا سطر في المصفوفة | {len(missing)} |",
        f"| أسطر في المصفوفة بلا عملية في العقد | {len(unused)} |",
        "",
    ]
    if missing:
        lines += ["**بلا سطر في المصفوفة:** " + "، ".join(missing), ""]
    if unused:
        lines += ["**أسطر بلا عملية في العقد:** " + "، ".join(unused), ""]
    lines += ["| الوحدة | العمليات |", "|---|---|"]
    lines += [f"| `{module}` | {count} |" for module, count in sorted(by_module.items())]
    lines.append("")
    current = ""
    for row in rows:
        if row[0] != current:
            current = row[0]
            lines += [
                "",
                f"## `{current}`",
                "",
                "| الفعل | العملية | اسم المسار | من يستدعيه | معرّف | يكتب | نطاق قسم |",
                "|---|---|---|---|---|---|---|",
            ]
        lines.append("| " + " | ".join(row[1:]) + " |")
    write("operations.md", lines)
    return {
        "operations": len(rows),
        "paths": len(spec["paths"]),
        "writes": writes,
        "with_id": with_id,
        "scoped_with_id": scoped_with_id,
        "missing": len(missing),
    }


# ------------------------------------------------------------------------- schema


def schema() -> dict[str, int]:
    tables: dict[str, str] = {}
    for model in registry.get_models(include_auto_created=True):
        tables[model._meta.db_table] = (
            model._meta.app_label if model.__module__.startswith("apps.") else "framework"
        )
    with connection.cursor() as cursor:
        cursor.execute(
            "select c.relname from pg_class c join pg_namespace n on n.oid = c.relnamespace "
            "where c.relkind = 'r' and n.nspname = 'public' order by 1"
        )
        existing = [row[0] for row in cursor.fetchall()]
        cursor.execute(
            "select conrelid::regclass::text, conname, contype, pg_get_constraintdef(oid) "
            "from pg_constraint where connamespace = 'public'::regnamespace order by 1, 2"
        )
        constraints = cursor.fetchall()
        cursor.execute(
            "select i.indrelid::regclass::text, i.indexrelid::regclass::text, "
            "pg_get_indexdef(i.indexrelid) from pg_index i "
            "join pg_class c on c.oid = i.indrelid "
            "where i.indisunique and c.relnamespace = 'public'::regnamespace "
            "and not exists (select 1 from pg_constraint k where k.conindid = i.indexrelid) "
            "order by 1, 2"
        )
        unique_indexes = cursor.fetchall()
        cursor.execute(
            "select t.tgrelid::regclass::text, t.tgname, p.proname, pg_get_triggerdef(t.oid) "
            "from pg_trigger t join pg_proc p on p.oid = t.tgfoid "
            "join pg_class c on c.oid = t.tgrelid "
            "where not t.tgisinternal and c.relnamespace = 'public'::regnamespace order by 1, 2"
        )
        triggers = cursor.fetchall()

    kinds = {"c": "check", "u": "unique", "x": "exclusion", "f": "fk", "p": "pk"}
    count: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    details: dict[str, list[str]] = defaultdict(list)
    for table, name, kind, definition in constraints:
        count[table][kinds.get(kind, kind)] += 1
        if kind in ("c", "u", "x"):
            details[table].append(f"`{name}`: `{cell(definition)}`")
    for table, name, definition in unique_indexes:
        count[table]["unique"] += 1
        where = definition.split(" WHERE ", 1)
        columns = definition.split(" USING ", 1)[-1].split(" WHERE ")[0]
        note = f" حيث `{cell(where[1])}`" if len(where) == 2 else ""
        details[table].append(f"`{name}`: فهرس تفرد على `{cell(columns)}`{note}")
    guards: dict[str, list[tuple[str, str, str]]] = defaultdict(list)
    for table, name, function, definition in triggers:
        timing = "BEFORE" if " BEFORE " in definition else "AFTER"
        head = definition.split(" ON ", 1)[0]
        events = [event for event in ("INSERT", "UPDATE", "DELETE", "TRUNCATE") if event in head]
        guards[table].append((name, f"{timing} {'/'.join(events)}", function))

    by_app: dict[str, list[str]] = defaultdict(list)
    for table in existing:
        by_app[tables.get(table, "framework")].append(table)

    total = dict.fromkeys(("check", "unique", "exclusion", "fk"), 0)
    for table in existing:
        for kind in total:
            total[kind] += count[table][kind]
    project = [table for table in existing if tables.get(table, "framework") != "framework"]
    project_total = {kind: sum(count[table][kind] for table in project) for kind in total}
    trigger_total = sum(len(found) for found in guards.values())

    def blocks(table: str, event: str) -> bool:
        return any(event in events for _, events, _ in guards[table])

    lines = [
        "# جرد الجداول وقيودها ومحفِّزاتها",
        "",
        GENERATED,
        "مقروء من فهرس PostgreSQL نفسه بعد تشغيل الهجرات، لا من النماذج: ما هنا هو ما تفرضه "
        "القاعدة فعلاً. فهارس التفرد الجزئية تُعد مع قيود التفرد.",
        "",
        "## الخلاصة",
        "",
        "| | جداول النظام | جداول الإطار |",
        "|---|---|---|",
        f"| الجداول | {len(project)} | {len(existing) - len(project)} |",
    ]
    names = {
        "check": "قيود التحقق",
        "unique": "قيود وفهارس التفرد",
        "exclusion": "قيود الاستبعاد",
        "fk": "المفاتيح الأجنبية",
    }
    for kind, label in names.items():
        lines.append(f"| {label} | {project_total[kind]} | {total[kind] - project_total[kind]} |")
    lines += [
        f"| المحفِّزات | {trigger_total} | 0 |",
        "",
        "## الجداول المالية وما يحرس صفوفها",
        "",
        "✓ تعني أن محفِّزاً يعمل عند الحدث، لا أنه يمنعه: بعضها يتحقق من شرط ويترك الباقي. "
        "المؤكد هو الغياب: جدول بلا محفِّز عند الحذف لا يمنع حذف صفه إلا مفتاح أجنبي يشير إليه. "
        "جدول إعداد بلا محفِّز ليس خطأ بالضرورة. المرحلة 2 تحاول الخرق بأمر SQL على كل جدول.",
        "",
        "| الجدول | عند التعديل | عند الحذف | عند الإضافة |",
        "|---|---|---|---|",
    ]
    for app in FINANCIAL:
        for table in by_app.get(app, []):
            lines.append(
                f"| `{table}` | {'✓' if blocks(table, 'UPDATE') else '—'} | "
                f"{'✓' if blocks(table, 'DELETE') else '—'} | "
                f"{'✓' if blocks(table, 'INSERT') else '—'} |"
            )
    for app in sorted(by_app):
        if app == "framework":
            continue
        lines += [
            "",
            f"## `{app}` {APP_NAMES.get(app, '')}",
            "",
            "| الجدول | تحقق | تفرد | استبعاد | مفاتيح أجنبية | محفِّزات |",
            "|---|---|---|---|---|---|",
        ]
        for table in by_app[app]:
            lines.append(
                f"| `{table}` | {count[table]['check']} | {count[table]['unique']} | "
                f"{count[table]['exclusion']} | {count[table]['fk']} | {len(guards[table])} |"
            )
        for table in by_app[app]:
            if not details[table] and not guards[table]:
                continue
            lines += ["", f"### `{table}`", ""]
            lines += [f"- {entry}" for entry in details[table]]
            lines += [
                f"- محفِّز `{name}`: {events}، ينفّذ `{function}()`"
                for name, events, function in guards[table]
            ]
    lines += ["", "## جداول الإطار", ""]
    lines += [f"- `{table}`" for table in by_app.get("framework", [])]
    write("schema.md", lines)
    return {
        "tables": len(project),
        "framework_tables": len(existing) - len(project),
        "triggers": trigger_total,
        "tables_with_triggers": sum(1 for table in project if guards[table]),
        **{f"{kind}": project_total[kind] for kind in project_total},
    }


# ----------------------------------------------------------------------- commands

WRITE_VERBS = {
    "create",
    "bulk_create",
    "update",
    "bulk_update",
    "delete",
    "get_or_create",
    "update_or_create",
    "save",
}


@dataclass
class Function:
    app: str
    name: str
    line: int
    public: bool
    params: list[str]
    atomic: bool = False
    claims_key: bool = False
    raw_sql: bool = False
    advisory: bool = False
    writes: set[str] = field(default_factory=set)
    unresolved: set[str] = field(default_factory=set)
    locks: set[str] = field(default_factory=set)
    calls: set[tuple[str, str]] = field(default_factory=set)


def chain_root(node: ast.AST) -> tuple[str, list[str]]:
    """The name an attribute/call chain starts from, and the attributes along it."""
    path: list[str] = []
    while True:
        if isinstance(node, ast.Call):
            node = node.func
        elif isinstance(node, ast.Attribute):
            path.append(node.attr)
            node = node.value
        elif isinstance(node, ast.Subscript):
            node = node.value
        elif isinstance(node, ast.Name):
            return node.id, list(reversed(path))
        else:
            return "", list(reversed(path))


def read_module(app: str, path: Path, module_kind: str) -> dict[str, Function]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    aliases: dict[str, str] = {}  # local name -> app whose services it is
    direct: dict[str, tuple[str, str]] = {}  # local name -> (app, function) imported directly
    attempts_names: set[str] = set()
    for node in tree.body:
        if not isinstance(node, ast.ImportFrom) or not node.module:
            continue
        parts = node.module.split(".")
        for name in node.names:
            local = name.asname or name.name
            if len(parts) == 2 and parts[0] == "apps" and name.name == "services":
                aliases[local] = parts[1]
            elif len(parts) == 3 and parts[0] == "apps" and parts[2] == "services":
                direct[local] = (parts[1], name.name)
            elif node.module == "apps.audit" and name.name == "attempts":
                attempts_names.add(local)
    own = {
        node.name for node in tree.body if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)
    }
    found: dict[str, Function] = {}

    def visit(function: ast.FunctionDef | ast.AsyncFunctionDef, label: str) -> None:
        args = function.args
        params = [arg.arg for arg in args.posonlyargs + args.args + args.kwonlyargs]
        info = Function(app, label, function.lineno, not label.startswith("_"), params)
        held: dict[str, str] = {}
        for arg in args.posonlyargs + args.args + args.kwonlyargs:
            if isinstance(arg.annotation, ast.Name) and arg.annotation.id in PROJECT_MODELS:
                held[arg.arg] = arg.annotation.id
        for decorator in function.decorator_list:
            if "atomic" in ast.unparse(decorator):
                info.atomic = True
        for node in ast.walk(function):
            if isinstance(node, ast.With) and any(
                "atomic" in ast.unparse(item.context_expr) for item in node.items
            ):
                info.atomic = True
            if (
                isinstance(node, ast.Constant)
                and isinstance(node.value, str)
                and "pg_advisory" in node.value
            ):
                info.advisory = True
            if isinstance(node, ast.Assign | ast.AnnAssign):
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                value = node.value
                model = ""
                if (
                    isinstance(node, ast.AnnAssign)
                    and isinstance(node.annotation, ast.Name)
                    and node.annotation.id in PROJECT_MODELS
                ):
                    model = node.annotation.id
                if not model and value is not None:
                    root, _ = chain_root(value)
                    if root in PROJECT_MODELS:
                        model = root
                if model:
                    for target in targets:
                        if isinstance(target, ast.Name):
                            held[target.id] = model
        for node in ast.walk(function):
            if not isinstance(node, ast.Call):
                continue
            callee = node.func
            if isinstance(callee, ast.Name):
                if callee.id in own:
                    info.calls.add(
                        (app if module_kind == "services" else f"{app}:{module_kind}", callee.id)
                    )
                elif callee.id in direct:
                    info.calls.add(direct[callee.id])
                continue
            if not isinstance(callee, ast.Attribute):
                continue
            root, path_ = chain_root(callee)
            verb = callee.attr
            if root in aliases and len(path_) == 1:
                info.calls.add((aliases[root], verb))
                continue
            if root in attempts_names and verb == "claim":
                info.claims_key = True
                continue
            if verb == "execute" and "cursor" in ast.unparse(callee).lower():
                info.raw_sql = True
            if verb == "select_for_update" or "select_for_update" in path_:
                info.locks.add(root if root in PROJECT_MODELS else held.get(root, "؟"))
            if verb in WRITE_VERBS:
                if root in PROJECT_MODELS:
                    info.writes.add(f"{root}.{verb}")
                elif root in held and len(path_) == 1:
                    info.writes.add(f"{held[root]}.{verb}")
                elif verb != "update" or "objects" in path_ or "filter" in path_:
                    text = ".".join([root or "؟", *path_])
                    if not text.startswith(("self.", "super.", "cursor.", "os.", "hashlib.")):
                        info.unresolved.add(text)
        found[label] = info

    for node in tree.body:
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            visit(node, node.name)
        elif isinstance(node, ast.ClassDef):
            for inner in node.body:
                if isinstance(inner, ast.FunctionDef | ast.AsyncFunctionDef):
                    visit(inner, f"{node.name}.{inner.name}")
    return found


def commands() -> dict[str, int]:
    services: dict[tuple[str, str], Function] = {}
    elsewhere: dict[str, dict[str, Function]] = {}
    for app_dir in sorted((BACKEND / "apps").iterdir()):
        if not app_dir.is_dir():
            continue
        for path in sorted(app_dir.rglob("*.py")):
            relative = path.relative_to(app_dir)
            if relative.parts[0] in ("tests", "migrations") or path.name.startswith("test_"):
                continue
            kind = "services" if relative.as_posix() == "services.py" else relative.as_posix()
            found = read_module(app_dir.name, path, kind)
            if kind == "services":
                for name, info in found.items():
                    services[(app_dir.name, name)] = info
            else:
                elsewhere[f"apps/{app_dir.name}/{relative.as_posix()}"] = found

    # Functions the API, a management command or another module calls by name.
    entered: dict[tuple[str, str], set[str]] = defaultdict(set)
    for file, found in elsewhere.items():
        for info in found.values():
            for callee in info.calls:
                if callee in services:
                    entered[callee].add(file)

    memo: dict[tuple[str, str], dict[str, set[str] | bool]] = {}

    def closure(key: tuple[str, str], trail: tuple[tuple[str, str], ...] = ()) -> dict:
        if key in memo:
            return memo[key]
        info = services[key]
        total = {
            "writes": set(info.writes),
            "unresolved": set(info.unresolved),
            "locks": set(info.locks),
            "advisory": info.advisory,
            "key": info.claims_key,
            "sql": info.raw_sql,
        }
        for callee in info.calls:
            if callee in services and callee not in trail and callee != key:
                below = closure(callee, (*trail, key))
                for name in ("writes", "unresolved", "locks"):
                    total[name] |= below[name]
                for name in ("advisory", "key", "sql"):
                    total[name] = total[name] or below[name]
        if not trail:
            memo[key] = total
        return total

    def models_written(total: dict) -> dict[str, set[str]]:
        grouped: dict[str, set[str]] = defaultdict(set)
        for entry in total["writes"]:
            grouped[entry.split(".")[0]].add(entry.split(".")[1])
        return grouped

    lines = [
        "# جرد الأوامر: ما يكتبه كل أمر، وما يقفله، وهل يحمل مفتاح محاولة",
        "",
        GENERATED,
        "مقروء من نص `services.py` في كل وحدة دون تشغيله. الأمر هنا دالة عامة تكتب في جدول، "
        "مباشرة أو عبر ما تناديه من دوال الأوامر. الأعمدة تجمع ما في الدالة وما تحتها:",
        "",
        "- **معاملة:** على الدالة نفسها `transaction.atomic`. الفارغ لا يعني غيابها: "
        "قد تفتحها الدالة المنادية.",
        "- **مفتاح:** تنادي `attempts.claim` هي أو ما تحتها. "
        "«معطى» تعني أنها تستقبل `attempt_key`.",
        "- **أقفال:** النماذج التي يُنادى عليها `select_for_update`، و«استشاري» لقفل `pg_advisory`.",
        "- **تدقيق:** تكتب صفاً في `AuditEvent`.",
        "- **يكتب في:** النماذج بأسمائها. **الغامق مالي.** «؟» كتابة لم يُعرف نموذجها من النص "
        "(عبر علاقة أو متغير)، وتُقرأ باليد في المرحلة 2.",
        "",
    ]
    flagged_key: list[str] = []
    flagged_audit: list[str] = []
    flagged_atomic: list[str] = []
    totals = {"commands": 0, "financial": 0, "entered": 0}
    per_app: dict[str, list[str]] = defaultdict(list)
    for key in sorted(services):
        info = services[key]
        if not info.public or "." in info.name:
            continue
        total = closure(key)
        grouped = models_written(total)
        if not grouped and not total["unresolved"] and not total["sql"]:
            continue
        totals["commands"] += 1
        money = sorted(name for name in grouped if app_of(name) in FINANCIAL)
        audited = "AuditEvent" in grouped
        is_entry = key in entered
        totals["entered"] += is_entry
        totals["financial"] += bool(money)
        gets_key = "attempt_key" in info.params
        key_text = "✓" if total["key"] else ""
        if gets_key and not total["key"]:
            key_text = "معطى ولا يُطالَب به"
        locks = sorted(total["locks"])
        if total["advisory"]:
            locks.append("استشاري")
        written = [f"**{name}**" if name in money else name for name in sorted(grouped)]
        if total["unresolved"]:
            written.append("؟ " + "، ".join(f"`{entry}`" for entry in sorted(total["unresolved"])))
        if total["sql"]:
            written.append("SQL مباشر")
        per_app[key[0]].append(
            f"| `{info.name}` | {'✓' if info.atomic else ''} | {key_text} | "
            f"{'، '.join(locks)} | {'✓' if audited else ''} | {'✓' if is_entry else ''} | "
            f"{'، '.join(written)} |"
        )
        label = f"`{key[0]}.{info.name}`"
        if is_entry and money and not total["key"]:
            flagged_key.append(f"{label} يكتب في {'، '.join(money)}")
        if is_entry and grouped and not audited:
            flagged_audit.append(f"{label} يكتب في {'، '.join(sorted(grouped))}")
        if is_entry and grouped and not info.atomic:
            flagged_atomic.append(label)

    lines += [
        "## الخلاصة",
        "",
        "| | العدد |",
        "|---|---|",
        f"| الأوامر (دوال عامة تكتب) | {totals['commands']} |",
        f"| منها تكتب في جدول مالي | {totals['financial']} |",
        f"| منها يناديها ملف خارج `services.py` (واجهة أو أمر إدارة) | {totals['entered']} |",
        f"| أوامر مالية يناديها الخارج بلا مفتاح محاولة | {len(flagged_key)} |",
        f"| أوامر يناديها الخارج وتكتب بلا تدقيق | {len(flagged_audit)} |",
        f"| أوامر يناديها الخارج وتكتب بلا معاملة على الدالة | {len(flagged_atomic)} |",
        "",
        "الأسطر الثلاثة الأخيرة **مرشحات للفحص لا ملاحظات**: القراءة بالاسم لا ترى معاملة "
        "تفتحها الواجهة، ولا مفتاحاً يُطالَب به في مكان آخر. كل مرشح يُقرأ باليد في المرحلتين 2 و3.",
        "",
        "### أوامر مالية يناديها الخارج بلا مفتاح محاولة",
        "",
    ]
    lines += [f"- {entry}" for entry in flagged_key] or ["لا شيء."]
    lines += ["", "### أوامر يناديها الخارج وتكتب بلا تدقيق", ""]
    lines += [f"- {entry}" for entry in flagged_audit] or ["لا شيء."]
    lines += ["", "### أوامر يناديها الخارج وتكتب بلا معاملة على الدالة", ""]
    lines += ["، ".join(flagged_atomic) if flagged_atomic else "لا شيء."]
    for app in sorted(per_app):
        lines += [
            "",
            f"## `{app}` {APP_NAMES.get(app, '')}",
            "",
            "| الأمر | معاملة | مفتاح | أقفال | تدقيق | يناديه الخارج | يكتب في |",
            "|---|---|---|---|---|---|---|",
            *per_app[app],
        ]

    # Writes that do not go through a command at all.
    outside: list[str] = []
    outside_money = 0
    for file in sorted(elsewhere):
        for info in elsewhere[file].values():
            names = sorted(info.writes)
            if not names and not info.raw_sql:
                continue
            money = [name for name in names if app_of(name.split(".")[0]) in FINANCIAL]
            outside_money += bool(money)
            shown = [f"**{name}**" if name in money else name for name in names]
            if info.raw_sql:
                shown.append("SQL مباشر")
            outside.append(f"| `{file}` | `{info.name}` | {'، '.join(shown)} |")
    lines += [
        "",
        "## كتابة خارج طبقة الأوامر",
        "",
        "كل كتابة في نموذج تقع في ملف غير `services.py` (عدا الاختبارات والهجرات). القاعدة: "
        "لا كتابة في جداول مالية خارج `services`. الغامق مالي، ويُقرأ كل سطر منه في المرحلة 2: "
        "بعضه بذر بيانات اصطناعية أو أمر إدارة، وهذا مقبول إن لم يبلغه مسار.",
        "",
        "| الملف | الدالة | يكتب |",
        "|---|---|---|",
        *outside,
    ]
    write("commands.md", lines)
    return {
        **totals,
        "no_key": len(flagged_key),
        "no_audit": len(flagged_audit),
        "no_atomic": len(flagged_atomic),
        "outside": len(outside),
        "outside_money": outside_money,
    }


# ------------------------------------------------------------------ state machines

# The state fields, and the prefix their states carry in the interface's status guide.
MACHINES: list[tuple[str, str, str, str]] = [
    ("Enrollment", "admin_status", "enrollment", "الحالة الإدارية للالتحاق"),
    ("Enrollment", "docs_status", "", "مستندات القبول"),
    ("TermRegistration", "academic_decision", "registration", "القرار الأكاديمي للقيد"),
    ("TermRegistration", "payment_status", "payment", "سداد الفصل"),
    ("StatusDecision", "state", "decision", "قرار الحالة"),
    ("Permit", "status", "permit", "الإذن"),
    ("PermitBatch", "status", "batch", "الإصدار الجماعي"),
    ("EmergencyReceipt", "outcome", "paper", "إيصال الطوارئ"),
    ("CashSession", "status", "cash", "جلسة الخزينة"),
    ("AcademicYear", "status", "year", "العام"),
    ("ExpenseRequest", "status", "expenseRequest", "طلب الصرف"),
    ("CertificateRequest", "status", "certificate", "طلب الشهادة"),
    ("ImportBatch", "status", "import", "دفعة الاستيراد"),
    ("Roster", "status", "roster", "قائمة الطلاب"),
    ("RosterRow", "outcome", "rosterRow", "سطر قائمة الطلاب"),
    ("RoleGrantRequest", "status", "grant", "طلب التكليف"),
    ("PriorPayment", "status", "priorPayment", "السداد السابق للنظام"),
]


def state_machines() -> dict[str, int]:
    guide = set(
        re.findall(
            r'^\s+"([\w.]+)":',
            (ROOT / "frontend/src/design/status.ts").read_text(encoding="utf-8"),
            re.MULTILINE,
        )
    )
    # Where the code names a state: `Permit.Status.COLLECTED`, or `Status.COLLECTED` where the
    # module says `Status = Permit.Status`. By function, or at the module's own level (a table).
    mentions: dict[tuple[str, str], set[str]] = defaultdict(set)
    enum_of: dict[tuple[str, str], tuple[str, str]] = {}
    for model, name, _, _ in MACHINES:
        choices = {value for value, _ in PROJECT_MODELS[model]._meta.get_field(name).choices or []}
        for attribute in vars(PROJECT_MODELS[model]).values():
            if (
                isinstance(attribute, type)
                and hasattr(attribute, "values")
                and set(attribute.values) == choices
            ):
                for member in attribute:
                    enum_of[(f"{model}.{attribute.__name__}", member.name)] = (
                        f"{model}.{name}",
                        member.value,
                    )
    owners = {owner for owner, _ in enum_of}
    for path in sorted((BACKEND / "apps").rglob("*.py")):
        relative = path.relative_to(BACKEND / "apps")
        if len(relative.parts) < 2 or {"tests", "migrations"} & set(relative.parts):
            continue
        if path.name == "models.py":
            continue
        if path.name.startswith("test_"):
            continue
        app = relative.parts[0]
        tree = ast.parse(path.read_text(encoding="utf-8"))
        alias: dict[str, str] = {}
        for node in tree.body:
            if isinstance(node, ast.Assign) and len(node.targets) == 1:
                target = node.targets[0]
                text = ast.unparse(node.value)
                if isinstance(target, ast.Name) and text in owners:
                    alias[target.id] = text

        def scan(node: ast.AST, where: str, alias: dict[str, str] = alias) -> None:
            for inner in ast.walk(node):
                if not isinstance(inner, ast.Attribute):
                    continue
                owner, _, member = ast.unparse(inner).rpartition(".")
                owner = alias.get(owner, ".".join(owner.split(".")[-2:]))
                hit = enum_of.get((owner, member))
                if hit:
                    mentions[hit].add(where)

        file = relative.as_posix()
        for node in tree.body:
            if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
                scan(
                    node,
                    f"`{app}.{node.name}`"
                    if path.name == "services.py"
                    else f"`{file}:{node.name}`",
                )
            elif isinstance(node, ast.ClassDef):
                scan(node, f"`{file}:{node.name}`")
            else:
                scan(node, f"جدول في `{file}`")

    lines = [
        "# جرد آلات الحالة",
        "",
        GENERATED,
        "كل حقل حالة في النماذج، وقيمه، وأين يذكر الكود كل قيمة باسمها خارج تعريفها "
        "(دالة أمر، صنف في الواجهة البرمجية، أو جدول في مستوى الوحدة)، وهل للحالة سطر في "
        "دليل الحالات `frontend/src/design/status.ts`.",
        "",
        "الذكر لا يفرّق بين كتابة الحالة وقراءتها: هذه قائمة الأماكن التي تمر عليها المرحلة 5 "
        "حين تبني جدول كل حالة × كل أمر. حالة لا يذكرها شيء لا يبلغها أمر باسمها، وتُفحص أولاً.",
        "",
    ]
    states = unnamed = unguided = 0
    for model, name, prefix, title in MACHINES:
        owner = PROJECT_MODELS[model]
        choices = owner._meta.get_field(name).choices or []
        lines += [
            f"## {title}: `{owner._meta.label}.{name}`",
            "",
            "| الحالة | الاسم | أين تُذكر | في دليل الحالات |",
            "|---|---|---|---|",
        ]
        for value, label in choices:
            states += 1
            found = sorted(mentions.get((f"{model}.{name}", value), set()))
            unnamed += not found
            in_guide = "—" if not prefix else ("✓" if f"{prefix}.{value}" in guide else "**لا**")
            unguided += in_guide == "**لا**"
            lines.append(
                f"| `{value}` | {label} | {'، '.join(found) or '**لا يذكرها شيء**'} | {in_guide} |"
            )
        if prefix:
            extra = sorted(
                key.split(".", 1)[1]
                for key in guide
                if key.startswith(prefix + ".")
                and key.split(".", 1)[1] not in {value for value, _ in choices}
            )
            if extra:
                lines += [
                    "",
                    "في دليل الحالات وليست قيمة في الحقل (مشتقة أو من مصدر آخر): "
                    + "، ".join(f"`{value}`" for value in extra),
                ]
        lines.append("")
    prefixes = {prefix for _, _, prefix, _ in MACHINES if prefix}
    other = sorted(key for key in guide if key.split(".")[0] not in prefixes)
    lines += [
        "## في دليل الحالات ولا حقل حالة يقابلها",
        "",
        "حالات يشتقها الخادم أو الواجهة من حقول أخرى (حساب نشط، تفويض نافذ، وما يماثلهما).",
        "",
        "، ".join(f"`{key}`" for key in other),
    ]
    lines[6:6] = [
        "## الخلاصة",
        "",
        "| | العدد |",
        "|---|---|",
        f"| حقول الحالة | {len(MACHINES)} |",
        f"| الحالات | {states} |",
        f"| حالات لا يذكرها شيء خارج تعريفها | {unnamed} |",
        f"| حالات لها بادئة في الدليل وليست فيه | {unguided} |",
        f"| مفاتيح في الدليل بلا حقل حالة | {len(other)} |",
        "",
    ]
    write("state-machines.md", lines)
    return {"machines": len(MACHINES), "states": states, "unnamed": unnamed, "unguided": unguided}


# -------------------------------------------------------------------- assumptions

MARKS = (
    ("**مبني على الافتراض", "مبني على افتراض"),
    ("**مبني على الخطة", "مبني على الخطة"),
    ("**قرار المطوّر", "حسمه المطوّر"),
    ("**ينتظر", "ينتظر قراراً"),
    ("**مفتوح", "مفتوح، غير مبني"),
)


def table_after(path: Path, heading: str) -> list[list[str]]:
    """The rows of the first table under a heading, without its header."""
    rows: list[list[str]] = []
    inside = False
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("## "):
            inside = line.startswith(heading)
            continue
        if inside and line.startswith("|"):
            rows.append([part.strip() for part in line.strip().strip("|").split(" | ")])
        elif inside and rows:
            break
    return rows[2:]


def assumptions() -> dict[str, int]:
    design = table_after(ROOT / "docs" / "01-system-design.md", "## ١٥.")
    plan = table_after(ROOT / "METC-Build-Plan.md", "## ١٥.")
    counts: dict[str, int] = defaultdict(int)
    body: list[str] = []
    for number, row in enumerate(design, start=1):
        decision, where, assumed = row[0], row[1], " | ".join(row[2:])
        state = next((name for mark, name in MARKS if assumed.startswith(mark)), "بلا وسم")
        counts[state] += 1
        body.append(f"| A-{number:03d} | {decision} | {where} | {state} |")
    lines = [
        "# جرد الافتراضات والقرارات المفتوحة",
        "",
        GENERATED,
        "كل سطر في القسم 15 من [تصميم النظام](../../01-system-design.md) برقم ثابت يُشار به إليه، "
        "وحاله كما يسمّيه التصميم. نص الافتراض نفسه يُقرأ هناك. المرحلة 11 تصنّف كل رقم: "
        "يمنع التشغيل، يُحسم في التجربة، أو يحتمل الانتظار.",
        "",
        "## الخلاصة",
        "",
        "| الحال | العدد |",
        "|---|---|",
        *[f"| {state} | {count} |" for state, count in sorted(counts.items(), key=lambda x: -x[1])],
        f"| **المجموع** | **{len(design)}** |",
        "",
        "## افتراضات التصميم",
        "",
        "| الرقم | القرار | أين يظهر في التصميم | الحال |",
        "|---|---|---|---|",
        *body,
        "",
        "## القرارات التي تسبق الاعتماد في خطة البناء",
        "",
        "القسم 15 من [خطة البناء](../../../METC-Build-Plan.md). "
        "كل قرار هنا تتفرع عنه افتراضات أعلاه.",
        "",
        "| الرقم | القرار | من يحسمه |",
        "|---|---|---|",
        *[f"| P-{number:02d} | {row[0]} | {row[-1]} |" for number, row in enumerate(plan, start=1)],
    ]
    write("assumptions.md", lines)
    return {"design": len(design), "plan": len(plan), **counts}


if __name__ == "__main__":
    for title, run in (
        ("operations", operations),
        ("schema", schema),
        ("commands", commands),
        ("state machines", state_machines),
        ("assumptions", assumptions),
    ):
        sys.stdout.write(f"{title}: {run()}\n")
