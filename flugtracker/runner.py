"""Ein täglicher Lauf: planen → abfragen → prüfen → speichern → benachrichtigen."""
from __future__ import annotations

import logging
import os
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from .analysis import build_view
from .config import ROOT, Config
from .grid import calls_used, detail_count, pick_details, plan_grid, scan
from .http import ApiError
from .models import Leg, Offer, Query, now_iso
from .planner import plan_for_day
from .providers import MissingKey, make_comparison, make_crosscheck, make_primary, resolve_mode
from .scoring import evaluate, select_offers
from .storage import Store

log = logging.getLogger("flugtracker")

FATAL_STATUS = {401, 402, 403}  # Key falsch / Guthaben leer → sofort abbrechen


def data_dir_for(mode: str) -> Path:
    """Mock-Daten landen nie im echten Datenordner."""
    override = os.environ.get("FLUG_DATA_DIR")
    if override:
        return Path(override)
    return ROOT / ("demo-data" if mode == "mock" else "data")


def local_now(cfg: Config) -> datetime:
    return datetime.now(ZoneInfo(cfg.general.get("timezone", "Europe/Berlin")))


def should_skip(cfg: Config, today: date, state: dict, scheduled: bool, force: bool, hour: int) -> str | None:
    if force:
        return None
    if cfg.general.get("paused"):
        return "paused"
    if today > cfg.end_date:
        return "ended"
    if scheduled:
        if hour < int(cfg.general.get("run_hour_local", 7)):
            return "too_early"
        if state.get("last_success_date") == today.isoformat():
            return "already_done"
        # Nach Fehlern höchstens ein zweiter Versuch am Tag, sonst käme zu jedem Startversuch eine Mail
        if sum(r.get("date") == today.isoformat() for r in state.get("runs", [])) >= 2:
            return "already_tried"
    return None


def verify_top(provider, queries: dict[str, Query], found: dict[str, list[tuple[Offer, object]]],
               cfg: Config, errors: list[str], max_calls: int, today: date) -> int:
    """Rückflug und Buchungsanbieter der günstigsten empfohlenen Kandidaten prüfen
    (höchstens max_calls Abfragen; die Spur, die zuerst drankommt, wechselt täglich)."""
    n = detail_count(cfg) if cfg.grid_on else int(cfg.providers.get("details_top_n", 3))
    verified = 0
    stop_at = provider.calls + max_calls
    for track in ("A", "B") if today.toordinal() % 2 else ("B", "A"):
        cands = [(o, opt) for lst in found.values() for o, opt in lst
                 if o.track == track and o.recommended and o.kind in ("roundtrip", "openjaw")]
        cands.sort(key=lambda p: p[0].price_pp)
        done_keys: set[str] = set()
        good, attempts = 0, 0
        for offer, opt in cands:
            if good >= n or attempts >= n * 2 or provider.calls + 2 > stop_at:
                break
            if offer.query_key in done_keys:
                continue
            q = queries[offer.query_key]
            attempts += 1
            try:
                returns = [r for r in provider.next_leg(q, opt) if r.price is not None]
                if not returns:
                    continue
                legs = [(r, Leg.from_option(r)) for r in returns]

                def ok(r, leg):
                    probe = Offer(**{**offer.__dict__, "back": leg, "warnings": [], "note": "x",
                                     "self_transfer": bool(offer.self_transfer or r.self_transfer)})
                    return evaluate(probe, cfg).recommended

                good_legs = [p for p in legs if ok(*p)]
                ret, leg = min(good_legs or legs, key=lambda p: p[0].price)
                offer.back = leg
                offer.price_pp = round(float(ret.price), 2)
                offer.self_transfer = bool(offer.self_transfer or ret.self_transfer) or None
                bookings = [b for b in provider.booking(q, [opt, ret]) if b.price is not None]
                if bookings:
                    clean = [b for b in bookings if not b.separate_tickets]
                    pick = min(clean or bookings, key=lambda b: b.price)
                    offer.seller = pick.seller
                    if pick.link:
                        offer.booking_link = pick.link
                    if pick.separate_tickets is not None:
                        offer.self_transfer = True if pick.separate_tickets else bool(offer.self_transfer)
                    # Buchungspreis ist am genauesten, wenn plausibel nah am Suchpreis
                    if abs(pick.price - offer.price_pp) / offer.price_pp < 0.25:
                        offer.price_pp = round(pick.price, 2)
                offer.verified = True
                offer.note = "" if offer.self_transfer is not None else "Ob es getrennte Tickets sind, bitte beim Anbieter prüfen"
                evaluate(offer, cfg)
                done_keys.add(offer.query_key)
                verified += 1
                if offer.recommended:
                    good += 1
            except ApiError as e:
                errors.append(f"Detailprüfung {q.route_text()} {q.dep_date}: {e}")
                if e.status in FATAL_STATUS:
                    return verified
    return verified


