import AppKit

let bundle = URL(fileURLWithPath: CommandLine.arguments[1])
let home = CommandLine.arguments[2]
let config = NSWorkspace.OpenConfiguration()
config.createsNewApplicationInstance = true
config.addsToRecentItems = false
config.environment = ["HOME": home, "CFFIXED_USER_HOME": home, "XDG_STATE_HOME": home + "/state",
                      "PATH": "/usr/bin:/bin:/usr/sbin:/sbin"]
let previous = Set(NSWorkspace.shared.runningApplications.map { $0.processIdentifier })
NSWorkspace.shared.openApplication(at: bundle, configuration: config) { running, error in
  guard let app = running, !previous.contains(app.processIdentifier),
        app.bundleURL?.standardizedFileURL.path == bundle.standardizedFileURL.path else {
    fputs("Could not launch the test copy: \(String(describing: error))\n", stderr)
    exit(1)
  }
  let pid = Int(app.processIdentifier)
  DispatchQueue.global().async {
    var visible = false
    for _ in 0..<100 {
      let windows = CGWindowListCopyWindowInfo([.optionAll, .excludeDesktopElements],
                                               kCGNullWindowID) as? [[String: Any]] ?? []
      for window in windows where window[kCGWindowOwnerPID as String] as? Int == pid {
        if window[kCGWindowIsOnscreen as String] as? Bool == true,
           let bounds = window[kCGWindowBounds as String] as? [String: NSNumber],
           (bounds["Width"]?.doubleValue ?? 0) > 600, (bounds["Height"]?.doubleValue ?? 0) > 400 {
          visible = true
        }
      }
      if visible { break }
      Thread.sleep(forTimeInterval: 0.25)
    }
    app.terminate()
    func exited() -> Bool { kill(pid_t(pid), 0) == -1 && errno == ESRCH }
    for _ in 0..<50 where !exited() {
      Thread.sleep(forTimeInterval: 0.1)
    }
    if !visible { fputs("Epura did not display its main window.\n", stderr) }
    if !exited() { fputs("Test instance did not quit.\n", stderr) }
    exit(visible && exited() ? 0 : 1)
  }
}
RunLoop.main.run()
