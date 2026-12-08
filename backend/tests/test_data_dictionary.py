"""The data dictionary in the design names every model, and only fields the model has.

CLAUDE.md asks that a change to the tables update the dictionary in the same change. The
review found it had drifted (F-061): three models unnamed, three names that were no model,
four fields no model had. The review's own tool reads both; this test asks it.
"""

import importlib.util
from pathlib import Path
from types import ModuleType

TOOL = Path(__file__).resolve().parents[2] / "docs" / "review" / "tools" / "dictionary.py"


def _tool() -> ModuleType:
    spec = importlib.util.spec_from_file_location("review_dictionary", TOOL)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_dictionary_names_every_model_and_no_field_a_model_lacks() -> None:
    found = _tool().compare()

    assert found["named"] == found["models"] > 50  # the reading itself works
    assert found["unnamed"] == []
    assert found["no_model"] == []
    assert found["missing"] == {}
