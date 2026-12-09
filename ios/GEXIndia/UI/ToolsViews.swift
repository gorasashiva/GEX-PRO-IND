import SwiftUI

// MARK: - Calculator

struct CalculatorView: View {
    @Environment(GEXEngine.self) private var engine
    @State private var capital = 200_000.0
    @State private var riskPct = 2.0
    @State private var entry = 120.0
    @State private var stop = 95.0

    @State private var target = 5_000.0
    @State private var premium = 120.0
    @State private var winPts = 10.0
    @State private var lossPts = 8.0
    @State private var trades = 2.0
    @State private var winRate = 60.0

    var body: some View {
        let lot = Double(engine.lotSizes[engine.symbol] ?? IndexInfo.named(engine.symbol).defaultLot)
        let riskPerLot = max(0, (entry - stop) * lot)
        let budget = capital * riskPct / 100
        let byRisk = riskPerLot > 0 ? floor(budget / riskPerLot) : 0
        let byCap = entry > 0 ? floor(capital / (entry * lot)) : 0
        let lots = min(byRisk, byCap)

        let expPerLot = trades * lot * (winRate / 100 * winPts - (1 - winRate / 100) * lossPts)
        let need: Double? = expPerLot > 0 ? ceil(target / expPerLot) : nil
        let capNeed = need.map { $0 * lot * premium }

        NavigationStack {
            ScrollView {
                VStack(spacing: 14) {
                    SymbolBar()
                    VStack(alignment: .leading, spacing: 12) {
                        CapsLabel(text: "Position sizing · lot \(Int(lot))")
                        field("Capital ₹", $capital)
                        field("Risk per trade %", $riskPct)
                        field("Entry premium ₹", $entry)
                        field("Stop-loss premium ₹", $stop)
                        Divider().overlay(.white.opacity(0.08))
                        HStack(alignment: .firstTextBaseline) {
                            Text("\(Int(lots))").font(.system(size: 40, weight: .bold, design: .rounded))
                                .contentTransition(.numericText(value: lots))
                            Text("lots · \(Fmt.num(lots * lot)) qty").foregroundStyle(.secondary)
                        }
                        row("Risk budget", "₹" + Fmt.num(budget))
                        row("Risk per lot", "₹" + Fmt.num(riskPerLot))
                        row("Capital deployed", "₹" + Fmt.num(lots * lot * entry))
                        row("Max loss at stop", "₹" + Fmt.num(lots * riskPerLot), color: .gRed)
                        if byCap < byRisk { Text("Capped by available capital, not risk.").font(.caption).foregroundStyle(.secondary) }
                    }
                    .glassCard()

                    VStack(alignment: .leading, spacing: 12) {
                        CapsLabel(text: "Income planner")
                        field("Daily income target ₹", $target)
                        field("Avg premium paid ₹", $premium)
                        field("Points captured on wins", $winPts)
                        field("Points lost on losses", $lossPts)
                        field("Trades per day", $trades)
                        field("Win rate %", $winRate)
                        Divider().overlay(.white.opacity(0.08))
                        HStack(alignment: .firstTextBaseline) {
                            Text(need.map { "\(Int($0))" } ?? "—").font(.system(size: 40, weight: .bold, design: .rounded))
                            Text(need == nil ? "negative expectancy" : "lots per trade").foregroundStyle(.secondary)
                        }
                        row("Expected per lot / day", "₹" + Fmt.num(expPerLot), color: expPerLot >= 0 ? .gGreen : .gRed)
                        row("Capital needed", capNeed.map { "₹" + Fmt.num($0) } ?? "—")
                        row("Expected monthly (20 days)", need.map { "₹" + Fmt.num($0 * expPerLot * 20) } ?? "—")
                    }
                    .glassCard()

                    Text("Planning tool only. Ignores brokerage, STT, slippage and gap risk. Not investment advice.")
                        .font(.caption2).foregroundStyle(.tertiary)
                }
                .padding(.horizontal, 16)
                .padding(.bottom, 30)
            }
            .scrollDismissesKeyboard(.interactively)
            .screenBackground(Tone(engine.board))
            .navigationTitle("Calculator")
            .navigationBarTitleDisplayMode(.inline)
        }
    }

