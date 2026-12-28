"""Preisraster: JEDE Kombination aus Hinflugtag × Rückflugtag je Ziel.

Eine Abfrage liefert viele Datumspaare auf einmal. Zuschnitt je nach Datenquelle:
  "7x7"  7 Hinflug- × 7 Rückflugtage (Toolzer Hub)  → 15×15 = 9 Abfragen je Ziel
  "stay" 1 Reisedauer × alle Hinflugtage (SerpApi)  → 14 bis 21 Tage = 8 Abfragen je Ziel
  "row"  1 Hinflugtag × alle Rückflugtage (SerpApi, ohne Einschränkung der Reisedauer) → 15 je Ziel
"""
from __future__ import annotations

import calendar
import logging
import math
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import date, timedelta

from .config import Config
from .http import ApiError
from .models import Query
from .providers.base import flights_link

log = logging.getLogger("flugtracker")
FATAL_STATUS = {401, 402, 403}


@dataclass(frozen=True)
class GridJob:
    dest: str
    deps: tuple[date, ...]
    rets: tuple[date, ...]
    stays: tuple[int, ...] = ()   # leer = jede Reisedauer

    @property
    def key(self) -> str:
        if len(self.stays) == 1:
            return f"{self.dest}|{self.stays[0]} Tage"
        return f"{self.dest}|{self.deps[0]}|{self.deps[-1]}|{self.rets[0]}|{self.rets[-1]}"

    def pairs(self) -> list[tuple[date, date]]:
        return [(d, r) for d in self.deps for r in self.rets
                if r > d and (not self.stays or (r - d).days in self.stays)]


def style(cfg: Config) -> str:
    if not cfg.free_plan:
        return "7x7"
    return "stay" if 0 < len(cfg.stays) <= len(cfg.departure_days()) else "row"


def _windows(days: list[date], size: int) -> list[tuple[date, ...]]:
    """Tage in Fenster schneiden; das letzte wird ans Ende geschoben, damit keins übersteht."""
    if len(days) <= size:
        return [tuple(days)]
    starts = list(range(0, len(days) - size, size)) + [len(days) - size]
    return [tuple(days[s:s + size]) for s in starts]


def all_jobs(cfg: Config) -> list[GridJob]:
    deps, rets = cfg.departure_days(), cfg.return_days()
    if style(cfg) == "stay":
        jobs = [GridJob(dest, tuple(deps), tuple(rets), (n,)) for n in cfg.stays for dest in cfg.grid_dests]
        return [j for j in jobs if j.pairs()]
    dep_parts = _windows(deps, 7) if style(cfg) == "7x7" else [(d,) for d in deps]
    ret_parts = _windows(rets, 7) if style(cfg) == "7x7" else [tuple(rets)]
    jobs = [GridJob(dest, d, r, cfg.stays) for d in dep_parts for r in ret_parts for dest in cfg.grid_dests]
    return [j for j in jobs if j.pairs()]


def all_pairs(cfg: Config) -> list[tuple[str, date, date]]:
    return [(dest, d, r) for dest in cfg.grid_dests for d in cfg.departure_days()
            for r in cfg.return_days() if r > d and (not cfg.stays or (r - d).days in cfg.stays)]


def detail_count(cfg: Config) -> int:
    return int(cfg.grid.get("details_per_day_free" if cfg.free_plan else "details_per_day", 1))


def detail_calls(cfg: Config) -> int:
    """Gratis: nur die Suche. Sonst: Suche + Rückflug + Buchungsanbieter."""
    return detail_count(cfg) * (1 if cfg.free_plan else 3)


@dataclass
class GridPlan:
    jobs: list[GridJob]
    skipped: int
    allowed_calls: int
    reason: str = ""


def free_per_day(cfg: Config) -> int:
    return int(cfg.budget.get("serpapi_calls_per_day", 7))


def calls_used(cfg: Config, state: dict, day: date) -> int:
    """Verbrauch, der auf das Kontingent zählt. Gratis: die letzten 31 Tage, denn der Abrechnungsmonat
    des Anbieters muss nicht am 1. beginnen. Sonst: der laufende Kalendermonat."""
    if not cfg.free_plan:
        return int(state.get("month_calls", {}).get(day.strftime("%Y-%m"), 0))
    since = (day - timedelta(days=30)).isoformat()
    return sum(n for d, n in state.get("day_calls", {}).items() if d >= since)


