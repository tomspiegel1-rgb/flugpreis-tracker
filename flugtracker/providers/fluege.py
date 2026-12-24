"""Vergleichspreis von fluege.de über deren offizielle Schnittstelle für KI-Agenten (kein Key nötig).

https://www.fluege.de/llms.txt: Preise dürfen abgerufen und mit Quellenangabe und Link zitiert werden.
Getestet am 24.12.2026: liefert meist nur ein Angebot und für manche Strecken gar keins –
deshalb nur Gegencheck für wenige Kombinationen am Tag, nicht Hauptquelle.
"""
from __future__ import annotations

from ..http import request_json
from ..models import Query

URL = "https://www.fluege.de/mcp"


def parse_offer(payload: dict) -> dict | None:
    items = ((payload.get("result") or {}).get("structuredContent") or {}).get("itineraries") or []
    items = [i for i in items if (i.get("price") or {}).get("currency_code") == "EUR"]
    if not items:
        return None
    best = min(items, key=lambda i: float(i["price"]["total_decimal"]))
    codes = [leg["carrier"] for s in best["outbound"]["segments"] for leg in s["legs"]]
    link = best.get("booking_url") or ""
    return {"price_pp": float(best["price"]["total_decimal"]), "airline": ", ".join(dict.fromkeys(codes)),
            "link": link if link.startswith("https://") else "https://www.fluege.de/"}


class FluegeDe:
    name = "fluege.de"

    def __init__(self, cfg):
        self.cfg = cfg

    def check(self, q: Query) -> dict | None:
        args = {"departure": q.origin, "arrival": q.out_to, "start_date": q.dep_date.isoformat(),
                "end_date": q.ret_date.isoformat(), "adults": 1, "max_results": 20,
                "max_stops": str(self.cfg.filters.get("max_stops", 1))}
        return parse_offer(request_json(URL, method="POST", headers={"Accept": "application/json, text/event-stream"},
                                        data={"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                              "params": {"name": "search_flights", "arguments": args}},
                                        timeout=40, retries=1))
