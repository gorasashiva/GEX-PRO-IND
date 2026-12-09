import Charts
import SwiftUI

struct ChartView: View {
    @Environment(GEXEngine.self) private var engine
    @AppStorage("candleInterval") private var interval = 5
    @AppStorage("showEMA") private var showEMA = true
    @State private var candles: [Candle] = []
    @State private var error: String?
    @State private var dock: Dock = .graph
    @State private var selected: Strike?

    enum Dock: String, CaseIterable, Identifiable { case graph = "GEX Graph", gamma = "Net Gamma", none = "None"; var id: String { rawValue } }

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(spacing: 14) {
                    SymbolBar()
                    if let error { ErrorBanner(message: error) }
                    if let b = engine.board {
                        chartCard(b)
                        LadderCard(board: b)
                        Picker("Dock", selection: $dock) { ForEach(Dock.allCases) { Text($0.rawValue).tag($0) } }
                            .pickerStyle(.segmented)
                        switch dock {
                        case .graph: GraphPanel(board: b, rows: b.visibleStrikes(each: 8), selected: $selected)
                        case .gamma:
                            VStack { GammaGauge(totals: b.totals) }.glassCard()
                            BalanceCard(board: b, chartHeight: 140)
                        case .none: EmptyView()
                        }
                    } else {
                        LoadingCard()
                    }
                }
                .padding(.horizontal, 16)
                .padding(.bottom, 30)
                .animation(.smooth, value: dock)
            }
            .screenBackground(Tone(engine.board))
            .navigationTitle("Chart")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .topBarLeading) {
                    Menu {
                        Picker("Interval", selection: $interval) {
                            ForEach([1, 5, 15, 60], id: \.self) { Text($0 == 60 ? "1 hour" : "\($0) min").tag($0) }
                        }
                        Toggle("EMA 9 / 21", isOn: $showEMA)
                    } label: {
                        Label(interval == 60 ? "1h" : "\(interval)m", systemImage: "chart.bar.xaxis")
                            .labelStyle(.titleAndIcon)
                    }
                }
                ToolbarItem(placement: .topBarTrailing) { ExpiryMenu() }
            }
            .task(id: "\(engine.symbol)|\(interval)|\(engine.isLive)") {
                while !Task.isCancelled {
                    do {
                        let all = try await engine.candles(interval: interval)
                        // keep the latest session so candles stay readable on a phone
                        let lastDay = all.last.map { Fmt.dayString($0.date) }
                        candles = all.filter { Fmt.dayString($0.date) == lastDay }
                        error = nil
                    } catch {
                        self.error = (error as? LocalizedError)?.errorDescription ?? error.localizedDescription
                    }
                    try? await Task.sleep(for: .seconds(20))
                }
            }
            .sheet(item: $selected) { s in
                StrikeHistorySheet(strike: s.strike).presentationDetents([.medium, .large])
            }
        }
    }

    private struct EMAPoint: Identifiable { let date: Date; let value: Double; var id: Date { date } }

    private func ema(_ n: Int) -> [EMAPoint] {
        let k = 2.0 / Double(n + 1)
        var prev: Double?
        return candles.map { c in
            let v = prev.map { c.close * k + $0 * (1 - k) } ?? c.close
            prev = v
            return EMAPoint(date: c.date, value: v)
        }
    }

    @ViewBuilder
    private func chartCard(_ b: Board) -> some View {
        let neg = !b.totals.positiveRegime
        let above = b.ladder.filter { $0.level > b.spot }
        let below = b.ladder.filter { $0.level < b.spot }
        let target = neg ? below.first : above.last
        let pts = target.map { abs($0.level - b.spot) }
        let accent: Color = neg ? .gRed : .gGreen

        let lastClose = candles.last?.close ?? b.spot
        let levels = [b.callResistance?.strike, b.putSupport?.strike, b.hvl].compactMap { $0 }
            .filter { abs($0 - lastClose) / lastClose < 0.015 }
        let lo = (candles.map(\.low) + levels).min() ?? b.spot * 0.99
        let hi = (candles.map(\.high) + levels).max() ?? b.spot * 1.01
        let pad = max((hi - lo) * 0.08, 1)

        VStack(alignment: .leading, spacing: 10) {
            HStack(alignment: .top) {
                VStack(alignment: .leading, spacing: 3) {
                    Text("\(b.symbol) · \(interval == 60 ? "1h" : "\(interval)m")").font(.headline)
                    if let c = candles.last {
                        Text("O \(Fmt.num(c.open, 2))  H \(Fmt.num(c.high, 2))  L \(Fmt.num(c.low, 2))  C \(Fmt.num(c.close, 2))")
                            .font(.caption2.monospacedDigit())
                            .foregroundStyle(c.up ? Color.gGreen : Color.gRed)
                    }
                    if showEMA {
                        HStack(spacing: 8) {
                            Text("EMA 9").foregroundStyle(Color.gBlue)
                            Text("EMA 21").foregroundStyle(Color.gPurple)
                        }
                        .font(.caption2)
                    }
                }
                Spacer()
                VStack(spacing: 3) {
                    HStack(spacing: 5) {
                        CapsLabel(text: "Room to run")
                        Text(neg ? "−GEX" : "+GEX")
                            .font(.caption2.monospaced().weight(.bold))
                            .padding(.horizontal, 5).padding(.vertical, 1)
                            .background(accent.opacity(0.18), in: RoundedRectangle(cornerRadius: 4))
                            .foregroundStyle(accent)
                    }
                    Text(pts.map { Fmt.num($0, 1) } ?? "—")
                        .font(.system(size: 30, weight: .bold, design: .rounded))
                        .monospacedDigit()
                        .contentTransition(.numericText(value: pts ?? 0))
                    if let target {
                        Text("\(neg ? "▼" : "▲") \(target.name) \(Fmt.num(target.level))")
                            .font(.caption2.weight(.semibold))
                            .foregroundStyle(accent)
                    }
                }
                .padding(10)
                .glassEffect(.regular.tint(accent.opacity(0.15)), in: .rect(cornerRadius: 16))
            }

            if candles.isEmpty {
                Text("Loading candles…").font(.footnote).foregroundStyle(.secondary)
                    .frame(maxWidth: .infinity, minHeight: 300)
            } else {
                GeometryReader { g in
                    let bodyW = max(1.5, min(8, g.size.width / Double(candles.count) * 0.62))
                    Chart {
                        ForEach(candles) { c in
                            RuleMark(x: .value("Time", c.date), yStart: .value("Low", c.low), yEnd: .value("High", c.high))
                                .lineStyle(StrokeStyle(lineWidth: 1))
                                .foregroundStyle((c.up ? Color.gGreen : Color.gRed).opacity(0.8))
                            RectangleMark(x: .value("Time", c.date),
                                          yStart: .value("Open", min(c.open, c.close)),
                                          yEnd: .value("Close", max(c.close, c.open) + (abs(c.close - c.open) < 0.01 ? 0.05 : 0)),
                                          width: .fixed(bodyW))
                                .foregroundStyle(c.up ? Color.gGreen : Color.gRed)
                        }
                        if showEMA {
                            ForEach(ema(9)) { p in
                                LineMark(x: .value("Time", p.date), y: .value("EMA", p.value), series: .value("S", "EMA9"))
                                    .foregroundStyle(Color.gBlue).lineStyle(StrokeStyle(lineWidth: 1.2))
                            }
                            ForEach(ema(21)) { p in
                                LineMark(x: .value("Time", p.date), y: .value("EMA", p.value), series: .value("S", "EMA21"))
                                    .foregroundStyle(Color.gPurple).lineStyle(StrokeStyle(lineWidth: 1.2))
                            }
                        }
                        if let cr = b.callResistance, levels.contains(cr.strike) {
                            levelRule(cr.strike, "CR \(Fmt.inr(cr.gex))", .gGreen)
                        }
                        if let ps = b.putSupport, levels.contains(ps.strike) {
                            levelRule(ps.strike, "PS \(Fmt.inr(ps.gex))", .gRed, trailing: true)
                        }
                        if let h = b.hvl, levels.contains(h) {
                            levelRule(h, "HVL \(Fmt.num(h))", .gYellow, dashed: true)
                        }
                        RuleMark(y: .value("Last", lastClose))
                            .foregroundStyle(Color.gYellow.opacity(0.6))
                            .lineStyle(StrokeStyle(lineWidth: 1, dash: [2, 3]))
                    }
                    .chartYScale(domain: (lo - pad)...(hi + pad))
                    .chartYAxis {
                        AxisMarks(position: .trailing, values: .automatic(desiredCount: 5)) { v in
                            AxisGridLine().foregroundStyle(.white.opacity(0.05))
                            AxisValueLabel { if let d = v.as(Double.self) { Text(Fmt.num(d)).font(.caption2) } }
                        }
                    }
                    .chartXAxis {
                        AxisMarks(values: .automatic(desiredCount: 5)) { _ in
                            AxisGridLine().foregroundStyle(.white.opacity(0.04))
                            AxisValueLabel(format: .dateTime.hour().minute())
                        }
                    }
                }
                .frame(height: 340)
                .transition(.opacity)
            }

            HStack {
                if let a = above.last {
                    Label("\(above.count) above · \(a.short) \(Fmt.num(a.level))", systemImage: "arrowtriangle.up.fill")
                }
                Spacer()
                if let bl = below.first {
                    Label("\(below.count) below · \(bl.short) \(Fmt.num(bl.level))", systemImage: "arrowtriangle.down.fill")
                }
            }
            .font(.caption.weight(.medium))
            .foregroundStyle(.secondary)
        }
        .glassCard(padding: 14)
    }

    private func levelRule(_ y: Double, _ label: String, _ color: Color, dashed: Bool = false, trailing: Bool = false) -> some ChartContent {
        RuleMark(y: .value("Level", y))
            .foregroundStyle(color)
            .lineStyle(StrokeStyle(lineWidth: 1.5, dash: dashed ? [5, 4] : []))
            .annotation(position: trailing ? .bottom : .top, alignment: trailing ? .trailing : .leading, spacing: 2) {
                Text(label)
                    .font(.caption2.weight(.bold))
                    .foregroundStyle(.black)
                    .padding(.horizontal, 6).padding(.vertical, 2)
                    .background(color, in: Capsule())
            }
    }
}

struct LadderCard: View {
    let board: Board

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            CapsLabel(text: "Key levels")
            ForEach(board.ladder) { l in
                HStack {
                    Circle().fill(color(l)).frame(width: 8, height: 8).shadow(color: color(l), radius: 4)
                    Text(l.name)
                    if l.touched {
                        Text("touched").font(.caption2.monospaced()).foregroundStyle(.secondary)
                            .padding(.horizontal, 6).padding(.vertical, 1)
                            .overlay(Capsule().stroke(.white.opacity(0.2)))
                    }
                    Spacer()
                    Text(Fmt.num(l.level, l.short == "HVL" ? 2 : 0)).fontWeight(.semibold).monospacedDigit()
                    Text(Fmt.signed(l.distance, 1)).font(.caption.monospacedDigit())
                        .foregroundStyle(l.distance >= 0 ? Color.gGreen : Color.gRed)
                        .frame(width: 70, alignment: .trailing)
                }
                .font(.subheadline)
            }
        }
        .glassCard()
    }

    private func color(_ l: LadderLevel) -> Color {
        switch l.short {
        case "CR": .gGreen
        case "PS": .gRed
        default: .gYellow
        }
    }
}