    private func field(_ label: String, _ value: Binding<Double>) -> some View {
        HStack {
            Text(label).font(.subheadline).foregroundStyle(.secondary)
            Spacer()
            TextField(label, value: value, format: .number)
                .keyboardType(.decimalPad)
                .multilineTextAlignment(.trailing)
                .font(.body.monospacedDigit().weight(.semibold))
                .frame(maxWidth: 140)
                .padding(.horizontal, 10).padding(.vertical, 6)
                .glassEffect(.regular.interactive(), in: .rect(cornerRadius: 10))
        }
    }

    private func row(_ k: String, _ v: String, color: Color = .primary) -> some View {
        HStack {
            Text(k).font(.subheadline).foregroundStyle(.secondary)
            Spacer()
            Text(v).font(.subheadline.weight(.semibold)).monospacedDigit().foregroundStyle(color)
        }
    }
}

// MARK: - Settings

struct SettingsView: View {
    @Environment(GEXEngine.self) private var engine
    @State private var token = ""
    @State private var busy = false
    @State private var checkOK = false
    @State private var checkMessage: String?
    @State private var confirmClear = false

    var body: some View {
        @Bindable var engine = engine
        NavigationStack {
            ScrollView {
                VStack(spacing: 14) {
                    dhanCard
                    VStack(alignment: .leading, spacing: 12) {
                        CapsLabel(text: "Engine")
                        Text("Indices polled while the app is open (Dhan allows one option-chain call every 3 s, so each extra index slows refresh)")
                            .font(.caption).foregroundStyle(.secondary)
                        ForEach(IndexInfo.all) { idx in
                            Toggle(idx.symbol, isOn: Binding(
                                get: { engine.pollSymbols.contains(idx.symbol) },
                                set: { on in
                                    if on { engine.pollSymbols.append(idx.symbol) } else { engine.pollSymbols.removeAll { $0 == idx.symbol } }
                                }))
                        }
                        Divider().overlay(.white.opacity(0.08))
                        Text("Lot sizes (update when NSE/BSE revise them)").font(.caption).foregroundStyle(.secondary)
                        ForEach(IndexInfo.all) { idx in
                            Stepper(value: Binding(get: { engine.lotSizes[idx.symbol] ?? idx.defaultLot },
                                                   set: { engine.lotSizes[idx.symbol] = max(1, $0) }),
                                    in: 1...2000, step: 5) {
                                HStack {
                                    Text(idx.symbol)
                                    Spacer()
                                    Text("\(engine.lotSizes[idx.symbol] ?? idx.defaultLot)").monospacedDigit().foregroundStyle(.secondary)
                                }
                            }
                        }
                        Divider().overlay(.white.opacity(0.08))
                        Toggle("Option-chain OI is in contracts", isOn: $engine.oiInContracts)
                        Text("Leave off if Dhan reports OI in quantity. Levels don't change either way; only ₹ sizes do.")
                            .font(.caption2).foregroundStyle(.secondary)
                        HStack {
                            Text("Risk-free rate")
                            Spacer()
                            TextField("Rate", value: $engine.riskFree, format: .number.precision(.fractionLength(3)))
                                .keyboardType(.decimalPad).multilineTextAlignment(.trailing).frame(width: 80)
                        }
                        Button("Apply engine settings") { engine.applyEngineSettings() }
                            .buttonStyle(.glassProminent)
                    }
                    .glassCard()

                    VStack(alignment: .leading, spacing: 10) {
                        CapsLabel(text: "On-device history")
                        Text("Snapshots power the 15m / 1h changes, builders and strike history. iOS pauses apps in the background, so history is collected only while GEX India is open during market hours. Kept for 14 days.")
                            .font(.caption).foregroundStyle(.secondary)
                        HStack {
                            Text("Stored")
                            Spacer()
                            Text(ByteCountFormatter.string(fromByteCount: Int64(engine.store.bytesUsed), countStyle: .file))
                                .foregroundStyle(.secondary)
                        }
                        Button("Clear history", role: .destructive) { confirmClear = true }
                            .buttonStyle(.glass)
                            .confirmationDialog("Delete all stored snapshots?", isPresented: $confirmClear) {
                                Button("Delete", role: .destructive) { engine.store.clearAll(); engine.applyEngineSettings() }
                            }
                    }
                    .glassCard()

                    Text("Market-data tool, not investment advice.").font(.caption2).foregroundStyle(.tertiary)
                }
                .padding(.horizontal, 16)
                .padding(.bottom, 30)
            }
            .scrollDismissesKeyboard(.interactively)
            .screenBackground(.neutral)
            .navigationTitle("Settings")
            .navigationBarTitleDisplayMode(.inline)
        }
    }

