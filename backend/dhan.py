"""Thin async client for the Dhan v2 market-data APIs used here."""
from __future__ import annotations

import asyncio
import base64
import json
import logging
import time
from collections import deque
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import httpx

BASE_URL = "https://api.dhan.co/v2"
IST = ZoneInfo("Asia/Kolkata")
OC_MIN_GAP = 3.6  # Dhan: 1 option-chain request every 3 s; sustained 3.35 s spacing still drew 805s, so keep margin
DATA_MIN_GAP = 0.6  # spacing for chart/data requests (Dhan returns DH-904 when bursted)
LTP_MIN_GAP = 1.1  # market-quote APIs: 1 request / second
RETRY_DELAYS = (1.0, 2.5, 5.0)
log = logging.getLogger("gex.dhan")
# Dhan's published limits for the endpoints used here (requests per second)
LIMITS = {"/optionchain": 1 / 3, "/optionchain/expirylist": 1 / 3, "/charts/intraday": 5, "/charts/rollingoption": 5,
          "/marketfeed/ltp": 1}


class DhanError(Exception):
    def __init__(self, msg: str, rate_limited: bool = False):
        super().__init__(msg)
        self.rate_limited = rate_limited


def _jwt_payload(token: str) -> dict:
    try:
        payload = token.split(".")[1]
        payload += "=" * (-len(payload) % 4)
        return json.loads(base64.urlsafe_b64decode(payload))
    except Exception:
        return {}


def client_id_from_token(token: str) -> str:
    """Dhan access tokens are JWTs carrying `dhanClientId` in the payload."""
    return str(_jwt_payload(token).get("dhanClientId", ""))


def token_expiry(token: str) -> float | None:
    exp = _jwt_payload(token).get("exp")
    return float(exp) if exp else None


def _side(d: dict | None) -> dict:
    d = d or {}
    g = d.get("greeks") or {}
    return {
        "oi": float(d.get("oi") or 0),
        "prev_oi": float(d.get("previous_oi") or 0),
        "iv": float(d.get("implied_volatility") or 0),
        "gamma": float(g.get("gamma") or 0),
        "ltp": float(d.get("last_price") or 0),
        "volume": float(d.get("volume") or 0),
    }


