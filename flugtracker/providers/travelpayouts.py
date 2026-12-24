"""Travelpayouts / Aviasales Data API – kostenloser Gegencheck mit gecachten Preisen.

Doku: https://support.travelpayouts.com/hc/en-us/articles/203956163-Aviasales-Data-API
Methode prices_for_dates (v3). Preise stammen aus Suchen anderer Nutzer der letzten
Tage – kein Live-Angebot, deshalb nur als Vergleichswert, nicht in den Ranglisten.
"""
from __future__ import annotations

from datetime import date

from ..http import ApiError, request_json

BASE_URL = "https://api.travelpayouts.com/aviasales/v3/prices_for_dates"


def parse_prices(payload: dict) -> list[dict]:
    if payload.get("success") is False:
        raise ApiError(f"Travelpayouts meldet Fehler: {payload.get('error')}")
    out = []
    for item in payload.get("data") or []:
        dep, ret = (item.get("departure_at") or "")[:10], (item.get("return_at") or "")[:10]
        if not dep or item.get("price") is None:
            continue
        link = item.get("link") or ""
        out.append(
            {
                "dest": item.get("destination", ""),
                "dep_date": dep,
                "ret_date": ret or None,
                "price_pp": float(item["price"]),
                "airline": item.get("airline", ""),
                "stops_out": item.get("transfers"),
                "stops_back": item.get("return_transfers"),
                "link": f"https://www.aviasales.com{link}" if link.startswith("/") else link,
            }
        )
    return out


class TravelpayoutsProvider:
    name = "travelpayouts"

    def __init__(self, token: str, cfg):
        self.token = token
        self.cfg = cfg
        self.calls = 0

    def month_prices(self, dest: str) -> list[dict]:
        dep_month = self.cfg.departure_from.strftime("%Y-%m")
        payload = request_json(
            BASE_URL,
            params={
                "origin": self.cfg.origin,
                "destination": dest,
                "departure_at": dep_month,
                "one_way": "false",
                "direct": "false",
                "currency": self.cfg.trip.get("currency", "EUR").lower(),
                "sorting": "price",
                "limit": 1000,
                "page": 1,
            },
            headers={"X-Access-Token": self.token},
            timeout=30,
        )
        self.calls += 1
        return parse_prices(payload)

    def cheapest(self, dest: str, stay_min: int, stay_max: int) -> dict | None:
        """Günstigster gecachter Preis im Reisefenster (Hinflug + Aufenthalt)."""
        lo, hi = self.cfg.departure_from, self.cfg.departure_to
        best = None
        for p in self.month_prices(dest):
            d = date.fromisoformat(p["dep_date"])
            if not (lo <= d <= hi) or not p["ret_date"]:
                continue
            stay = (date.fromisoformat(p["ret_date"]) - d).days
            if stay_min <= stay <= stay_max and (best is None or p["price_pp"] < best["price_pp"]):
                best = {**p, "stay": stay}
        return best
