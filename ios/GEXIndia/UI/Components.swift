import SwiftUI

// MARK: - Palette

extension Color {
    static let gGreen = Color(red: 0.24, green: 0.86, blue: 0.59)
    static let gTeal = Color(red: 0.37, green: 0.92, blue: 0.83)
    static let gRed = Color(red: 1.0, green: 0.36, blue: 0.42)
    static let gOrange = Color(red: 1.0, green: 0.66, blue: 0.30)
    static let gYellow = Color(red: 1.0, green: 0.82, blue: 0.40)
    static let gBlue = Color(red: 0.49, green: 0.61, blue: 1.0)
    static let gPurple = Color(red: 0.65, green: 0.55, blue: 0.98)
}

enum Tone: Equatable {
    case long, short, neutral
    init(_ board: Board?) {
        guard let board else { self = .neutral; return }
        self = board.totals.netGex < 0 ? .short : .long
    }
}

// MARK: - Animated mesh-gradient background

struct AuroraBackground: View {
    var tone: Tone

    private var palette: [Color] {
        let base = Color(red: 0.02, green: 0.025, blue: 0.045)
        switch tone {
        case .short:
            return [Color(red: 0.32, green: 0.06, blue: 0.14), base, Color(red: 0.20, green: 0.10, blue: 0.32),
                    base, Color(red: 0.10, green: 0.04, blue: 0.10), base,
                    Color(red: 0.06, green: 0.05, blue: 0.16), base, Color(red: 0.28, green: 0.10, blue: 0.06)]
        case .long:
            return [Color(red: 0.04, green: 0.24, blue: 0.18), base, Color(red: 0.08, green: 0.14, blue: 0.36),
                    base, Color(red: 0.03, green: 0.10, blue: 0.10), base,
                    Color(red: 0.05, green: 0.08, blue: 0.20), base, Color(red: 0.04, green: 0.20, blue: 0.22)]
        case .neutral:
            return [Color(red: 0.08, green: 0.12, blue: 0.32), base, Color(red: 0.18, green: 0.10, blue: 0.32),
                    base, Color(red: 0.05, green: 0.06, blue: 0.12), base,
                    Color(red: 0.05, green: 0.10, blue: 0.16), base, Color(red: 0.10, green: 0.08, blue: 0.24)]
        }
    }

    var body: some View {
        TimelineView(.animation(minimumInterval: 1 / 20)) { ctx in
            let t = ctx.date.timeIntervalSinceReferenceDate
            let s = Float(sin(t / 7)), c = Float(cos(t / 9))
            let points: [SIMD2<Float>] = [
                [0, 0], [0.5 + 0.18 * s, 0], [1, 0],
                [0, 0.45 + 0.12 * c], [0.5 + 0.14 * c, 0.5 + 0.12 * s], [1, 0.55 - 0.12 * s],
                [0, 1], [0.5 - 0.18 * c, 1], [1, 1],
            ]
            MeshGradient(width: 3, height: 3, points: points, colors: palette)
        }
        .overlay(Color.black.opacity(0.25))
        .animation(.easeInOut(duration: 1.2), value: tone)
        .ignoresSafeArea()
    }
}

// MARK: - Glass card

struct GlassCard: ViewModifier {
    var padding: CGFloat = 16
    var radius: CGFloat = 24
    var tint: Color? = nil

    func body(content: Content) -> some View {
        content
            .padding(padding)
            .frame(maxWidth: .infinity, alignment: .leading)
            .glassEffect(tint.map { Glass.regular.tint($0.opacity(0.22)) } ?? .regular, in: .rect(cornerRadius: radius))
    }
}

extension View {
    func glassCard(padding: CGFloat = 16, radius: CGFloat = 24, tint: Color? = nil) -> some View {
        modifier(GlassCard(padding: padding, radius: radius, tint: tint))
    }

    /// Standard screen chrome: aurora background behind scrolling content.
    func screenBackground(_ tone: Tone) -> some View {
        background { AuroraBackground(tone: tone) }
            .scrollContentBackground(.hidden)
    }
}

struct CapsLabel: View {
    let text: String
    var body: some View {
        Text(text.uppercased())
            .font(.caption2.monospaced().weight(.medium))
            .tracking(1.6)
            .foregroundStyle(.secondary)
    }
}

// MARK: - Header controls

struct SymbolBar: View {
    @Environment(GEXEngine.self) private var engine

