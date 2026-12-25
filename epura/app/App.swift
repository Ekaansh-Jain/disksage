import SwiftUI

struct Workspace: View {
  @EnvironmentObject var app: AppModel

  var body: some View {
    NavigationSplitView {
      List(selection: $app.place) {
        Section {
          entry(.overview)
          entry(.map)
        }
        Section("Make Room") {
          entry(.cleanup)
          entry(.downloads)
          entry(.compress)
        }
        Section("Developer") {
          entry(.models)
          entry(.environments)
          entry(.projects)
          entry(.tools)
        }
        Section { entry(.history) }
      }
      .listStyle(.sidebar).environment(\.defaultMinListRowHeight, 32)
      .navigationSplitViewColumnWidth(min: 180, ideal: 200, max: 250)
    } detail: {
      Detail()
    }
    .frame(
      minWidth: 940, idealWidth: 1080, maxWidth: .infinity,
      minHeight: 600, idealHeight: 760, maxHeight: .infinity
    )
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

  private func entry(_ place: Place) -> some View {
    // On the blue of a selected row a blue icon would disappear.
    let style = app.place == place ? AnyShapeStyle(.primary) : AnyShapeStyle(Color.accentColor)
    return Label {
      Text(place.title)
    } icon: {
      Image(systemName: place.icon).foregroundStyle(style)
    }.tag(place)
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
    .navigationTitle(place.title)
    .onAppear { app.arrive(place) }
    .onChange(of: place) { app.arrive($0) }
    .toolbar { tools(place) }
    .modifier(Search(list: app.list(place)))
  }

  @ViewBuilder private func screen(_ place: Place) -> some View {
    switch place {
    case .overview:
      OverviewScreen(map: app.map, cleanup: app.cleanup, history: app.history)
    case .map: MapScreen(model: app.map)
    case .cleanup: CleanUpScreen(list: app.cleanup)
    case .downloads: DownloadsScreen(list: app.downloads)
    case .projects: ProjectsScreen(list: app.projects)
    case .models: ModelsScreen(list: app.models)
    case .environments: EnvironmentsScreen(list: app.projects)
    case .tools: ToolsScreen(list: app.tools)
    case .compress: CompressScreen(list: app.compress)
    case .history: HistoryScreen(list: app.history)
    }
  }

  @ToolbarContentBuilder private func tools(_ place: Place) -> some ToolbarContent {
    if place == .map {
      ToolbarItem(placement: .navigation) { UpButton(model: app.map) }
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

struct UpButton: View {
  @ObservedObject var model: MapModel
  var body: some View {
    Button {
      model.up()
    } label: {
      Label("Back", systemImage: "chevron.left")
    }.disabled(model.focus == nil).keyboardShortcut("[").help("Out one folder (Esc)")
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
  var body: some Scene {
    Window("Epura", id: "main") { Workspace().environmentObject(app) }
      .defaultSize(width: 1080, height: 760)
      // Otherwise the window takes its limits from the screen it shows, and can
      // shrink or stop resizing when that changes.
      .windowResizability(.contentMinSize)
      .commands {
        CommandGroup(replacing: .newItem) {
          Button("Scan Again") { app.refresh() }.keyboardShortcut("r")
          Button("Clean Up Another Folder…") { chooseFolder() }.keyboardShortcut("o")
          Button("Export List…") { app.export() }.keyboardShortcut("e")
        }
        CommandGroup(before: .sidebar) {
          ForEach(Array(Place.allCases.enumerated()), id: \.element) { index, place in
            Button(place.title) { app.place = place }
              .keyboardShortcut(KeyEquivalent(Character("\((index + 1) % 10)")))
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
    app.cleanup.root = url.path
    app.cleanup.load()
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
    EpuraApp.main()
  }
}
