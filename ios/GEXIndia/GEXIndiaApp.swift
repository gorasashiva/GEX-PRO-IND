import SwiftUI

@main
struct GEXIndiaApp: App {
    @State private var engine = GEXEngine()

    var body: some Scene {
        WindowGroup {
            RootView()
                .environment(engine)
                .preferredColorScheme(.dark)
                .tint(.gBlue)
        }
    }
}

struct RootView: View {
    @Environment(GEXEngine.self) private var engine
    @Environment(\.scenePhase) private var scenePhase
    @AppStorage("tab") private var tab = "dashboard"   // reopen on the last-used tab

    var body: some View {
        TabView(selection: $tab) {
            Tab("Dashboard", systemImage: "gauge.with.dots.needle.67percent", value: "dashboard") { DashboardView() }
            Tab("GEX", systemImage: "chart.bar.xaxis", value: "gex") { GEXView() }
            Tab("Chart", systemImage: "chart.xyaxis.line", value: "chart") { ChartView() }
            Tab("Calculator", systemImage: "function", value: "calculator") { CalculatorView() }
            Tab("Settings", systemImage: "gearshape", value: "settings") { SettingsView() }
        }
        .tabBarMinimizeBehavior(.onScrollDown)
        .onChange(of: scenePhase, initial: true) { _, phase in
            // Polling runs only while the app is in the foreground (iOS suspends background apps).
            if phase == .active { engine.start() } else if phase == .background { engine.stop() }
        }
    }
}
