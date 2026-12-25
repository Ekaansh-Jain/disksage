import AppKit

for scale in [1, 2] {
  let bitmap = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: 640 * scale,
    pixelsHigh: 360 * scale, bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true,
    isPlanar: false, colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)!
  NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: bitmap)
  NSGraphicsContext.current!.cgContext.scaleBy(x: CGFloat(scale), y: CGFloat(scale))
  NSGradient(starting: NSColor(srgbRed: 0.99, green: 0.995, blue: 1, alpha: 1),
             ending: NSColor(srgbRed: 0.87, green: 0.93, blue: 0.98, alpha: 1))!
    .draw(in: NSRect(x: 0, y: 0, width: 640, height: 360), angle: -90)
  func label(_ title: String, _ y: CGFloat, _ size: CGFloat, _ weight: NSFont.Weight) {
    let text = NSAttributedString(string: title, attributes: [
      .font: NSFont.systemFont(ofSize: size, weight: weight),
      .foregroundColor: NSColor(srgbRed: 0.1, green: 0.19, blue: 0.32, alpha: 1)])
    text.draw(at: NSPoint(x: 320 - text.size().width / 2, y: y))
  }
  label("Install Epura", 290, 26, .semibold)
  label("Drag Epura to the Applications folder.", 261, 15, .regular)
  let arrow = NSBezierPath()
  arrow.lineWidth = 5
  arrow.lineCapStyle = .round
  arrow.lineJoinStyle = .round
  arrow.move(to: NSPoint(x: 283, y: 180))
  arrow.line(to: NSPoint(x: 357, y: 180))
  arrow.move(to: NSPoint(x: 340, y: 197))
  arrow.line(to: NSPoint(x: 357, y: 180))
  arrow.line(to: NSPoint(x: 340, y: 163))
  NSColor(srgbRed: 0.22, green: 0.43, blue: 0.69, alpha: 1).setStroke()
  arrow.stroke()
  NSGraphicsContext.current = nil
  let name = scale == 1 ? "install.png" : "install@2x.png"
  try bitmap.representation(using: .png, properties: [:])!.write(
    to: URL(fileURLWithPath: CommandLine.arguments[1]).appendingPathComponent(name))
}
