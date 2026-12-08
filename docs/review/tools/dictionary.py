"""The data dictionary in the design, compared with the models as they are.

Phase 7 of docs/05-review-plan.md: "the data dictionary is compared with the actual schema
by a program". The dictionary is the tables under section 4 of docs/01-system-design.md:
a model's name in the first cell, its main fields in backticks in the second.

    cd backend && DJANGO_DEBUG=1 DATABASE_URL=postgres:///<any database> \
        uv run python ../docs/review/tools/dictionary.py

It reads the design and the models, and no row of any table. Three lists come out: models
the dictionary does not name, names in the dictionary that are no model, and fields the
dictionary gives a model that the model does not have. Tables the design marks as not built
are listed apart. backend/tests/test_data_dictionary.py asks the same and fails on any.
"""

import os
import re
import sys
from pathlib import Path
from typing import Any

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


NOT_BUILT = "لم يُبنَ"


def dictionary() -> tuple[dict[str, set[str]], set[str]]:
    """Each name in a table's first cell, with the backticked words of its second.

    A row whose third cell says the table was not built is set apart: the design keeps it
    as what was planned, and no model is expected for it.
    """
    found: dict[str, set[str]] = {}
    unbuilt: set[str] = set()
    for line in section_four().splitlines():
        cells = [cell.strip() for cell in line.split("|")]
        if len(cells) < 4 or not cells[1].startswith("`"):
            continue
        fields = set(re.findall(r"`([a-z_][a-z0-9_]*)`", cells[2]))
        for name in re.findall(r"`([A-Z][A-Za-z]+)`", cells[1]):
            if NOT_BUILT in cells[3]:
                unbuilt.add(name)
                continue
            found.setdefault(name, set()).update(fields)
    return found, unbuilt


def compare() -> dict[str, Any]:
    """The three lists, and the planned tables set apart, for a reader or a test."""
    models = {
        model.__name__: model for model in apps.get_models() if model.__module__.startswith("apps.")
    }
    written, unbuilt = dictionary()
    missing: dict[str, list[str]] = {}
    for name in sorted(set(models) & set(written)):
        model = models[name]
        have = {field.name for field in model._meta.get_fields()}
        have |= {field.attname for field in model._meta.get_fields() if hasattr(field, "attname")}
        have |= {attribute for attribute in dir(model) if not attribute.startswith("_")}
        gone = sorted(written[name] - have)
        if gone:
            missing[f"{model._meta.app_label}.{name}"] = gone
    return {
        "models": len(models),
        "named": len(set(models) & set(written)),
        "unnamed": sorted(
            f"{models[name]._meta.app_label}.{name}" for name in set(models) - set(written)
        ),
        "no_model": sorted(set(written) - set(models)),
        "missing": missing,
        "unbuilt": sorted(unbuilt - set(models)),
    }


def main() -> None:
    found = compare()
    say = sys.stdout.write
    say(f"models: {found['models']}, named in the dictionary: {found['named']}\n")
    for title, key in (
        ("models the dictionary does not name", "unnamed"),
        ("names in the dictionary that are no model", "no_model"),
        ("planned in the dictionary, marked not built", "unbuilt"),
    ):
        names = found[key]
        say(f"\n{title} ({len(names)}):\n")
        for name in names:
            say(f"  {name}\n")
    missing = found["missing"]
    say("\nfields the dictionary gives that the model does not have:\n")
    for name, gone in missing.items():
        say(f"  {name}: {', '.join(gone)}\n")
    say(f"\n{sum(len(gone) for gone in missing.values())} fields\n")


if __name__ == "__main__":
    main()
