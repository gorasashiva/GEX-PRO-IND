"""Resolve MCX futures contracts (the underlying of each option expiry) from Dhan's instrument list.

Dhan's option chain for a commodity is addressed by the commodity id (GOLD = 114 ...), but its
`last_price` is not the live future, and charts / live ticks need the future's own security id.
MCX options expire a few days before their underlying future, so an option expiry maps to the
first future expiring on or after it (GOLD options of 31 Dec -> GOLD Feb future).

The list is downloaded once a day (~38 MB CSV, streamed; only MCX futures rows are kept) and
cached in data/mcx_contracts.json so a failed download still leaves yesterday's contracts.
"""
from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime

import httpx

from config import DATA_DIR, INSTRUMENTS, IST

log = logging.getLogger("gex.mcx")
SCRIP_URL = "https://images.dhan.co/api-data/api-scrip-master-detailed.csv"
CACHE = DATA_DIR / "mcx_contracts.json"
SYMBOLS = {k for k, v in INSTRUMENTS.items() if v["kind"] == "mcx"}


class McxContracts:
    def __init__(self):
        self.futures: dict[str, list[tuple[int, str]]] = {}  # symbol -> [(security_id, expiry)] by expiry
        self.day: str | None = None
        self.error: str | None = None
        self._lock = asyncio.Lock()
        try:
            c = json.loads(CACHE.read_text())
            self.futures = {k: [tuple(x) for x in v] for k, v in c["futures"].items()}
            self.day = c["day"]
        except (OSError, ValueError, KeyError):
            pass

    async def ensure(self) -> None:
        today = datetime.now(IST).date().isoformat()
        if self.day == today and self.futures:
            return
        async with self._lock:
            if self.day == today and self.futures:
                return
            try:
                self.futures = await self._download()
                self.day, self.error = today, None
                CACHE.write_text(json.dumps({"day": today, "futures": self.futures}))
                log.info("MCX contracts loaded: %s", {k: len(v) for k, v in self.futures.items()})
            except Exception as e:  # keep the cached list; retried on the next call
                self.error = f"MCX instrument list download failed: {e}"
                log.warning(self.error)
                if not self.futures:
                    raise RuntimeError(self.error) from e

    @staticmethod
    async def _download() -> dict[str, list[tuple[int, str]]]:
        out: dict[str, list[tuple[int, str]]] = {s: [] for s in SYMBOLS}
        cols = None
        async with httpx.AsyncClient(timeout=httpx.Timeout(30, read=60)) as c:
            async with c.stream("GET", SCRIP_URL) as r:
                r.raise_for_status()
                async for line in r.aiter_lines():
                    if cols is None:
                        cols = {name: i for i, name in enumerate(line.strip().split(","))}
                        continue
                    if not line.startswith("MCX,"):
                        continue
                    f = line.split(",")
                    if f[cols["INSTRUMENT"]] != "FUTCOM" or f[cols["UNDERLYING_SYMBOL"]] not in SYMBOLS:
                        continue
                    out[f[cols["UNDERLYING_SYMBOL"]]].append((int(f[cols["SECURITY_ID"]]), f[cols["SM_EXPIRY_DATE"]][:10]))
        for v in out.values():
            v.sort(key=lambda x: x[1])
        if not any(out.values()):
            raise RuntimeError("no MCX futures found in the instrument list")
        return out

    def future_for(self, symbol: str, option_expiry: str | None = None) -> tuple[int, str]:
        """(security_id, future expiry) of the future underlying `option_expiry` (default: front month)."""
        futs = self.futures.get(symbol) or []
        if not futs:
            raise RuntimeError(self.error or f"No MCX futures known for {symbol}")
        ref = option_expiry or datetime.now(IST).date().isoformat()
        return next((f for f in futs if f[1] >= ref), futs[-1])
