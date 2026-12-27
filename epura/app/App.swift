import SwiftUI

struct Workspace: View {
  @EnvironmentObject var app: AppModel

  var body: some View {
    NavigationSplitView {
      List(selection: $app.place) {
        Section {
          Entry(place: .overview, list: nil)
          Entry(place: .map, list: nil)
        }
        Section("Make Room") {
          Entry(place: .cleanup, list: app.cleanup)
          Entry(place: .downloads, list: app.downloads)
          Entry(place: .apps, list: nil)
          Entry(place: .compress, list: app.compress)
        }
        Section("Developer") {
          Entry(place: .models, list: app.models)
          Entry(place: .environments, list: app.projects)
          Entry(place: .projects, list: nil)
          Entry(place: .tools, list: app.tools)
        }
        Section {
          Entry(place: .history, list: nil)
          SettingsEntry()
        }
      }
      .listStyle(.sidebar).environment(\.defaultMinListRowHeight, 30)
      .navigationSplitViewColumnWidth(min: 244, ideal: 250, max: 300)
    } detail: {
      Detail()
    }
    .frame(
      minWidth: 940, idealWidth: 1080, maxWidth: .infinity,
      minHeight: 600, idealHeight: 760, maxHeight: .infinity
    )
    .confirmationDialog("Empty the Trash?", isPresented: $app.emptying) {
      Button("Empty Trash", role: .destructive) { app.empty() }
    } message: {
      let bin = app.trash.rows.first
      Text(
        "This erases everything in the Trash"
          + (bin.map { $0.part > 0 ? " (\(plural(Int($0.part), "item")), \(size($0.size)))" : "" } ?? "")
          + ", including things Epura didn’t put there. You can’t undo it."
      )
    }
    .onAppear {
      app.start()
      // With keyboard navigation on, the window would open with a ring around
      // the first control in it. Tab still starts there.
      DispatchQueue.main.async {
        guard let window = NSApp.windows.first(where: { $0.isVisible && $0.canBecomeMain }) else {
          return
        }
        window.makeFirstResponder(nil)
        Self.place(window)
      }
    }
  }

  /// SwiftUI opens the window at its smallest. Open it at a comfortable size,
  /// then wherever it was left.
  private static func place(_ window: NSWindow) {
    let name = "EpuraMain"
    if !window.setFrameUsingName(name), let room = window.screen?.visibleFrame {
      let size = NSSize(width: min(1160, room.width - 40), height: min(800, room.height - 40))
      let corner = NSPoint(x: room.midX - size.width / 2, y: room.midY - size.height / 2)
      window.setFrame(NSRect(origin: corner, size: size), display: true)
    }
    window.setFrameAutosaveName(name)
  }
}

/// A place in the sidebar, with what it can free.
private struct Entry: View {
  let place: Place
  let list: ListModel?
  var body: some View {
    Group {
      if let list { Counted(place: place, list: list) } else { label }
    }.tag(place)
  }

  private var label: some View { Label(place.title, systemImage: place.icon) }

  private struct Counted: View {
    let place: Place
    @ObservedObject var list: ListModel
    var body: some View {
      let bytes = Way.bytes(place, list)
      HStack(spacing: 6) {
        Label(place.title, systemImage: place.icon).lineLimit(1)
        Spacer(minLength: 2)
        if bytes > 0 {
          Text(size(bytes)).font(.callout).foregroundStyle(.secondary).monospacedDigit().fixedSize()
        }
      }
    }
  }
}

/// Settings is a window of its own on a Mac, but people look for it here.
private struct SettingsEntry: View {
  var body: some View {
    if #available(macOS 14, *) {
      SettingsLink { label }.buttonStyle(.plain)
    } else {
      Button {
        NSApp.sendAction(Selector(("showSettingsWindow:")), to: nil, from: nil)
      } label: {
        label
      }.buttonStyle(.plain)
    }
  }
  private var label: some View {
    Label("Settings", systemImage: "slider.horizontal.3")
      .frame(maxWidth: .infinity, alignment: .leading).contentShape(Rectangle())
  }
}

struct Detail: View {
  @EnvironmentObject var app: AppModel
  var body: some View {
    let place = app.place ?? .overview
    GeometryReader { geo in
      screen(place).frame(width: geo.size.width, height: geo.size.height)
        .environment(\.room, Room(geo.size.width))
    }
    .id(place).transition(.opacity)
    .background(Color.page.ignoresSafeArea())
    .overlay(alignment: .bottom) {
      if place != .history { Emptied(trash: app.trash) }
    }
    .navigationTitle(place.title)
    .onAppear { app.arrive(place) }
    .onChange(of: place) { app.arrive($0) }
    .toolbar { tools(place) }
    .modifier(Search(list: app.list(place)))
  }

