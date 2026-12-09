"""Synthetic data source with the same interface as DhanClient.

Used when no Dhan token is configured so the whole board can be explored
(and history accumulates) without a broker connection.
"""
from __future__ import annotations

import math
import random
from datetime import date, datetime, timedelta

from config import INDICES, IST, session_hours

EXPIRY_WEEKDAY = {"NIFTY": 1, "SENSEX": 3}  # Tue / Thu; others default to Tue
MCX_EXPIRY_DAY = {"CRUDEOIL": 16, "CRUDEOILM": 16, "GOLD": 28, "GOLDM": 27}  # monthly, approx


def _spot(symbol: str, t: float) -> float:
    base = INDICES[symbol]["demo_spot"]
    seed = sum(map(ord, symbol))
    wave = 0.006 * math.sin(2 * math.pi * t / 5400 + seed) + 0.0025 * math.sin(2 * math.pi * t / 1300 + seed * 2)
    rnd = random.Random(int(t // 60) * 7919 + seed)
    return round(base * (1 + wave + rnd.uniform(-0.0004, 0.0004)), 2)


def _session_frac(now: datetime) -> float:
    start = now.replace(hour=9, minute=15, second=0, microsecond=0)
    return min(1.0, max(0.0, (now - start).total_seconds() / (375 * 60)))


class DemoClient:
    mode = "demo"

    async def close(self):
        pass

    def usage(self, window: float = 300) -> dict:
        return {}

    @staticmethod
    def _symbol(security_id: int) -> str:
        return next(k for k, v in INDICES.items() if v["security_id"] == security_id)

    async def expiries(self, security_id: int, segment: str) -> list[str]:
        sym = self._symbol(security_id)
        if sym in MCX_EXPIRY_DAY:  # monthly options on futures
            t = date.today()
            out = []
            for m in range(4):
                y, mo = t.year + (t.month - 1 + m) // 12, (t.month - 1 + m) % 12 + 1
                e = date(y, mo, MCX_EXPIRY_DAY[sym])
                while e.weekday() >= 5:
                    e -= timedelta(days=1)
                if e >= t:
                    out.append(e.isoformat())
            return out[:3]
        wd = EXPIRY_WEEKDAY.get(sym, 1)
        d = date.today()
        out = []
        while len(out) < 4:
            if d.weekday() == wd:
                out.append(d.isoformat())
            d += timedelta(days=1)
        return out

    async def option_chain(self, security_id: int, segment: str, expiry: str):
        sym = self._symbol(security_id)
        meta = INDICES[sym]
        step, base = meta["step"] or meta["demo_step"], meta["demo_spot"]
        now = datetime.now(IST)
        spot = _spot(sym, now.timestamp())
        frac = _session_frac(now)
        days_out = max(0, (date.fromisoformat(expiry) - now.date()).days)
        size = 4_000_000 * (meta["lot"] / 65) ** 0.3 / (1 + days_out * 0.15)
        if meta["kind"] == "mcx":  # MCX OI is reported in contracts, not units
            size = 6_000 / (1 + days_out * 0.05)

        center = round(base / step) * step
        builder = center + 3 * step  # a call strike that keeps building through the day
        rows = []
        for i in range(-40, 41):
            K = center + i * step
            d = (K - base) / step
            round_bonus = 1.8 if K % (step * 4) == 0 else 1.0
            growth = 0.55 + 0.45 * frac
            call = size * (0.08 + math.exp(-((d - 4) ** 2) / 40)) * round_bonus * growth if d > -8 else size * 0.03
            put = size * (0.08 + math.exp(-((d + 5) ** 2) / 40)) * round_bonus * growth if d < 8 else size * 0.03
            if K == builder:
                call *= 1 + 1.2 * frac
            if K == center - 4 * step:
                put *= 1 + 0.9 * frac
            dist = abs(K - spot) / spot
            iv_c = 11.5 + 220 * dist ** 1.3 * 10
            iv_p = iv_c + 1.5 + 60 * max(0.0, (spot - K) / spot)
            rows.append(
                {
                    "strike": float(K),
                    "ce": {"oi": round(call), "prev_oi": round(call * 0.7), "iv": round(iv_c, 2), "gamma": 0.0,
                           "ltp": round(max(0.05, spot - K) + 40 * math.exp(-dist * 60), 2), "volume": 0},
                    "pe": {"oi": round(put), "prev_oi": round(put * 0.7), "iv": round(iv_p, 2), "gamma": 0.0,
                           "ltp": round(max(0.05, K - spot) + 40 * math.exp(-dist * 60), 2), "volume": 0},
                }
            )
        return spot, rows

    async def intraday(self, security_id: int, segment: str, interval: int, days: int = 5,
                       day: str | None = None, instrument: str = "INDEX"):
        sym = self._symbol(security_id)
        now = datetime.now(IST)
        if day:
            sessions = [date.fromisoformat(day)]
        else:
            sessions, d = [], now.date()
            while len(sessions) < 3:
                if d.weekday() < 5:
                    sessions.append(d)
                d -= timedelta(days=1)
        out = []
        for d in sorted(sessions):
            o, c = session_hours(sym, d)
            t = datetime.combine(d, o, IST)
            end = datetime.combine(d, c, IST)
            while t < end and t <= now:
                pts = [_spot(sym, t.timestamp() + s * 60) for s in range(interval)]
                prev = _spot(sym, t.timestamp() - 60)
                out.append({"time": int(t.timestamp()), "open": prev, "high": max(pts + [prev]),
                            "low": min(pts + [prev]), "close": pts[-1]})
                t += timedelta(minutes=interval)
        return out

    async def ltp(self, segment: str, security_ids: list[int]) -> dict[int, float]:
        now = datetime.now(IST).timestamp()
        return {sid: _spot(self._symbol(sid), now) for sid in security_ids}
