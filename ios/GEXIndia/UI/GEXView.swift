import Charts
import SwiftUI
import UIKit

enum GEXTab: String, CaseIterable, Identifiable {
    case graph = "Graph", chain = "Chain", compare = "Compare", timeline = "Timeline"
    var id: String { rawValue }
}

struct GEXView: View {
    @Environment(GEXEngine.self) private var engine
    @AppStorage("gexTab") private var tab: GEXTab = .graph
    @AppStorage("strikeRange") private var range = 12
    @State private var selected: Strike?
    @State private var copied = false

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(spacing: 14) {
                    SymbolBar()
                    Picker("View", selection: $tab) {
                        ForEach(GEXTab.allCases) { Text($0.rawValue).tag($0) }
                    }
                    .pickerStyle(.segmented)
                    if let msg = engine.errorMessage { ErrorBanner(message: msg) }
                    if let b = engine.board {
                        Group {
                            switch tab {
                            case .graph: GraphPanel(board: b, rows: b.visibleStrikes(each: range), selected: $selected)
                            case .chain: ChainPanel(board: b, rows: b.visibleStrikes(each: range), selected: $selected)
                            case .compare: ComparePanel(board: b, rows: b.visibleStrikes(each: range))
                            case .timeline: TimelinePanel(board: b)
                            }
                        }
                        .transition(.blurReplace)
                    } else {
                        LoadingCard()
                    }
                }
                .padding(.horizontal, 16)
                .padding(.bottom, 30)
                .animation(.smooth, value: tab)
            }
            .refreshable { await engine.reload() }
            .screenBackground(Tone(engine.board))
            .navigationTitle("GEX")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .topBarLeading) { ExpiryMenu() }
                ToolbarItemGroup(placement: .topBarTrailing) {
                    Menu {
                        Picker("Strikes each side", selection: $range) {
                            ForEach([8, 12, 20, 30], id: \.self) { Text("\($0) strikes each side").tag($0) }
                        }
                    } label: { Image(systemName: "slider.horizontal.3") }
                    Button {
                        if let b = engine.board { UIPasteboard.general.string = b.levelsText }
                        withAnimation { copied = true }
                        Task { try? await Task.sleep(for: .seconds(1.5)); withAnimation { copied = false } }
                    } label: { Image(systemName: copied ? "checkmark" : "doc.on.doc") }
                        .contentTransition(.symbolEffect(.replace))
                        .sensoryFeedback(.success, trigger: copied)
                }
            }
            .sheet(item: $selected) { s in
                StrikeHistorySheet(strike: s.strike)
                    .presentationDetents([.medium, .large])
            }
        }
    }
}

// MARK: - shared bits

private struct PanelHeader: View {
    let title: String
    let board: Board
    var body: some View {
        HStack(alignment: .firstTextBaseline) {
            Text(board.symbol)
                .font(.caption.monospaced().weight(.semibold))
                .padding(.horizontal, 8).padding(.vertical, 3)
                .background(Color.gBlue.opacity(0.18), in: RoundedRectangle(cornerRadius: 6))
                .foregroundStyle(Color.gBlue)
            Text(title).font(.headline)
            Spacer()
            CapsLabel(text: "Price")
            Text(Fmt.num(board.spot, 2))
                .font(.title3.weight(.bold))
                .monospacedDigit()
                .contentTransition(.numericText(value: board.spot))
        }
    }
}

private struct PriceDivider: View {
    let spot: Double
    var body: some View {
        HStack(spacing: 10) {
            Capsule().fill(LinearGradient(colors: [.clear, .gBlue], startPoint: .leading, endPoint: .trailing)).frame(height: 2)
            Text("price \(Fmt.num(spot, 2))").font(.caption.monospaced()).foregroundStyle(Color.gBlue)
                .lineLimit(1).fixedSize()
            Capsule().fill(LinearGradient(colors: [.gBlue, .clear], startPoint: .leading, endPoint: .trailing)).frame(height: 2)
        }
        .shadow(color: .gBlue.opacity(0.7), radius: 6)
        .padding(.vertical, 4)
    }
}

private struct RowItem: Identifiable {
    let strike: Strike
    let dividerBefore: Bool
    var id: Double { strike.strike }
}