def compare_sellers(cfg: Config, mode: str, today: date, todo: list[Query], prices: dict, store: Store) -> None:
    """Vergleichspreis von fluege.de für die günstigsten Kombinationen (kostenlos, darf fehlschlagen)."""
    comp = make_comparison(cfg, mode, today)
    if not comp:
        return
    rows = []
    for q in todo:
        row = {"dest": q.out_to, "dep_date": q.dep_date.isoformat(), "ret_date": q.ret_date.isoformat(),
               "own": prices[q.out_to][(q.dep_date, q.ret_date)], "price_pp": None}
        try:
            row.update(comp.check(q) or {})
        except Exception as e:  # Vergleich darf den Lauf nie scheitern lassen
            log.warning("%s: %s", comp.name, e)
        rows.append(row)
    store.save_crosscheck(today, {"source": comp.name, "grid": rows})


def run(cfg: Config, *, force: bool = False, scheduled: bool = False, today: date | None = None,
        mode: str | None = None, notify: bool = True) -> dict:
    mode = mode or resolve_mode(cfg)
    now = local_now(cfg)
    today = today or now.date()
    store = Store(data_dir_for(mode))
    state = store.state()

    skip = should_skip(cfg, today, state, scheduled, force, now.hour)
    if skip:
        log.info("Kein Lauf: %s", skip)
        if skip in ("paused", "ended"):
            state["status_note"] = {"paused": "pausiert", "ended": "beendet (Reisezeitraum vorbei)"}[skip]
            store.save_state(state)
        return {"status": "skipped", "reason": skip, "data_dir": str(store.dir)}
    state.pop("status_note", None)

    run_info = {"started": now_iso(), "date": today.isoformat(), "mode": mode, "status": "running",
                "errors": [], "calls": 0, "planned": 0, "ok": 0}
    month = today.strftime("%Y-%m")
    used = int(state.get("month_calls", {}).get(month, 0))

    try:
        provider = make_primary(cfg, mode, today)
    except MissingKey as e:
        run_info.update(status="failed", message=str(e), finished=now_iso())
        _finish(store, state, run_info, month, 0)
        return run_info

    errors: list[str] = run_info["errors"]
    fatal = None
    grid_prices: dict[str, dict] = {}
    if cfg.grid_on:
        plan = plan_grid(cfg, today, calls_used(cfg, state, today), store.grid()["jobs"], provider.quota(today))
        log.info("Raster: %d Abfragen (erlaubt %d, %d an anderen Tagen)", len(plan.jobs), plan.allowed_calls, plan.skipped)
        grid_prices, done, fatal = scan(provider, plan.jobs, cfg, errors)
        if done:
            store.save_grid(today, grid_prices, [j.key for j in done])
        todo = [] if fatal else pick_details(cfg, grid_prices)
        run_info.update(planned=len(plan.jobs) + len(todo), ok=len(done),
                        combos=sum(len(v) for v in grid_prices.values()))
    else:
        plan = plan_for_day(cfg, today, used)
        todo = plan.queries
        run_info["planned"] = len(todo)
        log.info("Plan: %d Abfragen (erlaubt %d, Reserve %d). %s", len(todo),
                 plan.allowed_calls, plan.detail_reserve, plan.reason)
    run_info["budget_note"] = plan.reason

    found: dict[str, list[tuple[Offer, object]]] = {}
    queries = {q.key: q for q in todo}
    consecutive_fail = 0
    for i, q in enumerate(todo, 1):
        try:
            options = provider.search(q)
            found[q.key] = select_offers(q, options, provider.name, cfg)
            run_info["ok"] += 1
            consecutive_fail = 0
        except ApiError as e:
            errors.append(f"{q.route_text()} {q.dep_date or ''}→{q.ret_date or ''}: {e}")
            consecutive_fail += 1
            if e.status in FATAL_STATUS:
                fatal = f"API verweigert den Zugriff (HTTP {e.status}) – Key oder Guthaben prüfen."
                break
            if consecutive_fail >= 8:
                fatal = "8 Abfragen hintereinander fehlgeschlagen – API vermutlich gestört."
                break
        if i % 25 == 0:
            log.info("… %d/%d Abfragen", i, len(todo))

    if not fatal and found and not (cfg.grid_on and cfg.free_plan):
        max_calls = plan.detail_reserve if cfg.free_plan else max(0, plan.allowed_calls - provider.calls)
        verify_top(provider, queries, found, cfg, errors, max_calls, today)

    offers = [o for lst in found.values() for o, _ in lst]
    if offers:
        store.save_offers(today, offers)
        store.append_prices(today, offers)
    store.prune(today)

    # Gegencheck (kostenlos, optional)
    if cfg.grid_on and todo and not fatal:
        compare_sellers(cfg, mode, today, todo, grid_prices, store)
    cc = None if cfg.grid_on else make_crosscheck(cfg, mode, today)
    if cc and not fatal:
        entry = {}
        for dest in ("HAN", "SGN", "DAD"):
            for track in ("A", "B"):
                t = cfg.track(track)
                try:
                    hit = cc.cheapest(dest, int(t["stay_min"]), int(t["stay_max"]))
                    if hit:
                        entry.setdefault(track, {})[dest] = hit
                except ApiError as e:
                    errors.append(f"Gegencheck {dest}: {e}")
                    break
        entry["source"] = cc.name
        store.save_crosscheck(today, entry)

    if fatal:
        status = "failed"
    elif run_info["ok"] == 0:
        status = "failed"
        fatal = "Keine einzige Abfrage erfolgreich."
    elif run_info["ok"] < 0.7 * max(1, run_info["planned"]):
        status = "partial"
    else:
        status = "ok"
    run_info.update(status=status, message=fatal or "", calls=provider.calls, offers=len(offers),
                    finished=now_iso(), provider=provider.name)
    run_info["errors"] = errors[:30]
    _finish(store, state, run_info, month, provider.calls)

    view = build_view(store, cfg, today, record_daily=bool(offers or grid_prices))
    run_info["alerts"] = view["alerts"]
    if notify:
        from .notify import send_daily
        try:
            run_info["notified"] = send_daily(cfg, view, run_info)
        except Exception as e:  # Benachrichtigung darf den Lauf nie scheitern lassen
            log.warning("Benachrichtigung fehlgeschlagen: %s", e)
            run_info["notified"] = f"Fehler: {e}"
    log.info("Fertig: %s, %d Abfragen, %d Angebote, %d Fehler", status, provider.calls, len(offers), len(errors))
    return run_info


