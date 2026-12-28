"""Mock-Modus: erzeugt realistische Antworten im Serpent-Format – ohne API-Key.

Die Antworten laufen durch denselben Parser wie echte Daten. Preise sind
kalibriert auf den Stand 20.12.2026 (FRA–HAN 17 Tage ca. 630–710 €,
FRA–SGN ca. 700–730 €, günstig oft LOT über Warschau) und verändern sich
von Tag zu Tag leicht, damit Verlauf und Diagramme realistisch aussehen.
"""
from __future__ import annotations

import base64
import hashlib
import json
import math
import random
import threading
from datetime import date, datetime, timedelta

from .serpent import SerpentProvider

CALIBRATION_DAY = date(2026, 12, 20)

# Hin+Rück 17 Tage, € pro Person, günstigste "normale" Verbindung ≈ Basis × 0,985
BASE_RT = {"HAN": 655, "SGN": 712, "LTH": 728, "DAD": 768, "CXR": 835, "PQC": 848}

# UTC-Versatz im September (für plausible Ortszeiten)
UTC_OFFSET = {
    "FRA": 2, "WAW": 2, "IST": 3, "DOH": 3, "DXB": 4, "DEL": 5.5, "BKK": 7, "SIN": 8,
    "HKG": 8, "PEK": 8, "ICN": 9, "HAN": 7, "SGN": 7, "LTH": 7, "DAD": 7, "CXR": 7, "PQC": 7,
}
# Flugzeit Frankfurt → Drehkreuz und Drehkreuz → Hanoi (Minuten)
FRA_TO_HUB = {"WAW": 105, "IST": 190, "DOH": 380, "DXB": 375, "DEL": 480, "BKK": 650,
              "SIN": 720, "HKG": 680, "PEK": 590, "ICN": 690}
HUB_TO_HAN = {"WAW": 610, "IST": 540, "DOH": 420, "DXB": 390, "DEL": 260, "BKK": 100,
              "SIN": 190, "HKG": 115, "PEK": 230, "ICN": 290}
DEST_ADJ = {"HAN": 0, "DAD": 25, "CXR": 45, "SGN": 50, "LTH": 50, "PQC": 60}
# Welche Drehkreuze fliegen das Ziel direkt an (sonst Inlandsanschluss mit Vietnam Airlines)
DIRECT_FROM = {
    "HAN": {"WAW", "IST", "DOH", "DXB", "BKK", "SIN", "HKG", "PEK", "ICN"},
    "SGN": {"WAW", "IST", "DOH", "DXB", "BKK", "SIN", "HKG", "PEK", "ICN"},
    "LTH": {"IST", "DOH", "DXB", "SIN", "ICN"},
    "DAD": {"SIN", "HKG", "ICN", "BKK", "DOH"},
    "CXR": {"ICN", "BKK"},
    "PQC": {"SIN", "BKK", "ICN"},
}

# name, Airline, Code, Drehkreuze, Faktor, Umstiegszeiten, Abflug Frankfurt, Merkmale
TEMPLATES = [
    dict(id="LO", airline="LOT", code="LO", hubs=["WAW"], f=0.985, lay=[165], dep="12:10"),
    dict(id="TK", airline="Turkish Airlines", code="TK", hubs=["IST"], f=1.03, lay=[140], dep="18:55"),
    dict(id="QR", airline="Qatar Airways", code="QR", hubs=["DOH"], f=1.07, lay=[120], dep="16:40"),
    dict(id="EK", airline="Emirates", code="EK", hubs=["DXB"], f=1.11, lay=[195], dep="14:30"),
    dict(id="KE", airline="Korean Air", code="KE", hubs=["ICN"], f=1.09, lay=[150], dep="19:20"),
    dict(id="SQ", airline="Singapore Airlines", code="SQ", hubs=["SIN"], f=1.14, lay=[110], dep="21:55"),
    dict(id="VN", airline="Vietnam Airlines", code="VN", hubs=[], f=1.24, lay=[], dep="13:45"),
    dict(id="CA", airline="Air China", code="CA", hubs=["PEK"], f=0.95, lay=[430], dep="20:10"),
    dict(id="AI", airline="Air India", code="AI", hubs=["DEL", "BKK"], f=0.88, lay=[300, 140], dep="21:00",
         second="Thai AirAsia"),
    dict(id="ST", airline="Condor", code="DE", hubs=["BKK"], f=0.82, lay=[245], dep="17:35",
         second="VietJet Air", self_transfer=True),
]
TPL = {t["id"]: t for t in TEMPLATES}

