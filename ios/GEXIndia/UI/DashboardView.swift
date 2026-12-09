import Charts
import SwiftUI

struct DashboardView: View {
    @Environment(GEXEngine.self) private var engine

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 14) {
                    SymbolBar()
                    if let msg = engine.errorMessage { ErrorBanner(message: msg) }
                    if let b = engine.board {
                        content(b)
                    } else {
                        LoadingCard()
                    }
                }
                .padding(.horizontal, 16)
                .padding(.bottom, 30)
                .animation(.smooth, value: engine.board?.symbol)
            }
            .refreshable { await engine.reload() }
            .screenBackground(Tone(engine.board))
            .navigationTitle("GEX India")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .topBarLeading) { StatusPill() }
                ToolbarItem(placement: .topBarTrailing) { ExpiryMenu() }
            }
        }
    }

    @ViewBuilder
    private func content(_ b: Board) -> some View {
        let short = b.totals.netGex < 0
        Text("Gamma is leaning \(short ? "short" : "long")")
            .font(.system(size: 32, weight: .bold, design: .rounded))
            .foregroundStyle(LinearGradient(colors: [.white, .white.opacity(0.6)], startPoint: .top, endPoint: .bottom))
            .contentTransition(.interpolate)
            .padding(.top, 4)

        HStack(spacing: 10) {
            LevelCard(title: "Call res.", value: b.callResistance.map { Fmt.num($0.strike) } ?? "—",
                      sub: b.callResistance.map { distance($0.strike, b.spot) } ?? "no call gamma",
                      color: .gGreen, touched: b.ladder.first { $0.short == "CR" }?.touched ?? false)
            LevelCard(title: "\(b.symbol)", value: Fmt.num(b.spot.rounded()),
                      sub: b.hvl.map { "HVL \(Fmt.num($0))" } ?? "last \(Fmt.num(b.spot, 2))", color: .gYellow)
            LevelCard(title: "Put support", value: b.putSupport.map { Fmt.num($0.strike) } ?? "—",
                      sub: b.putSupport.map { distance($0.strike, b.spot) } ?? "no put gamma",
                      color: .gRed, touched: b.ladder.first { $0.short == "PS" }?.touched ?? false)
        }

        VStack(spacing: 10) {
            GammaGauge(totals: b.totals)
                .padding(.horizontal, 6)
            Text("GAMMA BALANCE")
                .font(.caption.monospaced().weight(.semibold))
                .tracking(5)
            Text("\(b.symbol) · \(Fmt.dte(b.expiry))DTE · OTM calls \(Fmt.inr(b.totals.otmCallGex)) · puts \(Fmt.inr(b.totals.otmPutGex))")
                .font(.caption)
                .foregroundStyle(.secondary)
                .multilineTextAlignment(.center)
        }
        .frame(maxWidth: .infinity)
        .glassCard(padding: 18)

        BalanceCard(board: b)
        SinceOpenCard(board: b)
        BuildingCard(board: b, above: true)
        BuildingCard(board: b, above: false)

        Text("Computed on this iPhone from the live Dhan option chain · gamma re-priced with Black-Scholes from each strike's IV · levels are the biggest call / put gamma strikes · HVL is where net gamma flips sign")
            .font(.caption2)
            .foregroundStyle(.tertiary)
            .padding(.top, 6)
    }

    private func distance(_ level: Double, _ spot: Double) -> String {
        let d = level - spot
        return "\(Fmt.num(abs(d))) pts \(d >= 0 ? "above" : "below")"
    }
}

struct LevelCard: View {
    let title: String
    let value: String
    let sub: String
    let color: Color
    var touched = false

    var body: some View {
        VStack(alignment: .leading, spacing: 5) {
            HStack(spacing: 6) {
                Capsule().fill(color.gradient).frame(width: 4, height: 14).shadow(color: color, radius: 4)
                Text(title).font(.caption).foregroundStyle(.secondary).lineLimit(1)
            }
            Text(value)
                .font(.title3.weight(.bold))
                .monospacedDigit()
                .lineLimit(1)
                .minimumScaleFactor(0.6)
                .contentTransition(.numericText())
            Text(touched ? "\(sub) · touched" : sub)
                .font(.caption2)
                .foregroundStyle(.secondary)
                .lineLimit(2)
                .minimumScaleFactor(0.8)
        }
        .glassCard(padding: 12, radius: 20)
    }
}