private func withDividers(_ rows: [Strike], spot: Double) -> [RowItem] {
    var done = false
    return rows.enumerated().map { i, s in
        let show = !done && s.strike < spot && (i == 0 || rows[i - 1].strike >= spot)
        if show { done = true }
        return RowItem(strike: s, dividerBefore: show)
    }
}

private func shortDelta(_ v: Double?) -> String { v.map { Fmt.inr($0, sign: true, sym: false) } ?? "—" }

// MARK: - Graph

struct GraphPanel: View {
    let board: Board
    let rows: [Strike]
    @Binding var selected: Strike?
    @State private var grown = false

    var body: some View {
        let maxV = max(1, rows.map { max($0.callGex, $0.putGex) }.max() ?? 1)
        let cr = board.callResistance?.strike, ps = board.putSupport?.strike
        VStack(spacing: 2) {
            PanelHeader(title: "GEX Graph", board: board).padding(.bottom, 6)
            HStack {
                CapsLabel(text: "Call GEX").frame(maxWidth: .infinity, alignment: .trailing)
                CapsLabel(text: "Strike").frame(width: 66)
                CapsLabel(text: "Put GEX").frame(maxWidth: .infinity, alignment: .leading)
            }
            .padding(.bottom, 4)
            ForEach(withDividers(rows, spot: board.spot)) { item in
                let s = item.strike
                if item.dividerBefore { PriceDivider(spot: board.spot) }
                Button { selected = s } label: {
                    HStack(spacing: 6) {
                        GEXBar(value: s.callGex, maxValue: maxV, call: true, level: s.strike == cr, grown: grown)
                        Text(Fmt.num(s.strike))
                            .font(.footnote.weight(.semibold))
                            .monospacedDigit()
                            .foregroundStyle(s.strike == cr ? Color.gGreen : s.strike == ps ? Color.gRed : .primary)
                            .frame(width: 66)
                        GEXBar(value: s.putGex, maxValue: maxV, call: false, level: s.strike == ps, grown: grown)
                    }
                    .frame(height: 26)
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
            }
        }
        .glassCard(padding: 14)
        .onAppear { withAnimation(.spring(duration: 0.9, bounce: 0.15)) { grown = true } }
    }
}

struct GEXBar: View {
    let value: Double
    let maxValue: Double
    let call: Bool
    let level: Bool
    let grown: Bool

    var body: some View {
        GeometryReader { g in
            let ratio = grown ? value / maxValue : 0
            let w = max(2, g.size.width * ratio)
            let color: Color = call ? .gGreen : .gRed
            let fill = level
                ? AnyShapeStyle(LinearGradient(colors: [.white, Color(white: 0.9)], startPoint: .leading, endPoint: .trailing))
                : AnyShapeStyle(LinearGradient(colors: call ? [color.opacity(0.25), color.opacity(0.85)] : [color.opacity(0.85), color.opacity(0.25)],
                                               startPoint: .leading, endPoint: .trailing))
            let inside = ratio > 0.55
            HStack(spacing: 5) {
                if call { Spacer(minLength: 0) }
                if call && !inside { valueLabel.foregroundStyle(.secondary) }
                RoundedRectangle(cornerRadius: 5)
                    .fill(fill)
                    .frame(width: w, height: 20)
                    .overlay(alignment: call ? .leading : .trailing) {
                        if inside { valueLabel.foregroundStyle(level ? Color.black : .white).padding(.horizontal, 6) }
                    }
                    .overlay {
                        if level { RoundedRectangle(cornerRadius: 5).stroke(color, lineWidth: 2) }
                    }
                    .shadow(color: level ? color.opacity(0.7) : .clear, radius: 8)
                if !call && !inside { valueLabel.foregroundStyle(.secondary) }
                if !call { Spacer(minLength: 0) }
            }
            .frame(maxHeight: .infinity)
            .animation(.smooth(duration: 0.7), value: value)
        }
    }

    private var valueLabel: some View {
        Text(Fmt.inr(value))
            .font(.caption2.weight(level ? .bold : .regular))
            .monospacedDigit()
            .lineLimit(1)
            .fixedSize()
    }
}

// MARK: - Chain

struct ChainPanel: View {
    let board: Board
    let rows: [Strike]
    @Binding var selected: Strike?

