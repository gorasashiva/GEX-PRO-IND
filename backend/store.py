"""SQLite persistence for intraday snapshots (strike history, net-gamma series)."""
from __future__ import annotations

import sqlite3
import threading
from datetime import datetime

from config import DB_FILE, IST

SCHEMA = """
CREATE TABLE IF NOT EXISTS snapshots (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  symbol TEXT NOT NULL, expiry TEXT NOT NULL, day TEXT NOT NULL, ts REAL NOT NULL,
  spot REAL, call_gex REAL, put_gex REAL, net_gex REAL, hvl REAL, cr REAL, ps REAL
);
CREATE INDEX IF NOT EXISTS ix_snap ON snapshots(symbol, expiry, day, ts);
CREATE TABLE IF NOT EXISTS strikes (
  snap_id INTEGER NOT NULL, strike REAL NOT NULL,
  call_gex REAL, put_gex REAL, call_oi REAL, put_oi REAL
);
CREATE INDEX IF NOT EXISTS ix_strike ON strikes(snap_id, strike);
"""

KEEP_STRIKES = 40  # strikes stored each side of spot


class Store:
    def __init__(self, path=DB_FILE):
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.executescript(SCHEMA)
        self.lock = threading.Lock()
        self._migrate()

    def _migrate(self):
        cols = {r[1] for r in self.db.execute("PRAGMA table_info(snapshots)")}
        if "src" not in cols:
            # src = 'live' | 'demo'. Older rows: live data is only saved on trading weekdays,
            # so weekend rows can only have come from demo mode.
            self.db.execute("ALTER TABLE snapshots ADD COLUMN src TEXT")
            self.db.execute("UPDATE snapshots SET src = CASE WHEN strftime('%w', day) IN ('0','6')"
                            " THEN 'demo' ELSE 'live' END")
            self.db.commit()
        self.db.execute("CREATE INDEX IF NOT EXISTS ix_day ON snapshots(day, symbol, expiry)")

    def save(self, board: dict, src: str = "live") -> None:
        day = datetime.fromtimestamp(board["ts"], IST).date().isoformat()
        t, lv = board["totals"], board["levels"]
        spot = board["spot"]
        strikes = sorted(board["strikes"], key=lambda s: abs(s["strike"] - spot))[: KEEP_STRIKES * 2 + 1]
        with self.lock:
            cur = self.db.execute(
                "INSERT INTO snapshots(symbol,expiry,day,ts,spot,call_gex,put_gex,net_gex,hvl,cr,ps,src)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (board["symbol"], board["expiry"], day, board["ts"], spot, t["call_gex"], t["put_gex"],
                 t["net_gex"], lv["hvl"],
                 lv["call_resistance"]["strike"] if lv["call_resistance"] else None,
                 lv["put_support"]["strike"] if lv["put_support"] else None, src),
            )
            sid = cur.lastrowid
            self.db.executemany(
                "INSERT INTO strikes VALUES (?,?,?,?,?,?)",
                [(sid, s["strike"], s["call_gex"], s["put_gex"], s["call_oi"], s["put_oi"]) for s in strikes],
            )
            self.db.commit()

    def _snap_at(self, symbol, expiry, day, ts, first=False):
        q = ("SELECT id, ts, spot FROM snapshots WHERE symbol=? AND expiry=? AND day=?"
             + (" ORDER BY ts ASC LIMIT 1" if first else " AND ts<=? ORDER BY ts DESC LIMIT 1"))
        args = (symbol, expiry, day) if first else (symbol, expiry, day, ts)
        with self.lock:
            return self.db.execute(q, args).fetchone()

    def strikes_of(self, snap_id) -> dict[float, tuple[float, float]]:
        with self.lock:
            rows = self.db.execute("SELECT strike, call_gex, put_gex FROM strikes WHERE snap_id=?", (snap_id,)).fetchall()
        return {r[0]: (r[1], r[2]) for r in rows}

    def strikes_at(self, symbol, expiry, day, ts=None, first=False):
        """Return (snapshot_ts, {strike: (call_gex, put_gex)}) for the snapshot at/before ts."""
        snap = self._snap_at(symbol, expiry, day, ts, first=first)
        if not snap:
            return None, {}
        return snap[1], self.strikes_of(snap[0])

    def session(self, symbol, expiry, day, upto=None):
        with self.lock:
            rows = self.db.execute(
                "SELECT ts, spot, call_gex, put_gex, net_gex, hvl, cr, ps FROM snapshots"
                " WHERE symbol=? AND expiry=? AND day=? AND ts<=? ORDER BY ts",
                (symbol, expiry, day, upto if upto is not None else 1e12),
            ).fetchall()
        keys = ("ts", "spot", "call_gex", "put_gex", "net_gex", "hvl", "cr", "ps")
        return [dict(zip(keys, r)) for r in rows]

    def strike_history(self, symbol, expiry, day, strike):
        with self.lock:
            rows = self.db.execute(
                "SELECT s.ts, k.call_gex, k.put_gex, s.spot FROM strikes k JOIN snapshots s ON s.id=k.snap_id"
                " WHERE s.symbol=? AND s.expiry=? AND s.day=? AND k.strike=? ORDER BY s.ts",
                (symbol, expiry, day, strike),
            ).fetchall()
        return [{"ts": r[0], "call_gex": r[1], "put_gex": r[2], "spot": r[3]} for r in rows]

    def days(self, symbol, expiry):
        with self.lock:
            rows = self.db.execute(
                "SELECT DISTINCT day FROM snapshots WHERE symbol=? AND expiry=? ORDER BY day", (symbol, expiry)
            ).fetchall()
        return [r[0] for r in rows]

    # ---------- replay ----------
    def replay_index(self) -> list[dict]:
        """Every recorded (day, symbol, expiry) session, newest day first."""
        with self.lock:
            rows = self.db.execute(
                "SELECT day, symbol, expiry, COALESCE(src,'live'), COUNT(*), MIN(ts), MAX(ts) FROM snapshots"
                " GROUP BY day, symbol, expiry ORDER BY day DESC, symbol, expiry"
            ).fetchall()
        keys = ("day", "symbol", "expiry", "src", "count", "start", "end")
        return [dict(zip(keys, r)) for r in rows]

    def times(self, symbol, expiry, day) -> list[float]:
        with self.lock:
            rows = self.db.execute(
                "SELECT ts FROM snapshots WHERE symbol=? AND expiry=? AND day=? ORDER BY ts", (symbol, expiry, day)
            ).fetchall()
        return [r[0] for r in rows]

    def snapshot(self, symbol, expiry, day, ts):
        """Full snapshot at/before ts (or the first one of the day if ts is earlier)."""
        q = ("SELECT id, ts, spot, call_gex, put_gex, net_gex, hvl, cr, ps, COALESCE(src,'live') FROM snapshots"
             " WHERE symbol=? AND expiry=? AND day=?")
        with self.lock:
            row = self.db.execute(q + " AND ts<=? ORDER BY ts DESC LIMIT 1", (symbol, expiry, day, ts)).fetchone() \
                or self.db.execute(q + " ORDER BY ts ASC LIMIT 1", (symbol, expiry, day)).fetchone()
            if not row:
                return None
            ks = self.db.execute(
                "SELECT strike, call_gex, put_gex, call_oi, put_oi FROM strikes WHERE snap_id=? ORDER BY strike", (row[0],)
            ).fetchall()
        keys = ("id", "ts", "spot", "call_gex", "put_gex", "net_gex", "hvl", "cr", "ps", "src")
        snap = dict(zip(keys, row))
        snap["strikes"] = [dict(zip(("strike", "call_gex", "put_gex", "call_oi", "put_oi"), k)) for k in ks]
        return snap
