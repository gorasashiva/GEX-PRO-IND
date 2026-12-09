import Foundation

/// One stored board snapshot (strikes kept ±40 around spot, in parallel arrays to stay compact).
nonisolated struct Snapshot: Codable, Sendable {
    let ts: Double
    let spot: Double
    let c: Double          // total call GEX
    let p: Double          // total put GEX
    let hvl: Double?
    let cr: Double?
    let ps: Double?
    let k: [Double]        // strikes
    let cg: [Double]       // call GEX per strike
    let pg: [Double]       // put GEX per strike

    var map: [Double: (Double, Double)] {
        var m: [Double: (Double, Double)] = [:]
        m.reserveCapacity(k.count)
        for i in k.indices { m[k[i]] = (cg[i], pg[i]) }
        return m
    }

    func value(at strike: Double) -> (Double, Double)? {
        guard let i = k.firstIndex(of: strike) else { return nil }
        return (cg[i], pg[i])
    }
}

/// Intraday history on the phone: Application Support/snapshots/{SYMBOL}_{EXPIRY}_{DAY}.jsonl
/// Feeds the 15m / 1h deltas, builders, session line and strike history.
final class SnapshotStore {
    private var cache: [String: [Snapshot]] = [:]
    private var lastAppend: [String: Double] = [:]
    private let dir: URL
    private static let keepStrikes = 40
    private static let minGap: Double = 12      // seconds between stored snapshots per symbol/expiry

    init() {
        dir = URL.applicationSupportDirectory.appending(path: "snapshots", directoryHint: .isDirectory)
        try? FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        prune(olderThanDays: 14)
    }

    private func key(_ s: String, _ e: String, _ d: String) -> String { "\(s)_\(e)_\(d)" }
    private func url(_ key: String) -> URL { dir.appending(path: "\(key).jsonl") }

    func days(_ symbol: String, _ expiry: String) -> [String] {
        let prefix = "\(symbol)_\(expiry)_"
        let names = (try? FileManager.default.contentsOfDirectory(atPath: dir.path())) ?? []
        return names.compactMap { n -> String? in
            guard n.hasPrefix(prefix), n.hasSuffix(".jsonl") else { return nil }
            return String(n.dropFirst(prefix.count).dropLast(6))
        }.sorted()
    }

    /// Today if there's data for today, otherwise the most recent stored session.
    func sessionDay(_ symbol: String, _ expiry: String, ts: Double) -> String {
        let today = Fmt.dayString(Date(timeIntervalSince1970: ts))
        let all = days(symbol, expiry)
        if all.isEmpty || all.contains(today) || cache[key(symbol, expiry, today)]?.isEmpty == false { return today }
        return all.last ?? today
    }

    func ensureLoaded(_ symbol: String, _ expiry: String, _ day: String) async {
        let k = key(symbol, expiry, day)
        guard cache[k] == nil else { return }
        let loaded = await Self.read(url(k))
        if cache[k] == nil { cache[k] = loaded }
    }

    @concurrent
    private nonisolated static func read(_ url: URL) async -> [Snapshot] {
        guard let data = try? Data(contentsOf: url) else { return [] }
        let decoder = JSONDecoder()
        return data.split(separator: UInt8(ascii: "\n")).compactMap { try? decoder.decode(Snapshot.self, from: Data($0)) }
    }

    func snapshots(_ symbol: String, _ expiry: String, _ day: String) -> [Snapshot] {
        cache[key(symbol, expiry, day)] ?? []
    }

    func append(_ b: Board) {
        let day = Fmt.dayString(b.date)
        let k = key(b.symbol, b.expiry, day)
        if let last = lastAppend[k], b.ts - last < Self.minGap { return }
        let near = b.strikes.sorted { abs($0.strike - b.spot) < abs($1.strike - b.spot) }
            .prefix(Self.keepStrikes * 2 + 1)
            .sorted { $0.strike < $1.strike }
        let snap = Snapshot(ts: b.ts, spot: b.spot, c: b.totals.callGex, p: b.totals.putGex, hvl: b.hvl,
                            cr: b.callResistance?.strike, ps: b.putSupport?.strike,
                            k: near.map(\.strike), cg: near.map(\.callGex), pg: near.map(\.putGex))
        cache[k, default: []].append(snap)
        lastAppend[k] = b.ts
        guard var line = try? JSONEncoder().encode(snap) else { return }
        line.append(UInt8(ascii: "\n"))
        let file = url(k)
        if !FileManager.default.fileExists(atPath: file.path()) {
            FileManager.default.createFile(atPath: file.path(), contents: nil)
        }
        if let h = try? FileHandle(forWritingTo: file) {
            defer { try? h.close() }
            _ = try? h.seekToEnd()
            try? h.write(contentsOf: line)
        }
    }

    func history(_ symbol: String, _ expiry: String, _ day: String, strike: Double) -> [HistoryPoint] {
        snapshots(symbol, expiry, day).compactMap { s in
            s.value(at: strike).map { HistoryPoint(ts: s.ts, callGex: $0.0, putGex: $0.1) }
        }
    }

    var bytesUsed: Int {
        let names = (try? FileManager.default.contentsOfDirectory(atPath: dir.path())) ?? []
        return names.reduce(0) { sum, n in
            let attrs = try? FileManager.default.attributesOfItem(atPath: dir.appending(path: n).path())
            return sum + ((attrs?[.size] as? NSNumber)?.intValue ?? 0)
        }
    }

    func clearAll() {
        let names = (try? FileManager.default.contentsOfDirectory(atPath: dir.path())) ?? []
        for n in names { try? FileManager.default.removeItem(at: dir.appending(path: n)) }
        cache.removeAll()
        lastAppend.removeAll()
    }

    private func prune(olderThanDays days: Int) {
        let cutoff = Date.now.addingTimeInterval(-Double(days) * 86400)
        let names = (try? FileManager.default.contentsOfDirectory(atPath: dir.path())) ?? []
        for n in names {
            let u = dir.appending(path: n)
            if let m = (try? FileManager.default.attributesOfItem(atPath: u.path()))?[.modificationDate] as? Date, m < cutoff {
                try? FileManager.default.removeItem(at: u)
            }
        }
    }
}