    private var dhanCard: some View {
        let expired = engine.tokenExpiry.map { $0 < .now } ?? false
        let connected = engine.hasToken && !engine.demo
        return VStack(alignment: .leading, spacing: 12) {
            HStack {
                VStack(alignment: .leading, spacing: 2) {
                    Text("Dhan").font(.title3.weight(.bold))
                    Text("Option chain, greeks and candles via DhanHQ v2").font(.caption).foregroundStyle(.secondary)
                }
                Spacer()
                Label(connected ? (expired ? "Expired" : "Connected") : "Demo data",
                      systemImage: connected ? (expired ? "exclamationmark.circle.fill" : "checkmark.circle.fill") : "sparkles")
                    .font(.caption.weight(.semibold))
                    .foregroundStyle(connected ? (expired ? Color.gRed : Color.gGreen) : Color.gPurple)
            }
            if engine.hasToken {
                Text("Saved token: \(engine.tokenHint)").font(.caption.monospaced()).foregroundStyle(.secondary)
            }
            if let exp = engine.tokenExpiry {
                Text("\(expired ? "Expired" : "Expires") \(exp.formatted(date: .abbreviated, time: .shortened))")
                    .font(.caption).foregroundStyle(expired ? Color.gRed : .secondary)
            }
            SecureField("Paste Dhan access token (eyJ…)", text: $token)
                .textInputAutocapitalization(.never)
                .autocorrectionDisabled()
                .font(.footnote.monospaced())
                .padding(12)
                .glassEffect(.regular.interactive(), in: .rect(cornerRadius: 12))
            HStack {
                Button {
                    busy = true
                    Task {
                        let result = await engine.saveToken(token)
                        checkOK = result.ok
                        checkMessage = result.message
                        if result.ok { token = "" }
                        busy = false
                    }
                } label: {
                    if busy { ProgressView() } else { Text("Save & test") }
                }
                .buttonStyle(.glassProminent)
                .disabled(busy || token.isEmpty)
                if engine.hasToken {
                    Button("Remove", role: .destructive) { engine.removeToken(); checkMessage = nil }.buttonStyle(.glass)
                }
                Spacer()
                Toggle("Demo", isOn: Binding(get: { engine.demo }, set: { engine.setDemo($0) }))
                    .fixedSize()
            }
            if let checkMessage {
                Label(checkMessage, systemImage: checkOK ? "checkmark.seal.fill" : "xmark.octagon.fill")
                    .font(.footnote)
                    .foregroundStyle(checkOK ? Color.gGreen : Color.gRed)
                    .transition(.opacity)
            }
            Text("Get a token at web.dhan.co → My Profile → Access DhanHQ APIs. Tokens last ~24h. It's stored in the iOS Keychain and sent only to api.dhan.co. The Data API plan is required.")
                .font(.caption2).foregroundStyle(.secondary)
        }
        .glassCard()
        .animation(.smooth, value: checkMessage)
    }
}