    var body: some View {
        let spot = board.spot
        let cr = board.callResistance?.strike, ps = board.putSupport?.strike
        let top = board.top15?.strike
        let otmMax = max(1, rows.map { max($0.strike > spot ? $0.callGex : 0, $0.strike < spot ? $0.putGex : 0) }.max() ?? 1)

        VStack(spacing: 0) {
            PanelHeader(title: "GEX Chain", board: board).padding(.bottom, 10)
            HStack(spacing: 0) {
                CapsLabel(text: "+15m").frame(width: 56, alignment: .trailing)
                CapsLabel(text: "Call").frame(maxWidth: .infinity, alignment: .trailing)
                CapsLabel(text: "Strike").frame(width: 68)
                CapsLabel(text: "Put").frame(maxWidth: .infinity, alignment: .leading)
                CapsLabel(text: "+15m").frame(width: 56, alignment: .leading)
            }
            .padding(.bottom, 6)
            ForEach(withDividers(rows, spot: spot)) { item in
                let s = item.strike
                if item.dividerBefore { PriceDivider(spot: spot) }
                Button { selected = s } label: {
                    HStack(spacing: 0) {
                        Text(shortDelta(s.d15Call)).font(.caption2).foregroundStyle(.secondary)
                            .lineLimit(1).minimumScaleFactor(0.7)
                            .frame(width: 56, alignment: .trailing)
                        ChainCell(value: s.callGex, align: .trailing,
                                  style: s.strike == cr ? .level : heat(s.callGex, otm: s.strike > spot, max: otmMax))
                            .background(s.strike < spot ? Color.gBlue.opacity(0.07) : .clear)
                        Text(Fmt.num(s.strike))
                            .font(.callout.weight(.semibold))
                            .monospacedDigit()
                            .frame(width: 68)
                        ChainCell(value: s.putGex, align: .leading,
                                  style: s.strike == ps ? .level : heat(s.putGex, otm: s.strike < spot, max: otmMax))
                            .background(s.strike > spot ? Color.gBlue.opacity(0.07) : .clear)
                        Text(shortDelta(s.d15Put)).font(.caption2).foregroundStyle(.secondary)
                            .lineLimit(1).minimumScaleFactor(0.7)
                            .frame(width: 56, alignment: .leading)
                    }
                    .frame(height: 40)
                    .background(s.strike == top ? Color.gYellow.opacity(0.10) : .clear)
                    .overlay(alignment: .leading) {
                        if s.strike == top { Rectangle().fill(Color.gYellow).frame(width: 3) }
                    }
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                Divider().overlay(.white.opacity(0.05))
            }
            if let top {
                Text("\(Fmt.num(top)) added the most gamma in the last 15 min")
                    .font(.caption2).foregroundStyle(Color.gYellow).padding(.top, 8)
            }
        }
        .glassCard(padding: 14)
    }

    private func heat(_ v: Double, otm: Bool, max: Double) -> ChainCell.Style {
        guard otm else { return .plain }
        if v >= max * 0.5 { return .hot }
        if v >= max * 0.25 { return .warm }
        return .plain
    }
}

struct ChainCell: View {
    enum Style { case plain, warm, hot, level }
    let value: Double
    let align: Alignment
    let style: Style

