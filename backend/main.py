"""FastAPI app: REST API for the board + serves the built frontend."""
from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from datetime import datetime

import time

from fastapi import FastAPI, HTTPException, Request, Response, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

import auth
from config import INDICES, IST, ROOT
from dhan import DhanError
from engine import Engine, compact, dump, market_open

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
engine = Engine()


@asynccontextmanager
async def lifespan(app: FastAPI):
    task = asyncio.create_task(engine.run())
    engine.start_feed()
    yield
    task.cancel()
    await engine.stop_feed()
    await engine.client.close()


app = FastAPI(title="GEX India", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173"], allow_methods=["*"], allow_headers=["*"])
app.add_middleware(auth.AuthMiddleware)  # no-op unless APP_PASSWORD is set


@app.get("/api/auth")
async def auth_state(request: Request):
    return {"required": auth.enabled(), "ok": not auth.enabled() or auth.valid(request.cookies.get(auth.COOKIE))}


@app.post("/api/login")
async def login(body: dict, request: Request, response: Response):
    if not auth.enabled():
        return {"ok": True}
    ip = auth.client_ip(dict(request.headers), request.client.host if request.client else "")
    wait = auth.locked_for(ip)
    if wait:
        raise HTTPException(429, f"Too many attempts. Try again in {wait // 60 + 1} min.")
    ok = auth.check_password(str(body.get("password", "")))
    auth.record(ip, ok)
    if not ok:
        raise HTTPException(401, "Wrong password")
    response.set_cookie(auth.COOKIE, auth.new_session(), max_age=auth.SESSION_DAYS * 86400, httponly=True,
                        samesite="lax", secure=request.headers.get("x-forwarded-proto", request.url.scheme) == "https")
    return {"ok": True}


@app.post("/api/logout")
async def logout(response: Response):
    response.delete_cookie(auth.COOKIE)
    return {"ok": True}


async def _guard(coro):
    try:
        return await coro
    except KeyError as e:
        raise HTTPException(404, str(e))
    except DhanError as e:
        if e.rate_limited:
            raise HTTPException(429, "Dhan rate limit reached; data will refresh automatically in a few seconds.")
        raise HTTPException(502, f"Dhan API error: {e}")
    except RuntimeError as e:
        raise HTTPException(503, str(e))
    except (ValueError, TypeError) as e:
        raise HTTPException(400, f"Bad request: {e}")
    except asyncio.TimeoutError:
        raise HTTPException(503, "Dhan is busy; the board will load in a few seconds.")


def _json(text: str) -> Response:
    return Response(content=text, media_type="application/json")


@app.get("/api/status")
async def status():
    return {
        "mode": engine.mode,
        "market_open": market_open(),
        "open": {k: market_open(k) for k in INDICES},
        "feed": engine.feed.status(),
        "dhan_usage": engine.client.usage(),
        "now": datetime.now(IST).isoformat(),
        "errors": engine.errors,
        "last_poll": engine.last_poll,
        "poll_symbols": engine.settings["poll_symbols"],
    }


@app.get("/api/symbols")
async def symbols():
    lots = engine.settings["lot_sizes"]
    return [{"symbol": k, "label": v["label"], "kind": v["kind"], "exchange": v["exchange"],
             "lot": lots.get(k, v["lot"]), "step": v["step"]} for k, v in INDICES.items()]


@app.get("/api/expiries")
async def expiries(symbol: str):
    return await _guard(engine.upcoming_expiries(symbol))


@app.get("/api/board")
async def board(symbol: str, expiry: str | None = None):
    return _json(await _guard(engine.board_json(symbol, expiry)))


async def _after(delay: float, q: asyncio.Queue):
    await asyncio.sleep(delay)
    return await q.get()


@app.websocket("/ws/board")
async def board_ws(ws: WebSocket, symbol: str, expiry: str | None = None):
    """Pushes {"type":"board","board":{...}} whenever the board refreshes, and live spot as
    {"type":"tick","p":..,"t":..} (at most ~4/s). Being connected marks the board as on screen,
    which gives it first claim on Dhan's option-chain budget."""
    await ws.accept()
    try:
        key = await engine.resolve(symbol, expiry)
        bq = engine.subscribe(key)  # subscribe first so a slow first load still arrives as a push
        try:
            text = await engine.board_json(*key)
            await ws.send_text('{"type":"board","board":' + text + "}")
        except asyncio.TimeoutError:
            await ws.send_text('{"type":"loading"}')  # Dhan queue is busy; the board follows when ready
        tkey = (await engine.target(*key))[:2]
    except (WebSocketDisconnect, RuntimeError):  # browser left (switched symbol / closed tab) during the first load
        if "bq" in locals():
            engine.unsubscribe(key, bq)
        return
    except Exception as e:
        if "bq" in locals():
            engine.unsubscribe(key, bq)
        try:
            await ws.send_text(dump({"type": "error", "error": getattr(e, "detail", None) or str(e) or type(e).__name__}))
            await ws.close()
        except (WebSocketDisconnect, RuntimeError):
            pass
        return
    tq = engine.feed.listen(tkey)
    recv = asyncio.ensure_future(ws.receive())
    get_b = asyncio.ensure_future(bq.get())
    get_t = asyncio.ensure_future(tq.get())
    try:
        while True:
            done, _ = await asyncio.wait({recv, get_b, get_t}, timeout=20, return_when=asyncio.FIRST_COMPLETED)
            if not done:
                await ws.send_text('{"type":"ping"}')
                continue
            if recv in done:
                if recv.result().get("type") == "websocket.disconnect":
                    break
                recv = asyncio.ensure_future(ws.receive())
            if get_b in done:
                await ws.send_text('{"type":"board","board":' + get_b.result() + "}")
                get_b = asyncio.ensure_future(bq.get())
            if get_t in done:
                p, t = get_t.result()
                await ws.send_text(dump({"type": "tick", "p": p, "t": t}))
                # wait 0.25 s before taking the next tick: the queue keeps only the newest, so bursts are
                # coalesced but the latest price is never lost (the old code dropped it)
                get_t = asyncio.ensure_future(_after(0.25, tq))
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        for f in (recv, get_b, get_t):
            f.cancel()
        engine.unsubscribe(key, bq)
        engine.feed.unlisten(tkey, tq)


@app.get("/api/history")
async def history(symbol: str, expiry: str, strike: float, day: str | None = None):
    days = engine.store.days(symbol, expiry)
    day = day or (days[-1] if days else datetime.now(IST).date().isoformat())
    return {"day": day, "days": days, "strike": strike,
            "points": engine.store.strike_history(symbol, expiry, day, strike)}


@app.get("/api/replay/index")
async def replay_index():
    """Recorded sessions grouped by day → [{day, sessions: [{symbol, expiry, src, count, start, end}]}]."""
    days: dict[str, list] = {}
    for r in engine.store.replay_index():
        days.setdefault(r.pop("day"), []).append(r)
    return [{"day": d, "sessions": v} for d, v in days.items()]


@app.get("/api/replay/times")
async def replay_times(symbol: str, expiry: str, day: str):
    return engine.store.times(symbol, expiry, day)


@app.get("/api/replay/board")
async def replay_board(symbol: str, expiry: str, day: str, ts: float | None = None):
    b = await _guard(asyncio.to_thread(engine.replay_board, symbol, expiry, day, ts))
    b.pop("profile", None)
    return _json(dump(compact(b)))


@app.get("/api/candles")
async def candles(symbol: str, interval: int = 1, day: str | None = None, expiry: str | None = None):
    if interval not in (1, 5, 15, 25, 60):
        raise HTTPException(400, "interval must be one of 1,5,15,25,60")
    if day:
        return await _guard(engine.day_candles(symbol, interval, day, expiry))
    return await _guard(engine.candles(symbol, interval, expiry))


@app.websocket("/ws/ticks")
async def ticks(ws: WebSocket, symbol: str, expiry: str | None = None):
    """Live last-traded prices for one chart: {"p": price, "t": epoch seconds}, at most ~8 a second."""
    await ws.accept()
    try:
        key = (await engine.target(symbol, expiry))[:2]
    except Exception as e:
        try:
            await ws.send_json({"error": str(e)})
            await ws.close()
        except (WebSocketDisconnect, RuntimeError):
            pass
        return
    q = engine.feed.listen(key)
    try:
        if key in engine.feed.last:
            p, t = engine.feed.last[key]
            await ws.send_json({"p": p, "t": t})
        while True:
            try:
                p, t = await asyncio.wait_for(q.get(), timeout=15)
                await ws.send_json({"p": p, "t": t})
            except asyncio.TimeoutError:
                await ws.send_json({"ping": time.time(), "feed": engine.feed.state})
            await asyncio.sleep(0.12)  # coalesce bursts; the queue keeps only the newest tick
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        engine.feed.unlisten(key, q)


@app.get("/api/settings")
async def get_settings():
    return engine.public_settings()


@app.post("/api/settings")
async def post_settings(patch: dict):
    await engine.reconfigure(patch)
    result = {"settings": engine.public_settings(), "mode": engine.mode, "check": None}
    if engine.mode == "live":
        try:
            exps = await engine.expiries("NIFTY")
            result["check"] = {"ok": True, "message": f"Connected to Dhan. NIFTY expiries: {', '.join(exps[:3])}"}
        except Exception as e:
            result["check"] = {"ok": False, "message": str(e)}
    return result


@app.get("/api/alerts")
async def get_alerts():
    return engine.alert_settings()


@app.post("/api/alerts")
async def post_alerts(patch: dict):
    try:
        return engine.update_alert_settings(patch)
    except (ValueError, TypeError) as e:
        raise HTTPException(400, str(e))


@app.post("/api/alerts/test")
async def test_alert():
    s = engine.settings
    if not engine.alerts.configured():
        raise HTTPException(400, "Telegram is not configured on the server (TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID in .env)")
    sym = (s.get("poll_symbols") or ["NIFTY"])[0]
    try:
        exp = await engine.nearest_expiry(sym)
        b = engine.boards.get((sym, exp))
        if b:
            c, p = b["totals"]["call_gex"], b["totals"]["put_gex"]
            side, x = ("calls", c / p) if c >= p else ("puts", p / c)
            text = "🧪 <b>Test alert</b>: the next message like this is real.\n\n" + engine.alerts.message(b, side, x)
        else:
            text = "🧪 <b>Test alert</b> from GEX India: Telegram is connected."
        await engine.alerts.send(s, text)
    except Exception as e:
        raise HTTPException(502, str(e))
    return {"ok": True, "message": "Sent. Check Telegram."}


@app.middleware("http")
async def cache_headers(request, call_next):
    """index.html must always be revalidated (it names the current build's chunks);
    hashed assets never change, so they can be cached for good."""
    resp = await call_next(request)
    path = request.url.path
    if path.startswith("/assets/"):
        resp.headers["Cache-Control"] = "public, max-age=31536000, immutable"
    elif not path.startswith(("/api", "/ws")):
        resp.headers["Cache-Control"] = "no-cache"
    return resp


dist = ROOT / "frontend" / "dist"
if dist.exists():
    app.mount("/", StaticFiles(directory=dist, html=True), name="ui")
