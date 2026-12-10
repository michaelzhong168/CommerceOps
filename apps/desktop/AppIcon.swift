import AppKit

let output = URL(fileURLWithPath: CommandLine.arguments[1], isDirectory: true)
for points in [16, 32, 128, 256, 512] {
    for scale in [1, 2] {
        let size = points * scale
        let bitmap = NSBitmapImageRep(
            bitmapDataPlanes: nil, pixelsWide: size, pixelsHigh: size, bitsPerSample: 8,
            samplesPerPixel: 4, hasAlpha: true, isPlanar: false, colorSpaceName: .deviceRGB,
            bytesPerRow: 0, bitsPerPixel: 0
        )!
        NSGraphicsContext.saveGraphicsState()
        NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: bitmap)
        let transform = NSAffineTransform()
        transform.scale(by: CGFloat(size) / 1024)
        transform.concat()
        let tile = NSBezierPath(roundedRect: NSRect(x: 98, y: 98, width: 828, height: 828),
                                xRadius: 187, yRadius: 187)
        NSGradient(starting: NSColor(srgbRed: 0.58, green: 0.43, blue: 0.96, alpha: 1),
                   ending: NSColor(srgbRed: 0.33, green: 0.21, blue: 0.73, alpha: 1))!
            .draw(in: tile, angle: 260)
        let mark = NSBezierPath()
        func trace(_ coordinates: [(CGFloat, CGFloat)]) {
            guard let first = coordinates.first else { return }
            mark.move(to: NSPoint(x: first.0, y: first.1))
            for (x, y) in coordinates.dropFirst() { mark.line(to: NSPoint(x: x, y: y)) }
        }
        trace([(285, 480), (512, 620), (739, 480), (512, 340), (285, 480)])
        trace([(335, 350), (512, 240), (689, 350)])
        trace([(410, 633), (410, 750)])
        trace([(512, 672), (512, 798)])
        trace([(614, 633), (614, 750)])
        NSColor.white.setStroke()
        mark.lineWidth = 37
        mark.lineJoinStyle = .round
        mark.lineCapStyle = .round
        mark.stroke()
        NSGraphicsContext.restoreGraphicsState()
        let suffix = scale == 2 ? "@2x" : ""
        try bitmap.representation(using: .png, properties: [:])!
            .write(to: output.appendingPathComponent("icon_\(points)x\(points)\(suffix).png"))
    }
}
