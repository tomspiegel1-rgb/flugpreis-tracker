"""Toolzer Hub – Google-Flüge-Daten mit Datumsraster (7×7 Tage je Abfrage).

Doku: https://toolzerhub.com/docs/reference/google-flights.md, Stand 24.12.2026.
1,50 $ pro 1.000 Abfragen, ab 5 $ Einzahlung; im ersten Monat 100 Abfragen gratis, danach 50.
Fehlgeschlagene Abfragen sind kostenlos. Eine Abfrage kann bis zu 80 Sekunden dauern.
"""
from __future__ import annotations

import threading
from datetime import date

from ..http import ApiError, request_json
from ..models import BookingOption, FlightOption, Query, Segment
from .base import Provider, google_flights_link, layovers_from_segments

BASE_URL = "https://api.toolzerhub.com/v1/google-flights/"
STOPS = {0: "nonstop", 1: "one_stop", 2: "two_stops"}


def _data(payload: dict) -> dict:
    if payload.get("error"):
        raise ApiError(f"Toolzer Hub meldet Fehler: {payload['error']}")
    if "data" not in payload:
        raise ApiError("Unerwartete Antwort: 'data' fehlt")
    return payload["data"] or {}


def parse_grid(payload: dict, currency: str = "EUR") -> dict[tuple[date, date], float | None]:
    data = _data(payload)
    if data and data.get("currency") not in (None, currency):
        raise ApiError(f"Falsche Währung: {data.get('currency')}")
    return {(date.fromisoformat(c["departure_date"][:10]), date.fromisoformat(c["return_date"][:10])):
            (float(c["price"]) if c.get("price") is not None else None) for c in data.get("cells") or []}


def parse_flights(payload: dict) -> list[FlightOption]:
    data, options = _data(payload), []
    for item in (data.get("best_flights") or []) + (data.get("other_flights") or []):
        segs = [Segment(airline=s.get("airline") or "", flight_number=s.get("flight_number") or "",
                        dep_airport=(s.get("departure_airport") or {}).get("code") or "",
                        arr_airport=(s.get("arrival_airport") or {}).get("code") or "",
                        dep_time=(s.get("departure_time") or "").replace(" ", "T"),
                        arr_time=(s.get("arrival_time") or "").replace(" ", "T"),
                        duration=s.get("duration_minutes")) for s in item.get("segments") or []]
        if not segs:
            continue
        lays = layovers_from_segments(segs)
        for lay, raw in zip(lays, item.get("layovers") or []):
            if raw.get("duration_minutes") is not None:
                lay.minutes = raw["duration_minutes"]
        price = item.get("price")
        options.append(FlightOption(
            price=float(price) if price is not None else None, airlines=[s.airline for s in segs], segments=segs,
            total_duration=item.get("duration_minutes"), layovers=lays,
            departure_token=item.get("departure_token") or "", booking_token=item.get("booking_token") or "",
            self_transfer=None, extensions=[]))
    return options


def parse_booking(payload: dict, fallback_link: str = "") -> list[BookingOption]:
    # Ob ein Anbieter getrennte Tickets verkauft, liefert diese Quelle nicht → None = unbekannt
    return [BookingOption(seller=o.get("seller") or "?", price=float(o["price"]) if o.get("price") is not None else None,
                          link=o.get("booking_url") or fallback_link, separate_tickets=None)
            for o in _data(payload).get("options") or []]


class ToolzerProvider(Provider):
    name = "toolzer"

    def __init__(self, api_key: str, cfg, usd_per_1k: float = 1.5):
        super().__init__()
        self.api_key = api_key
        self.cfg = cfg
        self.usd_per_call = usd_per_1k / 1000
        self._lock = threading.Lock()

    def _call(self, endpoint: str, params: dict) -> dict:
        payload = request_json(BASE_URL + endpoint, params=params, headers={"x-api-key": self.api_key},
                               timeout=90, retries=2)
        with self._lock:
            self.calls += 1
        return payload

    @property
    def currency(self) -> str:
        return self.cfg.trip.get("currency", "EUR")

    def base_params(self, q: Query) -> dict:
        if q.kind != "roundtrip":
            raise ApiError("Toolzer Hub: nur Hin- und Rückflug eingebaut")
        return {"origin": q.origin, "destination": q.out_to, "departure_date": q.dep_date.isoformat(),
                "return_date": q.ret_date.isoformat(), "adults": 1, "cabin": "economy", "currency": self.currency}

    def grid(self, job) -> dict:
        return parse_grid(self._call("date-grid", {
            "origin": self.cfg.origin, "destination": job.dest,
            "departure_date": job.deps[len(job.deps) // 2].isoformat(),
            "return_date": job.rets[len(job.rets) // 2].isoformat(),
            "adults": 1, "cabin": "economy", "currency": self.currency,
            "stops": STOPS.get(int(self.cfg.filters.get("max_stops", 1)), "any")}), self.currency)

    def search(self, q: Query) -> list[FlightOption]:
        return parse_flights(self._call("search", self.base_params(q)))

    def next_leg(self, q: Query, chosen: FlightOption) -> list[FlightOption]:
        if not chosen.departure_token:
            return []
        return parse_flights(self._call("search", {"departure_token": chosen.departure_token, "currency": self.currency}))

    def booking(self, q: Query, options: list[FlightOption]) -> list[BookingOption]:
        token = options[-1].booking_token if options else ""
        if not token:
            return []
        return parse_booking(self._call("booking-options", {"booking_token": token, "currency": self.currency}),
                             google_flights_link(q))