    var body: some View {
        ScrollView(.horizontal, showsIndicators: false) {
            GlassEffectContainer(spacing: 8) {
                HStack(spacing: 8) {
                    ForEach(IndexInfo.all) { idx in
                        let active = engine.symbol == idx.symbol
                        Button {
                            withAnimation(.snappy) { engine.select(symbol: idx.symbol) }
                        } label: {
                            Text(idx.symbol)
                                .font(.subheadline.weight(.semibold))
                                .padding(.horizontal, 14)
                                .padding(.vertical, 9)
                                .foregroundStyle(active ? Color.white : Color.secondary)
                        }
                        .buttonStyle(.plain)
                        .glassEffect(active ? Glass.regular.tint(Color.gBlue.opacity(0.5)).interactive() : .regular.interactive(),
                                     in: .capsule)
                    }
                }
                .padding(.vertical, 2)
            }
        }
        .scrollClipDisabled()
    }
}

struct ExpiryMenu: View {
    @Environment(GEXEngine.self) private var engine

    var body: some View {
        Menu {
            ForEach(engine.expiries, id: \.self) { e in
                Button {
                    engine.select(expiry: e)
                } label: {
                    if e == engine.expiry {
                        Label("\(Fmt.expLong(e)) · \(Fmt.dte(e))DTE", systemImage: "checkmark")
                    } else {
                        Text("\(Fmt.expLong(e)) · \(Fmt.dte(e))DTE")
                    }
                }
            }
        } label: {
            // Plain Text (not Label) so the toolbar shows the date, not just an icon.
            Text("\(Image(systemName: "calendar"))  \(engine.expiry.map { "\(Fmt.expLong($0)) · \(Fmt.dte($0))DTE" } ?? "Expiry")")
                .font(.subheadline.weight(.medium))
                .lineLimit(1)
                .fixedSize()
                .padding(.horizontal, 4)
        }
    }
}

struct StatusPill: View {
    @Environment(GEXEngine.self) private var engine
    @State private var pulse = false

    var body: some View {
        let open = Fmt.isMarketOpen()
        let color: Color = !engine.isLive ? .gPurple : (open ? .gGreen : .gray)
        HStack(spacing: 6) {
            Circle()
                .fill(color)
                .frame(width: 7, height: 7)
                .overlay(Circle().stroke(color, lineWidth: 2).scaleEffect(pulse ? 2.4 : 1).opacity(pulse ? 0 : 0.8))
            Text(!engine.isLive ? "Demo" : (open ? "Live" : "Closed"))
                .font(.caption.weight(.semibold))
                .lineLimit(1)
                .fixedSize()
        }
        .padding(.horizontal, 4)
        .fixedSize()
        .onAppear {
            guard !engine.isLive || open else { return }
            withAnimation(.easeOut(duration: 1.6).repeatForever(autoreverses: false)) { pulse = true }
        }
    }
}

struct ErrorBanner: View {
    let message: String
    var body: some View {
        Label(message, systemImage: "exclamationmark.triangle.fill")
            .font(.footnote)
            .foregroundStyle(Color(red: 1, green: 0.75, blue: 0.78))
            .glassCard(padding: 12, radius: 16, tint: .gRed)
            .transition(.move(edge: .top).combined(with: .opacity))
    }
}

struct LoadingCard: View {
    @State private var phase = false
    var body: some View {
        VStack(spacing: 14) {
            ForEach(0..<3, id: \.self) { i in
                RoundedRectangle(cornerRadius: 22)
                    .fill(.white.opacity(phase ? 0.09 : 0.03))
                    .frame(height: i == 1 ? 260 : 110)
            }
        }
        .onAppear { withAnimation(.easeInOut(duration: 0.9).repeatForever()) { phase = true } }
    }
}

// MARK: - Gamma balance gauge

/// Tick ring segment; animates `from`/`to`/`progress` so the call/put split sweeps smoothly.
nonisolated struct TickArc: Shape {
    var from: Double
    var to: Double
    var progress: Double

    var animatableData: AnimatablePair<AnimatablePair<Double, Double>, Double> {
        get { AnimatablePair(AnimatablePair(from, to), progress) }
        set { from = newValue.first.first; to = newValue.first.second; progress = newValue.second }
    }

    func path(in rect: CGRect) -> Path {
        let n = 64
        var p = Path()
        let cx = rect.midX, cy = rect.minY + rect.height * 0.62
        let r1 = min(rect.width / 2, rect.height * 0.62) * 0.97
        let lo = from * Double(n), hi = to * Double(n)
        for i in 0..<n {
            let t = Double(i) / Double(n - 1)
            let idx = Double(i) + 0.5
            guard idx >= lo, idx <= hi, t <= progress else { continue }
            let a = (215 - 250 * t) * .pi / 180
            let ri = r1 * (i % 6 == 0 ? 0.80 : 0.85)
            p.move(to: CGPoint(x: cx + r1 * cos(a), y: cy - r1 * sin(a)))
            p.addLine(to: CGPoint(x: cx + ri * cos(a), y: cy - ri * sin(a)))
        }
        return p
    }
}

