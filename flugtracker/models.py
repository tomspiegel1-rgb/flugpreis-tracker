"""Datenmodelle: Abfrage (Query), Flugoption (vom Provider) und gespeichertes Angebot (Offer)."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import date, datetime


@dataclass(frozen=True)
class Query:
    track: str                 # "A" oder "B"
    kind: str                  # roundtrip | openjaw | oneway_out | oneway_back
    origin: str                # FRA
    out_to: str | None         # Ankunftsflughafen Hinflug (None bei oneway_back)
    back_from: str | None      # Abflughafen Rückflug (None bei oneway_out)
    dep_date: date | None      # Hinflugdatum (None bei oneway_back)
    ret_date: date | None      # Rückflugdatum (None bei oneway_out)
    group: str = ""
    priority: int = 9
    every_days: int = 1
    slot: int = 0  # Position in der Plangruppe, verteilt die Abfragen gleichmäßig auf die Tage

    @property
    def stay(self) -> int | None:
        if self.dep_date and self.ret_date:
            return (self.ret_date - self.dep_date).days
        return None

    @property
    def dest_label(self) -> str:
        if self.kind == "openjaw":
            return f"{self.out_to}/{self.back_from}"
        return self.out_to or self.back_from or "?"

    @property
    def key(self) -> str:
        return "|".join(
            [
                self.track,
                self.kind,
                self.out_to or "-",
                self.back_from or "-",
                self.dep_date.isoformat() if self.dep_date else "-",
                self.ret_date.isoformat() if self.ret_date else "-",
            ]
        )

    @property
    def is_round(self) -> bool:
        return self.kind in ("roundtrip", "openjaw")

    def route_text(self) -> str:
        o = self.origin
        if self.kind == "roundtrip":
            return f"{o} ⇄ {self.out_to}"
        if self.kind == "openjaw":
            return f"{o} → {self.out_to} · {self.back_from} → {o}"
        if self.kind == "oneway_out":
            return f"{o} → {self.out_to}"
        return f"{self.back_from} → {o}"


@dataclass
class Segment:
    airline: str
    flight_number: str
    dep_airport: str
    arr_airport: str
    dep_time: str  # ISO lokal "2027-09-08T13:45"
    arr_time: str
    duration: int | None = None  # Minuten


@dataclass
class Layover:
    airport: str
    minutes: int | None
    overnight: bool = False
    airport_change: str | None = None  # z. B. "CDG→ORY"


@dataclass
class FlightOption:
    """Eine Zeile aus den Suchergebnissen, normalisiert (unabhängig vom Provider)."""

    price: float | None
    airlines: list[str]
    segments: list[Segment]
    total_duration: int | None
    layovers: list[Layover] = field(default_factory=list)
    departure_token: str = ""
    booking_token: str = ""
    self_transfer: bool | None = None
    extensions: list[str] = field(default_factory=list)

    @property
    def stops(self) -> int:
        return max(0, len(self.segments) - 1)


@dataclass
class BookingOption:
    seller: str
    price: float | None
    link: str
    separate_tickets: bool = False


@dataclass
class Leg:
    """Zusammenfassung einer Richtung für die Anzeige."""

    stops: int | None = None
    duration: int | None = None          # Minuten
    airlines: list[str] = field(default_factory=list)
    via: list[str] = field(default_factory=list)
    dep_time: str = ""
    arr_time: str = ""
    max_layover: int | None = None
    min_layover: int | None = None
    overnight_layover: bool = False
    airport_change: str | None = None
    flight_numbers: list[str] = field(default_factory=list)

    @classmethod
    def from_option(cls, opt: FlightOption) -> "Leg":
        lays = [l.minutes for l in opt.layovers if l.minutes is not None]
        change = next((l.airport_change for l in opt.layovers if l.airport_change), None)
        return cls(
            stops=opt.stops,
            duration=opt.total_duration,
            airlines=list(dict.fromkeys(opt.airlines)),
            via=[l.airport for l in opt.layovers],
            dep_time=opt.segments[0].dep_time if opt.segments else "",
            arr_time=opt.segments[-1].arr_time if opt.segments else "",
            max_layover=max(lays) if lays else None,
            min_layover=min(lays) if lays else None,
            overnight_layover=any(l.overnight for l in opt.layovers),
            airport_change=change,
            flight_numbers=[s.flight_number for s in opt.segments],
        )


@dataclass
class Offer:
    """Ein gespeichertes Angebot (ein Eintrag im Daten-Archiv)."""

    query_key: str
    queried_at: str          # ISO-Zeitpunkt der Abfrage
    track: str
    kind: str
    dest: str                # Label für Tabellen, z. B. "HAN" oder "HAN/SGN"
    route: str
    dep_date: str | None
    ret_date: str | None
    stay: int | None
    price_pp: float          # EUR pro Person (gesamt für Hin+Rück bzw. One-Way)
    out: Leg | None = None
    back: Leg | None = None  # None = Rückflug-Details nicht geprüft
    self_transfer: bool | None = None
    seller: str = ""
    booking_link: str = ""
    return_link: str = ""     # bei 2 One-Way-Tickets: Link zum Rückflug
    provider: str = ""
    verified: bool = False   # Rückflug + Buchungsoptionen geprüft
    warnings: list[str] = field(default_factory=list)
    recommended: bool = False
    note: str = ""

    @property
    def airlines(self) -> list[str]:
        names: list[str] = []
        for leg in (self.out, self.back):
            if leg:
                names += leg.airlines
        return list(dict.fromkeys(names))

    def to_dict(self) -> dict:
        d = asdict(self)
        d["airlines"] = self.airlines
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "Offer":
        d = dict(d)
        d.pop("airlines", None)
        for k in ("out", "back"):
            if d.get(k):
                d[k] = Leg(**d[k])
        return cls(**d)


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")
