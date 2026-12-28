"""Aktueller Stand aus den gespeicherten Daten: Bestwerte, Tabelle, Verlauf, Änderungen, Alarme.
Wird vom Dashboard und von den Benachrichtigungen gemeinsam benutzt."""
from __future__ import annotations

from datetime import date, timedelta

from .config import Config
from .grid import dest_minimum, grid_alerts, grid_movers, grid_view
from .models import Offer
from .scoring import best, combine_one_ways, rank
from .storage import Store


def max_age(cfg: Config) -> int:
    if cfg.grid_on:
        return int(cfg.grid.get("details_max_age_days", 5))
    return max([int(g.get("every_days", 1)) for g in cfg.schedule] + [1]) + 1


def offer_json(o: Offer, cfg: Config, age_days: int | None = None) -> dict:
    d = o.to_dict()
    d["price_total"] = round(o.price_pp * cfg.travelers, 2)
    if age_days is not None:
        d["age_days"] = age_days
    return d


def latest_pool(store: Store, cfg: Config, today: date) -> tuple[list[Offer], dict[str, int]]:
    """Alle aktuell gültigen Angebote (je Kombination der letzte Stand) + Alter in Tagen."""
    latest = store.latest_offers(today, max_age(cfg))
    pool: list[Offer] = []
    ages: dict[str, int] = {}
    outs, backs = [], []
    for key, (day, lst) in latest.items():
        ages[key] = (today - day).days
        kind = lst[0].kind
        if kind == "oneway_out":
            outs += lst
        elif kind == "oneway_back":
            backs += lst
        else:
            pool += lst
    if cfg.grid_on:
        # Angebot verwerfen, wenn das Raster für diese Kombination inzwischen teurer ist
        cells = store.grid()["cells"]

        def outdated(o: Offer) -> bool:
            c = cells.get(o.dest, {}).get(f"{o.dep_date}|{o.ret_date}")
            return bool(c and ages[o.query_key] and c["d"] > latest[o.query_key][0].isoformat()
                        and (c["p"] is None or c["p"] > o.price_pp + 5))
        return [o for o in pool if o.dest in cfg.grid_dests and not outdated(o)], ages
    if cfg.track("B").get("check_one_way", True):
        for c in combine_one_ways(outs, backs, cfg, "B"):
            ages[c.query_key] = 0
            pool.append(c)
    return pool, ages


def daily_entry(pool: list[Offer], cfg: Config) -> dict:
    entry = {}
    for track in cfg.track_names:
        offers = [o for o in pool if o.track == track]
        if not offers:
            continue
        b_rec, b_any = best(offers, True), best(offers)
        dests: dict[str, dict] = {}
        for o in offers:
            d = dests.setdefault(o.dest, {"rec": None, "any": None})
            if d["any"] is None or o.price_pp < d["any"]:
                d["any"] = o.price_pp
            if o.recommended and (d["rec"] is None or o.price_pp < d["rec"]):
                d["rec"] = o.price_pp
        entry[track] = {
            "rec": b_rec.price_pp if b_rec else None,
            "any": b_any.price_pp if b_any else None,
            "rec_route": f"{b_rec.route}, {b_rec.dep_date}–{b_rec.ret_date}" if b_rec else "",
            "dests": dests,
        }
    return entry


def day_best(entry: dict, cfg: Config) -> float | None:
    """Bestpreis eines Tages. Mit Raster zählt der günstigste Rasterpreis, nicht nur das Detailangebot."""
    prices = [d["rec"] for d in entry.get("dests", {}).values() if d.get("rec")] if cfg.grid_on else []
    return min(prices) if prices else entry.get("rec")


def movers(store: Store, pool: list[Offer], today: date, limit: int = 12) -> list[dict]:
    """Größte Preisänderungen je Kombination seit der vorherigen Abfrage."""
    series = store.prices()
    by_key = {}
    for o in pool:
        if o.query_key not in by_key or o.price_pp < by_key[o.query_key].price_pp:
            by_key[o.query_key] = o
    out = []
    for key, obs in series.items():
        if len(obs) < 2 or obs[-1][0] != today.isoformat() or key not in by_key:
            continue
        cur, prev = obs[-1], obs[-2]
        use_rec = cur[2] is not None and prev[2] is not None
        now_p, before = (cur[2], prev[2]) if use_rec else (cur[1], prev[1])
        if not before:
            continue
        o = by_key[key]
        out.append({
            "key": key, "route": o.route, "track": o.track, "dest": o.dest,
            "dep_date": o.dep_date, "ret_date": o.ret_date, "stay": o.stay,
            "now": now_p, "before": before, "before_date": prev[0],
            "delta": round(now_p - before, 2), "pct": round((now_p - before) / before * 100, 1),
            "recommended": use_rec,
        })
    out.sort(key=lambda m: abs(m["pct"]), reverse=True)
    return out[:limit]


