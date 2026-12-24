"""Serpent API – Google-Flüge-Daten, Pay-as-you-go.

Doku: https://apiserpent.com/docs (Abschnitt Google Flights), Stand 20.12.2026.
GET https://apiserpent.com/api/google/flights, Header X-API-Key.
Ablauf Hin+Rück: Suche → (departure_token) Rückflug → (booking_token) Anbieter;
jeder Schritt ist eine eigene, abgerechnete Abfrage. Fehler (4xx/5xx) kosten nichts.
"""
from __future__ import annotations

from ..http import ApiError, request_json
from ..models import BookingOption, FlightOption, Query, Segment
from .base import Provider, has_self_transfer_marker, layovers_from_segments

BASE_URL = "https://apiserpent.com/api/google/flights"


def parse_flights(payload: dict) -> list[FlightOption]:
    if payload.get("success") is False:
        raise ApiError(f"Serpent meldet Fehler: {payload.get('error') or payload.get('message')}")
    if "flights" not in payload:
        raise ApiError("Antwort ohne 'flights' – Format geändert?")
    options = []
    for item in payload.get("flights") or []:
        segments = [
            Segment(
                airline=s.get("airline", ""),
                flight_number=s.get("flight_number", ""),
                dep_airport=(s.get("departure_airport") or {}).get("id", ""),
                arr_airport=(s.get("arrival_airport") or {}).get("id", ""),
                dep_time=s.get("departure_time", ""),
                arr_time=s.get("arrival_time", ""),
                duration=s.get("duration"),
            )
            for s in item.get("segments") or []
        ]
        if not segments:
            continue
        price = item.get("price")
        texts = list(item.get("extensions") or []) + [str(l) for l in item.get("layovers") or []]
        options.append(
            FlightOption(
                price=float(price) if price is not None else None,
                airlines=list(item.get("airlines") or [s.airline for s in segments]),
                segments=segments,
                total_duration=item.get("total_duration"),
                layovers=layovers_from_segments(segments),
                departure_token=item.get("departure_token") or "",
                booking_token=item.get("booking_token") or "",
                self_transfer=True if has_self_transfer_marker(texts) else None,
                extensions=list(item.get("extensions") or []),
            )
        )
    return options


def parse_booking(payload: dict) -> list[BookingOption]:
    result = []
    for b in payload.get("booking_options") or []:
        tickets = b.get("tickets") or []
        result.append(
            BookingOption(
                seller=b.get("seller", "") or "?",
                price=float(b["price"]) if b.get("price") is not None else None,
                link=b.get("link") or "",
                separate_tickets=len(tickets) > 0,
            )
        )
    return result


class SerpentProvider(Provider):
    name = "serpent"

    def __init__(self, api_key: str, cfg, usd_per_1k: float = 0.60):
        super().__init__()
        self.api_key = api_key
        self.cfg = cfg
        self.usd_per_call = usd_per_1k / 1000

    # -- Parameter ---------------------------------------------------------
    def base_params(self, q: Query) -> dict:
        t = self.cfg.trip
        p = {
            "adults": 1,
            "travel_class": "economy",
            "currency": t.get("currency", "EUR"),
            "country": t.get("country", "de"),
            "language": t.get("language", "de"),
        }
        o = q.origin
        if q.kind == "roundtrip":
            p.update(departure_id=o, arrival_id=q.out_to, outbound_date=q.dep_date.isoformat(),
                     return_date=q.ret_date.isoformat())
        elif q.kind == "openjaw":
            p["multi_city"] = (
                f"{o}:{q.out_to}:{q.dep_date.isoformat()},{q.back_from}:{o}:{q.ret_date.isoformat()}"
            )
        elif q.kind == "oneway_out":
            p.update(departure_id=o, arrival_id=q.out_to, outbound_date=q.dep_date.isoformat())
        elif q.kind == "oneway_back":
            p.update(departure_id=q.back_from, arrival_id=o, outbound_date=q.ret_date.isoformat())
        return p

    def _call(self, params: dict) -> dict:
        payload = request_json(BASE_URL, params=params, headers={"X-API-Key": self.api_key}, timeout=60)
        self.calls += 1  # nur erfolgreiche Abfragen werden abgerechnet
        return payload

    # -- Schnittstelle -----------------------------------------------------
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
        return parse_booking(self._call({**self.base_params(q), "booking_token": token}))
