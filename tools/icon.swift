// Renders the GEX India app icon (1024 px PNG): conic-style gradient ring on a dark rounded square.
import AppKit
let size = 1024.0
let img = NSImage(size: NSSize(width: size, height: size))
img.lockFocus()
let ctx = NSGraphicsContext.current!.cgContext
let rect = CGRect(x: 0, y: 0, width: size, height: size).insetBy(dx: 100, dy: 100)
let outer = CGPath(roundedRect: rect, cornerWidth: 190, cornerHeight: 190, transform: nil)
ctx.addPath(outer); ctx.clip()
let colors = [NSColor(srgbRed: 0.24, green: 0.86, blue: 0.59, alpha: 1), NSColor(srgbRed: 0.49, green: 0.61, blue: 1, alpha: 1),
              NSColor(srgbRed: 0.65, green: 0.55, blue: 0.98, alpha: 1), NSColor(srgbRed: 1, green: 0.36, blue: 0.42, alpha: 1)].map { $0.cgColor }
let grad = CGGradient(colorsSpace: CGColorSpace(name: CGColorSpace.sRGB), colors: colors as CFArray, locations: [0, 0.4, 0.65, 1])!
ctx.drawLinearGradient(grad, start: CGPoint(x: rect.minX, y: rect.maxY), end: CGPoint(x: rect.maxX, y: rect.minY), options: [])
ctx.resetClip()
let inner = rect.insetBy(dx: 120, dy: 120)
ctx.addPath(CGPath(roundedRect: inner, cornerWidth: 120, cornerHeight: 120, transform: nil))
ctx.setFillColor(NSColor(srgbRed: 0.043, green: 0.051, blue: 0.078, alpha: 1).cgColor); ctx.fillPath()
// three gamma bars
let bars: [(CGFloat, NSColor)] = [(0.42, .init(srgbRed: 0.24, green: 0.86, blue: 0.59, alpha: 1)), (0.78, .white), (0.56, .init(srgbRed: 1, green: 0.36, blue: 0.42, alpha: 1))]
let bw = inner.width * 0.14, gap = inner.width * 0.08
var x = inner.midX - (bw * 3 + gap * 2) / 2
for (h, c) in bars {
    let r = CGRect(x: x, y: inner.minY + inner.height * 0.2, width: bw, height: inner.height * 0.6 * h)
    ctx.addPath(CGPath(roundedRect: r, cornerWidth: bw / 2.5, cornerHeight: bw / 2.5, transform: nil))
    ctx.setFillColor(c.cgColor); ctx.fillPath(); x += bw + gap
}
img.unlockFocus()
let rep = NSBitmapImageRep(data: img.tiffRepresentation!)!
try! rep.representation(using: .png, properties: [:])!.write(to: URL(fileURLWithPath: CommandLine.arguments[1]))
