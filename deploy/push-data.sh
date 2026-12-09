#!/usr/bin/env bash
# Copy this machine's recordings (replay data) to the server and merge them in.
#   bash deploy/push-data.sh ubuntu@<server-ip> ~/path/to/key.pem [remote_dir=gex]
# Safe to run while the local app is recording, and safe to re-run (duplicates are skipped).
# Only data/gex.sqlite3 is sent: your token, settings and logs stay on this machine.
set -euo pipefail
HOST=${1:?usage: push-data.sh user@host key.pem [remote_dir]}
KEY=${2:?path to the .pem key}
RDIR=${3:-gex}
cd "$(dirname "$0")/.."
SSH=(ssh -i "$KEY" -o StrictHostKeyChecking=accept-new "$HOST")

TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT
echo "==> Snapshot of local recordings"
sqlite3 data/gex.sqlite3 ".backup '$TMP/import.sqlite3'"   # consistent copy even while recording
sqlite3 "$TMP/import.sqlite3" "SELECT COUNT(DISTINCT day)||' days, '||COUNT(*)||' snapshots, '||MIN(day)||' → '||MAX(day) FROM snapshots"
gzip -1 "$TMP/import.sqlite3"
ls -lh "$TMP/import.sqlite3.gz" | awk '{print "    compressed:", $5}'

echo "==> Upload"
scp -i "$KEY" -o StrictHostKeyChecking=accept-new "$TMP/import.sqlite3.gz" "$HOST:/tmp/gex-import.sqlite3.gz"

echo "==> Merge on server (app paused for a few seconds)"
"${SSH[@]}" "set -e; cd $RDIR; gunzip -f /tmp/gex-import.sqlite3.gz; sudo systemctl stop gex;
  [ -f data/gex.sqlite3 ] && cp data/gex.sqlite3 data/gex.sqlite3.before-import;
  PY=.venv/bin/python; [ -x $PY ] || PY=python3; $PY deploy/import_data.py /tmp/gex-import.sqlite3 || { sudo systemctl start gex; exit 1; };
  sudo systemctl start gex; rm -f /tmp/gex-import.sqlite3; echo 'App restarted.'"
