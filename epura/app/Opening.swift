import CoreGraphics
import Foundation

/// Where the window opens. Decided before it exists, so it never appears in one
/// place and then jumps to another. No SwiftUI, so the tests can compile this.
enum Opening {
  static let ideal = CGSize(width: 1160, height: 800)
  static let least = CGSize(width: 940, height: 600)

  /// Where it was left, as long as you could still grab it there. A display that
  /// was unplugged, or a smaller one, brings it back into view. `screens` are
  /// the usable parts, without the menu bar and Dock, the main one first.
  static func frame(_ saved: CGRect?, screens: [CGRect]) -> CGRect {
    guard let main = screens.first, main.width > 0, main.height > 0 else {
      return saved ?? CGRect(origin: .zero, size: ideal)
    }
    guard let saved, saved.width >= 200, saved.height >= 200 else { return centered(ideal, main) }
    // The strip you'd drag it by.
    let bar = CGRect(x: saved.minX, y: saved.maxY - 40, width: saved.width, height: 40)
    let seen = screens.map { screen -> CGFloat in
      let part = screen.intersection(bar)
      return part.isNull || part.height < 20 ? 0 : part.width
    }
    guard let most = seen.max(), most >= 160, let index = seen.firstIndex(of: most) else {
      return centered(saved.size, main)
    }
    let screen = screens[index]
    guard saved.width > screen.width || saved.height > screen.height else { return saved }
    return centered(saved.size, screen)
  }

  private static func centered(_ size: CGSize, _ screen: CGRect) -> CGRect {
    let width = min(max(size.width, least.width), screen.width)
    let height = min(max(size.height, least.height), screen.height)
    return CGRect(
      x: (screen.midX - width / 2).rounded(), y: (screen.midY - height / 2).rounded(),
      width: width, height: height)
  }

  /// AppKit keeps a frame as "x y width height" and then the screen's.
  static func read(_ text: String?) -> CGRect? {
    let parts = (text ?? "").split(separator: " ").compactMap { Double($0) }
    guard parts.count >= 4, parts.allSatisfy(\.isFinite) else { return nil }
    return CGRect(x: parts[0], y: parts[1], width: parts[2], height: parts[3])
  }

  static func write(_ frame: CGRect, screen: CGRect) -> String {
    [frame, screen].flatMap { [$0.minX, $0.minY, $0.width, $0.height] }
      .map { String(Int($0.rounded())) }.joined(separator: " ") + " "
  }
}
