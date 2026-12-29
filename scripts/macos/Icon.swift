// Vector artwork for the macOS document and checkmark icon, rendered at each Finder scale.
import AppKit

let folder = URL(fileURLWithPath: CommandLine.arguments[1])
for size in [16, 32, 128, 256, 512] {
    for scale in [1, 2] {
        let n = size * scale
        let image = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: n, pixelsHigh: n,
                                     bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true,
                                     isPlanar: false, colorSpaceName: .deviceRGB,
                                     bytesPerRow: 0, bitsPerPixel: 0)!
        let context = NSGraphicsContext(bitmapImageRep: image)!
        NSGraphicsContext.saveGraphicsState()
        NSGraphicsContext.current = context
        let factor = CGFloat(n) / 1024
        context.cgContext.scaleBy(x: factor, y: factor)
        let deep = NSColor(srgbRed: 0.04, green: 0.19, blue: 0.33, alpha: 1)
        let blue = NSColor(srgbRed: 0.08, green: 0.42, blue: 0.65, alpha: 1)
        let base = NSBezierPath(roundedRect: NSRect(x: 92, y: 92, width: 840, height: 840),
                                xRadius: 186, yRadius: 186)
        NSGradient(starting: deep, ending: blue)!.draw(in: base, angle: 65)
        NSColor.white.setFill()
        NSBezierPath(roundedRect: NSRect(x: 278, y: 236, width: 438, height: 568),
                     xRadius: 45, yRadius: 45).fill()
        blue.setFill()
        for (i, length) in [140, 286, 222].enumerated() {
            NSBezierPath(roundedRect: NSRect(x: 352, y: 660-i*95, width: length, height: 44),
                         xRadius: 22, yRadius: 22).fill()
        }
        NSColor(srgbRed: 0.26, green: 0.91, blue: 0.72, alpha: 1).setFill()
        NSBezierPath(ovalIn: NSRect(x: 485, y: 183, width: 326, height: 326)).fill()
        let check = NSBezierPath()
        check.move(to: NSPoint(x: 568, y: 347))
        check.line(to: NSPoint(x: 624, y: 291))
        check.line(to: NSPoint(x: 731, y: 400))
        check.lineWidth = 42
        check.lineJoinStyle = .round
        check.lineCapStyle = .round
        deep.setStroke()
        check.stroke()
        NSGraphicsContext.restoreGraphicsState()
        let name = "icon_\(size)x\(size)" + (scale == 2 ? "@2x" : "") + ".png"
        try image.representation(using: .png, properties: [:])!.write(to: folder.appendingPathComponent(name))
    }
}
