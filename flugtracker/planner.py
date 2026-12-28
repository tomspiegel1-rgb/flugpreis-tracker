"""Abfrageplan: welche Kombinationen heute abgefragt werden – innerhalb des Budgets."""
from __future__ import annotations

import calendar
import math
from dataclasses import dataclass, field, replace
from datetime import date, timedelta

from .config import Config
from .models import Query

DAYS_PER_MONTH = 30.4


def expand_group(cfg: Config, g: dict) -> list[Query]:
    """Alle Abfragen einer Plangruppe aus config.toml."""
    o, kind, track = cfg.origin, g["kind"], g["track"]
    meta = dict(group=g["name"], priority=int(g.get("priority", 9)), every_days=int(g.get("every_days", 1)))
    days = cfg.departure_days()
    out: list[Query] = []
    if kind == "roundtrip":
        for dest in g["destinations"]:
            for stay in g["stays"]:
                for d in days:
                    out.append(Query(track, kind, o, dest, dest, d, d + timedelta(days=stay), **meta))
    elif kind == "openjaw":
        for a, b in g["pairs"]:
            for stay in g["stays"]:
                for d in days:
                    out.append(Query(track, kind, o, a, b, d, d + timedelta(days=stay), **meta))
    elif kind == "oneway_out":
        for dest in g["destinations"]:
            for d in days:
                out.append(Query(track, kind, o, dest, None, d, None, **meta))
    elif kind == "oneway_back":
        t = cfg.track(track)
        first = days[0] + timedelta(days=int(t["stay_min"]))
        last = days[-1] + timedelta(days=int(t["stay_max"]))
        step = int(g.get("return_day_step", 1))
        rets, r = [], first
        while r <= last:
            rets.append(r)
            r += timedelta(days=step)
        for dest in g["destinations"]:
            for r in rets:
                out.append(Query(track, kind, o, None, dest, None, r, **meta))
    else:
        raise ValueError(f"Unbekannte Art '{kind}' in Gruppe {g['name']}")
    return [replace(q, slot=i) for i, q in enumerate(out)]


def all_queries(cfg: Config) -> list[Query]:
    seen, result = set(), []
    for g in cfg.schedule:
        for q in expand_group(cfg, g):
            if q.key not in seen:
                seen.add(q.key)
                result.append(q)
    return result


def due_today(q: Query, day: date) -> bool:
    """Verteilt Gruppen mit every_days > 1 gleichmäßig über die Tage."""
    n = max(1, q.every_days)
    return (q.slot + day.toordinal()) % n == 0


# ---------------------------------------------------------------------------
#  Budget
# ---------------------------------------------------------------------------

def usd_per_call(cfg: Config) -> float:
    if cfg.free_plan:
        return 0.0
    if cfg.providers.get("primary") == "toolzer":
        return float(cfg.budget.get("usd_per_1k_toolzer", 1.5)) / 1000
    return float(cfg.budget.get("usd_per_1k_calls", 0.60)) / 1000


def detail_calls_per_day(cfg: Config) -> int:
    """Rückflug + Buchungsoptionen für die Top-N jeder Spur (je 2 Abfragen).
    Im Gratis-Modus nur ein Kandidat pro Tag, Spur A und B im Wechsel."""
    if cfg.free_plan:
        return 2
    return 2 * int(cfg.providers.get("details_top_n", 3)) * 2


def monthly_call_cap(cfg: Config) -> int:
    if cfg.free_plan:
        return int(cfg.budget.get("serpapi_free_searches", 250))
    eur = float(cfg.budget.get("monthly_eur", 5))
    usd = eur / float(cfg.budget.get("usd_to_eur", 0.9))
    per = usd_per_call(cfg)
    return int(usd / per) if per > 0 else 10**9


@dataclass
class DayPlan:
    day: date
    queries: list[Query]
    dropped: list[Query] = field(default_factory=list)
    allowed_calls: int = 0
    detail_reserve: int = 0
    reason: str = ""


