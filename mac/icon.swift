// Draws the app icon from the cockpit's own SVG: swift icon.swift icon.svg out.iconset
import AppKit

let args = CommandLine.arguments
guard args.count == 3, let mark = NSImage(contentsOfFile: args[1]) else { fatalError("usage: icon.swift icon.svg out.iconset") }
try FileManager.default.createDirectory(atPath: args[2], withIntermediateDirectories: true)
for size in [16, 32, 128, 256, 512] {
    for scale in [1, 2] {
        let px = size * scale
        let rep = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: px, pixelsHigh: px, bitsPerSample: 8, samplesPerPixel: 4,
                                   hasAlpha: true, isPlanar: false, colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)!
        NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: rep)
        let edge = CGFloat(px), inset = edge * 100 / 1024  // the margin of the macOS icon grid
        mark.draw(in: NSRect(x: inset, y: inset, width: edge - 2 * inset, height: edge - 2 * inset))
        NSGraphicsContext.current?.flushGraphics()
        let name = "icon_\(size)x\(size)\(scale == 2 ? "@2x" : "").png"
        try rep.representation(using: .png, properties: [:])!.write(to: URL(filePath: args[2]).appending(path: name))
    }
}
