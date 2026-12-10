"""Module boundaries read from the source: who points at whose tables, and who writes them.

Phase 10 of docs/05-review-plan.md: "no module writes in another's tables, dependencies
go from the bottom up, no logic in `api` or in `save()`". Read with `ast`, nothing is run.

    python3 docs/review/tools/boundaries.py

Four lists: a `models.py` that imports the models of a module above it; code outside a
module's tests that writes through a model of another module; a write in an `api.py`;
and a `save` or `delete` a model overrides.
"""

# ruff: noqa: T201

import ast
from pathlib import Path

APPS = Path(__file__).resolve().parents[3] / "backend" / "apps"
# The design's table of modules (docs/01-system-design.md §3), bottom first.
ORDER = [
    "kernel",
    "identity",
    "audit",
    "treasury",
    "college",
    "access",
    "students",
    "fees",
    "permits",
    "payments",
    "expenses",
    "certificates",
    "reports",
    "imports",
    "rosters",
]
RANK = {name: index for index, name in enumerate(ORDER)}
WRITES = {
    "create",
    "bulk_create",
    "update",
    "bulk_update",
    "delete",
    "get_or_create",
    "update_or_create",
    "save",
}


def sources(app: Path) -> list[Path]:
    return [
        path
        for path in sorted(app.rglob("*.py"))
        if not {"tests", "migrations"} & set(path.relative_to(app).parts)
    ]


def foreign_models(tree: ast.Module, app: str) -> dict[str, str]:
    """Names this file binds to a model of another module: name → its module."""
    found: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            parts = node.module.split(".")
            if len(parts) >= 3 and parts[0] == "apps" and parts[2] == "models" and parts[1] != app:
                for alias in node.names:
                    found[alias.asname or alias.name] = parts[1]
    return found


def root_name(node: ast.AST) -> str | None:
    while isinstance(node, ast.Attribute | ast.Call):
        node = node.func if isinstance(node, ast.Call) else node.value
    return node.id if isinstance(node, ast.Name) else None


def main() -> None:
    upward: list[str] = []
    across: list[str] = []
    in_api: list[str] = []
    overrides: list[str] = []
    for app in sorted(path for path in APPS.iterdir() if path.is_dir() and path.name in RANK):
        for path in sources(app):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            where = path.relative_to(APPS)
            others = foreign_models(tree, app.name)
            if path.name == "models.py":
                for name, module in sorted(others.items()):
                    if RANK[module] > RANK[app.name]:
                        upward.append(f"{where}: {name} of {module}")
                for node in ast.walk(tree):
                    # A foreign key written as "module.Model" points up without an import.
                    if isinstance(node, ast.Constant) and isinstance(node.value, str):
                        module = node.value.split(".")[0]
                        if (
                            node.value.count(".") == 1
                            and node.value.split(".")[1][:1].isupper()
                            and RANK.get(module, -1) > RANK[app.name]
                        ):
                            upward.append(f"{where}:{node.lineno} \"{node.value}\"")
                    if isinstance(node, ast.FunctionDef) and node.name in ("save", "delete"):
                        overrides.append(f"{where}:{node.lineno} {node.name}")
            for node in ast.walk(tree):
                if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)):
                    continue
                if node.func.attr not in WRITES:
                    continue
                name = root_name(node.func.value)
                if name in others and "objects" in ast.unparse(node.func.value):
                    across.append(
                        f"{where}:{node.lineno} {name}.…{node.func.attr} ({others[name]})"
                    )
                if path.name == "api.py" and (
                    "objects" in ast.unparse(node.func.value) or node.func.attr == "save"
                ):
                    in_api.append(f"{where}:{node.lineno} {ast.unparse(node.func)[:70]}")
    for title, lines in (
        ("models that import the models of a module above them", upward),
        ("writes through another module's model", across),
        ("writes in an api.py", in_api),
        ("save or delete overridden on a model", overrides),
    ):
        print(f"\n{title} ({len(lines)}):")
        for line in lines:
            print(f"  {line}")


if __name__ == "__main__":
    main()
