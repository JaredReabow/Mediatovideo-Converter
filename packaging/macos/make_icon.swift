import AppKit

// Draw an original film frame and play symbol at each required icon size.
let output = URL(fileURLWithPath: CommandLine.arguments[1], isDirectory: true)
try FileManager.default.createDirectory(at: output, withIntermediateDirectories: true)
for size in [16, 32, 128, 256, 512] {
    for scale in [1, 2] {
        let pixels = size * scale
        let image = NSImage(size: NSSize(width: pixels, height: pixels), flipped: false) { rect in
            let scale = rect.width / 1024
            func bounds(_ x: CGFloat, _ y: CGFloat, _ w: CGFloat, _ h: CGFloat) -> NSRect {
                NSRect(x: x * scale, y: y * scale, width: w * scale, height: h * scale)
            }
            let tile = NSBezierPath(roundedRect: bounds(58, 58, 908, 908), xRadius: 190 * scale, yRadius: 190 * scale)
            NSGradient(starting: NSColor(srgbRed: 0.16, green: 0.28, blue: 0.41, alpha: 1),
                       ending: NSColor(srgbRed: 0.07, green: 0.10, blue: 0.15, alpha: 1))!.draw(in: tile, angle: -60)
            let frame = NSBezierPath(roundedRect: bounds(235, 315, 554, 394), xRadius: 53 * scale, yRadius: 53 * scale)
            NSColor(srgbRed: 0.30, green: 0.66, blue: 0.91, alpha: 1).setStroke()
            frame.lineWidth = 42 * scale
            frame.stroke()
            let triangle = NSBezierPath()
            triangle.move(to: NSPoint(x: 466 * scale, y: 405 * scale))
            triangle.line(to: NSPoint(x: 642 * scale, y: 512 * scale))
            triangle.line(to: NSPoint(x: 466 * scale, y: 619 * scale))
            triangle.close()
            NSColor(srgbRed: 0.99, green: 0.75, blue: 0.31, alpha: 1).setFill()
            triangle.fill()
            return true
        }
        guard let tiff = image.tiffRepresentation,
              let bitmap = NSBitmapImageRep(data: tiff),
              let png = bitmap.representation(using: .png, properties: [:]) else {
            fatalError("Could not render the icon")
        }
        let suffix = scale == 2 ? "@2x" : ""
        try png.write(to: output.appendingPathComponent("icon_\(size)x\(size)\(suffix).png"))
    }
}