struct GammaGauge: View {
    let totals: Totals
    var compact = false
    @State private var progress = 0.0

    var body: some View {
        let share = totals.callShare
        let putTilt = totals.netGex < 0
        GeometryReader { geo in
            let w = geo.size.width, h = geo.size.height
            ZStack {
                TickArc(from: 0, to: share, progress: progress)
                    .stroke(LinearGradient(colors: [.gGreen, .gTeal], startPoint: .bottomLeading, endPoint: .top),
                            style: StrokeStyle(lineWidth: compact ? 2.4 : 3, lineCap: .round))
                    .shadow(color: .gGreen.opacity(0.55), radius: 6)
                TickArc(from: share, to: 1, progress: progress)
                    .stroke(LinearGradient(colors: [.gRed, .gOrange], startPoint: .top, endPoint: .bottomTrailing),
                            style: StrokeStyle(lineWidth: compact ? 2.4 : 3, lineCap: .round))
                    .shadow(color: .gRed.opacity(0.5), radius: 6)

                VStack(spacing: 6) {
                    Text(Fmt.inr(totals.netGex))
                        .font(.system(size: 40, weight: .bold, design: .rounded))
                        .monospacedDigit()
                        .contentTransition(.numericText(value: totals.netGex))
                        .lineLimit(1)
                        .minimumScaleFactor(0.35)
                    HStack(spacing: 6) {
                        Text(putTilt ? "Put-tilted" : "Call-tilted")
                        Circle().fill(putTilt ? Color.gRed : Color.gGreen).frame(width: 7, height: 7)
                    }
                    .font(.subheadline)
                    .foregroundStyle(.secondary)
                    if !compact {
                        HStack(spacing: 14) {
                            legend("Calls", totals.callGex, .gGreen)
                            legend("Puts", totals.putGex, .gRed)
                        }
                        .padding(.top, 4)
                    }
                }
                .frame(width: w * 0.6)
                .position(x: w / 2, y: h * 0.6)
            }
        }
        .aspectRatio(1 / 0.8, contentMode: .fit)
        .animation(.smooth(duration: 0.8), value: share)
        .onAppear { withAnimation(.easeOut(duration: 1.3)) { progress = 1 } }
    }

    private func legend(_ name: String, _ v: Double, _ color: Color) -> some View {
        VStack(spacing: 2) {
            HStack(spacing: 4) {
                RoundedRectangle(cornerRadius: 2).fill(color).frame(width: 8, height: 8)
                Text(name)
            }
            .font(.caption2)
            .foregroundStyle(.secondary)
            Text(Fmt.inr(v))
                .font(.footnote.weight(.semibold))
                .monospacedDigit()
                .lineLimit(1)
                .minimumScaleFactor(0.5)
                .contentTransition(.numericText(value: v))
        }
    }
}

struct SplitBar: View {
    let call: Double
    let put: Double

    var body: some View {
        let total = max(1, call + put)
        HStack(alignment: .bottom, spacing: 12) {
            VStack(alignment: .leading, spacing: 2) {
                Text("Calls").font(.caption2).foregroundStyle(.secondary)
                Text(Fmt.inr(call)).font(.headline).monospacedDigit().contentTransition(.numericText(value: call))
            }
            GeometryReader { g in
                HStack(spacing: 5) {
                    Capsule().fill(Color.gGreen.gradient)
                        .frame(width: max(10, (g.size.width - 5) * call / total))
                        .shadow(color: .gGreen.opacity(0.5), radius: 6)
                    Capsule().fill(Color.gRed.gradient)
                        .shadow(color: .gRed.opacity(0.5), radius: 6)
                }
                .frame(height: 8)
                .frame(maxHeight: .infinity)
            }
            .frame(height: 30)
            VStack(alignment: .trailing, spacing: 2) {
                Text("Puts").font(.caption2).foregroundStyle(.secondary)
                Text(Fmt.inr(put)).font(.headline).monospacedDigit().contentTransition(.numericText(value: put))
            }
        }
        .animation(.smooth(duration: 0.8), value: call)
    }
}
