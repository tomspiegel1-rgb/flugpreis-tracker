"""Gemeinsame Basis für alle Datenquellen ("Provider")."""
from __future__ import annotations

import base64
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

    def quota(self, today) -> tuple[int, int] | None:
        """Optional: (übrige Abfragen, Tage bis zum neuen Kontingent) laut Anbieter."""
        return None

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


def _pb(field: int, value) -> bytes:
    """Ein Feld im Protobuf-Format (nur Zahlen < 128 und kurze Texte/Blöcke – mehr braucht der Link nicht)."""
    def varint(n: int) -> bytes:
        out = b""
        while n > 127:
            out, n = out + bytes([n & 127 | 128]), n >> 7
        return out + bytes([n])
    if isinstance(value, int):
        return varint(field << 3) + varint(value)
    value = value.encode() if isinstance(value, str) else value
    return varint(field << 3 | 2) + varint(len(value)) + value


def flights_link(cfg, dest: str, dep: str, ret: str) -> str:
    """Google-Flüge-Suche für Hin+Rück mit festem Datum und Stopp-Filter. Bei Ländern stehen alle
    Flughäfen drin, denn der einfache Text-Link ("Flights to Vietnam on …") verliert dort das Datum."""
    home, away = [cfg.origin], cfg.country(dest).get("airports") or [dest]

    def leg(day, a, b):
        return _pb(3, _pb(2, day) + _pb(5, int(cfg.filters.get("max_stops", 1)))
                   + b"".join(_pb(13, _pb(1, 1) + _pb(2, x)) for x in a)
                   + b"".join(_pb(14, _pb(1, 1) + _pb(2, x)) for x in b))
    msg = leg(dep, home, away) + leg(ret, away, home) + _pb(8, 1) + _pb(9, 1) + _pb(19, 1)
    tfs = base64.urlsafe_b64encode(msg).decode().rstrip("=")
    return f"https://www.google.com/travel/flights/search?tfs={tfs}&hl=de&curr=EUR"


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