struct BalanceCard: View {
    let board: Board
    var chartHeight: CGFloat = 170
    @State private var reveal: CGFloat = 0

    private struct Pt: Identifiable { let date: Date; let net: Double; var id: Date { date } }

    var body: some View {
        let t = board.totals
        let putsDom = t.putGex > t.callGex
        let color: Color = t.netGex >= 0 ? .gGreen : .gRed
        let pts: [Pt] = {
            var p = board.session.map { Pt(date: $0.date, net: $0.netGex) }
            if let last = p.last, last.date < board.date { p.append(Pt(date: board.date, net: t.netGex)) }
            return p
        }()
        let isToday = board.sessionDay == Fmt.today

        VStack(alignment: .leading, spacing: 12) {
            HStack(alignment: .top) {
                VStack(alignment: .leading, spacing: 3) {
                    Text("Gamma balance · \(isToday ? "today" : "last session")").font(.headline)
                    Text("\(Fmt.hhmmss(board.ts)) IST · latest").font(.caption).foregroundStyle(.secondary)
                }
                Spacer()
                VStack(alignment: .trailing, spacing: 0) {
                    Text(putsDom ? "Puts" : "Calls")
                        .font(.system(size: 28, weight: .bold, design: .rounded))
                        .foregroundStyle(putsDom ? Color.gRed : Color.gGreen)
                        .shadow(color: (putsDom ? Color.gRed : Color.gGreen).opacity(0.6), radius: 10)
                        .contentTransition(.interpolate)
                    Text("dominant").font(.caption).foregroundStyle(.secondary)
                }
            }
            if pts.count < 2 {
                Text("Collecting intraday history… keep the app open during market hours.")
                    .font(.footnote)
                    .foregroundStyle(.secondary)
                    .frame(maxWidth: .infinity, minHeight: chartHeight)
                    .multilineTextAlignment(.center)
            } else {
                Chart {
                    ForEach(pts) { p in
                        AreaMark(x: .value("Time", p.date), y: .value("Net", p.net))
                            .foregroundStyle(LinearGradient(colors: [color.opacity(0.35), color.opacity(0.0)], startPoint: .top, endPoint: .bottom))
                            .interpolationMethod(.catmullRom)
                        LineMark(x: .value("Time", p.date), y: .value("Net", p.net))
                            .foregroundStyle(color)
                            .lineStyle(StrokeStyle(lineWidth: 2, lineCap: .round))
                            .interpolationMethod(.catmullRom)
                    }
                    RuleMark(y: .value("Zero", 0)).foregroundStyle(.white.opacity(0.18))
                    if let last = pts.last {
                        PointMark(x: .value("Time", last.date), y: .value("Net", last.net))
                            .foregroundStyle(color)
                            .symbolSize(50)
                            .annotation(position: .top, alignment: .trailing) {
                                Text(Fmt.inr(last.net))
                                    .font(.caption2.weight(.semibold))
                                    .padding(.horizontal, 6).padding(.vertical, 3)
                                    .background(color.opacity(0.85), in: Capsule())
                            }
                    }
                }
                .chartYAxis {
                    AxisMarks(position: .trailing, values: .automatic(desiredCount: 3)) { v in
                        AxisGridLine().foregroundStyle(.white.opacity(0.06))
                        AxisValueLabel { if let d = v.as(Double.self) { Text(Fmt.inr(d)).font(.caption2) } }
                    }
                }
                .chartXAxis {
                    AxisMarks(values: .automatic(desiredCount: 4)) { _ in
                        AxisGridLine().foregroundStyle(.white.opacity(0.05))
                        AxisValueLabel(format: .dateTime.hour().minute())
                    }
                }
                .frame(height: chartHeight)
                .mask(alignment: .leading) {
                    GeometryReader { g in Rectangle().frame(width: g.size.width * reveal) }
                }
                .onAppear { withAnimation(.easeOut(duration: 1.4)) { reveal = 1 } }
            }
            Divider().overlay(.white.opacity(0.08))
            SplitBar(call: t.callGex, put: t.putGex)
        }
        .glassCard()
    }
}