def plan_grid(cfg: Config, day: date, used: int, checked: dict[str, str],
              quota: tuple[int, int] | None = None) -> GridPlan:
    """Was heute dran ist – die am längsten nicht geprüften Teile zuerst, nie über das Kontingent.
    quota = (echte Restabfragen, Tage bis zum neuen Kontingent) laut Anbieter, sonst zählt die eigene Statistik."""
    from .planner import monthly_call_cap
    days_left = calendar.monthrange(day.year, day.month)[1] - day.day + 1
    left = max(0, monthly_call_cap(cfg) - used)
    if quota:
        left = max(0, quota[0])
    jobs = sorted(all_jobs(cfg), key=lambda j: checked.get(j.key, ""))
    if cfg.free_plan:
        # Zweiter Lauf am selben Tag: nur nachholen, was heute noch fehlt
        jobs = [j for j in jobs if checked.get(j.key) != day.isoformat()] or jobs
        # Beim allerersten Lauf einmal alles, danach gleichmäßig
        allowed = min(left, free_per_day(cfg) if checked else len(jobs) + detail_calls(cfg))
        if quota and checked:
            allowed = min(allowed, math.ceil(left / max(1, quota[1])))  # lieber täglich 7 von 8 als am Ende gar nichts
            # Noch nie geprüfte Teile sofort holen, sonst fehlen ihre Preise ganz
            allowed = max(allowed, min(left, free_per_day(cfg), sum(j.key not in checked for j in jobs)))
    else:
        allowed = left // days_left
    chosen = jobs[:max(0, allowed - detail_calls(cfg))]
    skipped = len(jobs) - len(chosen)
    reason = ""
    if skipped and not cfg.free_plan:
        reason = f"Budget: {skipped} von {len(jobs)} Rasterabfragen heute ausgelassen."
    if not chosen:
        reason = "Das Gratis-Kontingent ist aufgebraucht, neue Preise gibt es wieder nach dem Monatswechsel bei SerpApi."
    return GridPlan(chosen, skipped, allowed, reason)


def scan(provider, jobs: list[GridJob], cfg: Config, errors: list[str]):
    """Alle Rasterabfragen ausführen. → ({Ziel: {(hin, zurück): Preis|None}}, erledigte Jobs, Abbruchgrund)"""
    from .scoring import plausible
    prices: dict[str, dict] = {}
    done: list[GridJob] = []
    fatal, failed = None, 0
    pool = ThreadPoolExecutor(max_workers=int(cfg.grid.get("parallel", 3)))
    futures = {pool.submit(provider.grid, j): j for j in jobs}
    try:
        for fut in as_completed(futures):
            job = futures[fut]
            try:
                got = fut.result()
            except ApiError as e:
                errors.append(f"Raster {job.key}: {e}")
                failed += 1
                if e.status in FATAL_STATUS:
                    fatal = f"API verweigert den Zugriff (HTTP {e.status}) – Key oder Guthaben prüfen."
                elif failed >= 8 and not done:
                    fatal = "8 Abfragen hintereinander fehlgeschlagen – API vermutlich gestört."
                if fatal:
                    break
                continue
            done.append(job)
            cells = prices.setdefault(job.dest, {})
            for pair in job.pairs():
                p = got.get(pair)
                cells[pair] = p if plausible(p, cfg) else None
    finally:
        pool.shutdown(wait=True, cancel_futures=True)
    return prices, done, fatal


def pick_details(cfg: Config, prices: dict[str, dict]) -> list[Query]:
    """Für welche Kombinationen die echten Flüge gesucht werden: günstigste je Ziel, dann die nächsten."""
    ranked = sorted((p, dest, pair) for dest, cells in prices.items() for pair, p in cells.items() if p)
    n = detail_count(cfg)
    first, rest, seen = [], [], set()
    for item in ranked:
        (rest if item[1] in seen else first).append(item)
        seen.add(item[1])
    return [Query("A", "roundtrip", cfg.origin, dest, dest, d, r, group="Detailsuche", priority=0)
            for _, dest, (d, r) in (first + rest)[:n]]


def cell_key(dest: str, dep: str, ret: str) -> str:
    """Gleicher Schlüssel wie Query.key, damit Raster und Angebote zusammenpassen."""
    return f"A|roundtrip|{dest}|{dest}|{dep}|{ret}"


