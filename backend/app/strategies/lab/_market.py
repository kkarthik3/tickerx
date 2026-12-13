"""The parts of market-lab's ``sm/market.py`` that the copied lab modules use, on platform services.

``DATA`` is the lab's data folder (swing summary, trade logs); ``CLASSIFICATION`` is the Sector Map's NSE
classification (market-lab kept both in ``data/``); the clock is the platform market clock.
"""
from __future__ import annotations

from app.core import market_hours as mh
from app.core.config import get_settings

from . import bars as B

IST = "Asia/Kolkata"
DATA = B.ROOT.parent
CLASSIFICATION = get_settings().data_dir / "sectors" / "classification.json"


def now_ist():
    return mh.now_ist()
