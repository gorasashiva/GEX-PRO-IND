"""Live tick feed: one Dhan market-feed WebSocket shared by every chart, plus a demo equivalent.

Dhan v2 feed (wss://api-feed.dhan.co): subscribe with JSON, ticks arrive as little-endian binary.
Every packet starts with an 8-byte header: code u8, length u16, exchange segment u8, security id u32.
  code 2 ticker / 4 quote / 8 full -> LTP is a float32 right after the header
  code 6 previous close, code 50 server disconnect (reason u16 after the header)
Ticks are stamped with the time they arrive (Dhan's own LTT field is not consistent across segments).
"""
from __future__ import annotations

import asyncio
import json
import logging
import math
import random
import struct
import time

import websockets

log = logging.getLogger("gex.feed")

FEED_URL = "wss://api-feed.dhan.co?version=2&token={token}&clientId={cid}&authType=2"
SEGMENTS = {0: "IDX_I", 1: "NSE_EQ", 2: "NSE_FNO", 3: "NSE_CURRENCY", 4: "BSE_EQ", 5: "MCX_COMM", 7: "BSE_CURRENCY", 8: "BSE_FNO"}
DISCONNECT = {
    805: "too many feed connections open for this Dhan account",
    806: "Data APIs are not enabled on this Dhan account",
    807: "access token expired",
    808: "invalid client id",
    809: "authentication failed",
}
SUBSCRIBE_TICKER = 15
BATCH = 100  # Dhan accepts up to 100 instruments per subscribe message

Key = tuple[str, int]  # (segment, security_id)


class _Hub:
    """Latest tick per instrument + fan-out to listeners (one asyncio.Queue each, newest tick wins)."""

    def __init__(self):
        self.last: dict[Key, tuple[float, float]] = {}  # key -> (price, ts)
        self.listeners: dict[Key, set[asyncio.Queue]] = {}
        self.wanted: set[Key] = set()
        self.state = "starting"
        self.detail = ""
        self.ticks = 0

    def listen(self, key: Key) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=1)
        self.listeners.setdefault(key, set()).add(q)
        self.want(key)
        return q

    def unlisten(self, key: Key, q: asyncio.Queue) -> None:
        self.listeners.get(key, set()).discard(q)

    def want(self, key: Key) -> None:
        self.wanted.add(key)

    def price(self, key: Key, max_age: float = 30) -> float | None:
        hit = self.last.get(key)
        return hit[0] if hit and time.time() - hit[1] <= max_age else None

    def _publish(self, key: Key, price: float, ts: float) -> None:
        self.last[key] = (price, ts)
        self.ticks += 1
        for q in self.listeners.get(key, ()):
            if q.full():  # slow consumer: drop the stale tick, keep the newest
                try:
                    q.get_nowait()
                except asyncio.QueueEmpty:
                    pass
            q.put_nowait((price, ts))

    def status(self) -> dict:
        return {"state": self.state, "detail": self.detail, "instruments": len(self.wanted), "ticks": self.ticks}


class DhanFeed(_Hub):
    def __init__(self, token: str, client_id: str):
        super().__init__()
        self.token, self.cid = token, client_id
        self._ws = None
        self._sent: set[Key] = set()

    def want(self, key: Key) -> None:
        super().want(key)
        if self._ws is not None and key not in self._sent:
            asyncio.get_running_loop().create_task(self._subscribe([key]))

    async def _subscribe(self, keys: list[Key]) -> None:
        ws = self._ws
        if ws is None:
            return
        keys = [k for k in keys if k not in self._sent]
        for i in range(0, len(keys), BATCH):
            chunk = keys[i:i + BATCH]
            msg = {"RequestCode": SUBSCRIBE_TICKER, "InstrumentCount": len(chunk),
                   "InstrumentList": [{"ExchangeSegment": seg, "SecurityId": str(sid)} for seg, sid in chunk]}
            try:
                await ws.send(json.dumps(msg))
                self._sent.update(chunk)
            except Exception as e:  # connection dropping; run() reconnects and resubscribes everything
                log.debug("subscribe failed: %s", e)
                return

    def _parse(self, buf: bytes) -> None:
        off, now = 0, time.time()
        while off + 8 <= len(buf):
            code, length, seg, sid = struct.unpack_from("<BHBI", buf, off)
            if length < 8:
                break
            if code in (2, 4, 8) and off + 12 <= len(buf):
                (ltp,) = struct.unpack_from("<f", buf, off + 8)
                if ltp > 0 and math.isfinite(ltp):
                    self._publish((SEGMENTS.get(seg, str(seg)), sid), round(ltp, 2), now)
            elif code == 50 and off + 10 <= len(buf):
                (reason,) = struct.unpack_from("<H", buf, off + 8)
                raise ConnectionError(DISCONNECT.get(reason, f"feed closed by Dhan (code {reason})"))
            off += length

    async def run(self) -> None:
        backoff = 1.0
        while True:
            self.state, self._sent = "connecting", set()
            try:
                url = FEED_URL.format(token=self.token, cid=self.cid)
                async with websockets.connect(url, max_size=2**20, ping_interval=None, open_timeout=15) as ws:
                    self._ws, self.state, self.detail = ws, "connected", ""
                    await self._subscribe(sorted(self.wanted))
                    backoff = 1.0
                    async for msg in ws:
                        if isinstance(msg, bytes):
                            self._parse(msg)
            except asyncio.CancelledError:
                raise
            except Exception as e:
                self.detail = str(e) or e.__class__.__name__
                fatal = any(w in self.detail for w in ("expired", "authentication", "invalid client", "not enabled"))
                backoff = 60.0 if fatal else min(backoff * 2, 30.0)
                log.warning("live feed down (%s); retrying in %.0fs", self.detail, backoff)
            finally:
                self._ws = None
            self.state = "reconnecting"
            await asyncio.sleep(backoff)


class DemoFeed(_Hub):
    """Synthetic ticks around the demo spot so live charts can be explored without a token."""

    def __init__(self, spot_fn):
        super().__init__()
        self.spot_fn = spot_fn  # (key, ts) -> price or None
        self.state = "demo"

    async def run(self) -> None:
        rnd = random.Random()
        while True:
            now = time.time()
            for key in list(self.wanted):
                base = self.spot_fn(key, now)
                if base:
                    self._publish(key, round(base * (1 + rnd.uniform(-0.00015, 0.00015)), 2), now)
            await asyncio.sleep(0.35)
