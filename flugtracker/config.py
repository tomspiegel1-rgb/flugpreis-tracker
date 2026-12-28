"""Konfiguration (config.toml) und Secrets (.env bzw. Umgebungsvariablen)."""
from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

SECRET_NAMES = [
    "SERPENT_API_KEY",
    "SERPAPI_API_KEY",
    "TOOLZERHUB_API_KEY",
    "TRAVELPAYOUTS_TOKEN",
    "TELEGRAM_BOT_TOKEN",
    "TELEGRAM_CHAT_ID",
    "SMTP_HOST",
    "SMTP_PORT",
    "SMTP_USER",
    "SMTP_PASSWORD",
    "EMAIL_TO",
]


def load_dotenv(path: Path | None = None) -> None:
    """Liest eine lokale .env (nur lokal; auf GitHub kommen Secrets als Umgebungsvariablen)."""
    path = path or ROOT / ".env"
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key, value = key.strip(), value.strip().strip('"').strip("'")
        if key and value and key not in os.environ:
            os.environ[key] = value


def secret(name: str) -> str:
    return os.environ.get(name, "").strip()


@dataclass
class Config:
    raw: dict
    path: Path = field(default=ROOT / "config.toml")

    # --- bequeme Zugriffe -------------------------------------------------
    @property
    def general(self) -> dict:
        return self.raw.get("general", {})

    @property
    def trip(self) -> dict:
        return self.raw.get("trip", {})

    @property
    def filters(self) -> dict:
        return self.raw.get("filters", {})

    @property
    def alerts(self) -> dict:
        return self.raw.get("alerts", {})

    @property
    def providers(self) -> dict:
        return self.raw.get("providers", {})

    @property
    def budget(self) -> dict:
        return self.raw.get("budget", {})

    @property
    def free_plan(self) -> bool:
        """Gratis-Modus: SerpApi mit festem Monatskontingent statt Bezahlung pro Abfrage."""
        return self.providers.get("primary") == "serpapi"

    @property
    def schedule(self) -> list[dict]:
        return self.raw.get("schedule", [])

    # --- Preisraster (jede Kombination Hinflug × Rückflug) ------------------
    @property
    def grid(self) -> dict:
        return self.raw.get("grid", {})

    @property
    def grid_on(self) -> bool:
        return bool(self.grid.get("enabled"))

    @property
    def grid_dests(self) -> list[str]:
        return list(self.grid.get("destinations_free" if self.free_plan else "destinations", []))

    def return_days(self) -> list[date]:
        a, b = date.fromisoformat(self.grid["return_from"]), date.fromisoformat(self.grid["return_to"])
        return [date.fromordinal(n) for n in range(a.toordinal(), b.toordinal() + 1)]

    @property
    def stays(self) -> tuple[int, ...]:
        """Erlaubte Reisedauern in Tagen; leer = keine Einschränkung."""
        a, b = self.grid.get("stay_min"), self.grid.get("stay_max")
        return tuple(range(int(a), int(b) + 1)) if a and b else ()

    def country(self, dest: str) -> dict:
        """Für Länder wie "VN": Google-Kennung und Flughäfen; für Flughäfen leer."""
        return self.raw.get("destinations", {}).get("countries", {}).get(dest, {})

    @property
    def track_names(self) -> tuple[str, ...]:
        return ("A",) if self.grid_on else ("A", "B")

    def track(self, name: str) -> dict:
        return self.raw.get(f"track_{name.lower()}", {})

    @property
    def dest_names(self) -> dict:
        return self.raw.get("destinations", {}).get("names", {})

    @property
    def origin(self) -> str:
        return self.trip.get("origin", "FRA")

    @property
    def departure_from(self) -> date:
        return date.fromisoformat(self.trip["departure_from"])

    @property
    def departure_to(self) -> date:
        return date.fromisoformat(self.trip["departure_to"])

    @property
    def end_date(self) -> date:
        return date.fromisoformat(self.general.get("end_date", self.trip["departure_to"]))

    @property
    def travelers(self) -> int:
        return int(self.trip.get("travelers", 2))

    def departure_days(self) -> list[date]:
        days, d = [], self.departure_from
        while d <= self.departure_to:
            days.append(d)
            d = date.fromordinal(d.toordinal() + 1)
        return days


def load_config(path: Path | str | None = None) -> Config:
    path = Path(path) if path else ROOT / "config.toml"
    with open(path, "rb") as fh:
        raw = tomllib.load(fh)
    return Config(raw=raw, path=path)


def from_dict(raw: dict) -> Config:
    return Config(raw=raw)
