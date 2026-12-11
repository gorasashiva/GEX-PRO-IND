"""Trade ideas from GEX level shifts (research: 9 recorded days, Nov 23 - Dec 11 2026).

A level "shifts" when it moves to a new strike and stays there for 5 minutes. What held up:
  Tier 1 (expiry day, after 11:30; strongest after 13:30)
    - any GEX level stepping DOWN  -> price kept falling (76-100% within an hour)
    - call wall AND put wall both stepping down within 15 min -> 11/11 lower an hour later
    - a level stepping UP -> usually a top, the up-move faded (75-88%)
  Tier 2 (any day, after 11:30)
    - put wall stepping UP -> pullback likely (60-67%)
    - call wall stepping DOWN -> lean short (67%, small sample)
Before 11:30 shifts were a coin flip, so nothing is sent then.
Every idea is logged with what price did 30 and 60 minutes later, and a scorecard goes out after the close.
These are tracking ideas from a small sample, not advice.
"""
from __future__ import annotations

import json
import logging
from datetime import datetime, time as dtime

from config import DATA_DIR, IST

log = logging.getLogger("gex.ideas")
FILE = DATA_DIR / "ideas.json"
HOLD = 300            # a new level must hold this long (s)
GAP_RESET = 900       # no board for this long -> forget the level (no shift across a data gap)
COOLDOWN = 15 * 60    # at most one idea per symbol per 15 min ...
SAME_KIND = 30 * 60   # ... and the same kind of idea at most once per 30 min (the both-walls combo may override)
COMBO_WINDOW = 15 * 60
START, LATE, END = dtime(11, 30), dtime(13, 30), dtime(15, 15)
SYMBOLS = {"NIFTY", "SENSEX", "BANKNIFTY"}
KEEP = 600

NAMES = {
    "CR": "Call wall (biggest call strike)",
    "PS": "Put wall (biggest put strike)",
    "CR2": "2nd call wall",
    "PS2": "2nd put wall",
    "CR_otm": "Biggest call strike above price",
    "MAXG": "Biggest gamma strike",
    "HVL": "HVL (gamma flip)",
}
# past record per level on expiry days: (worked, out of)
DOWN_REC = {"PS": (18, 18), "HVL": (26, 27), "MAXG": (24, 25), "CR": (23, 25), "CR_otm": (25, 30), "PS2": (19, 23), "CR2": (24, 31)}
UP_REC = {"MAXG": (10, 11), "HVL": (11, 14), "PS": (9, 12), "CR2": (14, 18), "PS2": (15, 20), "CR_otm": (11, 15)}


def _n(x) -> str:
    return "—" if x is None else f"{x:,.0f}" if abs(x) >= 100 else f"{x:,.2f}"


def levels_of(board: dict, step: float) -> dict:
    """The levels we watch, from one board."""
    spot = board["spot"]
    ks = [s for s in board["strikes"] if abs(s["strike"] - spot) / spot <= 0.03] or board["strikes"]
    by_c = sorted(ks, key=lambda s: s["call_gex"], reverse=True)
    by_p = sorted(ks, key=lambda s: s["put_gex"], reverse=True)
    above = [s for s in ks if s["strike"] > spot]
    below = [s for s in ks if s["strike"] < spot]
    lv = board.get("levels") or {}
    return {
        "CR": (lv.get("call_resistance") or {}).get("strike"),
        "PS": (lv.get("put_support") or {}).get("strike"),
        "CR2": by_c[1]["strike"] if len(by_c) > 1 else None,
        "PS2": by_p[1]["strike"] if len(by_p) > 1 else None,
        "CR_otm": max(above, key=lambda s: s["call_gex"])["strike"] if above else None,
        "MAXG": max(ks, key=lambda s: s["call_gex"] + s["put_gex"])["strike"] if ks else None,
        "HVL": round(lv["hvl"] / step) * step if lv.get("hvl") and step else None,
        "_next_put_below": max(below, key=lambda s: s["put_gex"])["strike"] if below else None,
    }