class DhanClient:
    mode = "live"

    def __init__(self, access_token: str, client_id: str = "", stamp_file=None):
        self.token = access_token.strip()
        self.client_id = (client_id or client_id_from_token(self.token)).strip()
        self._http = httpx.AsyncClient(base_url=BASE_URL, timeout=20)
        self._oc_lock = asyncio.Lock()
        self._last_oc = 0.0
        self.oc_gap = OC_MIN_GAP
        self._oc_relax_at = 0.0
        # remember the last chain call across restarts so a relaunch can't burst inside Dhan's 3 s window
        self._stamp = stamp_file
        try:
            ago = time.time() - float(stamp_file.read_text()) if stamp_file else 1e9
            if ago < OC_MIN_GAP:
                self._last_oc = time.monotonic() - ago
        except (OSError, ValueError):
            pass
        self._data_lock = asyncio.Lock()
        self._last_data = 0.0
        self._ltp_lock = asyncio.Lock()
        self._last_ltp = 0.0
        self._log: deque[tuple[float, str, int]] = deque(maxlen=20000)  # (monotonic, path, status)

    def usage(self, window: float = 300) -> dict:
        """Requests to Dhan in the last `window` s per endpoint: count, peak rate, tightest gap, throttled."""
        now = time.monotonic()
        out: dict[str, dict] = {}
        groups = {"/optionchain": "option chain", "/optionchain/expirylist": "option chain"}
        by: dict[str, list[tuple[float, int]]] = {}
        for t, path, st in self._log:
            if now - t <= window:
                by.setdefault(groups.get(path, path), []).append((t, st))
        for name, rows in by.items():
            ts = [t for t, _ in rows]
            gaps = [b - a for a, b in zip(ts, ts[1:])]
            peak = max(sum(1 for x in ts if t <= x < t + 10) for t in ts) / 10 if ts else 0
            out[name] = {"requests": len(rows), "per_min": round(len(rows) / (window / 60), 1),
                         "peak_per_s_10s": round(peak, 2), "min_gap_s": round(min(gaps), 2) if gaps else None,
                         "throttled": sum(1 for _, st in rows if st == 429)}
        return out

    async def close(self):
        await self._http.aclose()

    def _headers(self):
        return {
            "access-token": self.token,
            "client-id": self.client_id,
            "Content-Type": "application/json",
            "Accept": "application/json",
        }

    async def _post(self, path: str, body: dict, min_gap: float = 0.0):
        """POST with retry/backoff on rate limiting (HTTP 429 / DH-904) and transient 5xx.
        A rate-limited retry waits at least one full slot of that endpoint's limit (`min_gap`)."""
        for attempt in range(len(RETRY_DELAYS) + 1):
            try:
                r = await self._http.post(path, json=body, headers=self._headers())
            except httpx.TransportError as e:
                if attempt < len(RETRY_DELAYS):
                    await asyncio.sleep(RETRY_DELAYS[attempt])
                    continue
                raise DhanError(f"{path} network error: {e}") from e
            rate_limited = r.status_code == 429 or "DH-904" in r.text[:500]
            self._log.append((time.monotonic(), path, 429 if rate_limited else r.status_code))
            if rate_limited:
                now = time.monotonic()
                recent = ", ".join(f"{p}@-{now - t:.1f}s" for t, p, _ in list(self._log)[-8:-1])
                if path.startswith("/optionchain"):
                    # Adaptive: widen option-chain spacing for 10 minutes after any throttle.
                    self.oc_gap = min(6.0, self.oc_gap + 0.7)
                    self._oc_relax_at = now + 600
                log.warning("rate limited on %s (attempt %d) oc_gap now %.1fs; recent: %s | %s",
                            path, attempt, self.oc_gap, recent, r.text[:120])
            if (rate_limited or r.status_code >= 500) and attempt < len(RETRY_DELAYS):
                wait = RETRY_DELAYS[attempt]
                if rate_limited:  # Dhan warns repeated 805s can block the user: back well off
                    wait = max(wait, 2 * max(min_gap, self.oc_gap if path.startswith("/optionchain") else 0) * (attempt + 1))
                await asyncio.sleep(wait)
                continue
            if r.status_code != 200:
                raise DhanError(f"{path} HTTP {r.status_code}: {r.text[:300]}", rate_limited)
            data = r.json()
            if isinstance(data, dict) and data.get("status") == "failure":
                raise DhanError(f"{path}: {json.dumps(data)[:300]}")
            return data

    async def _spaced(self, lock: asyncio.Lock, attr: str, gap: float, path: str, body: dict):
        async with lock:
            wait = getattr(self, attr) + gap - time.monotonic()
            if wait > 0:
                await asyncio.sleep(wait)
            try:
                return await self._post(path, body, gap)
            finally:
                setattr(self, attr, time.monotonic())
                if attr == "_last_oc" and self._stamp:
                    try:
                        self._stamp.write_text(f"{time.time():.3f}")
                    except OSError:
                        pass

    async def _throttled(self, path: str, body: dict):
        if self.oc_gap > OC_MIN_GAP and time.monotonic() > self._oc_relax_at:
            self.oc_gap = OC_MIN_GAP
        return await self._spaced(self._oc_lock, "_last_oc", self.oc_gap, path, body)

    async def expiries(self, security_id: int, segment: str) -> list[str]:
        data = await self._throttled(
            "/optionchain/expirylist", {"UnderlyingScrip": security_id, "UnderlyingSeg": segment}
        )
        return sorted(data.get("data") or [])

    async def option_chain(self, security_id: int, segment: str, expiry: str) -> tuple[float, list[dict]]:
        data = await self._throttled(
            "/optionchain",
            {"UnderlyingScrip": security_id, "UnderlyingSeg": segment, "Expiry": expiry},
        )
        d = data.get("data") or {}
        spot = float(d.get("last_price") or 0)
        rows = []
        for k, v in (d.get("oc") or {}).items():
            rows.append({"strike": float(k), "ce": _side(v.get("ce")), "pe": _side(v.get("pe"))})
        rows.sort(key=lambda r: r["strike"])
        return spot, rows

    async def intraday(self, security_id: int, segment: str, interval: int, days: int = 5,
                       day: str | None = None, instrument: str = "INDEX") -> list[dict]:
        now = datetime.now()
        if day:
            # Dhan returns nothing for a range inside one date: ask for a window around it, keep that day below
            d0 = datetime.fromisoformat(day)
            frm = (d0 - timedelta(days=4)).strftime("%Y-%m-%d 09:00:00")
            to = (d0 + timedelta(days=1)).strftime("%Y-%m-%d 09:00:00")
        else:
            frm = (now - timedelta(days=days)).strftime("%Y-%m-%d 09:00:00")
            to = now.strftime("%Y-%m-%d %H:%M:%S")
        body = {
            "securityId": str(security_id),
            "exchangeSegment": segment,
            "instrument": instrument,
            "interval": str(interval),
            "oi": False,
            "fromDate": frm,
            "toDate": to,
        }
        d = await self._spaced(self._data_lock, "_last_data", DATA_MIN_GAP, "/charts/intraday", body)
        ts = d.get("timestamp") or []
        return [
            {"time": int(ts[i]), "open": d["open"][i], "high": d["high"][i], "low": d["low"][i], "close": d["close"][i]}
            for i in range(len(ts))
            if not day or datetime.fromtimestamp(int(ts[i]), IST).date().isoformat() == day
        ]

    async def ltp(self, segment: str, security_ids: list[int]) -> dict[int, float]:
        """Last traded price for a few instruments (REST fallback when the live feed has no tick yet)."""
        data = await self._spaced(self._ltp_lock, "_last_ltp", LTP_MIN_GAP, "/marketfeed/ltp",
                                  {segment: [int(x) for x in security_ids]})
        seg = ((data.get("data") or {}).get(segment)) or {}
        return {int(k): float(v.get("last_price") or 0) for k, v in seg.items()}