    var body: some View {
        Text(Fmt.inr(value, sym: false))
            .font(.footnote.weight(style == .level ? .bold : .regular))
            .monospacedDigit()
            .foregroundStyle(style == .warm ? Color.gOrange : .primary)
            .lineLimit(1)
            .minimumScaleFactor(0.7)
            .padding(.horizontal, 8).padding(.vertical, 5)
            .overlay {
                switch style {
                case .hot: RoundedRectangle(cornerRadius: 8).stroke(Color.gRed, lineWidth: 1.5).shadow(color: .gRed, radius: 4)
                case .level: RoundedRectangle(cornerRadius: 8).stroke(.white, lineWidth: 1.5).shadow(color: .white.opacity(0.6), radius: 4)
                default: EmptyView()
                }
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: align)
    }
}

// MARK: - Compare

struct ComparePanel: View {
    let board: Board
    let rows: [Strike]

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            Text("GEX conventions compare").font(.headline)
            Text("₹ GEX per 1% move vs share GEX (net qty dealers trade per 1-point move · lot \(board.lot))")
                .font(.caption).foregroundStyle(.secondary).padding(.bottom, 10)
            HStack {
                CapsLabel(text: "Call ₹").frame(maxWidth: .infinity, alignment: .trailing)
                CapsLabel(text: "Put ₹").frame(maxWidth: .infinity, alignment: .leading)
                CapsLabel(text: "Strike").frame(width: 64)
                CapsLabel(text: "Net Δ").frame(maxWidth: .infinity)
                CapsLabel(text: "Lots").frame(width: 54)
            }
            .padding(.bottom, 6)
            ForEach(withDividers(rows, spot: board.spot)) { item in
                let s = item.strike
                if item.dividerBefore { PriceDivider(spot: board.spot) }
                HStack {
                    Text(Fmt.inr(s.callGex)).frame(maxWidth: .infinity, alignment: .trailing)
                    Text(Fmt.inr(s.putGex)).frame(maxWidth: .infinity, alignment: .leading)
                    Text(Fmt.num(s.strike)).fontWeight(.semibold).frame(width: 64)
                    Text(Fmt.signed(s.shareNet)).fontWeight(.semibold)
                        .foregroundStyle(s.shareNet >= 0 ? Color.gGreen : Color.gRed).frame(maxWidth: .infinity)
                    Text(Fmt.signed(s.shareNet / Double(board.lot), 1))
                        .foregroundStyle(s.shareNet >= 0 ? Color.gGreen : Color.gRed).frame(width: 54)
                }
                .font(.caption.monospacedDigit())
                .lineLimit(1)
                .minimumScaleFactor(0.7)
                .frame(height: 34)
                Divider().overlay(.white.opacity(0.05))
            }
        }
        .glassCard(padding: 14)
    }
}

// MARK: - Timeline

struct TimelinePanel: View {
    let board: Board
    @State private var strike: Double?

    var body: some View {
        let strikes = board.visibleStrikes(each: 25).map(\.strike)
        let current = strike ?? board.callResistance?.strike ?? strikes.first ?? 0
        VStack(spacing: 14) {
            VStack(alignment: .leading, spacing: 10) {
                HStack {
                    Text("Strike timeline").font(.headline)
                    Spacer()
                    Picker("Strike", selection: Binding(get: { current }, set: { strike = $0 })) {
                        ForEach(strikes, id: \.self) { Text(Fmt.num($0)).tag($0) }
                    }
                    .pickerStyle(.menu)
                }
                HStack(spacing: 8) {
                    if let cr = board.callResistance {
                        Button("Call Resistance") { strike = cr.strike }.buttonStyle(.glass).tint(.gGreen)
                    }
                    if let ps = board.putSupport {
                        Button("Put Support") { strike = ps.strike }.buttonStyle(.glass).tint(.gRed)
                    }
                }
                .font(.caption)
                StrikeHistoryContent(strike: current)
            }
            .glassCard()

            VStack(alignment: .leading, spacing: 8) {
                Text("Price vs HVL").font(.headline)
                Text("spot (yellow) and zero-gamma level (purple) through the session").font(.caption).foregroundStyle(.secondary)
                if board.session.count < 2 {
                    Text("Collecting intraday history…").font(.footnote).foregroundStyle(.secondary)
                        .frame(maxWidth: .infinity, minHeight: 160)
                } else {
                    Chart {
                        ForEach(board.session) { p in
                            LineMark(x: .value("Time", p.date), y: .value("Spot", p.spot), series: .value("S", "Spot"))
                                .foregroundStyle(Color.gYellow)
                        }
                        ForEach(board.session.filter { $0.hvl != nil }) { p in
                            LineMark(x: .value("Time", p.date), y: .value("HVL", p.hvl ?? 0), series: .value("S", "HVL"))
                                .foregroundStyle(Color.gPurple)
                        }
                    }
                    .chartYScale(domain: .automatic(includesZero: false))
                    .chartYAxis { AxisMarks(position: .trailing, values: .automatic(desiredCount: 4)) }
                    .frame(height: 200)
                }
            }
            .glassCard()

            VStack(alignment: .leading, spacing: 8) {
                Text("Level changes").font(.headline)
                let changes = levelChanges
                if changes.isEmpty {
                    Text("No history yet.").font(.footnote).foregroundStyle(.secondary)
                }
                ForEach(changes) { p in
                    HStack {
                        Text(Fmt.hhmm(p.ts)).font(.caption.monospaced())
                        Spacer()
                        Text("CR \(Fmt.num(p.cr))").foregroundStyle(Color.gGreen).bold()
                        Text("·").foregroundStyle(.secondary)
                        Text("PS \(Fmt.num(p.ps))").foregroundStyle(Color.gRed).bold()
                    }
                    .font(.caption)
                    Divider().overlay(.white.opacity(0.05))
                }
            }
            .glassCard()
        }
    }

