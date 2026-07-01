import Cocoa

// Renders a 1024x1024 app icon (dark rounded tile + green rising line + "$")
// to the path given as argv[1].
let outPath = CommandLine.arguments.count > 1 ? CommandLine.arguments[1] : "icon.png"
let size = 1024
let rep = NSBitmapImageRep(
    bitmapDataPlanes: nil, pixelsWide: size, pixelsHigh: size,
    bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true, isPlanar: false,
    colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)!

NSGraphicsContext.saveGraphicsState()
NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: rep)
let ctx = NSGraphicsContext.current!.cgContext

let full = CGRect(x: 0, y: 0, width: size, height: size)
ctx.clear(full)

// Rounded background tile
let inset: CGFloat = 64
let tile = full.insetBy(dx: inset, dy: inset)
let bgPath = CGPath(roundedRect: tile, cornerWidth: 180, cornerHeight: 180, transform: nil)
ctx.addPath(bgPath)
ctx.setFillColor(CGColor(red: 0.075, green: 0.082, blue: 0.110, alpha: 1)) // #13151c
ctx.fillPath()

// Subtle green border
ctx.addPath(bgPath)
ctx.setStrokeColor(CGColor(red: 0.063, green: 0.725, blue: 0.506, alpha: 0.9)) // emerald
ctx.setLineWidth(14)
ctx.strokePath()

// Rising line chart
let green = CGColor(red: 0.063, green: 0.725, blue: 0.506, alpha: 1)
let pts: [CGPoint] = [
    CGPoint(x: 300, y: 420),
    CGPoint(x: 440, y: 540),
    CGPoint(x: 560, y: 470),
    CGPoint(x: 700, y: 660),
]
ctx.setStrokeColor(green)
ctx.setLineWidth(46)
ctx.setLineJoin(.round)
ctx.setLineCap(.round)
ctx.beginPath()
ctx.move(to: pts[0])
for p in pts.dropFirst() { ctx.addLine(to: p) }
ctx.strokePath()

// Arrow head at the end
let tip = CGPoint(x: 724, y: 690)
ctx.setFillColor(green)
ctx.beginPath()
ctx.move(to: tip)
ctx.addLine(to: CGPoint(x: tip.x - 120, y: tip.y))
ctx.addLine(to: CGPoint(x: tip.x, y: tip.y - 120))
ctx.closePath()
ctx.fillPath()

// "$" mark
let dollar = "$"
let para = NSMutableParagraphStyle(); para.alignment = .center
let attrs: [NSAttributedString.Key: Any] = [
    .font: NSFont.systemFont(ofSize: 300, weight: .heavy),
    .foregroundColor: NSColor(red: 1, green: 1, blue: 1, alpha: 0.92),
    .paragraphStyle: para,
]
let s = NSAttributedString(string: dollar, attributes: attrs)
let textRect = CGRect(x: 300, y: 150, width: 424, height: 360)
s.draw(in: textRect)

NSGraphicsContext.restoreGraphicsState()

if let data = rep.representation(using: .png, properties: [:]) {
    try? data.write(to: URL(fileURLWithPath: outPath))
    print("wrote \(outPath)")
}