SELLERS = [("Opodo", -7), ("Trip.com", -3), ("Mytrip", -9), ("Expedia", 4), ("Kiwi.com", -12)]


def _rng(*parts) -> random.Random:
    h = hashlib.sha256("|".join(map(str, parts)).encode()).hexdigest()
    return random.Random(int(h[:16], 16))


def _h(text: str) -> int:
    return int(hashlib.sha256(text.encode()).hexdigest()[:8], 16)


def _enc(obj) -> str:
    return base64.urlsafe_b64encode(json.dumps(obj).encode()).decode()


def _dec(token: str):
    return json.loads(base64.urlsafe_b64decode(token.encode()).decode())


def route_base(legs: list[tuple[str, str, str]], run_date: date) -> float:
    """Grundpreis € pro Person für die ganze Reise (vor Airline-Faktor)."""
    vn = [a for leg in legs for a in leg[:2] if a in BASE_RT]
    dep = date.fromisoformat(legs[0][2])
    if len(legs) == 2:
        ret = date.fromisoformat(legs[1][2])
        base = sum(BASE_RT[a] for a in vn) / len(vn) + (25 if len(set(vn)) > 1 else 0)
        stay = (ret - dep).days
        base *= 1 + 0.004 * abs(stay - 17) + (0.07 if stay >= 30 else 0)
    else:
        base = BASE_RT[vn[0]] * (0.56 if legs[0][0] == "FRA" else 0.52)
    base *= 1.03 if dep.weekday() in (4, 5, 6) else 1.0
    base *= 1.02 - 0.003 * (dep.day - 1) if dep.month == 9 else 1.0
    days = (run_date - CALIBRATION_DAY).days
    key = "|".join("-".join(l) for l in legs)
    phase = _rng(key).random() * 6.28
    trend = 1 + 0.0004 * days + 0.035 * math.sin(days / 9 + phase)
    noise = 1 + (_rng(key, run_date).random() - 0.5) * 0.03
    return base * trend * noise


def _leg_segments(tpl: dict, frm: str, to: str, day: str) -> tuple[list[dict], int, list[str]]:
    """Segmente einer Richtung im Serpent-Format bauen."""
    outbound = frm == "FRA"
    vn = to if outbound else frm
    if tpl["id"] == "VN":
        if vn in ("HAN", "SGN"):
            hops = [(frm, to, 690 if vn == "HAN" else 735)]
        else:  # Langstrecke nach HAN, dann Inlandsflug
            hops = [(frm, "HAN", 690), ("HAN", to, 85)] if outbound else [(frm, "HAN", 85), ("HAN", to, 690)]
        lays = [150] * (len(hops) - 1)
        airlines = ["Vietnam Airlines"] * len(hops)
    else:
        hubs = list(tpl["hubs"])
        chain = ["FRA", *hubs]
        hops = []
        for a, b in zip(chain, chain[1:]):
            hops.append((a, b, FRA_TO_HUB[b] if a == "FRA" else 235))
        last = hubs[-1]
        if last in DIRECT_FROM.get(vn, set()):
            hops.append((last, vn, HUB_TO_HAN[last] + DEST_ADJ[vn]))
            lays = list(tpl["lay"])
        else:
            hops.append((last, "SGN", HUB_TO_HAN[last] + 50))
            hops.append(("SGN", vn, 70))
            lays = list(tpl["lay"]) + [130]
        airlines = [tpl["airline"]] * len(hops)
        if tpl.get("second"):
            airlines[-1] = tpl["second"]
        if not outbound:
            hops = [(b, a, m) for a, b, m in reversed(hops)]
            lays = list(reversed(lays))
            airlines = list(reversed(airlines))
    dep_local = datetime.fromisoformat(f"{day}T{tpl['dep'] if outbound else '10:25'}")
    if not outbound:
        dep_local += timedelta(minutes=(_h(tpl["id"]) % 5) * 37)
    utc = dep_local - timedelta(hours=UTC_OFFSET[hops[0][0]])
    segs, total, extras = [], 0, []
    for i, (a, b, minutes) in enumerate(hops):
        arr_utc = utc + timedelta(minutes=minutes)
        code = tpl["code"] if airlines[i] == tpl["airline"] else ("VJ" if "VietJet" in airlines[i] else "FD")
        if airlines[i] == "Vietnam Airlines":
            code = "VN"
        segs.append({
            "airline": airlines[i],
            "flight_number": f"{code} {100 + (_h(a + b + tpl["id"]) % 800)}",
            "departure_airport": {"id": a, "name": a},
            "arrival_airport": {"id": b, "name": b},
            "departure_time": (utc + timedelta(hours=UTC_OFFSET[a])).strftime("%Y-%m-%dT%H:%M"),
            "arrival_time": (arr_utc + timedelta(hours=UTC_OFFSET[b])).strftime("%Y-%m-%dT%H:%M"),
            "duration": minutes,
            "airplane": "Boeing 787" if minutes > 300 else "Airbus A321",
            "codeshares": [],
        })
        total += minutes
        if i < len(lays):
            utc = arr_utc + timedelta(minutes=lays[i])
            total += lays[i]
    if tpl.get("self_transfer"):
        extras.append("Self transfer")
    return segs, total, extras


