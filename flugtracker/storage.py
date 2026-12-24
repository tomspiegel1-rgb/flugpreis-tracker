"""Datenablage als JSON-Dateien im Repo (gut lesbar, git-freundlich).

data/
  offers/YYYY-MM-DD.json   Angebote eines Laufs (die interessantesten je Abfrage), 21 Tage aufbewahrt
  prices.json              Preisreihe je Kombination: [Datum, günstigst, günstigst empfohlen]
  daily.json               Tagesbestwerte je Spur und Ziel (für Diagramme, Vortag, Tiefstwert)
  grid.json                Raster: je Ziel und Datumspaar aktueller Preis, Vorpreis, Tiefstwert
  grid/YYYY-MM-DD.json     Raster-Preise eines Tages (vollständiger Verlauf, wird nicht gelöscht)
  crosscheck.json          Gegencheck-Preise (Travelpayouts) je Tag
  state.json               letzter Lauf, Fehler, verbrauchte Abfragen pro Monat
"""
from __future__ import annotations

import json
import os
import tempfile
from datetime import date, timedelta
from pathlib import Path

from .models import Offer

RETENTION_DAYS = 21


class Store:
    def __init__(self, data_dir: Path):
        self.dir = Path(data_dir)
        (self.dir / "offers").mkdir(parents=True, exist_ok=True)

    # -- Hilfen -------------------------------------------------------------
    def _read(self, name: str, default):
        p = self.dir / name
        if not p.exists():
            return default
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            # Kaputte Datei nicht überschreiben, sondern sichern
            p.rename(p.with_suffix(".broken.json"))
            return default

    def _write(self, name: str, obj, indent: int | None = 1) -> None:
        p = self.dir / name
        p.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=p.parent, suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(obj, fh, ensure_ascii=False, indent=indent, sort_keys=True)
            fh.write("\n")
        os.replace(tmp, p)

    # -- Zustand ------------------------------------------------------------
    def state(self) -> dict:
        return self._read("state.json", {"month_calls": {}, "runs": []})

    def save_state(self, st: dict) -> None:
        st["runs"] = st.get("runs", [])[-60:]
        self._write("state.json", st)

    # -- Angebote -----------------------------------------------------------
    def save_offers(self, day: date, offers: list[Offer]) -> None:
        """Angebote eines Tages speichern. Mehrere Läufe am selben Tag werden zusammengeführt."""
        name = f"offers/{day.isoformat()}.json"
        existing = self._read(name, {"date": day.isoformat(), "offers": []})
        new_keys = {o.query_key for o in offers}
        kept = [o for o in existing["offers"] if o["query_key"] not in new_keys]
        existing["offers"] = kept + [o.to_dict() for o in offers]
        self._write(name, existing, indent=None)

    def offer_days(self) -> list[date]:
        days = []
        for p in sorted((self.dir / "offers").glob("*.json")):
            try:
                days.append(date.fromisoformat(p.stem))
            except ValueError:
                pass
        return days

    def load_offers(self, day: date) -> list[Offer]:
        raw = self._read(f"offers/{day.isoformat()}.json", {"offers": []})
        return [Offer.from_dict(o) for o in raw["offers"]]

    def latest_offers(self, today: date, max_age_days: int = 8) -> dict[str, tuple[date, list[Offer]]]:
        """Je Kombination die zuletzt abgefragten Angebote (höchstens max_age_days alt)."""
        latest: dict[str, tuple[date, list[Offer]]] = {}
        for day in sorted(self.offer_days()):
            if day > today or (today - day).days > max_age_days:
                continue
            by_key: dict[str, list[Offer]] = {}
            for o in self.load_offers(day):
                by_key.setdefault(o.query_key, []).append(o)
            for k, lst in by_key.items():
                latest[k] = (day, lst)  # spätere Tage überschreiben frühere
        return latest

    def prune(self, today: date) -> None:
        for day in self.offer_days():
            if (today - day).days > RETENTION_DAYS:
                (self.dir / "offers" / f"{day.isoformat()}.json").unlink(missing_ok=True)

    # -- Preisreihen --------------------------------------------------------
    def prices(self) -> dict:
        return self._read("prices.json", {})

    def append_prices(self, day: date, offers: list[Offer]) -> None:
        series = self.prices()
        by_key: dict[str, list[Offer]] = {}
        for o in offers:
            by_key.setdefault(o.query_key, []).append(o)
        d = day.isoformat()
        for k, lst in by_key.items():
            any_p = min(o.price_pp for o in lst)
            rec = [o.price_pp for o in lst if o.recommended]
            row = [d, any_p, min(rec) if rec else None]
            obs = [r for r in series.get(k, []) if r[0] != d]
            series[k] = obs + [row]
        self._write("prices.json", series, indent=None)

    # -- Tageswerte ---------------------------------------------------------
    def daily(self) -> dict:
        return self._read("daily.json", {})

    def save_daily(self, day: date, entry: dict) -> None:
        d = self.daily()
        d[day.isoformat()] = entry
        self._write("daily.json", d)

    # -- Preisraster --------------------------------------------------------
    def grid(self) -> dict:
        return self._read("grid.json", {"cells": {}, "jobs": {}})

    def grid_days(self) -> list[date]:
        return sorted(date.fromisoformat(p.stem) for p in (self.dir / "grid").glob("????-??-??.json"))

    def save_grid(self, day: date, prices: dict[str, dict], job_keys: list[str]) -> None:
        """cells[Ziel]["hin|zurück"] = p Preis, d geprüft am, pp/pd vorheriger Preis/Tag, low/ld Tiefstwert."""
        g, today = self.grid(), day.isoformat()
        log = self._read(f"grid/{today}.json", {})
        for dest, cells in prices.items():
            stored = g["cells"].setdefault(dest, {})
            for (dep, ret), price in cells.items():
                key = f"{dep}|{ret}"
                c = stored.get(key, {})
                if c and c["d"] != today:
                    c["pp"], c["pd"] = c["p"], c["d"]
                c["p"], c["d"] = price, today
                if price is not None and (c.get("low") is None or price < c["low"]):
                    c["low"], c["ld"] = price, today
                stored[key] = c
                log.setdefault(dest, {}).setdefault(dep.isoformat(), {})[ret.isoformat()] = price
        g["jobs"].update({k: today for k in job_keys})
        self._write("grid.json", g, indent=None)
        self._write(f"grid/{today}.json", log, indent=None)

    # -- Gegencheck ---------------------------------------------------------
    def crosscheck(self) -> dict:
        return self._read("crosscheck.json", {})

    def save_crosscheck(self, day: date, entry: dict) -> None:
        d = self.crosscheck()
        d[day.isoformat()] = entry
        cutoff = (day - timedelta(days=90)).isoformat()
        d = {k: v for k, v in d.items() if k >= cutoff}
        self._write("crosscheck.json", d)
