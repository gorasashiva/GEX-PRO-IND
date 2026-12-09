# GEX India Pro

Live dealer gamma-exposure board for Indian index options (NIFTY, BANKNIFTY, FINNIFTY, MIDCPNIFTY, SENSEX) and MCX commodity options (GOLD, GOLD MINI, CRUDE OIL, CRUDE OIL MINI), powered by the Dhan v2 data APIs.

## Run

**Desktop app (recommended):** double-click **`GEX India.app`** in this folder. It opens a native macOS window with no browser or terminal, and runs the engine inside the app. Drag it to the Dock to keep it handy. If you move this folder, run `./make_app.sh` once to rebuild the app. Logs go to `data/app.log`.

**Browser:**

```bash
./start.sh            # installs deps on first run, builds the UI, serves http://localhost:8000
```

If the app is opened while `start.sh` is already serving, it attaches to that server, so Dhan is never polled twice.

Without a token it runs on synthetic **demo data**. To go live, open **Integrations**, paste your Dhan access token (web.dhan.co → My Profile → Access DhanHQ APIs) and click *Save & test connection*. Tokens last about 24h, so paste a fresh one each trading day. The Data API plan is required.

Dev mode with hot reload: `cd backend && ../.venv/bin/uvicorn main:app --reload` plus `cd frontend && npm run dev` (http://localhost:5173).

## Markets

| | Instruments | Hours (IST) | Model |
|---|---|---|---|
| NSE / BSE | NIFTY, BANKNIFTY, FINNIFTY, MIDCPNIFTY, SENSEX | 09:15–15:30 | Black-Scholes on the index; OI in units |
| MCX | GOLD, GOLDM, CRUDEOIL, CRUDEOILM | 09:00–23:30 (US summer) / 23:55 (US winter) | Black-76 (options on futures); OI in lots × contract size (GOLD ×100, GOLDM ×10, CRUDEOIL ×100, CRUDEOILM ×10) |

- Each MCX option expiry is priced off the future it settles into: the first future expiring on or after it, so GOLD's 31 Dec options use the GOLD Feb future. Contracts are resolved daily from Dhan's instrument list (cached in `data/mcx_contracts.json`).
- MCX spot is the live future price from the feed, because Dhan's chain `last_price` isn't the live future.
- Each market is polled and recorded only during its own hours. Once a market closes on expiry day, the board moves to the next expiry; the expired session stays available in Replay.
- The default polled set is NIFTY, BANKNIFTY, SENSEX, CRUDEOIL and GOLD. Change it under Integrations. Background symbols share Dhan's option-chain budget, so each extra symbol slows the refresh of the others (see *Dhan rate limits*).

## Live chart feed

The Chart page streams ticks over WebSockets. The engine keeps one Dhan market-feed connection (`wss://api-feed.dhan.co`) and fans ticks out to the browser at `/ws/ticks`. Each tick updates the forming candle and the EMAs immediately. It reconnects automatically and falls back to polling candles if the feed is down. The chip next to the interval shows **LIVE**, **CONNECTING** or **OFFLINE · polling**. Demo mode streams simulated ticks.

## Live boards and Dhan rate limits

- **Board push.** The open board arrives over `/ws/board` and is pushed again each time it refreshes, together with the live spot price. Plain HTTP polling is used only if that socket drops.
- **One scheduler owns the option-chain budget.** Boards someone is waiting for come first, then boards on screen, then background symbols. Refresh intervals adapt so the app plans to use at most 70% of Dhan's limit: on-screen boards refresh every 12 s or more, and background symbols share the rest (every 15–40 s).
- **Spacing and back-off.** Option-chain calls are at least 3.6 s apart, and that spacing survives restarts. Dhan answers sustained 1-per-3 s traffic with `805 Too many requests` and warns that repeats can block the account. On an 805 the app backs off and widens its spacing for 10 minutes. Throttles are logged to `data/app.log`, and *Status → dhan_usage* shows calls per minute, the tightest gap and the throttled count.
- **Instant first paint.** A board not yet fetched shows its last recorded snapshot straight away (marked *saved hh:mm · refreshing*). Expiry lists are cached for the day in `data/expiries.json`.
- **Shared account budget.** The budget belongs to the Dhan account. Running the iPhone build or another tool on the same account at the same time eats into it.

## Pages

| Page | What it shows |
|---|---|
| Dashboard | Gamma leaning headline, Call Resistance / spot / Put Support cards, gamma-balance gauge, net-gamma session line, calls-vs-puts split, since-open / 15m / 1h change, strikes building above and below price |
| GEX → Graph | Call bars left, put bars right, CR/PS highlighted, price line, +15m / +1h change columns, a thin line marking each bar's value 1h ago |
| GEX → Chain | Options-chain layout of rupee GEX, ITM shading, heavy OTM strikes boxed red (≥50% of max) or orange (25–50%), CR/PS boxed white, top 15-min builder row lit |
| GEX → Compare | Rupee GEX next to share GEX (net quantity, and lots, per 1-point move) |
| GEX → Timeline | Any strike's call/put GEX from the open, level-change log, spot vs HVL |
| Chart | Candles with EMA 9/21, CR/PS/HVL lines, Room to Run, level badges, dockable Net Gamma / Chain / Graph panel |
| Calculator | Position sizing and income planner |
| Integrations | Dhan token, polled symbols, lot sizes (MCX: Rs per point per lot), OI unit, demo toggle |

Click any strike row in Graph or Chain to open its intraday history in place.

## Replay

Every board the platform polls during market hours is saved to `data/gex.sqlite3`. Nothing is deleted automatically (about 25 MB per day for three indices).
Click **Replay** in the top bar to revisit any recorded session, including expired weeklies:

- pick the day and expiry, then scrub the timeline or press play (1, 5 or 15 min of market time per second)
- Dashboard, GEX (Graph, Chain, Compare, Timeline, strike history) and Chart all show the board as it stood at that moment; the chart loads that day's candles up to the replay time
- replayed boards are rebuilt from the stored snapshots (±40 strikes): GEX, OI, levels and changes match what was live; per-strike IV and option prices aren't stored
- sessions recorded in demo mode are marked "demo"

## Method

- `GEX = gamma × OI × S² × 1%` (₹ per 1% move). Gamma is re-priced with Black-Scholes from each strike's IV (missing IVs are filled from the nearest strike).
- **Call Resistance** is the strike with the largest call GEX; **Put Support** is the strike with the largest put GEX.
- **HVL** is the spot level where the re-priced net-GEX profile changes sign.
- Option-chain calls are rate-limited (see above). The poller cycles through the indices selected in Integrations during market hours (09:15–15:30 IST) and stores snapshots in `data/gex.sqlite3`, which feed the 15m / 1h deltas and strike history.

Market-data tool only, not investment advice.

## Deploy on a server (Ubuntu EC2)

Run it on a small cloud server to use it from every device (phone, laptop, tablet) over HTTPS with a password.

1. **Launch the instance.** Ubuntu 24.04, t3.small or larger, 20 GB disk. Attach an **Elastic IP** so the address never changes.
2. **Open these ports** in the security group: 22 from your own IP only, and 80 and 443 from anywhere.
3. **Install it on the server:**
   ```bash
   git clone https://github.com/gorasashiva/GEX-PRO-IND.git gex && cd gex
   bash deploy/setup.sh            # or: bash deploy/setup.sh gex.yourdomain.com
   ```
   The script asks you to choose a login password. It installs Python, Node and Caddy (which handles HTTPS), builds the UI and starts the app as a service. Without a domain it uses `<your-ip>.sslip.io`, which still gets a real certificate.
4. **Finish in the browser.** Open the printed `https://…` address, log in, and paste your Dhan token under **Integrations**. On iPhone, use Safari → Share → **Add to Home Screen**.

**Update after pushing new code:** `bash deploy/update.sh`. Your recordings, settings and token in `data/`, and `.env`, are kept.

**Logs:** `journalctl -u gex -f`

**Data size:**
- Recordings are stored compressed: about 15 MB per trading day for all five markets, roughly 3.5 GB a year.
- A database recorded with an older version shrinks with `sudo systemctl stop gex && .venv/bin/python deploy/compact_db.py && sudo systemctl start gex`. It checks every snapshot before it deletes anything.

**Export for Excel, pandas or backtests:** `.venv/bin/python deploy/export_data.py [SYMBOL|ALL] [from-day] [to-day]` writes gzipped CSVs to `exports/`. It gives one levels file and one per-strike file per day.

**Copy recordings from another machine:** `bash deploy/push-data.sh ubuntu@<ip> key.pem [remote_dir]`

**Security:**
- With `APP_PASSWORD` set, every API call and WebSocket needs a login. Sessions last 30 days.
- 5 wrong passwords lock that IP out for 5 minutes.
- Changing the password signs out every device.
- The app itself only listens on localhost; Caddy is the only public entry point.
