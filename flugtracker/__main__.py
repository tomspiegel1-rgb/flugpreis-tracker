"""Kommandozeile:  python -m flugtracker <befehl>

  run         täglicher Lauf (Abfragen, Speichern, Benachrichtigung)
  build       Dashboard nach site/ bauen
  demo        Mock-Verlauf erzeugen (Standard 30 Tage) und Dashboard bauen
  budget      Budget-Rechnung anzeigen
  plan        heutigen Abfrageplan anzeigen
  test-api    eine echte Test-Abfrage FRA–HAN (verbraucht 1 Abfrage)
  test-notify Test-Nachricht an Telegram bzw. E-Mail
  telegram-chat-id  Chat-ID ermitteln (vorher dem Bot eine Nachricht schicken)
  send-report Bericht mit dem gespeicherten Stand verschicken (fragt nichts ab)
  status      Exit-Code 1, wenn der letzte Lauf fehlgeschlagen ist (für GitHub Actions)
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
from datetime import date, timedelta

from .config import ROOT, load_config, load_dotenv


def main(argv: list[str] | None = None) -> int:
    load_dotenv()
    ap = argparse.ArgumentParser(prog="flugtracker", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=["run", "build", "demo", "budget", "plan", "test-api",
                                        "test-notify", "send-report", "status", "telegram-chat-id"])
    ap.add_argument("--mock", action="store_true", help="Beispieldaten statt echter API")
    ap.add_argument("--force", action="store_true", help="auch wenn pausiert/schon gelaufen")
    ap.add_argument("--scheduled", action="store_true", help="Aufruf durch Zeitplan (Uhrzeit-Prüfung)")
    ap.add_argument("--no-notify", action="store_true")
    ap.add_argument("--date", help="Datum simulieren (YYYY-MM-DD)")
    ap.add_argument("--days", type=int, default=30, help="Tage für demo")
    ap.add_argument("--out", default=str(ROOT / "site"), help="Zielordner für build")
    ap.add_argument("--config", default=None)
    args = ap.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
                        datefmt="%H:%M:%S")
    cfg = load_config(args.config)
    from .providers import resolve_mode
    mode = "mock" if args.mock else resolve_mode(cfg)
    today = date.fromisoformat(args.date) if args.date else None

    if args.command == "budget":
        from .planner import format_budget
        print(format_budget(cfg))
        return 0

    if args.command == "plan" and cfg.grid_on:
        from .grid import all_pairs, calls_used, detail_calls, plan_grid
        from .runner import data_dir_for, local_now
        from .storage import Store
        day = today or local_now(cfg).date()
        store = Store(data_dir_for(mode))
        used = calls_used(cfg, store.state(), day)
        gp = plan_grid(cfg, day, used, store.grid()["jobs"])
        print(f"Plan für {day}: {sum(len(j.pairs()) for j in gp.jobs)} Datumspaare in {len(gp.jobs)} Abfragen "
              f"(+ {detail_calls(cfg)} Detailabfragen); insgesamt {len(all_pairs(cfg))} Kombinationen. {gp.reason}")
        return 0

    if args.command == "plan":
        from .planner import plan_for_day
        from .runner import data_dir_for, local_now
        from .storage import Store
        day = today or local_now(cfg).date()
        st = Store(data_dir_for(mode)).state()
        used = int(st.get("month_calls", {}).get(day.strftime("%Y-%m"), 0))
        p = plan_for_day(cfg, day, used)
        groups: dict[str, int] = {}
        for q in p.queries:
            groups[q.group] = groups.get(q.group, 0) + 1
        print(f"Plan für {day}: {len(p.queries)} Abfragen (+ bis zu {p.detail_reserve} Detailabfragen), "
              f"erlaubt heute {p.allowed_calls}. {p.reason}")
        for g, n in groups.items():
            print(f"  {n:4}  {g}")
        return 0

    if args.command == "run":
        from .dashboard import build_site
        from .runner import data_dir_for, run
        from .storage import Store
        from .runner import record_crash
        try:
            info = run(cfg, force=args.force, scheduled=args.scheduled, today=today, mode=mode,
                       notify=not args.no_notify)
        except Exception as exc:
            logging.exception("Unerwarteter Fehler im Lauf")
            record_crash(cfg, mode, today, exc)
            return 1
        print(json.dumps({k: v for k, v in info.items() if k != "errors"}, ensure_ascii=False, indent=1))
        for e in (info.get("errors") or [])[:10]:
            print("  Fehler:", e)
        from .runner import local_now
        build_site(cfg, Store(data_dir_for(mode)), args.out, today or local_now(cfg).date(), mode)
        return 0

    if args.command == "build":
        from .dashboard import build_site
        from .runner import data_dir_for, local_now
        from .storage import Store
        path = build_site(cfg, Store(data_dir_for(mode)), args.out, today or local_now(cfg).date(), mode)
        print(f"Dashboard gebaut: {path}")
        return 0

    if args.command == "demo":
        import os
        import shutil
        from .dashboard import build_site
        from .runner import data_dir_for, run
        from .storage import Store
        os.environ["FLUG_MODE"] = "mock"
        target = data_dir_for("mock")
        if target.exists():
            shutil.rmtree(target)
        end = today or date.today()
        for i in range(args.days - 1, -1, -1):
            d = end - timedelta(days=i)
            info = run(cfg, force=True, today=d, mode="mock", notify=False)
            logging.info("Demo %s: %s, %s Angebote", d, info["status"], info.get("offers"))
        path = build_site(cfg, Store(target), args.out, end, "mock")
        print(f"Demo-Dashboard gebaut: {path}")
        return 0

    if args.command == "test-api":
        return _test_api(cfg)

    if args.command == "send-report":
        from .analysis import build_view
        from .notify import send_daily
        from .runner import data_dir_for
        from .storage import Store
        store = Store(data_dir_for(mode))
        days = store.offer_days() + store.grid_days()
        if not days:
            print("Noch keine Daten gespeichert.")
            return 1
        result = send_daily(cfg, build_view(store, cfg, max(days)), store.state().get("last_run") or {})
        print("Verschickt über:", result)
        return 0 if "mail" in result or "telegram" in result else 1

    if args.command == "test-notify":
        from .notify import email_ready, send_email, send_telegram, telegram_ready
        text = "✅ Test vom Flugpreis-Tracker: Benachrichtigungen funktionieren."
        if telegram_ready():
            send_telegram(text)
            print("Telegram-Nachricht gesendet.")
        elif email_ready():
            send_email("Flugpreis-Tracker Test", text)
            print("E-Mail gesendet.")
        else:
            print("Weder Telegram noch E-Mail eingerichtet.")
            return 1
        return 0

    if args.command == "telegram-chat-id":
        from .config import secret
        from .http import request_json
        token = secret("TELEGRAM_BOT_TOKEN")
        if not token:
            print("TELEGRAM_BOT_TOKEN fehlt.")
            return 1
        res = request_json(f"https://api.telegram.org/bot{token}/getUpdates", timeout=20)
        chats = {}
        for u in res.get("result", []):
            msg = u.get("message") or u.get("channel_post") or {}
            ch = msg.get("chat") or {}
            if ch.get("id"):
                chats[ch["id"]] = ch.get("first_name") or ch.get("title") or ""
        if not chats:
            print("Keine Nachrichten gefunden – schick dem Bot zuerst eine Nachricht (z. B. /start).")
            return 1
        for cid, name in chats.items():
            print(f"Chat-ID: {cid}  ({name})")
        return 0

    if args.command == "status":
        from .runner import data_dir_for
        from .storage import Store
        last = Store(data_dir_for(mode)).state().get("last_run") or {}
        print(f"Letzter Lauf: {last.get('date')} {last.get('status')} {last.get('message', '')}")
        return 1 if last.get("status") == "failed" else 0
    return 0


def _test_api(cfg) -> int:
    """Eine echte Abfrage + Plausibilitätsprüfung gegen den Stand 20.12.2026."""
    from .models import Query
    from .providers import make_primary
    from .scoring import select_offers
    q = Query("A", "roundtrip", cfg.origin, "HAN", "HAN", date(2027, 9, 8), date(2027, 9, 25))
    prov = make_primary(cfg, "live", date.today())
    if cfg.grid_on:
        from .grid import all_jobs
        job = all_jobs(cfg)[0]
        cells = {k: v for k, v in prov.grid(job).items() if k in job.pairs()}
        priced = {k: v for k, v in cells.items() if v}
        print(f"Raster {job.dest}: {len(priced)} von {len(job.pairs())} Datumspaaren mit Preis (1 Abfrage)")
        for (d, r), p in sorted(priced.items(), key=lambda x: x[1])[:5]:
            print(f"  {p:7.0f} € p. P.  {d} – {r}")
        if not priced:
            print("Keine Preise im Raster – Datenquelle prüfen!")
            return 1
        if cfg.free_plan:
            return 0
    opts = prov.search(q)
    picked = select_offers(q, opts, prov.name, cfg, keep=5)
    print(f"{len(opts)} Flüge erhalten, {prov.calls} Abfrage(n) verbraucht.")
    for o, _ in picked:
        print(f"  {o.price_pp:7.0f} € p. P.  {', '.join(o.airlines):35} "
              f"Stopps hin {o.out.stops}, {o.out.duration} Min.  {'EMPFOHLEN' if o.recommended else '; '.join(o.warnings)}")
    if not picked:
        print("Keine plausiblen Preise – Parser oder Parameter prüfen!")
        return 1
    cheapest = picked[0][0].price_pp
    ok = 450 <= cheapest <= 1100
    print(f"Plausibilität (erwartet ca. 630–710 € am 20.12.2026): günstigster {cheapest:.0f} € → "
          f"{'OK' if ok else 'AUFFÄLLIG'}")
    return 0 if ok else 2


if __name__ == "__main__":
    sys.exit(main())