class Ideas:
    def __init__(self):
        self.track: dict[tuple, dict] = {}        # (symbol, day, level) -> {cur, cand, since, seen}
        self.last_sent: dict[str, float] = {}     # symbol -> ts of last idea
        self.last_kind: dict[tuple, float] = {}   # (symbol, kind) -> ts of last idea of that kind
        self.recent_moves: dict[str, list] = {}   # symbol -> confirmed shifts [(ts, level, move)]
        self.ideas: list[dict] = []
        self.reports: dict[str, bool] = {}
        try:
            d = json.loads(FILE.read_text())
            self.ideas, self.reports = d.get("ideas", []), d.get("reports", {})
        except (FileNotFoundError, json.JSONDecodeError):
            pass

    def _save(self) -> None:
        self.ideas = self.ideas[-KEEP:]
        self.reports = {d: self.reports[d] for d in sorted(self.reports)[-30:]}
        try:
            FILE.write_text(json.dumps({"ideas": self.ideas, "reports": self.reports}))
        except OSError as e:
            log.warning("ideas not saved: %s", e)

    # ---------- detection ----------
    def _shifts(self, symbol: str, day: str, ts: float, lv: dict) -> list[dict]:
        out = []
        for name in NAMES:
            v = lv.get(name)
            if v is None:
                continue
            key = (symbol, day, name)
            st = self.track.get(key)
            if st is None or ts - st["seen"] > GAP_RESET:
                self.track[key] = {"cur": v, "cand": None, "since": ts, "seen": ts}
                continue
            st["seen"] = ts
            if v == st["cur"]:
                st["cand"] = None
            elif v != st["cand"]:
                st["cand"], st["since"] = v, ts
            elif ts - st["since"] >= HOLD:
                out.append({"name": name, "old": st["cur"], "new": v, "move": "down" if v < st["cur"] else "up"})
                st["cur"], st["cand"] = v, None
        return out

    def observe(self, board: dict, step: float, near: bool) -> dict | None:
        """Feed every fresh live board while its market is open. Returns a new idea (not yet sent) or None."""
        symbol = board["symbol"]
        if symbol not in SYMBOLS or not near:
            return None
        at = datetime.fromtimestamp(board["ts"], IST)
        day = at.date().isoformat()
        expiry_day = board["expiry"] == day
        if symbol == "BANKNIFTY" and not expiry_day:     # monthly only: its walls are far away otherwise
            return None
        self.update_outcomes(symbol, board["spot"], board["ts"])
        lv = levels_of(board, step)
        moves = self._shifts(symbol, day, board["ts"], lv)
        if not moves:
            return None
        rm = self.recent_moves.setdefault(symbol, [])
        rm.extend((board["ts"], m["name"], m["move"]) for m in moves)
        self.recent_moves[symbol] = [x for x in rm if board["ts"] - x[0] <= COMBO_WINDOW]
        if not (START <= at.time() <= END):
            return None
        idea = self._rule(symbol, expiry_day, at, moves, lv)
        if not idea:
            return None
        ts = board["ts"]
        quiet = ts - self.last_sent.get(symbol, 0) < COOLDOWN or ts - self.last_kind.get((symbol, idea["kind"]), 0) < SAME_KIND
        # the both-walls combo still goes out (once per 30 min) inside the cooldown
        if quiet and (idea["kind"] != "combo_down" or self._combo_since(symbol, ts - SAME_KIND)):
            return None
        self.last_kind[(symbol, idea["kind"])] = ts
        idea.update(id=f"{symbol}-{int(board['ts'])}", t=board["ts"], day=day, symbol=symbol, expiry=board["expiry"],
                    spot=board["spot"], r30=None, r60=None, sent=False)
        self.last_sent[symbol] = board["ts"]
        self.ideas.append(idea)
        self._save()
        return idea

    def _combo_since(self, symbol, since) -> bool:
        return any(i["symbol"] == symbol and i["kind"] == "combo_down" and i["t"] >= since for i in self.ideas)

    def _rule(self, symbol, expiry_day, at, moves, lv) -> dict | None:
        late = at.time() >= LATE
        below = _n(lv["_next_put_below"])
        downs = [m for m in moves if m["move"] == "down" and m["name"] in DOWN_REC]
        ups = [m for m in moves if m["move"] == "up" and m["name"] in UP_REC]
        if expiry_day:
            recent_down = {n for _, n, mv in self.recent_moves.get(symbol, []) if mv == "down"}
            if downs and {"CR", "PS"} <= recent_down:
                return dict(kind="combo_down", tier=1, strong=2, side="short", levels=downs,
                            title="Strong short", headline="Call wall AND put wall both stepped down",
                            why="When both walls stepped down together on expiry days, price was lower an hour later 11 of 11 times.",
                            plan=f"Favour shorts, don't buy dips. Next put wall below: {below}.")
            if downs:
                best = max(downs, key=lambda m: DOWN_REC[m["name"]][0] / DOWN_REC[m["name"]][1])
                w, n = DOWN_REC[best["name"]]
                return dict(kind="down_follow", tier=1, strong=1 if late else 0, side="short", levels=downs,
                            title="Lean short", headline="GEX level stepped down",
                            why=f"On expiry days, when the {NAMES[best['name']].split(' (')[0].lower()} stepped down, "
                                f"price kept falling within the hour {w} of {n} times so far.",
                            plan=f"Favour shorts / avoid longs. Next put wall below: {below}.")
            if ups:
                best = max(ups, key=lambda m: UP_REC[m["name"]][0] / UP_REC[m["name"]][1])
                w, n = UP_REC[best["name"]]
                return dict(kind="up_fade", tier=1, strong=1 if late else 0, side="short", levels=ups,
                            title="Up-move likely to fade", headline="GEX level stepped up",
                            why=f"On expiry days a level stepping up has usually marked a top, not a breakout "
                                f"(price lower an hour later {w} of {n} times).",
                            plan=f"Don't chase longs, tighten stops. Short only if price turns down. Cap above: {_n(lv['CR_otm'])}.")
            return None
        ps_up = [m for m in moves if m["name"] == "PS" and m["move"] == "up"]
        cr_down = [m for m in moves if m["name"] == "CR" and m["move"] == "down"]
        if ps_up:
            return dict(kind="ps_up_fade", tier=2, strong=0, side="short", levels=ps_up,
                        title="Pullback possible", headline="Put wall stepped up",
                        why="On normal days a put wall stepping up often came near a short-term top, "
                            "but only about half to 60% of the time: a heads-up, not a signal.",
                        plan="Avoid chasing longs here; consider taking some profit.")
        if cr_down:
            return dict(kind="cr_down_follow", tier=2, strong=0, side="short", levels=cr_down,
                        title="Mild short lean", headline="Call wall stepped down",
                        why="On normal days, a call wall stepping down was followed by lower prices about 60-67% of the time "
                            "(small sample): a heads-up, not a signal.",
                        plan=f"Favour shorts / avoid longs. Next put wall below: {below}.")
        return None

    # ---------- outcomes ----------
    def update_outcomes(self, symbol: str, spot: float, ts: float, final: bool = False) -> None:
        """Fill +30/+60 min results from a later price. final=True (after the close) fills what's left with `spot`."""
        changed = False
        day = datetime.fromtimestamp(ts, IST).date().isoformat()
        for i in self.ideas:
            if i["symbol"] != symbol or (i["r30"] is not None and i["r60"] is not None):
                continue
            if i["day"] != day and not final:
                continue
            r = round((-1 if i["side"] == "short" else 1) * (spot / i["spot"] - 1) * 100, 3)
            for h, k in ((1800, "r30"), (3600, "r60")):
                if i[k] is None and (ts - i["t"] >= h or final):
                    i[k] = r
                    changed = True
        if changed:
            self._save()

    # ---------- text ----------
    @staticmethod
    def message(i: dict) -> str:
        stars = " ★★" if i["strong"] == 2 else " ★" if i["strong"] == 1 else ""
        head = ("🔻🔻" if i["strong"] == 2 else "🔻") if i["tier"] == 1 else "🟠"
        when = "expiry day" if i["day"] == i["expiry"] else "normal day"
        lines = [f"{head} <b>{i['symbol']}: {i['title']}</b>", f"{i['headline']} · Tier {i['tier']}{stars} · {when}"]
        for m in i["levels"]:
            arrow = "⬇️" if m["move"] == "down" else "⬆️"
            lines.append(f"{arrow} {NAMES[m['name']]}: {_n(m['old'])} → <b>{_n(m['new'])}</b> (held 5 min)")
        at = datetime.fromtimestamp(i["t"], IST).strftime("%H:%M IST")
        lines += [f"<b>Why:</b> {i['why']}", f"<b>Plan:</b> {i['plan']}", f"Spot {_n(i['spot'])} · {at}",
                  "<i>Tracking idea from 9 days of data, not advice. Result checked at +30 and +60 min.</i>"]
        return "\n".join(lines)

    def for_day(self, symbol: str, day: str, upto: float | None = None) -> list[dict]:
        keep = ("id", "t", "tier", "strong", "kind", "side", "title", "headline", "why", "plan", "spot", "r30", "r60", "levels")
        out = []
        for i in self.ideas:
            if i["symbol"] != symbol or i["day"] != day or (upto is not None and i["t"] > upto):
                continue
            d = {k: i.get(k) for k in keep}
            if upto is not None:  # replay: don't reveal results before the replayed clock gets there
                if i["t"] + 1800 > upto:
                    d["r30"] = None
                if i["t"] + 3600 > upto:
                    d["r60"] = None
            out.append(d)
        return out

    def scorecard(self, day: str) -> str | None:
        today = [i for i in self.ideas if i["day"] == day]
        if not today:
            return None
        d = datetime.fromisoformat(day)
        lines = [f"📋 <b>GEX ideas scorecard · {d.strftime('%a %d %b')}</b>"]
        for i in today:
            r = i["r60"] if i["r60"] is not None else i["r30"]
            mark = "⏳" if r is None else "✅" if r > 0 else "❌"
            at = datetime.fromtimestamp(i["t"], IST).strftime("%H:%M")
            res = "pending" if r is None else f"{r:+.2f}% after {'60' if i['r60'] is not None else '30'} min"
            lines.append(f"{mark} {at} {i['symbol']} · T{i['tier']} · {i['title']} · {res}")
        done = [i for i in today if i["r60"] is not None]
        if done:
            lines.append(f"Today: {sum(i['r60'] > 0 for i in done)}/{len(done)} worked after 60 min")
        week = d.isocalendar()[:2]
        wk = [i for i in self.ideas if i["r60"] is not None and datetime.fromisoformat(i["day"]).isocalendar()[:2] == week]
        if wk:
            t1 = [i for i in wk if i["tier"] == 1]
            t2 = [i for i in wk if i["tier"] == 2]
            lines.append(f"This week: {sum(i['r60'] > 0 for i in wk)}/{len(wk)}"
                         + (f" · Tier 1 {sum(i['r60'] > 0 for i in t1)}/{len(t1)}" if t1 else "")
                         + (f" · Tier 2 {sum(i['r60'] > 0 for i in t2)}/{len(t2)}" if t2 else ""))
        lines.append("<i>Worked = price moved the idea's way. Small sample: judge after a few weeks.</i>")
        return "\n".join(lines)