def alerts(cfg: Config, view: dict) -> list[str]:
    a = cfg.alerts
    threshold = float(a.get("threshold_eur_pp", 600))
    drop = float(a.get("drop_percent", 8))
    msgs = []
    for track, info in view["tracks"].items():
        b = info.get("best_rec")
        if not b:
            continue
        if b["price_pp"] < threshold:
            msgs.append(f"Spur {track}: {b['price_pp']:.0f} € p. P. liegt unter deiner Schwelle von {threshold:.0f} €!")
        y = info.get("yesterday_rec")
        if y and b["price_pp"] < y * (1 - drop / 100):
            msgs.append(f"Spur {track}: Bestpreis fällt um {(1 - b['price_pp'] / y) * 100:.0f} % "
                        f"({y:.0f} € → {b['price_pp']:.0f} €).")
    for m in view["movers"]:
        if m["recommended"] and m["pct"] <= -drop:
            msgs.append(f"{m['route']} {m['dep_date']}–{m['ret_date']}: {m['pct']:.0f} % "
                        f"({m['before']:.0f} € → {m['now']:.0f} €)")
            if len(msgs) >= 6:
                break
    return msgs


def build_view(store: Store, cfg: Config, today: date, record_daily: bool = False) -> dict:
    pool, ages = latest_pool(store, cfg, today)
    gv = grid_view(store, cfg, today) if cfg.grid_on else None
    if record_daily and (pool or gv):
        entry = daily_entry(pool, cfg)
        if gv:
            a = entry.setdefault("A", {"rec": None, "any": None, "rec_route": ""})
            mins = dest_minimum(gv)
            a["dests"] = {d: {"rec": p, "any": p} for d, p in mins.items()}
            if mins:
                a["rec"] = a["any"] = min(mins.values())
        store.save_daily(today, entry)
    daily = store.daily()
    yesterday = (today - timedelta(days=1)).isoformat()
    tracks = {}
    for track in cfg.track_names:
        offers = [o for o in pool if o.track == track]
        b_rec, b_any = best(offers, True), best(offers)
        hist = [(d, p) for d, v in sorted(daily.items())
                if d <= today.isoformat() and (p := day_best(v.get(track) or {}, cfg)) is not None]
        preferred = None
        if track == "A" and not cfg.grid_on:
            pref = int(cfg.track("A").get("stay_preferred", 17))
            preferred = best([o for o in offers if o.stay == pref], True)
        prev = [p for d, p in hist if d < today.isoformat()]
        tracks[track] = {
            "label": "Bestes geprüftes Angebot" if cfg.grid_on else cfg.track(track).get("label", f"Spur {track}"),
            "best_rec": offer_json(b_rec, cfg, ages.get(b_rec.query_key)) if b_rec else None,
            "best_any": offer_json(b_any, cfg, ages.get(b_any.query_key)) if b_any else None,
            "best_preferred": offer_json(preferred, cfg) if preferred else None,
            "yesterday_rec": day_best(daily.get(yesterday, {}).get(track) or {}, cfg),
            "low_rec": min([p for _, p in hist] or [None]) if hist else None,
            "low_rec_date": min(hist, key=lambda x: x[1])[0] if hist else None,
            "prev_low_rec": min(prev) if prev else None,
            "ranking_rec": [offer_json(o, cfg, ages.get(o.query_key)) for o in rank(offers, True, 30)],
            "ranking_any": [offer_json(o, cfg, ages.get(o.query_key)) for o in rank(offers, False, 30)],
        }
    # Tabelle: je Kombination günstigstes Angebot gesamt und empfohlen
    cells: dict[str, dict] = {}
    for o in pool:
        c = cells.setdefault(o.query_key, {
            "key": o.query_key, "track": o.track, "kind": o.kind, "dest": o.dest,
            "dep_date": o.dep_date, "ret_date": o.ret_date, "stay": o.stay,
            "age_days": ages.get(o.query_key, 0), "any": None, "rec": None,
        })
        if c["any"] is None or o.price_pp < c["any"]["price_pp"]:
            c["any"] = offer_json(o, cfg)
        if o.recommended and (c["rec"] is None or o.price_pp < c["rec"]["price_pp"]):
            c["rec"] = offer_json(o, cfg)
    view = {
        "today": today.isoformat(),
        "travelers": cfg.travelers,
        "tracks": tracks,
        "cells": list(cells.values()),
        "history": {d: v for d, v in sorted(daily.items())},
        "movers": grid_movers(gv) if gv else movers(store, pool, today),
        "grid": gv,
        "crosscheck": (sorted(store.crosscheck().items())[-1:] or [(None, {})])[0],
    }
    view["alerts"] = grid_alerts(cfg, gv) if gv else alerts(cfg, view)
    return view
