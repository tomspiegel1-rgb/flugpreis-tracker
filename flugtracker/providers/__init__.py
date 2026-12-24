"""Austauschbare Datenquellen. Neue Quelle: Klasse mit search/next_leg/booking
(siehe base.Provider) schreiben und hier in make_primary eintragen."""
from __future__ import annotations

import os
from datetime import date

from ..config import Config, secret
from .base import Provider
from .fluege import FluegeDe
from .mock import MockCrosscheck, MockFluegeDe, MockProvider
from .serpapi import SerpApiProvider
from .serpent import SerpentProvider
from .toolzer import ToolzerProvider
from .travelpayouts import TravelpayoutsProvider

KEY_FOR = {"serpent": "SERPENT_API_KEY", "serpapi": "SERPAPI_API_KEY",
           "toolzer": "TOOLZERHUB_API_KEY"}


class MissingKey(RuntimeError):
    pass


def resolve_mode(cfg: Config) -> str:
    """'mock' oder 'live'."""
    mode = os.environ.get("FLUG_MODE") or cfg.general.get("mode", "auto")
    if mode in ("mock", "live"):
        return mode
    primary = cfg.providers.get("primary", "serpent")
    return "live" if secret(KEY_FOR.get(primary, "")) else "mock"


def make_primary(cfg: Config, mode: str, run_date: date) -> Provider:
    if mode == "mock":
        return MockProvider(cfg, run_date)
    primary = cfg.providers.get("primary", "serpent")
    key = secret(KEY_FOR.get(primary, ""))
    if not key:
        raise MissingKey(f"{KEY_FOR.get(primary, primary)} fehlt – bitte als Secret/.env setzen.")
    if primary == "serpent":
        return SerpentProvider(key, cfg, cfg.budget.get("usd_per_1k_calls", 0.60))
    if primary == "serpapi":
        return SerpApiProvider(key, cfg)
    if primary == "toolzer":
        return ToolzerProvider(key, cfg, cfg.budget.get("usd_per_1k_toolzer", 1.5))
    raise ValueError(f"Unbekannter Provider: {primary}")


def make_comparison(cfg: Config, mode: str, run_date: date):
    """Vergleichsportal für die günstigsten Raster-Treffer."""
    if cfg.grid.get("compare") != "fluege.de":
        return None
    return MockFluegeDe(cfg, run_date) if mode == "mock" else FluegeDe(cfg)


def make_crosscheck(cfg: Config, mode: str, run_date: date):
    name = cfg.providers.get("crosscheck", "")
    if not name:
        return None
    if mode == "mock":
        return MockCrosscheck(cfg, run_date)
    if name == "travelpayouts":
        token = secret("TRAVELPAYOUTS_TOKEN")
        return TravelpayoutsProvider(token, cfg) if token else None
    return None