def plan_for_day(cfg: Config, day: date, calls_used_this_month: int = 0) -> DayPlan:
    candidates = [q for q in all_queries(cfg) if due_today(q, day)]
    candidates.sort(key=lambda q: (q.priority, q.track, q.key))
    cap = monthly_call_cap(cfg)
    days_in_month = calendar.monthrange(day.year, day.month)[1]
    days_left = days_in_month - day.day + 1
    remaining = max(0, cap - calls_used_this_month)
    allowed = math.floor(remaining / days_left)
    reserve = min(detail_calls_per_day(cfg), allowed // 3)
    room = max(0, allowed - reserve)
    chosen, dropped = [], []
    for prio in sorted({q.priority for q in candidates}):
        group = [q for q in candidates if q.priority == prio]
        free = room - len(chosen)
        if free >= len(group):
            chosen += group
        elif free <= 0:
            dropped += group
        else:
            # Rotieren, damit bei knappem Budget nicht jeden Tag dieselben wegfallen
            start = (day.toordinal() * free) % len(group)
            rot = group[start:] + group[:start]
            chosen += rot[:free]
            dropped += rot[free:]
    reason = ""
    if dropped:
        reason = (f"Budget: {len(dropped)} von {len(candidates)} geplanten Abfragen heute "
                  f"ausgelassen (niedrigste Priorität zuerst).")
    return DayPlan(day, chosen, dropped, allowed, reserve, reason)


def budget_report(cfg: Config, price_multiplier: float = 1.0) -> dict:
    """Rechnung: Kombinationen × Häufigkeit → Abfragen und Kosten pro Monat."""
    per_call = usd_per_call(cfg) * price_multiplier
    usd_to_eur = float(cfg.budget.get("usd_to_eur", 0.9))
    rows = []
    if cfg.grid_on:
        from .grid import budget_rows
        rows = budget_rows(cfg)
    for g in [] if cfg.grid_on else cfg.schedule:
        qs = expand_group(cfg, g)
        n = max(1, int(g.get("every_days", 1)))
        per_day = len(qs) / n
        rows.append({
            "name": g["name"],
            "priority": int(g.get("priority", 9)),
            "combos": len(qs),
            "every_days": n,
            "per_day": per_day,
            "per_month": per_day * DAYS_PER_MONTH,
        })
    if not cfg.grid_on:
        detail = detail_calls_per_day(cfg)
        rows.append({"name": "Detailprüfung Top-Kandidaten (Rückflug + Anbieter)", "priority": 0,
                     "combos": detail, "every_days": 1, "per_day": detail, "per_month": detail * DAYS_PER_MONTH})
    per_day = sum(r["per_day"] for r in rows)
    per_month = per_day * DAYS_PER_MONTH
    cost_usd = per_month * per_call
    return {
        "rows": rows,
        "per_day": per_day,
        "per_month": per_month,
        "usd_per_1k": per_call * 1000,
        "cost_usd": cost_usd,
        "cost_eur": cost_usd * usd_to_eur,
        "budget_eur": float(cfg.budget.get("monthly_eur", 5)),
        "cap_calls_month": (int(float(cfg.budget.get("monthly_eur", 5)) / usd_to_eur / per_call)
                            if per_call else monthly_call_cap(cfg)),
        "free": cfg.free_plan,
        "all_combos": sum(r["combos"] for r in rows if r["priority"]) if cfg.grid_on else len(all_queries(cfg)),
    }


def format_budget(cfg: Config) -> str:
    lines = []
    variants = [(1.0, "heutiger Preis"), (10.0, "falls Serpent die Preise verzehnfacht")]
    for mult, title in variants if cfg.providers.get("primary") == "serpent" else variants[:1]:
        r = budget_report(cfg, mult)
        if r["free"]:
            lines.append(f"\n== Gratis-Modus: SerpApi, {r['cap_calls_month']} Suchen pro Monat ==")
        else:
            lines.append(f"\n== Budget ({title}: {r['usd_per_1k']:.2f} $ pro 1.000 Abfragen) ==")
        lines.append(f"{'Gruppe':55} {'Komb.':>6} {'alle':>5} {'/Tag':>7} {'/Monat':>8}")
        for row in r["rows"]:
            lines.append(f"{row['name'][:55]:55} {row['combos']:>6} {row['every_days']:>4}T "
                         f"{row['per_day']:>7.1f} {row['per_month']:>8.0f}")
        lines.append(f"{'SUMME':55} {r['all_combos']:>6} {'':>5} {r['per_day']:>7.1f} {r['per_month']:>8.0f}")
        if r["free"]:
            lines.append(f"Kosten: 0 € (Kontingent {r['cap_calls_month']} Suchen/Monat)")
        else:
            lines.append(f"Kosten: {r['cost_usd']:.2f} $ ≈ {r['cost_eur']:.2f} € pro Monat "
                         f"(Budget {r['budget_eur']:.2f} € = max. {r['cap_calls_month']} Abfragen/Monat)")
        if r["per_month"] > r["cap_calls_month"]:
            lines.append("→ Über Budget: Der Planer lässt täglich automatisch die Gruppen mit der "
                         "niedrigsten Priorität weg.")
    return "\n".join(lines)
