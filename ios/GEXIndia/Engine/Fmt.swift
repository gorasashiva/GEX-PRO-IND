import Foundation

/// Indian number formatting (₹ Cr / L) and IST date helpers.
nonisolated enum Fmt {
    static let ist = TimeZone(identifier: "Asia/Kolkata")!
    static let istCalendar: Calendar = {
        var c = Calendar(identifier: .gregorian)
        c.timeZone = ist
        return c
    }()
    private static let inLocale = Locale(identifier: "en_IN")
    private static let months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]

    /// ₹1,234 Cr · ₹12.5 L · ₹45K
    static func inr(_ v: Double?, sign: Bool = false, sym: Bool = true) -> String {
        guard let v, v.isFinite else { return "—" }
        let a = abs(v)
        let s: String
        if a >= 1e7 {
            let cr = a / 1e7
            s = grouped(cr, cr >= 1000 ? 0 : cr >= 100 ? 1 : 2) + " Cr"
        } else if a >= 1e5 {
            s = String(format: "%.1f L", a / 1e5)
        } else if a >= 1e3 {
            s = String(format: "%.0fK", a / 1e3)
        } else {
            s = String(format: "%.0f", a)
        }
        let pre = v < 0 ? "−" : (sign ? "+" : "")
        return pre + (sym ? "₹" : "") + s
    }

    private static func grouped(_ v: Double, _ maxDigits: Int) -> String {
        v.formatted(.number.locale(inLocale).precision(.fractionLength(0...maxDigits)))
    }

    static func num(_ v: Double?, _ digits: Int = 0) -> String {
        guard let v, v.isFinite else { return "—" }
        return v.formatted(.number.locale(inLocale).precision(.fractionLength(digits)))
    }

    static func signed(_ v: Double?, _ digits: Int = 0) -> String {
        guard let v, v.isFinite else { return "—" }
        return (v < 0 ? "−" : "+") + num(abs(v), digits)
    }

    static func dayString(_ date: Date) -> String {
        let c = istCalendar.dateComponents([.year, .month, .day], from: date)
        return String(format: "%04d-%02d-%02d", c.year ?? 0, c.month ?? 0, c.day ?? 0)
    }

    static func dateTimeString(_ date: Date) -> String {
        let c = istCalendar.dateComponents([.year, .month, .day, .hour, .minute, .second], from: date)
        return String(format: "%04d-%02d-%02d %02d:%02d:%02d", c.year ?? 0, c.month ?? 0, c.day ?? 0,
                      c.hour ?? 0, c.minute ?? 0, c.second ?? 0)
    }

    static func parseDay(_ s: String) -> Date? {
        let p = s.split(separator: "-").compactMap { Int($0) }
        guard p.count == 3 else { return nil }
        return istCalendar.date(from: DateComponents(year: p[0], month: p[1], day: p[2]))
    }

    static func hhmm(_ ts: Double) -> String {
        let c = istCalendar.dateComponents([.hour, .minute], from: Date(timeIntervalSince1970: ts))
        return String(format: "%02d:%02d", c.hour ?? 0, c.minute ?? 0)
    }

    static func hhmmss(_ ts: Double) -> String {
        let c = istCalendar.dateComponents([.hour, .minute, .second], from: Date(timeIntervalSince1970: ts))
        return String(format: "%02d:%02d:%02d", c.hour ?? 0, c.minute ?? 0, c.second ?? 0)
    }

    static var today: String { dayString(.now) }

    static func dte(_ expiry: String) -> Int {
        guard let e = parseDay(expiry) else { return 0 }
        let start = istCalendar.startOfDay(for: .now)
        return max(0, istCalendar.dateComponents([.day], from: start, to: e).day ?? 0)
    }

    /// "Nov 24"
    static func expLong(_ s: String) -> String {
        let p = s.split(separator: "-").compactMap { Int($0) }
        guard p.count == 3, (1...12).contains(p[1]) else { return s }
        return "\(months[p[1] - 1]) \(p[2])"
    }

    /// "FRI, NOV 21"
    static func dayLong(_ s: String) -> String {
        guard let d = parseDay(s) else { return s }
        let names = ["SUN", "MON", "TUE", "WED", "THU", "FRI", "SAT"]
        let wd = istCalendar.component(.weekday, from: d)
        return "\(names[wd - 1]), \(expLong(s).uppercased())"
    }

    static func isMarketOpen(_ now: Date = .now) -> Bool {
        let c = istCalendar.dateComponents([.weekday, .hour, .minute], from: now)
        guard let wd = c.weekday, wd != 1, wd != 7 else { return false }
        let mins = (c.hour ?? 0) * 60 + (c.minute ?? 0)
        return mins >= 9 * 60 + 15 && mins <= 15 * 60 + 30
    }
}
