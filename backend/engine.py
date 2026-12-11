"""Board engine: polls the chain, computes GEX once, persists snapshots, enriches views."""
from __future__ import annotations

import asyncio
import json
import logging
import time
from datetime import date, datetime, time as dtime

from alerts import Alerts
from config import DATA_DIR, INDICES, IST, is_open, load_settings, save_settings, session_hours
from demo import DemoClient, _spot as demo_spot
from dhan import DhanClient, client_id_from_token, token_expiry
from feed import DemoFeed, DhanFeed
from gex import compute_board, years_to_expiry
from ideas import Ideas
from mcx import McxContracts
from store import Store

log = logging.getLogger("gex")


def market_open(symbol: str | None = None) -> bool:
    """Is `symbol`'s market in session (any market when no symbol is given)."""
    if symbol:
        return is_open(symbol)
    return any(is_open(s) for s in INDICES)


def _is_mcx(symbol: str) -> bool:
    return INDICES[symbol]["kind"] == "mcx"


class Engine:
    def __init__(self):
        self.settings = load_settings()
        self.store = Store()
        self.alerts = Alerts()
        self.ideas = Ideas()
        self.client = None
        self.boards: dict[tuple[str, str], dict] = {}
        self.expiry_cache: dict[str, tuple[str, list[str]]] = {}
        self._expiry_locks: dict[str, asyncio.Lock] = {}
        self.candle_cache: dict[tuple[str, int], tuple[float, list]] = {}
        self.errors: dict[str, str] = {}
        self.locks: dict[tuple[str, str], asyncio.Lock] = {}
        self.last_poll: float | None = None
        self.mcx = McxContracts()
        # --- option-chain scheduler state (Dhan allows one chain call every 3 s; viewers go first) ---
        self.demand: dict[tuple[str, str], float] = {}         # key -> last time someone asked for it
        self.viewers: dict[tuple[str, str], int] = {}          # key -> open board websockets
        self.cold: dict[tuple[str, str], asyncio.Future] = {}  # key -> waiters for a first board
        self.subs: dict[tuple[str, str], set[asyncio.Queue]] = {}
        self.payload: dict[tuple[str, str], tuple[float, str]] = {}  # key -> (board ts, compact JSON)
        self.failed: dict[tuple[str, str], float] = {}         # key -> time of last failed refresh
        self.wake = asyncio.Event()
        self.feed = None
        self._feed_task: asyncio.Task | None = None
        self._build_client()
        self._load_expiry_cache()

    # ---------- configuration ----------
    def _build_client(self):
        tok = self.settings.get("access_token") or ""
        if tok and not self.settings.get("demo"):
            self.client = DhanClient(tok, self.settings.get("client_id") or "", stamp_file=DATA_DIR / ".dhan_oc_last")
            self.feed = DhanFeed(self.client.token, self.client.client_id)
        else:
            self.client = DemoClient()
            self.feed = DemoFeed(self._demo_tick)

    def _demo_tick(self, key, ts):
        seg, sid = key
        sym = next((k for k, v in INDICES.items() if v["security_id"] == sid), None)
        return demo_spot(sym, ts) if sym else None

    def start_feed(self) -> None:
        self._feed_task = asyncio.get_running_loop().create_task(self.feed.run())

    async def stop_feed(self) -> None:
        if self._feed_task:
            self._feed_task.cancel()
            try:
                await self._feed_task
            except (asyncio.CancelledError, Exception):
                pass
            self._feed_task = None

    @property
    def mode(self) -> str:
        return self.client.mode

    async def reconfigure(self, patch: dict) -> None:
        s = self.settings
        tok = (patch.get("access_token") or "").strip()
        if tok and "•" not in tok:
            s["access_token"] = tok
            s["client_id"] = (patch.get("client_id") or "").strip() or client_id_from_token(tok)
        elif patch.get("client_id"):
            s["client_id"] = patch["client_id"].strip()
        if patch.get("clear_token"):
            s["access_token"], s["client_id"] = "", ""
        for k in ("poll_symbols", "oi_in_contracts", "demo", "risk_free_rate"):
            if k in patch:
                s[k] = patch[k]
        if isinstance(patch.get("lot_sizes"), dict):
            s["lot_sizes"].update({k: int(v) for k, v in patch["lot_sizes"].items() if k in INDICES and int(v) > 0})
        save_settings(s)
        old = self.client
        await self.stop_feed()
        self._build_client()
        self.start_feed()
        await old.close()
        self.boards.clear()
        self.payload.clear()
        self.failed.clear()
        for f in self.cold.values():
            if not f.done():
                f.set_exception(RuntimeError("settings changed, reloading"))
        self.cold.clear()
        self.expiry_cache.clear()
        self._load_expiry_cache()
        self.candle_cache.clear()
        self.errors.clear()

    def public_settings(self) -> dict:
        s = dict(self.settings)
        tok = s.pop("access_token", "")
        s["has_token"] = bool(tok)
        s["token_hint"] = f"{tok[:6]}••••{tok[-4:]}" if tok else ""
        s["token_expires"] = token_expiry(tok) if tok else None
        return s

    # ---------- data ----------
    def _meta(self, symbol: str) -> dict:
        if symbol not in INDICES:
            raise KeyError(f"Unknown symbol {symbol}")
        return INDICES[symbol]

    async def expiries(self, symbol: str) -> list[str]:
        today = date.today().isoformat()
        cached = self.expiry_cache.get(symbol)
        if cached and cached[0] == today:
            return cached[1]
        # Coalesce: many cold callers for one symbol share a single expirylist request
        # instead of each queueing a 3 s option-chain slot.
        lock = self._expiry_locks.setdefault(symbol, asyncio.Lock())
        async with lock:
            cached = self.expiry_cache.get(symbol)
            if cached and cached[0] == today:
                return cached[1]
            m = self._meta(symbol)
            exps = await self.client.expiries(m["security_id"], m["segment"])
            self.expiry_cache[symbol] = (today, exps)
            self._save_expiry_cache()
            return exps

    EXPIRY_FILE = DATA_DIR / "expiries.json"

    def _load_expiry_cache(self) -> None:
        """Expiry lists only change daily; keep them across restarts so a relaunch doesn't spend
        9 option-chain slots (~30 s of Dhan budget) re-fetching them."""
        try:
            saved = json.loads(self.EXPIRY_FILE.read_text())
            today = date.today().isoformat()
            if saved.get("mode") == self.mode:  # never mix demo and live expiry lists
                self.expiry_cache.update({k: (d, v) for k, (d, v) in saved.get("cache", {}).items() if d == today})
        except (OSError, ValueError, TypeError):
            pass

    def _save_expiry_cache(self) -> None:
        try:
            self.EXPIRY_FILE.write_text(json.dumps({"mode": self.mode, "cache": self.expiry_cache}))
        except OSError:
            pass

    async def upcoming_expiries(self, symbol: str) -> list[str]:
        """Expiries still trading: today's expiry drops out once that market closes (15:30 NSE/BSE,
        23:30/23:55 MCX), so after the bell the board moves on to the next expiry."""
        now = datetime.now(IST)
        today = now.date().isoformat()
        close = session_hours(symbol, now.date())[1]
        return [e for e in await self.expiries(symbol) if e > today or (e == today and now.time() < close)]

    async def nearest_expiry(self, symbol: str) -> str:
        upcoming = await self.upcoming_expiries(symbol)
        if not upcoming:
            raise RuntimeError(f"No upcoming expiry for {symbol}")
        return upcoming[0]

    async def target(self, symbol: str, expiry: str | None = None) -> tuple[str, int, str]:
        """(segment, security_id, instrument) for charts / ticks: the index itself, or for MCX the
        future underlying `expiry` (default: the nearest option expiry, i.e. what the board shows)."""
        m = self._meta(symbol)
        if not _is_mcx(symbol):
            return m["segment"], m["security_id"], "INDEX"
        if self.mode == "demo":
            return m["segment"], m["security_id"], "FUTCOM"
        await self.mcx.ensure()
        if not expiry:
            expiry = await self.nearest_expiry(symbol)
        fid, _ = self.mcx.future_for(symbol, expiry)
        return m["segment"], fid, "FUTCOM"

    async def _future_price(self, symbol: str, expiry: str) -> float | None:
        """MCX: the chain's last_price is not the live future, so use the feed (or a REST quote)."""
        seg, sid, _ = await self.target(symbol, expiry)
        self.feed.want((seg, sid))
        px = self.feed.price((seg, sid))
        if px is None:
            try:
                px = (await self.client.ltp(seg, [sid])).get(sid) or None
            except Exception as e:
                log.warning("LTP %s failed: %s", symbol, e)
        return px

    async def refresh(self, symbol: str, expiry: str) -> dict:
        m = self._meta(symbol)
        spot, rows = await self.client.option_chain(m["security_id"], m["segment"], expiry)
        mcx = _is_mcx(symbol)
        if mcx and rows:
            spot = await self._future_price(symbol, expiry) or spot
        if not rows or spot <= 0:
            raise RuntimeError(f"Empty option chain for {symbol} {expiry}")
        s = self.settings
        close = session_hours(symbol, date.fromisoformat(expiry))[1]
        # after the bell, price gamma as of the close (not hours later) so the closing board stays put
        now = datetime.now(IST)
        today_close = session_hours(symbol, now.date())[1]
        at = datetime.combine(now.date(), today_close, IST) if now.weekday() < 5 and now.time() > today_close else now
        board = compute_board(symbol, expiry, spot, rows, int(s["lot_sizes"].get(symbol, m["lot"])),
                              bool(s["oi_in_contracts"]) or mcx, float(s["risk_free_rate"]), now=at, close=close, fut=mcx)
        board["ts"] = now.timestamp()  # fetch time (drives refresh/staleness)
        if self.mode == "demo" or market_open(symbol):
            self.store.save(board, src=self.mode)
        if self.mode == "live" and market_open(symbol):
            asyncio.get_running_loop().create_task(self._alert(board))
            await self._idea(board)
        self.boards[(symbol, expiry)] = board
        self.errors.pop(symbol, None)
        return board

    async def _alert(self, board: dict) -> None:
        """Telegram alert check, near (0DTE) expiry only."""
        try:
            if board["expiry"] == await self.nearest_expiry(board["symbol"]):
                await self.alerts.check(board, self.settings)
        except Exception as e:
            log.warning("alert check %s failed: %s", board.get("symbol"), e)

    async def _idea(self, board: dict) -> None:
        """Level-shift ideas (ideas.py): detected here so the board that triggers one already carries it."""
        try:
            sym = board["symbol"]
            near = board["expiry"] == await self.nearest_expiry(sym)
            step = INDICES[sym]["step"] or _strike_step(board["strikes"], board["spot"])
            idea = self.ideas.observe(board, step, near)
        except Exception as e:
            log.warning("idea check %s failed: %s", board.get("symbol"), e)
            return
        if idea:
            log.info("idea %s %s tier %s", idea["symbol"], idea["kind"], idea["tier"])
            if self.settings.get("ideas_enabled", True) and self.alerts.configured():
                asyncio.get_running_loop().create_task(self._send_idea(idea))

    async def _send_idea(self, idea: dict) -> None:
        try:
            await self.alerts.send(self.settings, self.ideas.message(idea))
            idea["sent"] = True
            self.ideas._save()
        except Exception as e:
            self.alerts.last_error = str(e)
            log.warning("idea not sent: %s", e)

    async def ideas_reporter(self) -> None:
        """After the index close: settle +30/+60 results and send the day's scorecard once."""
        while True:
            try:
                now = datetime.now(IST)
                day = now.date().isoformat()
                if now.weekday() < 5 and now.time() >= dtime(15, 35) and not self.ideas.reports.get(day):
                    for sym in {i["symbol"] for i in self.ideas.ideas if i["day"] == day}:
                        last = [b for (s, _), b in self.boards.items() if s == sym
                                and datetime.fromtimestamp(b["ts"], IST).date().isoformat() == day]
                        if last:
                            b = max(last, key=lambda x: x["ts"])
                            self.ideas.update_outcomes(sym, b["spot"], b["ts"], final=True)
                    text = self.ideas.scorecard(day)
                    if text and self.mode == "live" and self.settings.get("ideas_enabled", True) and self.alerts.configured():
                        await self.alerts.send(self.settings, text)
                    self.ideas.reports[day] = True
                    self.ideas._save()
            except asyncio.CancelledError:
                raise
            except Exception as e:
                log.warning("ideas scorecard failed: %s", e)
            await asyncio.sleep(60)

    def alert_settings(self) -> dict:
        s = self.settings
        return {"enabled": bool(s.get("alerts_enabled")), "ratio": float(s.get("alert_ratio") or 2.0),
                "ideas_enabled": bool(s.get("ideas_enabled", True)),
                "configured": self.alerts.configured(), "recent": self.alerts.recent[-10:][::-1],
                "last_error": self.alerts.last_error}

    def update_alert_settings(self, patch: dict) -> dict:
        """On/off, ratio and level-shift ideas only (bot credentials come from the server's .env). No Dhan client rebuild."""
        s = self.settings
        if "enabled" in patch:
            s["alerts_enabled"] = bool(patch["enabled"])
        if "ideas_enabled" in patch:
            s["ideas_enabled"] = bool(patch["ideas_enabled"])
        if "ratio" in patch:
            r = float(patch["ratio"])
            if not 2 <= r <= 20:
                raise ValueError("ratio must be between 2 and 20")
            s["alert_ratio"] = r
        save_settings(s)
        return self.alert_settings()

    def _target_age(self, symbol: str, viewed: bool) -> float:
        if self.mode == "demo":
            return 10
        if not market_open(symbol):
            return 300
        viewed_age, polled_age = self._budget_ages()
        return viewed_age if viewed else polled_age

    BUDGET_USE = 0.7  # plan to use ≤70% of Dhan's option-chain rate; sustained 100% draws 805s

    def _budget_ages(self) -> tuple[float, float]:
        """Refresh intervals that keep total chain calls inside the budget: on-screen boards get
        ≥12 s, background symbols share what's left (≥15 s). Recomputed at most once a second."""
        now = time.time()
        hit = getattr(self, "_ages_cache", None)
        if hit and now - hit[0] < 1:
            return hit[1]
        gap = getattr(self.client, "oc_gap", 3.6) or 3.6
        rate = self.BUDGET_USE / gap
        viewed = {k for k, n in self.viewers.items() if n > 0} | {k for k, t in self.demand.items() if now - t < 20}
        viewed = {k for k in viewed if market_open(k[0])}
        vsyms = {k[0] for k in viewed}
        polled = [s for s in self.settings["poll_symbols"] if s not in vsyms and market_open(s)]
        viewed_age = max(12.0, len(viewed) / (rate * 0.6)) if viewed else 12.0
        left = rate - (len(viewed) / viewed_age if viewed else 0)
        polled_age = max(15.0, len(polled) / left) if left > 0 else 300.0
        ages = (round(viewed_age, 1), round(polled_age, 1))
        self._ages_cache = (now, ages)
        return ages

    async def resolve(self, symbol: str, expiry: str | None) -> tuple[str, str]:
        # Unknown/stale expiry (e.g. a tab left open from demo mode) -> nearest real expiry
        if not expiry or expiry not in await self.expiries(symbol):
            expiry = await self.nearest_expiry(symbol)
        return symbol, expiry

    async def board_json(self, symbol: str, expiry: str | None, wait: float = 25) -> str:
        """Compact JSON of the enriched board. Served from cache straight away (the scheduler
        refreshes it in the background); only a board never fetched before waits for Dhan."""
        key = await self.resolve(symbol, expiry)
        self.demand[key] = time.time()
        if key not in self.boards and not self._seed_from_store(key):
            fut = self.cold.get(key)
            if fut is None or fut.done():
                fut = self.cold[key] = asyncio.get_running_loop().create_future()
            self.wake.set()
            await asyncio.wait_for(asyncio.shield(fut), wait)
        elif time.time() - self.boards[key]["ts"] > self._target_age(symbol, True):
            self.wake.set()
        return self._payload(key)

    async def board(self, symbol: str, expiry: str | None) -> dict:
        return json.loads(await self.board_json(symbol, expiry))

    def _payload(self, key) -> str:
        b = self.boards[key]
        hit = self.payload.get(key)
        if hit and hit[0] == b["ts"]:
            return hit[1]
        out = self.enrich(b)
        out.pop("profile", None)
        out["stale"] = bool(b.get("seeded")) or (key in self.failed and time.time() - b["ts"] > 3 * self._target_age(key[0], True))
        text = dump(compact(out))
        self.payload[key] = (b["ts"], text)
        return text

    def subscribe(self, key) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=1)
        self.subs.setdefault(key, set()).add(q)
        self.viewers[key] = self.viewers.get(key, 0) + 1
        self.wake.set()
        return q

    def unsubscribe(self, key, q) -> None:
        self.subs.get(key, set()).discard(q)
        self.viewers[key] = max(0, self.viewers.get(key, 1) - 1)

    def _publish(self, key) -> None:
        subs = self.subs.get(key)
        if not subs:
            return
        text = self._payload(key)
        for q in subs:
            if q.full():
                try:
                    q.get_nowait()
                except asyncio.QueueEmpty:
                    pass
            q.put_nowait(text)

    async def candles(self, symbol: str, interval: int, expiry: str | None = None) -> list[dict]:
        seg, sid, instrument = await self.target(symbol, expiry)
        key = (seg, sid, interval)
        ttl = 20 if (market_open(symbol) or self.mode == "demo") else 600
        hit = self.candle_cache.get(key)
        if hit and time.time() - hit[0] < ttl:
            return hit[1]
        # one in-flight fetch per (symbol, interval); concurrent callers share it
        async with self.locks.setdefault(("candles",) + key, asyncio.Lock()):
            hit = self.candle_cache.get(key)
            if hit and time.time() - hit[0] < ttl:
                return hit[1]
            try:
                data = await self.client.intraday(sid, seg, interval, instrument=instrument)
            except Exception as e:
                if hit:  # serve last good candles rather than failing the chart
                    log.warning("candles %s %sm failed, serving cache: %s", symbol, interval, e)
                    return hit[1]
                raise
            self.candle_cache[key] = (time.time(), data)
            return data

    # ---------- enrichment ----------
    def session_day(self, symbol: str, expiry: str, ts: float) -> str:
        today = datetime.fromtimestamp(ts, IST).date().isoformat()
        days = self.store.days(symbol, expiry)
        if today in days or not days:
            return today
        return days[-1]

    def _baseline(self, symbol, expiry, day, now_ts, ago):
        ts0, prev = self.store.strikes_at(symbol, expiry, day, now_ts - ago)
        if not prev:
            ts0, prev = self.store.strikes_at(symbol, expiry, day, first=True)
            if not prev or now_ts - ts0 < 60:
                return None, {}
        return ts0, prev

    def enrich(self, b: dict, day: str | None = None, replay: bool = False) -> dict:
        sym, exp, spot, now_ts = b["symbol"], b["expiry"], b["spot"], b["ts"]
        day = day or self.session_day(sym, exp, now_ts)
        out = dict(b)
        strikes = [dict(s) for s in b["strikes"]]

        windows = {}
        for label, ago in (("15m", 900), ("1h", 3600)):
            ts0, prev = self._baseline(sym, exp, day, now_ts, ago)
            windows[label] = ts0
            for s in strikes:
                p = prev.get(s["strike"])
                s[f"d{label}_call"] = s["call_gex"] - p[0] if p else None
                s[f"d{label}_put"] = s["put_gex"] - p[1] if p else None

        def best(cands, label):
            def key(s):
                return (s[f"d{label}_call"] or 0) + (s[f"d{label}_put"] or 0)
            c = [s for s in cands if s[f"d{label}_call"] is not None and key(s) > 0]
            if not c:
                return None
            top = max(c, key=key)
            return {"strike": top["strike"], "call": top[f"d{label}_call"], "put": top[f"d{label}_put"], "total": key(top)}

        builders = {}
        for label in ("15m", "1h"):
            builders[label] = {
                "top": best(strikes, label),
                "above": best([s for s in strikes if s["strike"] > spot], label),
                "below": best([s for s in strikes if s["strike"] < spot], label),
                "since": windows[label],
            }

        # Since-open change for the two named strikes
        _, opening = self.store.strikes_at(sym, exp, day, first=True)
        lv = {k: (dict(v) if isinstance(v, dict) else v) for k, v in b["levels"].items()}
        for name, side in (("call_resistance", 0), ("put_support", 1)):
            if lv.get(name):
                o = opening.get(lv[name]["strike"])
                lv[name]["open"] = o[side] if o else None

        # in replay, only what had happened by the replayed moment
        session = self.store.session(sym, exp, day, upto=now_ts if replay else None)
        spots = [x["spot"] for x in session] + [spot]
        lo, hi = min(spots), max(spots)
        named = []
        if lv.get("call_resistance"):
            named.append(("Call Resistance", lv["call_resistance"]["strike"]))
        if lv.get("put_support"):
            named.append(("Put Support", lv["put_support"]["strike"]))
        if lv.get("hvl"):
            named.append(("HVL", lv["hvl"]))
        ladder = sorted(
            [{"name": n, "level": v, "distance": round(v - spot, 2), "touched": lo <= v <= hi} for n, v in named],
            key=lambda x: -x["level"],
        )
        above = [x for x in ladder if x["level"] > spot]
        below = [x for x in ladder if x["level"] < spot]

        step = max(1, len(session) // 400)
        sampled = session[::step]
        if session and sampled[-1] is not session[-1]:
            sampled.append(session[-1])
        out.update(
            strikes=strikes,
            levels=lv,
            ladder=ladder,
            room_to_run={
                "up": {"name": above[-1]["name"], "points": above[-1]["distance"]} if above else None,
                "down": {"name": below[0]["name"], "points": below[0]["distance"]} if below else None,
            },
            builders=builders,
            session=sampled,
            session_day=day,
            ideas=self.ideas.for_day(sym, day, upto=now_ts if replay else None),
            session_range=[lo, hi],
            mode="replay" if replay else self.mode,
            market_open=False if replay else market_open(sym),
            replay=replay,
            kind=INDICES[sym]["kind"],
            label=INDICES[sym]["label"],
            lot=int(self.settings["lot_sizes"].get(sym, INDICES[sym]["lot"])),
            step=INDICES[sym]["step"] or _strike_step(strikes, spot),
        )
        return out

    # ---------- replay ----------
    def replay_board(self, symbol: str, expiry: str, day: str, ts: float | None = None) -> dict:
        """Rebuild the board as it stood at `ts` on `day` from stored snapshots."""
        b, src = self._snap_board(symbol, expiry, day, ts)
        out = self.enrich(b, day=day, replay=True)
        out["src"] = src
        return out

    def _seed_from_store(self, key) -> bool:
        """Warm start: show the last recorded snapshot of this board at once (marked by its old
        ts, so the scheduler refreshes it next) instead of making the viewer wait for Dhan."""
        try:
            days = self.store.days(*key)
            if not days:
                return False
            b, _ = self._snap_board(key[0], key[1], days[-1], None)
        except Exception as e:
            log.info("seed %s %s failed: %s", key[0], key[1], e)
            return False
        b["seeded"] = True
        self.boards[key] = b
        return True

    def _snap_board(self, symbol: str, expiry: str, day: str, ts: float | None) -> tuple[dict, str]:
        self._meta(symbol)
        snap = self.store.snapshot(symbol, expiry, day, ts if ts is not None else 1e12)
        if not snap:
            raise KeyError(f"No recorded data for {symbol} {expiry} on {day}")
        spot = snap["spot"]
        scale = spot * spot * 0.01
        _, opening = self.store.strikes_at(symbol, expiry, day, first=True)
        open_oi = self._open_oi(symbol, expiry, day)
        strikes = []
        for k in snap["strikes"]:
            c, p, c_oi, p_oi = k["call_gex"] or 0, k["put_gex"] or 0, k["call_oi"] or 0, k["put_oi"] or 0
            o = open_oi.get(k["strike"])
            strikes.append({
                "strike": k["strike"], "call_gex": c, "put_gex": p, "net": c - p,
                "share_net": (c - p) / scale if scale else 0,
                "call_gamma": c / (c_oi * scale) if c_oi and scale else 0,
                "put_gamma": p / (p_oi * scale) if p_oi and scale else 0,
                "call_oi": c_oi, "put_oi": p_oi,
                # change vs the first snapshot of the session (prev-day OI isn't stored)
                "call_oi_chg": c_oi - o[0] if o else 0,
                "put_oi_chg": p_oi - o[1] if o else 0,
                "call_iv": None, "put_iv": None, "call_ltp": None, "put_ltp": None,
            })
        by = {s["strike"]: s for s in strikes}
        cr, ps, hvl = by.get(snap["cr"]), by.get(snap["ps"]), snap["hvl"]
        if hvl is not None:
            regime = "positive" if spot >= hvl else "negative"
        else:
            regime = "positive" if snap["net_gex"] >= 0 else "negative"
        at = datetime.fromtimestamp(snap["ts"], IST)
        close = session_hours(symbol, date.fromisoformat(expiry))[1]
        b = {
            "symbol": symbol, "expiry": expiry, "spot": spot, "ts": snap["ts"],
            "dte_hours": round(years_to_expiry(expiry, at, close) * 365 * 24, 2),
            "strikes": strikes,
            "levels": {
                "call_resistance": {"strike": cr["strike"], "gex": cr["call_gex"]} if cr else None,
                "put_support": {"strike": ps["strike"], "gex": ps["put_gex"]} if ps else None,
                "hvl": hvl,
            },
            "totals": {
                "call_gex": snap["call_gex"], "put_gex": snap["put_gex"], "net_gex": snap["net_gex"],
                "otm_call_gex": sum(s["call_gex"] for s in strikes if s["strike"] > spot),
                "otm_put_gex": sum(s["put_gex"] for s in strikes if s["strike"] < spot),
                "regime": regime,
            },
            "profile": [],
        }
        return b, snap["src"]

    def _open_oi(self, symbol, expiry, day) -> dict[float, tuple[float, float]]:
        key = ("open_oi", symbol, expiry, day)
        hit = self.candle_cache.get(key)
        if hit:
            return hit[1]
        snap = self.store.snapshot(symbol, expiry, day, 0)
        oi = {k["strike"]: (k["call_oi"] or 0, k["put_oi"] or 0) for k in (snap or {}).get("strikes", [])}
        if day != datetime.now(IST).date().isoformat():
            self.candle_cache[key] = (time.time(), oi)  # past sessions never change
        return oi

    async def day_candles(self, symbol: str, interval: int, day: str, expiry: str | None = None) -> list[dict]:
        """Candles for one past session (cached for good once the day is over)."""
        seg, sid, instrument = await self.target(symbol, expiry)
        key = (seg, sid, interval, day)
        hit = self.candle_cache.get(key)
        today = datetime.now(IST).date().isoformat()
        if hit and (day < today or time.time() - hit[0] < 20):
            return hit[1]
        async with self.locks.setdefault(("dcandles",) + key, asyncio.Lock()):
            hit = self.candle_cache.get(key)
            if hit and (day < today or time.time() - hit[0] < 20):
                return hit[1]
            data = await self.client.intraday(sid, seg, interval, day=day, instrument=instrument)
            self.candle_cache[key] = (time.time(), data)
            return data

    # ---------- background poller ----------
    async def _next_key(self):
        """What to fetch next: first boards someone is waiting for, then boards on screen,
        then background-polled symbols; most overdue first within each tier."""
        now = time.time()
        best = None
        for key, fut in list(self.cold.items()):
            if fut.done():
                self.cold.pop(key, None)
            elif key not in self.boards and now - self.failed.get(key, 0) > 5:
                return key
        keys = {k for k, n in self.viewers.items() if n > 0} | {k for k, t in self.demand.items() if now - t < 20}
        for key in keys:
            age = now - self.boards[key]["ts"] if key in self.boards else 1e9
            if age >= self._target_age(key[0], True) and now - self.failed.get(key, 0) > 10:
                if best is None or (1, -age) < best[0]:
                    best = ((1, -age), key)
        if best:
            return best[1]
        for sym in self.settings["poll_symbols"]:
            if self.mode != "demo" and not market_open(sym):
                continue
            try:
                key = (sym, await self.nearest_expiry(sym))
            except Exception as e:
                self.errors[sym] = str(e)
                continue
            age = now - self.boards[key]["ts"] if key in self.boards else 1e9
            if age >= self._target_age(sym, False) and now - self.failed.get(key, 0) > 15:
                if best is None or (2, -age) < best[0]:
                    best = ((2, -age), key)
        return best[1] if best else None

    async def _prefetch_expiries(self) -> bool:
        """Idle slot: fetch one uncached expiry list so a later cold board needs only its chain call."""
        today = date.today().isoformat()
        for sym in INDICES:
            c = self.expiry_cache.get(sym)
            if (c and c[0] == today) or time.time() - self.failed.get(("_exp", sym), 0) < 60:
                continue
            try:
                await self.expiries(sym)
            except Exception as e:
                self.failed[("_exp", sym)] = time.time()
                log.info("expiry prefetch %s failed: %s", sym, e)
            return True
        return False

    async def run(self):
        """Single owner of the option-chain budget: one refresh at a time, highest priority first."""
        while True:
            try:
                key = await self._next_key()
                if key is None:
                    if await self._prefetch_expiries():
                        continue
                    self.wake.clear()
                    try:
                        await asyncio.wait_for(self.wake.wait(), 1.0)
                    except asyncio.TimeoutError:
                        pass
                    continue
                fut = self.cold.get(key)
                try:
                    await self.refresh(*key)
                    self.failed.pop(key, None)
                    self.last_poll = time.time()
                    if fut and not fut.done():
                        fut.set_result(True)
                    self._publish(key)
                except Exception as e:
                    self.failed[key] = time.time()
                    self.errors[key[0]] = str(e)
                    log.warning("refresh %s %s failed: %s", key[0], key[1], e)
                    if fut and not fut.done():
                        fut.set_exception(e)
                    if key in self.boards:
                        self.payload.pop(key, None)  # re-render with stale=True
                        self._publish(key)
            except asyncio.CancelledError:
                raise
            except Exception as e:
                self.errors["poller"] = str(e)
                log.exception("scheduler")
                await asyncio.sleep(2)


def _strike_step(strikes: list[dict], spot: float) -> float:
    """Strike interval near the money (MCX chains space strikes wider far from spot)."""
    ks = sorted({s["strike"] for s in strikes})
    near = [k for k in ks if abs(k - spot) / spot < 0.03] or ks
    gaps = [b - a for a, b in zip(near, near[1:]) if b > a]
    return min(gaps) if gaps else 1.0


def _r(v):
    if isinstance(v, float):
        if v != v or v in (float("inf"), float("-inf")):
            return None
        a = abs(v)
        if a >= 1000:
            return round(v)
        if a >= 1:
            return round(v, 2)
        return float(f"{v:.4g}")
    return v


KEEP_EACH_SIDE = 45  # the UI shows at most 40 strikes either side of spot


def compact(b: dict) -> dict:
    """Smaller board for the browser: strikes near spot only, floats at display precision."""
    out = dict(b)
    spot = b["spot"]
    ks = sorted(b["strikes"], key=lambda s: s["strike"])
    i = next((n for n, s in enumerate(ks) if s["strike"] >= spot), len(ks))
    out["strikes"] = [{k: _r(v) for k, v in s.items()} for s in ks[max(0, i - KEEP_EACH_SIDE): i + KEEP_EACH_SIDE]]
    out["session"] = [{k: _r(v) for k, v in p.items()} for p in b.get("session", [])]
    out["spot"] = round(spot, 2)
    return out


def dump(obj) -> str:
    return json.dumps(obj, separators=(",", ":"), allow_nan=False, default=str)
