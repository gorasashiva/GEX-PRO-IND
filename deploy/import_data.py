"""Merge recordings from another GEX India database into this server's data/gex.sqlite3.

    python3 deploy/import_data.py /path/to/other.sqlite3

Keeps everything already recorded here. A snapshot is skipped when this database already has
one for the same symbol + expiry within 20 seconds (e.g. both machines recorded the same day).
Stop the app first (sudo systemctl stop gex) so nothing writes while merging.
"""
from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEST = ROOT / "data" / "gex.sqlite3"
NEAR_SECONDS = 20


def cols(db: sqlite3.Connection, schema: str, table: str) -> list[str]:
    return [r[1] for r in db.execute(f"PRAGMA {schema}.table_info({table})")]


def main(src_path: str) -> None:
    DEST.parent.mkdir(exist_ok=True)
    db = sqlite3.connect(DEST)
    sys.path.insert(0, str(ROOT / "backend"))
    from store import SCHEMA  # tables may not exist yet on a server that never recorded

    db.executescript(SCHEMA)
    db.execute("ATTACH DATABASE ? AS src", (src_path,))

    # columns can differ between app versions (e.g. 'src'): add missing ones, copy the shared ones
    for c in cols(db, "src", "snapshots"):
        if c not in cols(db, "main", "snapshots"):
            db.execute(f"ALTER TABLE main.snapshots ADD COLUMN {c}")
    snap_cols = [c for c in cols(db, "src", "snapshots") if c != "id"]
    main_strike = cols(db, "main", "strikes")
    strike_cols = [c for c in cols(db, "src", "strikes") if c != "snap_id" and c in main_strike]

    top = db.execute("SELECT COALESCE(MAX(id), 0) FROM main.snapshots").fetchone()[0]
    src_min = db.execute("SELECT COALESCE(MIN(id), 0) FROM src.snapshots").fetchone()[0]
    offset = top - src_min + 1  # imported ids land just above the current max

    db.execute("DROP TABLE IF EXISTS temp.m")
    db.execute(
        """CREATE TEMP TABLE m AS
           SELECT s.id AS old FROM src.snapshots s
           WHERE NOT EXISTS (SELECT 1 FROM main.snapshots d
                             WHERE d.symbol = s.symbol AND d.expiry = s.expiry AND d.day = s.day
                               AND d.ts BETWEEN s.ts - ? AND s.ts + ?)""",
        (NEAR_SECONDS, NEAR_SECONDS),
    )
    total = db.execute("SELECT COUNT(*) FROM src.snapshots").fetchone()[0]
    new = db.execute("SELECT COUNT(*) FROM temp.m").fetchone()[0]
    with db:
        db.execute(
            f"INSERT INTO main.snapshots (id, {', '.join(snap_cols)}) "
            f"SELECT s.id + ?, {', '.join('s.' + c for c in snap_cols)} "
            f"FROM src.snapshots s JOIN temp.m ON m.old = s.id",
            (offset,),
        )
        if db.execute("SELECT 1 FROM src.sqlite_master WHERE name='snap_strikes'").fetchone():
            db.execute("INSERT INTO main.snap_strikes (snap_id, data) SELECT p.snap_id + ?, p.data "
                       "FROM src.snap_strikes p JOIN temp.m ON m.old = p.snap_id", (offset,))
        cur = db.execute(
            f"INSERT INTO main.strikes (snap_id, {', '.join(strike_cols)}) "
            f"SELECT t.snap_id + ?, {', '.join('t.' + c for c in strike_cols)} "
            f"FROM src.strikes t JOIN temp.m ON m.old = t.snap_id",
            (offset,),
        )
    n_days, first, last = db.execute("SELECT COUNT(DISTINCT day), MIN(day), MAX(day) FROM main.snapshots").fetchone()
    print(f"Imported {new} of {total} snapshots ({total - new} already here), {cur.rowcount} old-format strike rows (plus packed ones).")
    print(f"Server now has {n_days} recorded days, {first} → {last}.")
    db.close()


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(sys.argv[1])
