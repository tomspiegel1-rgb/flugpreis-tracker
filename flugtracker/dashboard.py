"""Baut das statische Dashboard (site/) aus den gespeicherten Daten."""
from __future__ import annotations

import json
import shutil
from datetime import date
from pathlib import Path

from .analysis import build_view
from .config import ROOT, Config
from .grid import calls_used
from .models import now_iso
from .planner import budget_report, monthly_call_cap
from .storage import Store

WEB = ROOT / "web"


def build_site(cfg: Config, store: Store, out_dir: Path, today: date, mode: str) -> Path:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    for f in WEB.iterdir():
        if f.is_file():
            shutil.copy2(f, out_dir / f.name)

    # "heute" = Tag des letzten Laufs mit Daten (falls heute noch nichts lief)
    days = store.offer_days() + store.grid_days()
    data_day = max([d for d in days if d <= today], default=today)
    view = build_view(store, cfg, data_day)
    state = store.state()
    report = budget_report(cfg)
    view["meta"] = {
        "mode": mode,
        "built_at": now_iso(),
        "data_day": data_day.isoformat(),
        "dest_names": cfg.dest_names,
        "origin": cfg.origin,
        "departure_from": cfg.departure_from.isoformat(),
        "departure_to": cfg.departure_to.isoformat(),
        "end_date": cfg.end_date.isoformat(),
        "paused": bool(cfg.general.get("paused")),
        "ended": today > cfg.end_date,
        "stay_preferred": int(cfg.track("A").get("stay_preferred", 17)),
        "filters": cfg.filters,
        "threshold": cfg.alerts.get("threshold_eur_pp", 600),
        "drop_percent": cfg.alerts.get("drop_percent", 8),
        "last_run": state.get("last_run"),
        "last_success": state.get("last_success"),
        "status_note": state.get("status_note"),
        "runs": state.get("runs", [])[-14:],
        "budget": {
            "calls_this_month": calls_used(cfg, state, today),
            "cap_this_month": monthly_call_cap(cfg),
            "planned_per_day": round(report["per_day"]),
            "cost_eur_month": round(report["cost_eur"], 2),
            "budget_eur": report["budget_eur"],
            "usd_per_1k": report["usd_per_1k"],
            "free": report["free"],
        },
    }
    payload = json.dumps(view, ensure_ascii=False, separators=(",", ":"))
    (out_dir / "data.json").write_text(payload, encoding="utf-8")
    (out_dir / "data.js").write_text(f"window.FLIGHT_DATA={payload};\n", encoding="utf-8")
    (out_dir / ".nojekyll").write_text("", encoding="utf-8")
    return out_dir / "index.html"