def budget_rows(cfg: Config) -> list[dict]:
    from .planner import DAYS_PER_MONTH, monthly_call_cap
    jobs = all_jobs(cfg)
    per_day = free_per_day(cfg) if cfg.free_plan else monthly_call_cap(cfg) // 31
    room = max(1, per_day - detail_calls(cfg))
    every = max(1, math.ceil(len(jobs) / room))
    rows = []
    for dest in cfg.grid_dests:
        n = sum(j.dest == dest for j in jobs)
        combos = sum(p[0] == dest for p in all_pairs(cfg))
        rows.append({"name": f"Raster {dest}: {n} Abfragen", "priority": 1, "combos": combos,
                     "every_days": every, "per_day": n / every, "per_month": n / every * DAYS_PER_MONTH})
    d = detail_calls(cfg)
    if d:
        rows.append({"name": "Detailsuche für die günstigsten Kombinationen", "priority": 0, "combos": detail_count(cfg),
                     "every_days": 1, "per_day": d, "per_month": d * DAYS_PER_MONTH})
    return rows


# ---------------------------------------------------------------------------
#  Auswertung für Dashboard und Nachricht
# ---------------------------------------------------------------------------

def grid_view(store, cfg: Config, today: date) -> dict:
    raw = store.grid()
    cells = {}
    best_list = []
    fresh = 0
    wanted = {(dest, d.isoformat(), r.isoformat()) for dest, d, r in all_pairs(cfg)}
    for dest, d, r in sorted(wanted):
        c = raw.get("cells", {}).get(dest, {}).get(f"{d}|{r}")
        if not c or c["d"] > today.isoformat():
            continue
        age = (today - date.fromisoformat(c["d"])).days
        fresh += age == 0
        cells.setdefault(dest, {})[f"{d}|{r}"] = {"p": c["p"], "age": age, "prev": c.get("pp"),
                                                  "prev_date": c.get("pd"), "low": c.get("low"), "low_date": c.get("ld"), "link": flights_link(cfg, dest, d, r)}
        if c["p"]:
            best_list.append({"key": cell_key(dest, d, r), "dest": dest, "dep_date": d, "ret_date": r,
                              "stay": (date.fromisoformat(r) - date.fromisoformat(d)).days,
                              "price_pp": c["p"], "age_days": age, "prev": c.get("pp")})
    best_list.sort(key=lambda x: (x["price_pp"], x["dep_date"], x["ret_date"]))
    return {"cells": cells, "deps": [d.isoformat() for d in cfg.departure_days()],
            "rets": [r.isoformat() for r in cfg.return_days()], "dests": cfg.grid_dests,
            "stays": list(cfg.stays), "total": len(wanted), "checked": sum(len(v) for v in cells.values()), "fresh": fresh,
            "top": best_list[:15]}


def grid_movers(gv: dict, limit: int = 12) -> list[dict]:
    out = []
    for dest, cells in gv["cells"].items():
        for key, c in cells.items():
            if c["age"] or not c["p"] or not c["prev"]:
                continue
            d, r = key.split("|")
            diff = c["p"] - c["prev"]
            if abs(diff) < 1:
                continue
            out.append({"key": cell_key(dest, d, r), "route": f"FRA ⇄ {dest}", "track": "A", "dest": dest,
                        "dep_date": d, "ret_date": r,
                        "stay": (date.fromisoformat(r) - date.fromisoformat(d)).days,
                        "now": c["p"], "before": c["prev"], "before_date": c["prev_date"],
                        "delta": round(diff, 2), "pct": round(diff / c["prev"] * 100, 1), "recommended": True})
    out.sort(key=lambda m: abs(m["pct"]), reverse=True)
    return out[:limit] if limit else out


def grid_alerts(cfg: Config, gv: dict) -> list[str]:
    threshold = float(cfg.alerts.get("threshold_eur_pp", 600))
    drop = float(cfg.alerts.get("drop_percent", 8))

    def short(iso):
        return f"{iso[8:10]}.{iso[5:7]}."
    msgs = []
    cheap = [t for t in gv["top"] if t["price_pp"] < threshold and t["age_days"] == 0]
    if cheap:
        t = cheap[0]
        msgs.append(f"{cfg.origin}–{cfg.dest_names.get(t['dest'], t['dest'])} {short(t['dep_date'])}–{short(t['ret_date'])}: {t['price_pp']:.0f} € p. P. "
                    f"liegt unter deiner Schwelle von {threshold:.0f} €!")
    fallen = [m for m in grid_movers(gv, 0) if m["pct"] <= -drop]
    if fallen:
        m = fallen[0]
        msgs.append(f"{len(fallen)} Kombination(en) um mehr als {drop:.0f} % gefallen. Am stärksten: "
                    f"{short(m['dep_date'])}–{short(m['ret_date'])} {m['before']:.0f} € → {m['now']:.0f} € ({m['pct']:.0f} %)")
    return msgs


def dest_minimum(gv: dict) -> dict[str, float]:
    return {dest: min(ps) for dest, cells in gv["cells"].items() if (ps := [c["p"] for c in cells.values() if c["p"]])}