struct SinceOpenCard: View {
    let board: Board

    private func change(_ ago: Double?) -> Double? {
        let s = board.session
        guard let first = s.first else { return nil }
        guard let ago else { return board.totals.netGex - first.netGex }
        let base = s.last { $0.ts <= board.ts - ago } ?? first
        return board.totals.netGex - base.netGex
    }

    var body: some View {
        let t = board.totals
        let lead = t.putGex >= t.callGex
        let pct = Int(((lead ? 1 - t.callShare : t.callShare) * 100).rounded())
        let note = (!board.isLive || Fmt.isMarketOpen()) ? "live" : "market closed"
        let rows: [(String, Double?)] = [("Since open", change(nil)), ("Last 15m", change(900)), ("Last hour", change(3600))]

        VStack(alignment: .leading, spacing: 10) {
            CapsLabel(text: "Since open")
            HStack(alignment: .top) {
                Text("Live board")
                Spacer()
                VStack(alignment: .trailing, spacing: 2) {
                    HStack(spacing: 6) {
                        Text("\(pct)% \(lead ? "puts" : "calls")").font(.body.weight(.semibold))
                        Circle().fill(lead ? Color.gRed : Color.gGreen).frame(width: 7, height: 7)
                    }
                    Text("\(lead ? "puts" : "calls") lead by \(Fmt.inr(abs(t.netGex)))").font(.caption).foregroundStyle(.secondary)
                }
            }
            ForEach(rows, id: \.0) { row in
                Divider().overlay(.white.opacity(0.06))
                HStack {
                    Text(row.0)
                    Spacer()
                    Text(row.1.map { Fmt.inr($0, sign: true) } ?? "—")
                        .font(.body.weight(.semibold))
                        .monospacedDigit()
                        .foregroundStyle(row.1 == nil ? Color.secondary : (row.1! >= 0 ? Color.gGreen : Color.gRed))
                        .contentTransition(.numericText(value: row.1 ?? 0))
                    Text(note).font(.caption).foregroundStyle(.secondary).frame(width: 90, alignment: .trailing)
                }
            }
        }
        .glassCard()
    }
}

struct BuildingCard: View {
    let board: Board
    let above: Bool

    private struct Builder: Identifiable { let strike: Strike; let total: Double; var id: Double { strike.strike } }

    var body: some View {
        let list: [Builder] = board.strikes
            .filter { above ? $0.strike > board.spot : $0.strike < board.spot }
            .compactMap { s in s.d15Total.flatMap { $0 > 0 ? Builder(strike: s, total: $0) : nil } }
            .sorted { $0.total > $1.total }
            .prefix(4)
            .map { $0 }

        VStack(alignment: .leading, spacing: 10) {
            CapsLabel(text: "Building \(above ? "above" : "below") (15 min)")
            if !board.hasHistory15 {
                Text("Collecting history. Builders appear after a few minutes of snapshots.")
                    .font(.subheadline).foregroundStyle(.secondary)
            } else if list.isEmpty {
                Text("No strike \(above ? "above" : "below") price added gamma in the last 15 min.")
                    .font(.subheadline).foregroundStyle(.secondary)
            } else {
                ForEach(list) { item in
                    HStack {
                        VStack(alignment: .leading, spacing: 2) {
                            Text(Fmt.num(item.strike.strike)).font(.title3.weight(.bold)).monospacedDigit()
                            Text("\(Fmt.num(abs(item.strike.strike - board.spot))) pts \(above ? "above" : "below")")
                                .font(.caption).foregroundStyle(.secondary)
                        }
                        Spacer()
                        VStack(alignment: .trailing, spacing: 2) {
                            Text(Fmt.inr(item.total, sign: true)).font(.headline).foregroundStyle(Color.gGreen).monospacedDigit()
                            Text("call \(Fmt.inr(item.strike.d15Call, sign: true)) · put \(Fmt.inr(item.strike.d15Put, sign: true))")
                                .font(.caption2).foregroundStyle(.secondary)
                        }
                    }
                    .transition(.opacity.combined(with: .move(edge: .trailing)))
                }
            }
        }
        .glassCard()
        .animation(.smooth, value: list.map(\.id))
    }
}
