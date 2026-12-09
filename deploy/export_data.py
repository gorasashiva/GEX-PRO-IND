"""Export recordings to plain CSV (gzipped) for Excel, pandas, backtests, anything.

    .venv/bin/python deploy/export_data.py                       # everything → exports/
    .venv/bin/python deploy/export_data.py NIFTY 2026-12-01 2026-12-09
    .venv/bin/python deploy/export_data.py ALL 2026-12-09        # one day, every symbol

Writes two files per (symbol, day) into exports/:
  <SYMBOL>_<day>_levels.csv.gz   one row per snapshot: time, spot, totals, HVL, call wall (CR), put wall (PS)
  <SYMBOL>_<day>_strikes.csv.gz  one row per snapshot x strike: GEX and OI per strike
"""
from __future__ import annotations

import csv
import gzip
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))
from config import IST  # noqa: E402
from store import Store  # noqa: E402

sym = (sys.argv[1] if len(sys.argv) > 1 else "ALL").upper()
d0 = sys.argv[2] if len(sys.argv) > 2 else "0000-00-00"
d1 = sys.argv[3] if len(sys.argv) > 3 else (sys.argv[2] if len(sys.argv) > 2 else "9999-99-99")
out = ROOT / "exports"
out.mkdir(exist_ok=True)

st = Store()
sessions = [s for s in st.replay_index() if d0 <= s["day"] <= d1 and (sym == "ALL" or s["symbol"] == sym)]
by_day: dict[tuple, list] = {}
for s in sessions:
    by_day.setdefault((s["symbol"], s["day"]), []).append(s["expiry"])

for (symbol, day), expiries in sorted(by_day.items()):
    lv_path, sk_path = out / f"{symbol}_{day}_levels.csv.gz", out / f"{symbol}_{day}_strikes.csv.gz"
    n = 0
    with gzip.open(lv_path, "wt", newline="") as lf, gzip.open(sk_path, "wt", newline="") as kf:
        lw, kw = csv.writer(lf), csv.writer(kf)
        lw.writerow(["time_ist", "ts", "symbol", "expiry", "spot", "call_gex", "put_gex", "net_gex", "hvl", "cr", "ps"])
        kw.writerow(["time_ist", "ts", "symbol", "expiry", "spot", "strike", "call_gex", "put_gex", "call_oi", "put_oi"])
        for expiry in sorted(expiries):
            with st.lock:
                snaps = st.db.execute("SELECT id, ts, spot, call_gex, put_gex, net_gex, hvl, cr, ps FROM snapshots"
                                      " WHERE symbol=? AND expiry=? AND day=? ORDER BY ts", (symbol, expiry, day)).fetchall()
            for sid, ts, spot, cg, pg, ng, hvl, cr, ps in snaps:
                t = datetime.fromtimestamp(ts, IST).strftime("%Y-%m-%d %H:%M:%S")
                lw.writerow([t, ts, symbol, expiry, spot, cg, pg, ng, hvl, cr, ps])
                with st.lock:
                    rows = st._rows(sid)
                for k, cg_, pg_, co, po in rows:  # GEX is stored as float32: print its 7 real digits
                    kw.writerow([t, ts, symbol, expiry, spot, k, f"{cg_:.7g}", f"{pg_:.7g}", int(co), int(po)])
                n += 1
    print(f"{symbol} {day}: {n} snapshots → {lv_path.name}, {sk_path.name}")
print(f"Done → {out}")
