"""Bewertung: Warnhinweise, Filter "Empfehlung" und Ranglisten."""
from __future__ import annotations

from datetime import date

from .config import Config
from .models import FlightOption, Leg, Offer, Query, now_iso
from .providers.base import google_flights_link


def fmt_hours(minutes: int | None) -> str:
    if minutes is None:
        return "?"
    h, m = divmod(int(minutes), 60)
    return f"{h} Std." if m == 0 else f"{h} Std. {m} Min."


def leg_issues(leg: Leg | None, label: str, f: dict) -> tuple[list[str], list[str]]:
    """(Ausschlussgründe für 'Empfehlung', reine Warnhinweise) für eine Richtung."""
    if leg is None:
        return [], []
    blockers, warns = [], []
    max_stops = int(f.get("max_stops", 1))
    max_min = float(f.get("max_leg_hours", 20)) * 60
    if leg.stops is not None and leg.stops > max_stops:
        blockers.append(f"{label} {leg.stops} Stopps")
    if leg.duration is not None and leg.duration > max_min:
        blockers.append(f"{label} {round(leg.duration / 60)} Std.")
    if leg.airport_change:
        msg = f"{label} Flughafenwechsel ({leg.airport_change})"
        (warns if f.get("allow_airport_change") else blockers).append(msg)
    if leg.min_layover is not None and leg.min_layover < int(f.get("short_layover_minutes", 60)):
        warns.append(f"{label} kurzer Umstieg ({leg.min_layover} Min.)")
    if leg.max_layover is not None and leg.max_layover > float(f.get("long_layover_hours", 8)) * 60:
        warns.append(f"{label} langer Umstieg ({fmt_hours(leg.max_layover)})")
    if leg.overnight_layover:
        warns.append(f"{label} Umstieg über Nacht")
    return blockers, warns


def evaluate(offer: Offer, cfg: Config) -> Offer:
    """Setzt warnings und recommended (in place) und gibt das Angebot zurück."""
    f = cfg.filters
    b1, w1 = leg_issues(offer.out, "Hinflug", f)
    b2, w2 = leg_issues(offer.back, "Rückflug", f)
    blockers = b1 + b2
    warns = w1 + w2
    if offer.self_transfer:
        msg = "Eigener Transfer / getrennte Tickets"
        (warns if f.get("allow_self_transfer") else blockers).insert(0, msg)
    offer.warnings = blockers + warns
    offer.recommended = not blockers
    if offer.kind in ("roundtrip", "openjaw") and offer.back is None and not offer.note:
        offer.note = "Rückflug-Details nicht geprüft"
    return offer


def plausible(price: float | None, cfg: Config, one_way: bool = False) -> bool:
    if price is None:
        return False
    lo = float(cfg.filters.get("plausible_min_eur", 200)) * (0.4 if one_way else 1)
    hi = float(cfg.filters.get("plausible_max_eur", 6000))
    return lo <= price <= hi


def offer_from_option(q: Query, opt: FlightOption, provider: str, cfg: Config) -> Offer:
    leg = Leg.from_option(opt)
    is_back_only = q.kind == "oneway_back"
    offer = Offer(
        query_key=q.key,
        queried_at=now_iso(),
        track=q.track,
        kind=q.kind,
        dest=q.dest_label,
        route=q.route_text(),
        dep_date=q.dep_date.isoformat() if q.dep_date else None,
        ret_date=q.ret_date.isoformat() if q.ret_date else None,
        stay=q.stay,
        price_pp=round(float(opt.price), 2),
        out=None if is_back_only else leg,
        back=leg if is_back_only else None,
        self_transfer=opt.self_transfer,
        booking_link=google_flights_link(q, cfg.trip.get("currency", "EUR"), cfg.trip.get("language", "de")),
        provider=provider,
    )
    return evaluate(offer, cfg)


def select_offers(q: Query, options: list[FlightOption], provider: str, cfg: Config,
                  keep: int = 2) -> list[tuple[Offer, FlightOption]]:
    """Plausible Optionen bewerten und nur die interessanten behalten:
    die günstigsten `keep` insgesamt plus die günstigsten empfohlenen."""
    one_way = q.kind.startswith("oneway")
    pairs = [(offer_from_option(q, o, provider, cfg), o) for o in options if plausible(o.price, cfg, one_way)]
    pairs.sort(key=lambda p: p[0].price_pp)
    chosen = pairs[:keep]
    rec = [p for p in pairs if p[0].recommended][:keep]
    for p in rec:
        if p not in chosen:
            chosen.append(p)
    return chosen


def best(offers: list[Offer], recommended: bool | None = None) -> Offer | None:
    pool = [o for o in offers if recommended is None or o.recommended == recommended]
    return min(pool, key=lambda o: o.price_pp) if pool else None


def rank(offers: list[Offer], recommended_only: bool, limit: int = 25) -> list[Offer]:
    pool = [o for o in offers if o.recommended] if recommended_only else list(offers)
    pool.sort(key=lambda o: (o.price_pp, len(o.warnings)))
    return pool[:limit]


def combine_one_ways(outs: list[Offer], backs: list[Offer], cfg: Config, track: str = "B") -> list[Offer]:
    """Spur B: zwei One-Way-Tickets (hin + zurück) zu Kombinationen zusammensetzen.
    Pro Abflugtag und Ziel-Kombination bleibt die günstigste übrig."""
    t = cfg.track(track)
    lo, hi = int(t.get("stay_min", 35)), int(t.get("stay_max", 42))
    best_out: dict[tuple, Offer] = {}
    for o in outs:
        k = (o.dep_date, o.dest)
        if o.recommended and (k not in best_out or o.price_pp < best_out[k].price_pp):
            best_out[k] = o
    best_back: dict[tuple, Offer] = {}
    for b in backs:
        k = (b.ret_date, b.dest)
        if b.recommended and (k not in best_back or b.price_pp < best_back[k].price_pp):
            best_back[k] = b
    combos: dict[tuple, Offer] = {}
    for (dep, d_out), o in best_out.items():
        dep_d = date.fromisoformat(dep)
        for (ret, d_back), b in best_back.items():
            stay = (date.fromisoformat(ret) - dep_d).days
            if not (lo <= stay <= hi):
                continue
            label = d_out if d_out == d_back else f"{d_out}/{d_back}"
            price = round(o.price_pp + b.price_pp, 2)
            k = (dep, label)
            if k in combos and combos[k].price_pp <= price:
                continue
            combo = Offer(
                query_key=f"{track}|2x_oneway|{d_out}|{d_back}|{dep}|{ret}",
                queried_at=min(o.queried_at, b.queried_at),
                track=track,
                kind="2x_oneway",
                dest=label,
                route=f"{o.route} · {b.route} (2 Tickets)",
                dep_date=dep,
                ret_date=ret,
                stay=stay,
                price_pp=price,
                out=o.out,
                back=b.back,
                self_transfer=False,
                seller=" + ".join(x for x in (o.seller, b.seller) if x),
                booking_link=o.booking_link,
                return_link=b.booking_link,
                provider=o.provider,
                verified=o.verified and b.verified,
                note=f"2 One-Way-Tickets: hin {o.price_pp:.0f} € + zurück {b.price_pp:.0f} €",
            )
            combos[k] = evaluate(combo, cfg)
    return list(combos.values())
