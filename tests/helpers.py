import json
from pathlib import Path

from flugtracker.config import load_config

FIX = Path(__file__).parent / "fixtures"
ROOT = Path(__file__).parent.parent


def fixture(name: str) -> dict:
    return json.loads((FIX / name).read_text(encoding="utf-8"))


def cfg(**overrides):
    """Echte config.toml laden, einzelne Abschnitte überschreiben."""
    c = load_config(ROOT / "config.toml")
    # Alter Plan mit Einzelabfragen; das Preisraster testet test_grid.py
    c.raw["providers"]["primary"] = "serpent"
    c.raw["grid"]["enabled"] = False
    c.raw["trip"]["departure_to"] = c.raw["general"]["end_date"] = "2027-09-13"
    for section, values in overrides.items():
        if isinstance(values, dict):
            c.raw.setdefault(section, {}).update(values)
        else:
            c.raw[section] = values
    return c