    private var levelChanges: [SessionPoint] {
        var out: [SessionPoint] = []
        var prev: SessionPoint?
        for p in board.session {
            if prev == nil || p.cr != prev?.cr || p.ps != prev?.ps { out.append(p) }
            prev = p
        }
        return Array(out.suffix(12).reversed())
    }
}

// MARK: - Strike history

struct StrikeHistorySheet: View {
    let strike: Double
    var body: some View {
        NavigationStack {
            ScrollView {
                StrikeHistoryContent(strike: strike).padding(20)
            }
            .navigationTitle("Strike \(Fmt.num(strike))")
            .navigationBarTitleDisplayMode(.inline)
        }
    }
}

struct StrikeHistoryContent: View {
    @Environment(GEXEngine.self) private var engine
    let strike: Double
    @State private var day: String?
    @State private var points: [HistoryPoint] = []

    var body: some View {
        let days = engine.storedDays()
        let current = day ?? engine.board?.sessionDay ?? days.last ?? Fmt.today
        let di = days.firstIndex(of: current)
        VStack(alignment: .leading, spacing: 12) {
            HStack {
                VStack(alignment: .leading, spacing: 2) {
                    CapsLabel(text: "Strike GEX")
                    Text(Fmt.num(strike)).font(.title2.weight(.bold)).monospacedDigit()
                }
                Spacer()
                Button { if let di, di > 0 { day = days[di - 1] } } label: { Image(systemName: "chevron.left") }
                    .disabled(di == nil || di == 0)
                Text(Fmt.dayLong(current)).font(.caption.monospaced())
                Button { if let di, di < days.count - 1 { day = days[di + 1] } } label: { Image(systemName: "chevron.right") }
                    .disabled(di == nil || di == days.count - 1)
            }
            .buttonStyle(.glass)

            if let a = points.first, let z = points.last {
                HStack(spacing: 18) {
                    move("call", a.callGex, z.callGex, .gGreen)
                    move("put", a.putGex, z.putGex, .gRed)
                }
            }
            if points.count < 2 {
                Text("No intraday history for this strike yet. History is collected while the app is open during market hours.")
                    .font(.footnote).foregroundStyle(.secondary)
                    .frame(maxWidth: .infinity, minHeight: 140)
            } else {
                Chart(points) { p in
                    LineMark(x: .value("Time", p.date), y: .value("GEX", p.callGex), series: .value("Side", "Call"))
                        .foregroundStyle(Color.gGreen)
                        .interpolationMethod(.catmullRom)
                    LineMark(x: .value("Time", p.date), y: .value("GEX", p.putGex), series: .value("Side", "Put"))
                        .foregroundStyle(Color.gRed)
                        .interpolationMethod(.catmullRom)
                }
                .chartYAxis {
                    AxisMarks(position: .trailing, values: .automatic(desiredCount: 4)) { v in
                        AxisGridLine().foregroundStyle(.white.opacity(0.06))
                        AxisValueLabel { if let d = v.as(Double.self) { Text(Fmt.inr(d)).font(.caption2) } }
                    }
                }
                .frame(height: 200)
            }
        }
        .task(id: "\(strike)|\(current)") {
            while !Task.isCancelled {
                points = await engine.history(strike: strike, day: current)
                try? await Task.sleep(for: .seconds(15))
            }
        }
    }

    private func move(_ label: String, _ a: Double, _ z: Double, _ color: Color) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            HStack(spacing: 4) {
                RoundedRectangle(cornerRadius: 2).fill(color).frame(width: 8, height: 8)
                Text(label).font(.caption).foregroundStyle(.secondary)
            }
            Text("\(Fmt.inr(a)) → \(Fmt.inr(z))").font(.footnote.weight(.semibold)).monospacedDigit()
            Text(Fmt.inr(z - a, sign: true)).font(.caption).foregroundStyle(z - a >= 0 ? Color.gGreen : Color.gRed)
        }
    }
}