def _finish(store: Store, state: dict, run_info: dict, month: str, calls: int) -> None:
    mc = state.setdefault("month_calls", {})
    mc[month] = int(mc.get(month, 0)) + int(calls)
    dc = state.setdefault("day_calls", {})
    dc[run_info["date"]] = int(dc.get(run_info["date"], 0)) + int(calls)
    state["day_calls"] = dict(sorted(dc.items())[-62:])
    state["last_run"] = run_info
    if run_info["status"] in ("ok", "partial"):
        state["last_success"] = run_info.get("finished")
        state["last_success_date"] = run_info["date"]
    state.setdefault("runs", []).append(
        {k: run_info.get(k) for k in ("date", "started", "status", "calls", "ok", "planned", "mode")}
    )
    store.save_state(state)


def record_crash(cfg: Config, mode: str, today: date | None, exc: BaseException) -> None:
    """Unerwarteter Programmfehler: im Zustand vermerken, damit das Dashboard warnt."""
    store = Store(data_dir_for(mode))
    state = store.state()
    day = today or local_now(cfg).date()
    info = {"date": day.isoformat(), "started": now_iso(), "finished": now_iso(), "mode": mode,
            "status": "failed", "message": f"Programmfehler: {type(exc).__name__}: {exc}",
            "errors": [], "calls": 0, "planned": 0, "ok": 0}
    _finish(store, state, info, day.strftime("%Y-%m"), 0)
