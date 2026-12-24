"""Gemeinsame Basis für alle Datenquellen ("Provider")."""
from __future__ import annotations

import urllib.parse
from datetime import datetime

from ..http import ApiError
from ..models import BookingOption, FlightOption, Layover, Query, Segment

SELF_TRANSFER_MARKERS = (
    "self transfer",
    "self-transfer",
    "separate tickets",
    "eigener transfer",
    "selbst umsteigen",
    "getrennte tickets",
)


class Provider:
    """Schnittstelle. Neue Quelle = Unterklasse mit diesen drei Methoden."""

    name = "base"
    #: Kosten pro abgerechneter Abfrage in USD (für die Budget-Rechnung)
    usd_per_call = 0.0

    def __init__(self) -> None:
        self.calls = 0  # abgerechnete Abfragen in diesem Lauf

    def grid(self, job) -> dict:
        """Optional: Preisraster {(Hinflug, Rückflug): Preis p. P. oder None} für einen GridJob."""
        raise ApiError(f"Die Datenquelle '{self.name}' kann kein Preisraster. "
                       "In config.toml primary = \"toolzer\" oder \"serpapi\" setzen.", status=403)

    def search(self, q: Query) -> list[FlightOption]:
        """Erste Suche. Bei Hin+Rück enthält price den Gesamtpreis pro Person."""
        raise NotImplementedError

    def next_leg(self, q: Query, chosen: FlightOption) -> list[FlightOption]:
        """Rückflug-Optionen zum gewählten Hinflug (price = Gesamtpreis)."""
        raise NotImplementedError

    def booking(self, q: Query, options: list[FlightOption]) -> list[BookingOption]:
        """Buchungsanbieter für die gewählte Kombination (letzte Option zählt)."""
        raise NotImplementedError


def parse_time(value: str | None) -> datetime | None:
    if not value:
        return None
    value = value.strip().replace(" ", "T")
    for fmt in ("%Y-%m-%dT%H:%M", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(value[:19] if fmt.endswith("%S") else value[:16], fmt)
        except ValueError:
            continue
    return None


def layovers_from_segments(segments: list[Segment]) -> list[Layover]:
    """Umstiege aus den Segmenten ableiten (Dauer, über Nacht, Flughafenwechsel)."""
    result = []
    for a, b in zip(segments, segments[1:]):
        t1, t2 = parse_time(a.arr_time), parse_time(b.dep_time)
        minutes = int((t2 - t1).total_seconds() // 60) if t1 and t2 else None
        overnight = bool(t1 and t2 and t1.date() != t2.date())
        change = f"{a.arr_airport}→{b.dep_airport}" if a.arr_airport != b.dep_airport else None
        result.append(Layover(airport=a.arr_airport, minutes=minutes, overnight=overnight, airport_change=change))
    return result


def has_self_transfer_marker(texts) -> bool:
    joined = " ".join(str(t) for t in texts if t).lower()
    return any(m in joined for m in SELF_TRANSFER_MARKERS)


def google_flights_link(q: Query, currency: str = "EUR", lang: str = "de") -> str:
    """Link auf die passende Google-Flüge-Suche (Fallback, falls kein Anbieter-Link)."""
    if q.kind == "roundtrip":
        text = f"Flights from {q.origin} to {q.out_to} on {q.dep_date} through {q.ret_date}"
    elif q.kind == "openjaw":
        text = (
            f"Flights from {q.origin} to {q.out_to} on {q.dep_date} "
            f"and from {q.back_from} to {q.origin} on {q.ret_date}"
        )
    elif q.kind == "oneway_out":
        text = f"One way flights from {q.origin} to {q.out_to} on {q.dep_date}"
    else:
        text = f"One way flights from {q.back_from} to {q.origin} on {q.ret_date}"
    params = {"q": text + " economy", "hl": lang, "curr": currency}
    return "https://www.google.com/travel/flights?" + urllib.parse.urlencode(params)
