"""docs/entities_list.md must match MAPPING and the English translation."""
import importlib.util
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "gen_entities.py"


def _generator():
    spec = importlib.util.spec_from_file_location("gen_entities", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_entities_doc_is_up_to_date():
    assert _generator().is_current(), "docs/entities_list.md is out of date: run python scripts/gen_entities.py"