class MockProvider(SerpentProvider):
    name = "mock"

    def __init__(self, cfg, run_date: date | None = None, fail_keys: set | None = None):
        super().__init__(api_key="mock", cfg=cfg, usd_per_1k=cfg.budget.get("usd_per_1k_calls", 0.6))
        self.run_date = run_date or date.today()
        self.fail_keys = fail_keys or set()
        self._lock = threading.Lock()

    def grid(self, job) -> dict:
        """Raster passend zu search(): günstigste Verbindung mit höchstens 1 Stopp."""
        if job.key in self.fail_keys:
            from ..http import ApiError
            raise ApiError("Mock: simulierter Ausfall", status=503, retryable=True)
        with self._lock:
            self.calls += 1
        # Ganzes Land: der günstigste Flughafen zählt
        airports = self.cfg.country(job.dest).get("airports") or [job.dest]
        return {(d, r): float(round(0.96 * min(route_base(
            [("FRA", a, d.isoformat()), (a, "FRA", r.isoformat())], self.run_date) for a in airports)))
            for d, r in job.pairs()}

    def _legs(self, p: dict) -> list[tuple[str, str, str]]:
        if p.get("multi_city"):
            return [tuple(x.split(":")) for x in p["multi_city"].split(",")]
        legs = [(p["departure_id"], p["arrival_id"], p["outbound_date"])]
        if p.get("return_date"):
            legs.append((p["arrival_id"], p["departure_id"], p["return_date"]))
        return legs

    def _call(self, params: dict) -> dict:
        from ..http import ApiError

        legs = self._legs(params)
        key = "|".join("-".join(l) for l in legs)
        if key in self.fail_keys:
            raise ApiError("Mock: simulierter Ausfall", status=503, retryable=True)
        self.calls += 1
        base = route_base(legs, self.run_date)

        def price_for(tpl):
            r = _rng(key, tpl["id"], self.run_date).random()
            return round(base * tpl["f"] * (1 + (r - 0.5) * 0.05))

        if params.get("booking_token"):
            info = _dec(params["booking_token"])
            tpl, price = TPL[info["t"]], info["p"]
            opts = [{"seller": tpl["airline"], "price": price, "link": "https://www.google.com/travel/flights",
                     "phone": "", "flight_numbers": [], "tickets": []}]
            r = _rng(key, "sellers", self.run_date)
            for name, delta in r.sample(SELLERS, 3):
                tickets = [{"seller": "Condor"}, {"seller": "VietJet Air"}] if tpl.get("self_transfer") else []
                opts.append({"seller": name, "price": price + delta + r.randint(-3, 3),
                             "link": f"https://www.google.com/travel/clk?mock={name}", "phone": "",
                             "flight_numbers": [], "tickets": tickets})
            if tpl.get("self_transfer"):
                opts[0]["tickets"] = [{"seller": "Condor"}, {"seller": "VietJet Air"}]
            return {"success": True, "flights": [], "booking_options": opts}

        if params.get("departure_token"):
            info = _dec(params["departure_token"])
            chosen, chosen_price = info["t"], info["p"]
            leg = legs[1]
            flights = []
            for tpl in TEMPLATES:
                if tpl.get("self_transfer") != TPL[chosen].get("self_transfer") and tpl["id"] != chosen:
                    continue
                segs, total, ext = _leg_segments(tpl, leg[0], leg[1], leg[2])
                delta = 0 if tpl["id"] == chosen else 40 + _rng(key, tpl["id"], "ret").randint(0, 160)
                p = chosen_price + delta
                flights.append(self._flight(tpl, segs, total, ext, p, dep_tok="",
                                            book_tok=_enc({"t": tpl["id"], "p": p})))
            return self._envelope(params, flights)

        flights = []
        leg = legs[0]
        for tpl in TEMPLATES:
            if tpl["id"] == "VN" and leg[0] != "FRA" and leg[1] != "FRA":
                continue
            segs, total, ext = _leg_segments(tpl, leg[0], leg[1], leg[2])
            p = price_for(tpl)
            dep_tok = _enc({"t": tpl["id"], "p": p}) if len(legs) > 1 else ""
            book_tok = _enc({"t": tpl["id"], "p": p})
            flights.append(self._flight(tpl, segs, total, ext, p, dep_tok, book_tok))
        return self._envelope(params, flights)

    @staticmethod
    def _flight(tpl, segs, total, ext, price, dep_tok, book_tok) -> dict:
        return {
            "airlines": list(dict.fromkeys(s["airline"] for s in segs)),
            "price": price,
            "total_duration": total,
            "stops": len(segs) - 1,
            "segments": segs,
            "layovers": [],
            "best": tpl["id"] == "LO",
            "extensions": ext,
            "departure_token": dep_tok,
            "booking_token": book_tok,
        }

    def _envelope(self, params, flights) -> dict:
        prices = [f["price"] for f in flights]
        return {
            "success": True,
            "departure_id": params.get("departure_id", ""),
            "arrival_id": params.get("arrival_id", ""),
            "outbound_date": params.get("outbound_date", ""),
            "return_date": params.get("return_date", ""),
            "currency": "EUR",
            "flights": flights,
            "lowest_price": min(prices) if prices else None,
            "price_level": "typical",
            "typical_price_low": None,
            "typical_price_high": None,
            "price_history": [],
            "booking_options": [],
        }