  @ViewBuilder private func screen(_ place: Place) -> some View {
    switch place {
    case .overview:
      OverviewScreen(
        map: app.map, cleanup: app.cleanup, history: app.history, compress: app.compress,
        downloads: app.downloads, models: app.models, projects: app.projects)
    case .map: MapScreen(model: app.map, item: app.item)
    case .cleanup: CleanUpScreen(list: app.cleanup)
    case .downloads: DownloadsScreen(
        list: app.downloads, sorting: app.sorting, moves: app.moves)
    case .apps: AppsScreen(list: app.apps)
    case .projects: ProjectsScreen(list: app.projects)
    case .models: ModelsScreen(list: app.models)
    case .environments: EnvironmentsScreen(list: app.projects)
    case .tools: ToolsScreen(list: app.tools)
    case .compress: CompressScreen(list: app.compress, history: app.history)
    case .history: HistoryScreen(list: app.history, trash: app.trash)
    }
  }

  @ToolbarContentBuilder private func tools(_ place: Place) -> some ToolbarContent {
    ToolbarItemGroup(placement: .navigation) {
      Button {
        app.back()
      } label: {
        Label("Back", systemImage: "chevron.left")
      }.disabled(app.past.isEmpty).help("Back (⌘[)")
      Button {
        app.forward()
      } label: {
        Label("Forward", systemImage: "chevron.right")
      }.disabled(app.ahead.isEmpty).help("Forward (⌘])")
    }
    ToolbarItemGroup {
      Button {
        app.refresh()
      } label: {
        Label("Scan Again", systemImage: "arrow.clockwise")
      }.help("Scan again (⌘R)")
    }
  }
}

/// How emptying the Trash is going, wherever it was asked for. History has a
/// place of its own for it; here it sits above the screen's own bar.
private struct Emptied: View {
  @ObservedObject var trash: ListModel
  var body: some View {
    if trash.applying || trash.outcome != nil {
      ActionBar(list: trash, items: [], verb: "") { _ in }.padding(.bottom, 58)
    }
  }
}

/// Only lists can be searched; the other screens have nothing to filter.
struct Search: ViewModifier {
  let list: ListModel?
  func body(content: Content) -> some View {
    if let list { Field(list: list, content: content) } else { content }
  }
  private struct Field<C: View>: View {
    @ObservedObject var list: ListModel
    let content: C
    var body: some View { content.searchable(text: $list.query, prompt: "Search") }
  }
}

struct EpuraApp: App {
  @StateObject private var app = AppModel()
  @NSApplicationDelegateAdaptor(Delegate.self) private var delegate
  var body: some Scene {
    Window("Epura", id: "main") {
      Workspace().environmentObject(app).onAppear { delegate.attach(app) }
    }
      .defaultSize(width: 1080, height: 760)
      // Otherwise the window takes its limits from the screen it shows, and can
      // shrink or stop resizing when that changes.
      .windowResizability(.contentMinSize)
      .commands {
        CommandGroup(replacing: .newItem) {
          Button("Scan Again") { app.refresh() }.keyboardShortcut("r")
          Button("Clean Up Another Folder…") { chooseFolder() }.keyboardShortcut("o")
          Button("Export List…") { app.export() }.keyboardShortcut("e")
            .disabled(app.list(app.place) == nil)
          Divider()
          Button("Empty Trash…") { app.askToEmpty() }
            .disabled(!app.trash.rows.contains(where: \.canSelect))
        }
        CommandGroup(after: .textEditing) {
          Button("Find") { find() }.keyboardShortcut("f").disabled(app.list(app.place) == nil)
        }
        CommandGroup(before: .sidebar) {
          Button("Back") { app.back() }.keyboardShortcut("[").disabled(app.past.isEmpty)
          Button("Forward") { app.forward() }.keyboardShortcut("]").disabled(app.ahead.isEmpty)
          Divider()
          ForEach(Place.allCases) { place in
            Button(place.title) { app.place = place }
              .keyboardShortcut(KeyEquivalent(place.key))
          }
          Divider()
        }
        CommandGroup(replacing: .help) {
          Link("Epura Help", destination: URL(string: "https://github.com/Ekaansh-Jain/disksage")!)
        }
      }
    Settings { SettingsWindow() }
  }

  private func chooseFolder() {
    let panel = NSOpenPanel()
    panel.canChooseDirectories = true
    panel.canChooseFiles = false
    guard panel.runModal() == .OK, let url = panel.url else { return }
    app.place = .cleanup
    app.cleanup.look(in: url.path)
  }

  /// The search field is in the toolbar, where ⌘F doesn't find it by itself.
  private func find() {
    let items = NSApp.keyWindow?.toolbar?.items ?? []
    items.compactMap { $0 as? NSSearchToolbarItem }.first?.beginSearchInteraction()
  }
}

@main enum Launcher {
  static func main() throws {
    let arguments = CommandLine.arguments
    if arguments.dropFirst().first == "--measure" { return try Measure.main() }
    // Exercise the installed window-to-engine path without opening a window or moving files.
    if arguments.count == 3 && arguments[1] == "--check-scan" {
      let request = Request("cleanup", ["root": arguments[2], "minimum": 1])
      let data = try Engine.run(Process(), try request.data(), request.mode) { _ in }
      _ = try JSONDecoder().decode(Report.self, from: data)
      return FileHandle.standardOutput.write(data)
    }
    if arguments.dropFirst().first == "--automatic" { return try Notices.run() }
    EpuraApp.main()
  }
}
