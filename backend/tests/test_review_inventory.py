"""The review's generated inventories match the code and the migrated schema.

The inventory pages under docs/review/inventory are generated, and the review asks that they
be made again with every change to a route, a command, a table or a state. Three changes
once added routes and left them as they were, and nothing noticed (F-054). This test makes
them again over the test database, which is migrated, and compares.
"""

import importlib.util
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parents[2]
TOOL = ROOT / "docs" / "review" / "tools" / "inventory.py"
SAVED = ROOT / "docs" / "review" / "inventory"
PAGES = ("operations", "schema", "commands", "state_machines", "assumptions")


def _tool() -> ModuleType:
    spec = importlib.util.spec_from_file_location("review_inventory", TOOL)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.django_db
def test_the_inventory_pages_are_as_the_generator_makes_them_now(tmp_path: Path) -> None:
    tool = _tool()
    setattr(tool, "OUT", tmp_path)  # noqa: B010 - a module loaded by path has no declared names
    for page in PAGES:
        getattr(tool, page)()

    made = sorted(path.name for path in tmp_path.glob("*.md"))
    assert made == sorted(path.name for path in SAVED.glob("*.md"))
    stale = [
        name
        for name in made
        if (tmp_path / name).read_text(encoding="utf-8")
        != (SAVED / name).read_text(encoding="utf-8")
    ]
    assert stale == [], (
        "Regenerate the inventory: cd backend && DATABASE_URL=<migrated> "
        "uv run python ../docs/review/tools/inventory.py"
    )