class MockCrosscheck:
    """Mock für den Travelpayouts-Gegencheck."""

    name = "travelpayouts-mock"

    def __init__(self, cfg, run_date: date | None = None):
        self.cfg = cfg
        self.run_date = run_date or date.today()
        self.calls = 0

    def cheapest(self, dest: str, stay_min: int, stay_max: int) -> dict | None:
        self.calls += 1
        r = _rng("tp", dest, self.run_date)
        if dest not in BASE_RT or r.random() < 0.15:
            return None  # Cache hat oft Lücken
        dep = self.cfg.departure_from + timedelta(days=r.randint(0, 12))
        stay = r.randint(stay_min, stay_max)
        legs = [("FRA", dest, dep.isoformat()), (dest, "FRA", (dep + timedelta(days=stay)).isoformat())]
        price = round(route_base(legs, self.run_date) * (0.96 + r.random() * 0.1))
        return {"dest": dest, "dep_date": dep.isoformat(), "ret_date": legs[1][2], "stay": stay,
                "price_pp": float(price), "airline": r.choice(["LO", "TK", "QR", "CA"]),
                "stops_out": 1, "stops_back": 1, "link": "https://www.aviasales.com/"}


class MockFluegeDe:
    """Mock für den Vergleich mit fluege.de."""

    name = "fluege.de (Mock)"

    def __init__(self, cfg, run_date: date | None = None):
        self.run_date = run_date or date.today()

    def check(self, q) -> dict | None:
        r = _rng("fluege", q.key, self.run_date)
        if r.random() < 0.4:
            return None  # findet in Wirklichkeit oft nichts
        base = route_base([("FRA", q.out_to, q.dep_date.isoformat()), (q.out_to, "FRA", q.ret_date.isoformat())], self.run_date)
        return {"price_pp": round(base * (1 + r.random() * 0.15), 2), "airline": r.choice(["LO", "AI", "TK"]),
                "link": "https://www.fluege.de/"}
