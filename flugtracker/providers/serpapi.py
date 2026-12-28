"""SerpApi – Google-Flüge-Daten (Alternative; Gratis-Plan 250 Suchen/Monat).

Doku: https://serpapi.com/google-flights-api, Stand 20.12.2026.
GET https://serpapi.com/search?engine=google_flights&api_key=…
type: 1 Hin+Rück, 2 One-Way, 3 Multi-City (multi_city_json).
Gecachte (1 h) und fehlgeschlagene Suchen zählen nicht.
"""
from __future__ import annotations

import json
import threading
from datetime import date

from ..http import ApiError, request_json
from ..models import BookingOption, FlightOption, Query, Segment
from .base import Provider, google_flights_link, has_self_transfer_marker, layovers_from_segments

BASE_URL = "https://serpapi.com/search"
ACCOUNT_URL = "https://serpapi.com/account.json"


def parse_flights(payload: dict) -> list[FlightOption]:
    if payload.get("error"):
        # "hasn't returned any results" ist kein technischer Fehler
        if "any results" in str(payload["error"]).lower():
            return []
        raise ApiError(f"SerpApi meldet Fehler: {payload['error']}")
    options = []
    for item in (payload.get("best_flights") or []) + (payload.get("other_flights") or []):
        segs = []
        for f in item.get("flights") or []:
            segs.append(
                Segment(
                    airline=f.get("airline", ""),
                    flight_number=f.get("flight_number", ""),
                    dep_airport=(f.get("departure_airport") or {}).get("id", ""),
                    arr_airport=(f.get("arrival_airport") or {}).get("id", ""),
                    dep_time=((f.get("departure_airport") or {}).get("time") or "").replace(" ", "T"),
                    arr_time=((f.get("arrival_airport") or {}).get("time") or "").replace(" ", "T"),
                    duration=f.get("duration"),
                )
            )
        if not segs:
            continue
        derived = layovers_from_segments(segs)
        # SerpApi liefert Umstiegsdauer direkt – genauer als die Ableitung
        for lay, raw in zip(derived, item.get("layovers") or []):
            if raw.get("duration") is not None:
                lay.minutes = raw["duration"]
            lay.overnight = bool(raw.get("overnight", lay.overnight))
        texts = list(item.get("extensions") or [])
        for f in item.get("flights") or []:
            texts += f.get("extensions") or []
        for raw in item.get("layovers") or []:
            texts.append(raw.get("name", ""))
            if raw.get("change_of_airport") or raw.get("self_transfer"):
                texts.append("self transfer")
        price = item.get("price")
        options.append(
            FlightOption(
                price=float(price) if price is not None else None,
                airlines=[s.airline for s in segs],
                segments=segs,
                total_duration=item.get("total_duration"),
                layovers=derived,
                departure_token=item.get("departure_token") or "",
                booking_token=item.get("booking_token") or "",
                self_transfer=True if has_self_transfer_marker(texts) else None,
                extensions=list(item.get("extensions") or []),
            )
        )
    return options


def parse_grid(payload: dict) -> dict[tuple[date, date], float | None]:
    """Antwort von engine=google_flights_calendar."""
    if payload.get("error"):
        if "any results" in str(payload["error"]).lower():
            return {}
        raise ApiError(f"SerpApi meldet Fehler: {payload['error']}")
    if "prices" not in payload:
        raise ApiError("Unerwartete Antwort: 'prices' fehlt")
    return {(date.fromisoformat(c["outbound_date"]), date.fromisoformat(c["return_date"])):
            (float(c["price"]) if c.get("price") is not None else None)
            for c in payload["prices"] if c.get("return_date")}


def parse_booking(payload: dict, fallback_link: str = "") -> list[BookingOption]:
    result = []
    for b in payload.get("booking_options") or []:
        part = b.get("together") or b.get("departing") or {}
        price = part.get("price")
        if b.get("separate_tickets") and b.get("departing") and b.get("returning"):
            p1, p2 = b["departing"].get("price"), b["returning"].get("price")
            price = (p1 or 0) + (p2 or 0) if p1 is not None and p2 is not None else None
        req = part.get("booking_request") or {}
        # Links mit post_data lassen sich nicht als einfacher Link öffnen → Google-Flüge-Link
        link = req.get("url") if req.get("url") and not req.get("post_data") else fallback_link
        result.append(
            BookingOption(
                seller=part.get("book_with", "?"),
                price=float(price) if price is not None else None,
                link=link or fallback_link,
                separate_tickets=bool(b.get("separate_tickets")),
            )
        )
    return result


