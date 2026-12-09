"""Telegram alerts: call vs put GEX imbalance on each market's near (0DTE) expiry.

Fires when total call GEX >= ratio x total put GEX (or the reverse). After an alert that side
re-arms only once the imbalance falls back below 90% of the ratio, and never more than once per
COOLDOWN per side, so a ratio hovering around 2x doesn't spam. State survives restarts.
"""
from __future__ import annotations

import json
import logging
import os
import re
import time
from datetime import datetime

import httpx

from config import DATA_DIR, IST

log = logging.getLogger("gex.alerts")
STATE_FILE = DATA_DIR / "alerts.json"
COOLDOWN = 15 * 60
REARM = 0.9
KEEP_RECENT = 30


class _Redact(logging.Filter):
    """httpx logs full URLs; Telegram puts the bot token in the path."""

    def filter(self, record):
        if isinstance(record.args, tuple):
            record.args = tuple(re.sub(r"/bot[^/\s]+/", "/bot<redacted>/", str(a)) if "/bot" in str(a) else a
                                for a in record.args)
        record.msg = re.sub(r"/bot[^/\s]+/", "/bot<redacted>/", str(record.msg))
        return True


logging.getLogger("httpx").addFilter(_Redact())


def _cr(x: float) -> str:
    return f"₹{x / 1e7:,.0f} Cr" if abs(x) >= 1e7 else f"₹{x / 1e5:,.1f} L"


def _num(x) -> str:
    return "—" if x is None else f"{x:,.2f}".rstrip("0").rstrip(".")


class Alerts:
    def __init__(self):
        self.state: dict[str, dict] = {}
        self.recent: list[dict] = []
        try:
            d = json.loads(STATE_FILE.read_text())
            self.state, self.recent = d.get("state", {}), d.get("recent", [])
        except (FileNotFoundError, json.JSONDecodeError):
            pass
        self.last_error = ""

    def _save(self) -> None:
        today = datetime.now(IST).date().isoformat()  # forget expiries that are over
        self.state = {k: v for k, v in self.state.items() if k.split("|")[1] >= today}
        self.recent = self.recent[-KEEP_RECENT:]
        STATE_FILE.write_text(json.dumps({"state": self.state, "recent": self.recent}))

    @staticmethod
    def _creds() -> tuple[str, str]:
        # only from the environment (.env on the server): never stored in settings or sent to the browser
        return os.environ.get("TELEGRAM_BOT_TOKEN", "").strip(), os.environ.get("TELEGRAM_CHAT_ID", "").strip()

    @classmethod
    def configured(cls, s: dict | None = None) -> bool:
        return all(cls._creds())

    async def send(self, s: dict, text: str) -> None:
        token, chat = self._creds()
        async with httpx.AsyncClient(timeout=10) as c:
            r = await c.post(f"https://api.telegram.org/bot{token}/sendMessage",
                             json={"chat_id": chat, "text": text, "parse_mode": "HTML",
                                   "disable_web_page_preview": True})
        if r.status_code != 200:
            try:
                why = r.json().get("description", r.text)
            except ValueError:
                why = r.text
            raise RuntimeError(f"Telegram: {why}")

    async def check(self, board: dict, s: dict) -> None:
        """Call with every fresh near-expiry board while the market is open."""
        if not s.get("alerts_enabled") or not self.configured(s):
            return
        ratio = max(2.0, float(s.get("alert_ratio") or 2.0))  # never alert below 2x
        c, p = board["totals"]["call_gex"], board["totals"]["put_gex"]
        if c <= 0 or p <= 0:
            return
        r = c / p
        side = "calls" if r >= ratio else "puts" if 1 / r >= ratio else None
        key = f"{board['symbol']}|{board['expiry']}"
        st = self.state.setdefault(key, {"side": None, "t": 0.0})

        # re-arm once the imbalance on the alerted side has eased
        if (st["side"] == "calls" and r < ratio * REARM) or (st["side"] == "puts" and 1 / r < ratio * REARM):
            st["side"] = None
            self._save()
        if not side or side == st["side"]:
            return
        now = time.time()
        if st.get("last_side") == side and now - st["t"] < COOLDOWN:
            return
        x = r if side == "calls" else 1 / r
        if x < ratio:  # belt and braces: nothing under the threshold is ever sent
            return
        try:
            await self.send(s, self.message(board, side, x))
        except Exception as e:  # network / bad token: log it, try again on the next board
            self.last_error = str(e)
            log.warning("alert not sent: %s", e)
            return
        self.last_error = ""
        st.update(side=side, last_side=side, t=now)
        self.recent.append({"t": now, "symbol": board["symbol"], "expiry": board["expiry"], "side": side,
                            "ratio": round(x, 2)})
        self._save()
        log.info("alert sent: %s %s %s %.2fx", board["symbol"], board["expiry"], side, x)

    @staticmethod
    def message(b: dict, side: str, x: float) -> str:
        lv, t = b["levels"], b["totals"]
        cr = lv.get("call_resistance") or {}
        ps = lv.get("put_support") or {}
        head = "🟢 CALL GEX dominant" if side == "calls" else "🔴 PUT GEX dominant"
        exp = datetime.fromisoformat(b["expiry"]).strftime("%d %b")
        at = datetime.fromtimestamp(b["ts"], IST).strftime("%H:%M IST")
        big, small = ("Calls", "puts") if side == "calls" else ("Puts", "calls")
        return (f"<b>{head}: {b['symbol']}</b>  ({exp} expiry)\n"
                f"{big} = <b>{x:.2f}×</b> {small}\n"
                f"Call GEX {_cr(t['call_gex'])} · Put GEX {_cr(t['put_gex'])}\n"
                f"Spot {_num(b['spot'])} · HVL {_num(lv.get('hvl'))}\n"
                f"CR {_num(cr.get('strike'))} · PS {_num(ps.get('strike'))}\n"
                f"<i>{at}</i>")
