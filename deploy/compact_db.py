"""One-time (re-runnable) shrink of data/gex.sqlite3: packs old per-strike rows into the compressed
table, checks every snapshot reads back identically, then reclaims the disk space.

    sudo systemctl stop gex && .venv/bin/python deploy/compact_db.py && sudo systemctl start gex
"""
from __future__ import annotations

import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))
from config import DB_FILE  # noqa: E402
from store import Store, unpack_strikes  # noqa: E402

before = os.path.getsize(DB_FILE)
t0 = time.time()
st = Store()
db = st.db

# pack, but keep the old rows until verification passes
done, last = 0, 0
while True:
    ids = [r[0] for r in db.execute("SELECT id FROM snapshots WHERE id > ? AND id NOT IN (SELECT snap_id FROM snap_strikes)"
                                    " ORDER BY id LIMIT 5000", (last,))]
    if not ids:
        break
    from store import pack_strikes
    for sid in ids:
        rows = db.execute("SELECT strike, call_gex, put_gex, call_oi, put_oi FROM strikes WHERE snap_id=?", (sid,)).fetchall()
        if rows:
            db.execute("INSERT INTO snap_strikes VALUES (?,?)", (sid, pack_strikes(rows)))
    db.commit()
    done, last = done + len(ids), ids[-1]
    print(f"packed {done} snapshots")

# verify: strikes/OI exact, GEX within float32 rounding
bad = checked = 0
for sid, blob in db.execute("SELECT snap_id, data FROM snap_strikes WHERE snap_id IN (SELECT DISTINCT snap_id FROM strikes)"):
    old = db.execute("SELECT strike, call_gex, put_gex, call_oi, put_oi FROM strikes WHERE snap_id=? ORDER BY strike", (sid,)).fetchall()
    new = unpack_strikes(blob)
    checked += 1
    ok = len(old) == len(new) and all(
        a[0] == b[0] and a[3] == b[3] and a[4] == b[4]
        and abs(a[1] - b[1]) <= 1e-6 * max(1.0, abs(a[1])) and abs(a[2] - b[2]) <= 1e-6 * max(1.0, abs(a[2]))
        for a, b in zip(old, new))
    bad += not ok
print(f"verified {checked} snapshots, mismatches: {bad}")
if bad:
    sys.exit("Mismatch found: old rows kept, nothing deleted.")

db.execute("DELETE FROM strikes")
db.execute("DROP INDEX IF EXISTS ix_strike")
db.commit()
print("reclaiming space (VACUUM)…")
db.execute("VACUUM")
db.close()
after = os.path.getsize(DB_FILE)
print(f"{before / 1e6:.0f} MB → {after / 1e6:.0f} MB ({before / after:.1f}x smaller) in {time.time() - t0:.0f}s")