class SerpApiProvider(Provider):
    name = "serpapi"

    def __init__(self, api_key: str, cfg, usd_per_call: float = 0.025):
        super().__init__()
        self.api_key = api_key
        self.cfg = cfg
        self.usd_per_call = usd_per_call
        self._lock = threading.Lock()

    def quota(self, today) -> tuple[int, int] | None:
        """Kontostand abfragen (kostet keine Suche). Schlägt das fehl, zählt die eigene Statistik."""
        try:
            a = request_json(ACCOUNT_URL, params={"api_key": self.api_key}, timeout=30)
            return int(a["total_searches_left"]), (date.fromisoformat(a["plan_renewal_date"][:10]) - today).days
        except (ApiError, KeyError, TypeError, ValueError):
            return None

    def grid(self, job) -> dict:
        t = self.cfg.trip
        if len(job.stays) == 1:   # eine Reisedauer, alle Hinflugtage
            span = {"round_trip_days": job.stays[0], "date_range_end": job.deps[-1].isoformat()}
        else:                     # ein Hinflugtag, alle Rückflugtage
            span = {"fixed_outbound_date": "true", "date_range_end": job.rets[-1].isoformat()}
        return parse_grid(self._call({
            "engine": "google_flights_calendar", "api_key": self.api_key, "type": 1,
            "departure_id": self.cfg.origin, "arrival_id": self.cfg.country(job.dest).get("id", job.dest),
            "date_range_start": job.deps[0].isoformat(), **span,
            "adults": 1, "travel_class": 1, "stops": int(self.cfg.filters.get("max_stops", 1)) + 1,
            "currency": t.get("currency", "EUR"), "hl": t.get("language", "de"), "gl": t.get("country", "de")}))

    def base_params(self, q: Query) -> dict:
        t = self.cfg.trip
        p = {
            "engine": "google_flights",
            "api_key": self.api_key,
            "adults": 1,
            "travel_class": 1,
            "currency": t.get("currency", "EUR"),
            "hl": t.get("language", "de"),
            "gl": t.get("country", "de"),
        }
        o = q.origin
        if q.kind == "roundtrip":
            p.update(type=1, departure_id=o, arrival_id=q.out_to,
                     outbound_date=q.dep_date.isoformat(), return_date=q.ret_date.isoformat())
        elif q.kind == "openjaw":
            p.update(type=3, multi_city_json=json.dumps([
                {"departure_id": o, "arrival_id": q.out_to, "date": q.dep_date.isoformat()},
                {"departure_id": q.back_from, "arrival_id": o, "date": q.ret_date.isoformat()},
            ]))
        elif q.kind == "oneway_out":
            p.update(type=2, departure_id=o, arrival_id=q.out_to, outbound_date=q.dep_date.isoformat())
        else:
            p.update(type=2, departure_id=q.back_from, arrival_id=o, outbound_date=q.ret_date.isoformat())
        return p

    def _call(self, params: dict) -> dict:
        payload = request_json(BASE_URL, params=params, timeout=90)
        meta = payload.get("search_metadata") or {}
        if not meta.get("cached"):
            with self._lock:
                self.calls += 1
        return payload

    def search(self, q: Query) -> list[FlightOption]:
        return parse_flights(self._call(self.base_params(q)))

    def next_leg(self, q: Query, chosen: FlightOption) -> list[FlightOption]:
        if not chosen.departure_token:
            return []
        return parse_flights(self._call({**self.base_params(q), "departure_token": chosen.departure_token}))

    def booking(self, q: Query, options: list[FlightOption]) -> list[BookingOption]:
        token = options[-1].booking_token if options else ""
        if not token:
            return []
        params = {k: v for k, v in self.base_params(q).items()}
        params["booking_token"] = token
        return parse_booking(self._call(params), google_flights_link(q))
