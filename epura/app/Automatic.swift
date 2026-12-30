import SwiftUI
import UserNotifications

/// What Epura may do on its own, as the engine keeps it.
struct Care: Decodable {
  struct Settings: Decodable, Equatable {
    var sort = false
    var wait = 3600
    var keep_free: Int64 = 0
    var trash_days = 0
    var leftovers = false
    var tell = true
  }
  struct Event: Decodable, Identifiable {
    let title, body, place: String
    let when: Double
    var id: String { "\(when)\(title)" }
  }
  var settings = Settings()
  var done: [Event] = []
  var problems: [String: String] = [:]

  static func load() async throws -> Care {
    let report = try await Engine.report(Request("automatic"))
    return try JSONDecoder().decode(Care.self, from: Data(report.summary.utf8))
  }

  @ViewBuilder static func waits(_ now: Int) -> some View {
    Text("Right away").tag(0)
    Text("After an hour").tag(3600)
    Text("After a day").tag(86400)
    Text("After a week").tag(604800)
    if ![0, 3600, 86400, 604800].contains(now) {
      Text("After \(now / 3600) hours").tag(now)  // set by hand in the file
    }
  }
}

/// Notifications, from the hourly run and back into the window.
enum Notices {
  struct Notice: Decodable {
    let title, body, place, undo: String
  }

  static func ask() {
    let center = UNUserNotificationCenter.current()
    center.requestAuthorization(options: [.alert]) { _, _ in }
  }

  static func ready() {
    let undo = UNNotificationAction(identifier: "undo", title: "Undo")
    let show = UNNotificationAction(identifier: "show", title: "Show", options: [.foreground])
    UNUserNotificationCenter.current().setNotificationCategories([
      UNNotificationCategory(identifier: "undo", actions: [undo, show], intentIdentifiers: []),
      UNNotificationCategory(identifier: "show", actions: [show], intentIdentifiers: []),
    ])
  }

  /// The hourly run: do what's turned on, say what was done, and leave.
  static func run() throws {
    let request = Request("automatic run")
    let data = try Engine.run(Process(), try request.data(), request.mode) { _ in }
    let summary = try JSONDecoder().decode(Report.self, from: data).summary
    let notices = try JSONDecoder().decode([Notice].self, from: Data(summary.utf8))
    guard !notices.isEmpty else { return }
    ready()
    let center = UNUserNotificationCenter.current()
    let wait = DispatchGroup()
    for notice in notices {
      let content = UNMutableNotificationContent()
      content.title = notice.title
      content.body = notice.body
      content.categoryIdentifier = notice.undo.isEmpty ? "show" : "undo"
      content.userInfo = ["place": notice.place, "undo": notice.undo]
      wait.enter()
      center.add(
        UNNotificationRequest(identifier: UUID().uuidString, content: content, trigger: nil)
      ) { _ in wait.leave() }
    }
    _ = wait.wait(timeout: .now() + 5)
  }
}

final class Delegate: NSObject, NSApplicationDelegate, UNUserNotificationCenterDelegate {
  weak var app: AppModel?
  private var waiting: [() -> Void] = []
  private var kept = Date.distantPast  // when you last chose to keep going

  func applicationWillFinishLaunching(_ notification: Notification) {
    // One window, so no tabs and none of their menu items.
    NSWindow.allowsAutomaticWindowTabbing = false
  }

  func applicationDidFinishLaunching(_ notification: Notification) {
    UNUserNotificationCenter.current().delegate = self
    Notices.ready()
  }

  /// Quitting would drop what's still waiting, so it asks first.
  func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
    let left = MainActor.assumeIsolated { app?.unfinished ?? 0 }
    guard left > 0 else { return .terminateNow }
    // Closing the window asks to quit twice, and one answer is enough.
    if Date().timeIntervalSince(kept) < 1 { return .terminateCancel }
    let main = sender.windows.first { $0.frameAutosaveName == WindowPlace.name }
    let frame = main?.frame
    let alert = NSAlert()
    alert.messageText = "Epura is still working"
    alert.informativeText =
      "\(plural(left, "item")) \(left == 1 ? "isn’t" : "aren’t") done yet. If you quit, what hasn’t started stays where it is."
    alert.addButton(withTitle: "Keep Going")
    alert.addButton(withTitle: "Quit")
    guard alert.runModal() == .alertFirstButtonReturn else { return .terminateNow }
    kept = Date()
    // Asked because the window was closed: without it, there'd be nothing to see.
    DispatchQueue.main.async {
      guard let main, let frame, !main.isVisible else { return }
      main.makeKeyAndOrderFront(nil)
      main.setFrame(frame, display: true)  // SwiftUI would show it at its smallest
    }
    return .terminateCancel
  }

  func applicationWillTerminate(_ notification: Notification) { Engine.stopLooking() }

  func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { true }

  @MainActor func attach(_ app: AppModel) {
    self.app = app
    waiting.forEach { $0() }
    waiting = []
  }

  func userNotificationCenter(
    _ center: UNUserNotificationCenter, didReceive response: UNNotificationResponse,
    withCompletionHandler finish: @escaping () -> Void
  ) {
    let info = response.notification.request.content.userInfo
    let batch = info["undo"] as? String ?? ""
    let place = Place(rawValue: info["place"] as? String ?? "") ?? .overview
    let undo = response.actionIdentifier == "undo"
    Task { @MainActor in
      let act = { [weak self] in
        guard let app = self?.app else { return }
        app.sortingShown = place == .downloads
        app.go(place)
        if undo && !batch.isEmpty { app.undo(batch) }
      }
      // Clicked while Epura wasn't open: the window comes first.
      if self.app == nil { self.waiting.append { act() } } else { act() }
      finish()
    }
  }

  func userNotificationCenter(
    _ center: UNUserNotificationCenter, willPresent notification: UNNotification,
    withCompletionHandler show: @escaping (UNNotificationPresentationOptions) -> Void
  ) { show([.banner, .list]) }
}
