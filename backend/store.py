"""SQLite persistence for intraday snapshots (strike history, net-gamma series)."""
from __future__ import annotations

import sqlite3
import struct
import threading
import zlib
from array import array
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
-- compact form: all strikes of one snapshot packed + zlib'd into one row (~4x smaller than `strikes`)
CREATE TABLE IF NOT EXISTS snap_strikes (snap_id INTEGER PRIMARY KEY, data BLOB NOT NULL);
"""

STRIKE_KEYS = ("strike", "call_gex", "put_gex", "call_oi", "put_oi")
_HDR = struct.Struct("<BH")  # format version, strike count
_V_F32, _V_F64 = 1, 2  # GEX as float32 (7 significant digits) / float64 when OI isn't whole


def pack_strikes(rows: list[tuple]) -> bytes:
    """rows: (strike, call_gex, put_gex, call_oi, put_oi), any order.
    Strikes are stored as delta-coded paise and OI as integers, both exact; GEX as float32."""
    rows = sorted(rows)
    n = len(rows)
    k, cg, pg, co, po = zip(*rows) if rows else ((),) * 5
    exact = all(x == round(x) for x in co + po) and all(x * 100 == round(x * 100) for x in k)
    if not exact:  # never seen so far; keep everything as float64 rather than round anything
        body = b"".join(array("d", c).tobytes() for c in (k, cg, pg, co, po))
        return zlib.compress(_HDR.pack(_V_F64, n) + body, 6)
    ks = [round(x * 100) for x in k]
    deltas = [ks[0]] + [ks[i] - ks[i - 1] for i in range(1, n)] if n else []
    body = (array("q", deltas).tobytes() + array("f", cg).tobytes() + array("f", pg).tobytes()
            + array("q", [round(x) for x in co]).tobytes() + array("q", [round(x) for x in po]).tobytes())
    return zlib.compress(_HDR.pack(_V_F32, n) + body, 6)


def unpack_strikes(blob: bytes) -> list[tuple]:
    """Inverse of pack_strikes: [(strike, call_gex, put_gex, call_oi, put_oi)] sorted by strike."""
    raw = zlib.decompress(blob)
    ver, n = _HDR.unpack_from(raw)
    off = _HDR.size

    def take(code):
        nonlocal off
        a = array(code)
        a.frombytes(raw[off: off + n * a.itemsize])
        off += n * a.itemsize
        return a

    if ver == _V_F64:
        k, cg, pg, co, po = (take("d") for _ in range(5))
    else:
        d = take("q")
        acc, k = 0, []
        for x in d:
            acc += x
            k.append(acc / 100)
        cg, pg = take("f"), take("f")
        co, po = [float(x) for x in take("q")], [float(x) for x in take("q")]
    return list(zip(k, cg, pg, co, po))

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
            self.db.execute(
                "INSERT INTO snap_strikes VALUES (?,?)",
                (sid, pack_strikes([(s["strike"], s["call_gex"], s["put_gex"], s["call_oi"], s["put_oi"]) for s in strikes])),
            )
            self.db.commit()

    def _snap_at(self, symbol, expiry, day, ts, first=False):
        q = ("SELECT id, ts, spot FROM snapshots WHERE symbol=? AND expiry=? AND day=?"
             + (" ORDER BY ts ASC LIMIT 1" if first else " AND ts<=? ORDER BY ts DESC LIMIT 1"))
        args = (symbol, expiry, day) if first else (symbol, expiry, day, ts)
        with self.lock:
            return self.db.execute(q, args).fetchone()

    def _rows(self, snap_id) -> list[tuple]:
        """(strike, call_gex, put_gex, call_oi, put_oi) sorted by strike; packed form first, old row form as fallback.
        Caller holds self.lock."""
        b = self.db.execute("SELECT data FROM snap_strikes WHERE snap_id=?", (snap_id,)).fetchone()
        if b:
            return unpack_strikes(b[0])
        return self.db.execute("SELECT strike, call_gex, put_gex, call_oi, put_oi FROM strikes"
                               " WHERE snap_id=? ORDER BY strike", (snap_id,)).fetchall()

    def strikes_of(self, snap_id) -> dict[float, tuple[float, float]]:
        with self.lock:
            rows = self._rows(snap_id)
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
        out = []
        with self.lock:
            snaps = self.db.execute("SELECT id, ts, spot FROM snapshots WHERE symbol=? AND expiry=? AND day=?"
                                    " ORDER BY ts", (symbol, expiry, day)).fetchall()
            for sid, ts, spot in snaps:
                for k in self._rows(sid):
                    if k[0] == strike:
                        out.append({"ts": ts, "call_gex": k[1], "put_gex": k[2], "spot": spot})
                        break
        return out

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
            ks = self._rows(row[0])
        keys = ("id", "ts", "spot", "call_gex", "put_gex", "net_gex", "hvl", "cr", "ps", "src")
        snap = dict(zip(keys, row))
        snap["strikes"] = [dict(zip(STRIKE_KEYS, k)) for k in ks]
        return snap
