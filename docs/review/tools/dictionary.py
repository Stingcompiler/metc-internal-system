"""The data dictionary in the design, compared with the models as they are.

Phase 7 of docs/05-review-plan.md: "the data dictionary is compared with the actual schema
by a program". The dictionary is the tables under section 4 of docs/01-system-design.md:
a model's name in the first cell, its main fields in backticks in the second.

    cd backend && DJANGO_DEBUG=1 DATABASE_URL=postgres:///<any database> \
        uv run python ../docs/review/tools/dictionary.py

It reads the design and the models, and no row of any table. Three lists come out: models
the dictionary does not name, names in the dictionary that are no model, and fields the
dictionary gives a model that the model does not have.
"""

import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "backend"))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
os.environ.setdefault("DJANGO_DEBUG", "1")

import django  # noqa: E402

django.setup()

from django.apps import apps  # noqa: E402

DESIGN = ROOT / "docs" / "01-system-design.md"


def section_four() -> str:
    text = DESIGN.read_text(encoding="utf-8")
    start = text.index("\n## ٤.")
    return text[start : text.index("\n## ٥.", start)]


def dictionary() -> dict[str, set[str]]:
    """Each name in a table's first cell, with the backticked words of its second."""
    found: dict[str, set[str]] = {}
    for line in section_four().splitlines():
        cells = [cell.strip() for cell in line.split("|")]
        if len(cells) < 4 or not cells[1].startswith("`"):
            continue
        fields = set(re.findall(r"`([a-z_][a-z0-9_]*)`", cells[2]))
        for name in re.findall(r"`([A-Z][A-Za-z]+)`", cells[1]):
            found.setdefault(name, set()).update(fields)
    return found


def main() -> None:
    models = {
        model.__name__: model for model in apps.get_models() if model.__module__.startswith("apps.")
    }
    written = dictionary()
    unnamed = sorted(set(models) - set(written))
    no_model = sorted(set(written) - set(models))
    print(f"models: {len(models)}, named in the dictionary: {len(set(models) & set(written))}")
    print(f"\nmodels the dictionary does not name ({len(unnamed)}):")
    for name in unnamed:
        print(f"  {models[name]._meta.app_label}.{name}")
    print(f"\nnames in the dictionary that are no model ({len(no_model)}):")
    for name in no_model:
        print(f"  {name}")
    print("\nfields the dictionary gives that the model does not have:")
    missing = 0
    for name in sorted(set(models) & set(written)):
        model = models[name]
        have = {field.name for field in model._meta.get_fields()}
        have |= {field.attname for field in model._meta.get_fields() if hasattr(field, "attname")}
        have |= {attribute for attribute in dir(model) if not attribute.startswith("_")}
        gone = sorted(written[name] - have)
        if gone:
            missing += len(gone)
            print(f"  {model._meta.app_label}.{name}: {', '.join(gone)}")
    print(f"\n{missing} fields")


if __name__ == "__main__":
    main()
