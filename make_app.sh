#!/usr/bin/env bash
# Builds "GEX India.app" (a native macOS window around the engine). Re-run after moving this folder.
set -euo pipefail
cd "$(dirname "$0")"
ROOT="$(pwd)"
APP="$ROOT/GEX India.app"

[ -x .venv/bin/python ] || { python3 -m venv .venv; }
.venv/bin/pip install -q -r backend/requirements.txt
[ -f frontend/dist/index.html ] || (cd frontend && npm install --silent && npx vite build)

rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"

cat > "$APP/Contents/MacOS/GEX India" <<LAUNCH
#!/bin/bash
cd "$ROOT"
exec "$ROOT/.venv/bin/python" "$ROOT/backend/desktop.py"
LAUNCH
chmod +x "$APP/Contents/MacOS/GEX India"

cat > "$APP/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleName</key><string>GEX India</string>
  <key>CFBundleDisplayName</key><string>GEX India</string>
  <key>CFBundleIdentifier</key><string>app.gexindia.desktop</string>
  <key>CFBundleExecutable</key><string>GEX India</string>
  <key>CFBundleIconFile</key><string>AppIcon</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>2.0</string>
  <key>LSMinimumSystemVersion</key><string>12.0</string>
  <key>NSHighResolutionCapable</key><true/>
  <key>LSApplicationCategoryType</key><string>public.app-category.finance</string>
</dict></plist>
PLIST

# icon
TMP="$(mktemp -d)"
if swift tools/icon.swift "$TMP/icon.png" 2>/dev/null; then
  ICONSET="$TMP/AppIcon.iconset"; mkdir -p "$ICONSET"
  for s in 16 32 128 256 512; do
    sips -z $s $s "$TMP/icon.png" --out "$ICONSET/icon_${s}x${s}.png" >/dev/null
    sips -z $((s*2)) $((s*2)) "$TMP/icon.png" --out "$ICONSET/icon_${s}x${s}@2x.png" >/dev/null
  done
  iconutil -c icns "$ICONSET" -o "$APP/Contents/Resources/AppIcon.icns"
fi
rm -rf "$TMP"
touch "$APP"
echo "Built: $APP"
