# GEX India for iPhone

A native SwiftUI app (iOS 26+, Liquid Glass) that runs the **whole GEX engine on the phone**. There is no server. The app calls Dhan directly, computes GEX, Call Resistance, Put Support and HVL on device, and stores intraday history locally.

## Install on your iPhone

1. Open `ios/GEXIndia.xcodeproj` in Xcode 26 or later.
2. Select the **GEXIndia** target → *Signing & Capabilities* → choose your **Team**. A free Apple ID works. If Xcode says the bundle id is taken, change it to something unique, e.g. `com.yourname.gexindia`.
3. Connect the iPhone by cable (or the same Wi-Fi), pick it as the run destination and press **Run** (⌘R).
4. First time only, on the phone: *Settings → General → VPN & Device Management →* trust your developer certificate. Also turn on *Settings → Privacy & Security → Developer Mode* if prompted.
5. In the app, open **Settings**, paste today's Dhan access token and tap **Save & test**.

With a free Apple ID, the app must be re-run from Xcode every 7 days. A paid Apple Developer account removes that limit and allows TestFlight.

## What's inside

| Tab | Shows |
|---|---|
| Dashboard | Gamma leaning headline, CR / spot / PS cards, gamma-balance gauge, net-gamma session line, calls-vs-puts split, since-open / 15m / 1h change, strikes building above and below price |
| GEX | Graph, Chain, Compare (₹ vs share GEX) and Timeline; tap any strike for its intraday history; copy levels |
| Chart | Candles (1m/5m/15m/1h) with EMA 9/21, CR/PS/HVL lines, Room to Run, key-level ladder, docked GEX Graph or Net Gamma |
| Calculator | Position sizing and income planner using the index lot size |
| Settings | Dhan token (stored in Keychain), demo toggle, polled indices, lot sizes, OI unit, history storage |

## How it works on device

- `Engine/DataSources.swift`: Dhan v2 client. Option-chain calls are spaced 3.1 s apart and chart calls 0.6 s apart, and rate-limit or server errors are retried with backoff. Also contains the demo data source.
- `Engine/GEXMath.swift`: the same math as the web version. `GEX = gamma × OI × S² × 1%`, with gamma re-priced by Black-Scholes from each strike's IV. HVL is the zero crossing of the re-priced net-GEX profile.
- `Engine/SnapshotStore.swift`: snapshots are kept in `Application Support/snapshots/*.jsonl`, at most one every 12 s per index, ±40 strikes, for 14 days.
- `Engine/GEXEngine.swift`: the polling loop, which runs while the app is in the foreground and during market hours, plus enrichment (deltas, builders, ladder, session).

**iOS limitation:** iOS suspends apps in the background, so snapshots (and the Building / 15m / 1h / strike-history views) only accumulate while the app is open. The board and levels are always current whenever you open it.

Market-data tool only, not investment advice.
