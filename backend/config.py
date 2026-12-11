"""Instrument metadata, market hours and persisted user settings."""
from __future__ import annotations

import json
import os
from datetime import date, datetime, time as dtime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
DATA_DIR.mkdir(exist_ok=True)
SETTINGS_FILE = DATA_DIR / "settings.json"
DB_FILE = DATA_DIR / "gex.sqlite3"

load_dotenv(ROOT / ".env")

IST = ZoneInfo("Asia/Kolkata")

# Instruments. Indices: Dhan underlying ids in segment IDX_I, options on the index (Black-Scholes).
# MCX: options on futures (Black-76). `security_id` is the commodity id Dhan's option chain accepts;
# the underlying future for each option expiry is resolved daily from Dhan's instrument list.
# `lot` = units per contract (indices) or price multiplier per contract (MCX: Rs per 1 point).
# Lot sizes change periodically, so they are editable from the Settings page.
INSTRUMENTS: dict[str, dict] = {
    "NIFTY": {"kind": "index", "label": "NIFTY", "exchange": "NSE", "security_id": 13, "segment": "IDX_I",
              "lot": 65, "step": 50, "demo_spot": 25850},
    "BANKNIFTY": {"kind": "index", "label": "BANKNIFTY", "exchange": "NSE", "security_id": 25, "segment": "IDX_I",
                  "lot": 30, "step": 100, "demo_spot": 58600},
    "FINNIFTY": {"kind": "index", "label": "FINNIFTY", "exchange": "NSE", "security_id": 27, "segment": "IDX_I",
                 "lot": 60, "step": 50, "demo_spot": 27400},
    "MIDCPNIFTY": {"kind": "index", "label": "MIDCP", "exchange": "NSE", "security_id": 442, "segment": "IDX_I",
                   "lot": 120, "step": 25, "demo_spot": 13600},
    "SENSEX": {"kind": "index", "label": "SENSEX", "exchange": "BSE", "security_id": 51, "segment": "IDX_I",
               "lot": 20, "step": 100, "demo_spot": 84500},
    # GOLD quotes Rs/10 g, 1 kg contract -> x100. GOLDM 100 g -> x10. CRUDEOIL 100 bbl -> x100. CRUDEOILM 10 bbl -> x10.
    "GOLD": {"kind": "mcx", "label": "GOLD", "exchange": "MCX", "security_id": 114, "segment": "MCX_COMM",
             "lot": 100, "step": None, "demo_step": 500, "demo_spot": 129800},
    "GOLDM": {"kind": "mcx", "label": "GOLD M", "exchange": "MCX", "security_id": 117, "segment": "MCX_COMM",
              "lot": 10, "step": None, "demo_step": 500, "demo_spot": 129700},
    "CRUDEOIL": {"kind": "mcx", "label": "CRUDE", "exchange": "MCX", "security_id": 294, "segment": "MCX_COMM",
                 "lot": 100, "step": None, "demo_step": 50, "demo_spot": 7640},
    "CRUDEOILM": {"kind": "mcx", "label": "CRUDE M", "exchange": "MCX", "security_id": 556, "segment": "MCX_COMM",
                  "lot": 10, "step": None, "demo_step": 50, "demo_spot": 7645},
}
INDICES = INSTRUMENTS  # older name, still used in places

INDEX_OPEN, INDEX_CLOSE = dtime(9, 15), dtime(15, 30)
MCX_OPEN = dtime(9, 0)


def _nth_sunday(year: int, month: int, n: int) -> date:
    d = date(year, month, 1)
    d += timedelta(days=(6 - d.weekday()) % 7)
    return d + timedelta(weeks=n - 1)


def mcx_close(d: date) -> dtime:
    """MCX evening session ends 23:30 while the US is on daylight time, 23:55 otherwise."""
    us_dst = _nth_sunday(d.year, 3, 2) <= d < _nth_sunday(d.year, 11, 1)
    return dtime(23, 30) if us_dst else dtime(23, 55)


def session_hours(symbol: str, d: date) -> tuple[dtime, dtime]:
    if INSTRUMENTS[symbol]["kind"] == "mcx":
        return MCX_OPEN, mcx_close(d)
    return INDEX_OPEN, INDEX_CLOSE


def is_open(symbol: str, now: datetime | None = None) -> bool:
    now = now or datetime.now(IST)
    if now.weekday() >= 5:
        return False
    o, c = session_hours(symbol, now.date())
    return o <= now.time() <= c


DEFAULT_SETTINGS = {
    "access_token": os.getenv("DHAN_ACCESS_TOKEN", ""),
    "client_id": os.getenv("DHAN_CLIENT_ID", ""),
    # Symbols polled continuously during market hours (Dhan allows 1 option-chain call / 3s).
    "poll_symbols": ["NIFTY", "BANKNIFTY", "SENSEX", "CRUDEOIL", "GOLD"],
    "lot_sizes": {k: v["lot"] for k, v in INSTRUMENTS.items()},
    # Dhan's option-chain "oi" is reported in quantity (units). Flip this if your
    # numbers look ~lot-size times too small.
    "oi_in_contracts": False,
    "risk_free_rate": 0.065,
    # Force demo data even if a token is present.
    "demo": os.getenv("GEX_DEMO", "").lower() in ("1", "true", "yes"),
    "settings_version": 2,
    # Telegram alert: near-expiry call GEX vs put GEX imbalance (see backend/alerts.py).
    # Bot token + chat ID live only in the server's .env (TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID).
    "alerts_enabled": True,
    "alert_ratio": 2.0,
    # Telegram + chart ideas from GEX level shifts (see backend/ideas.py).
    "ideas_enabled": True,
}


def load_settings() -> dict:
    s = json.loads(json.dumps(DEFAULT_SETTINGS))
    if SETTINGS_FILE.exists():
        try:
            saved = json.loads(SETTINGS_FILE.read_text())
            for k, v in saved.items():
                if k == "lot_sizes" and isinstance(v, dict):
                    s["lot_sizes"].update(v)
                elif k in s and v is not None:
                    s[k] = v
            # v2 added MCX: start polling crude + gold for people upgrading from index-only settings
            if saved.get("settings_version", 1) < 2:
                for sym in ("CRUDEOIL", "GOLD"):
                    if sym not in s["poll_symbols"]:
                        s["poll_symbols"].append(sym)
                s["settings_version"] = 2
        except json.JSONDecodeError:
            pass
    s["poll_symbols"] = [x for x in s["poll_symbols"] if x in INSTRUMENTS]
    return s


def save_settings(s: dict) -> None:
    SETTINGS_FILE.write_text(json.dumps(s, indent=2))
    try:
        os.chmod(SETTINGS_FILE, 0o600)
    except OSError:
        pass
