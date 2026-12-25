import SwiftUI

struct SettingsWindow: View {
  var body: some View {
    TabView {
      GeneralSettings().tabItem { Label("General", systemImage: "gearshape") }
      ExclusionSettings().tabItem { Label("Exclusions", systemImage: "eye.slash") }
      AISettings().tabItem { Label("AI Labels", systemImage: "tag") }
    }.frame(width: 480)
  }
}

struct GeneralSettings: View {
  @AppStorage(Defaults.minimum) private var minimum = 20
  @AppStorage(Defaults.large) private var large = 200
  @AppStorage(Defaults.duplicate) private var duplicate = 50
  @AppStorage("deleteCachesDirectly") private var direct = false
  @AppStorage(Defaults.hidden) private var hidden = false
  @AppStorage(Defaults.apps) private var apps = false
  @AppStorage(Defaults.drives) private var drives = false
  @State private var every = "off"
  @State private var known = false
  @State private var problem = ""

  var body: some View {
    Form {
      Section("Reminder") {
        Picker("Tell me how full the disk is", selection: $every) {
          Text("Never").tag("off")
          Text("Every week").tag("week")
          Text("Every month").tag("month")
        }.disabled(!known)
        if !problem.isEmpty { Text(problem).foregroundStyle(.red) }
      }
      Section("What Clean Up lists") {
        Picker("Folders", selection: $minimum) { sizes([5, 20, 50, 100, 500]) }
        Picker("Large files", selection: $large) { sizes([100, 200, 500, 1000, 5000]) }
        Picker("Duplicate files", selection: $duplicate) { sizes([10, 50, 100, 500]) }
      }
      Section {
        Toggle("Hidden folders", isOn: $hidden)
        Toggle("Folders that apps manage", isOn: $apps)
        Toggle("External drives", isOn: $drives)
      } header: {
        Text("Also look for projects in")
      } footer: {
        Text("Epura only shows what it finds there. It never removes anything from these places.")
          .foregroundStyle(.secondary)
      }
      Section {
        Toggle("Delete caches right away instead of using the Trash", isOn: $direct)
      }
    }
    .formStyle(.grouped).fixedSize(horizontal: false, vertical: true)
    .task {
      guard let report = try? await Engine.report(Request("reminders")) else { return }
      every =
        report.summary.contains("week")
        ? "week" : report.summary.contains("month") ? "month" : "off"
      // Let the picker take that value before its changes mean anything.
      DispatchQueue.main.async { known = true }
    }
    .onChange(of: every) { value in
      guard known else { return }
      Task {
        do {
          try await Engine.change(Request("reminders", ["value": value]))
          problem = ""
        } catch { problem = error.localizedDescription }
      }
    }
  }

  private func sizes(_ values: [Int]) -> some View {
    ForEach(values, id: \.self) { value in
      Text("From \(size(Int64(value) * 1_000_000))").tag(value)
    }
  }
}

struct ExclusionSettings: View {
  @State private var rules: [Finding] = []
  @State private var chosen: String?
  @State private var pattern = ""
  @State private var problem = ""

  var body: some View {
    VStack(alignment: .leading, spacing: 12) {
      Text("Epura never lists or touches these.").foregroundStyle(.secondary)
      List(rules, selection: $chosen) { rule in
        Text(rule.name).lineLimit(1).truncationMode(.middle).tag(rule.id)
      }
      .listStyle(.bordered(alternatesRowBackgrounds: true)).frame(height: 190)
      .overlay { if rules.isEmpty { Text("No exclusions").foregroundStyle(.secondary) } }
      HStack {
        TextField("Path or pattern, like ~/Projects/*/data", text: $pattern)
          .textFieldStyle(.roundedBorder).onSubmit { add(pattern) }
        Button("Add") { add(pattern) }.disabled(pattern.isEmpty)
        Button("Choose…") {
          let panel = NSOpenPanel()
          panel.canChooseDirectories = true
          if panel.runModal() == .OK, let url = panel.url { add(url.path) }
        }
        Button("Remove") {
          guard let rule = rules.first(where: { $0.id == chosen }) else { return }
          change(Request("ignore"), rule.name)
        }.disabled(chosen == nil)
      }
      if !problem.isEmpty { Text(problem).foregroundStyle(.red) }
    }
    .padding(20).task { await load() }
  }

  private func load() async {
    rules = (try? await Engine.report(Request("ignore")).rows) ?? []
  }

  private func add(_ path: String) {
    guard !path.isEmpty else { return }
    change(Request("ignore", ["value": path]), path)
    pattern = ""
  }

  private func change(_ request: Request, _ path: String) {
    Task {
      do {
        try await Engine.change(request, only: path)
        problem = ""
      } catch { problem = error.localizedDescription }
      await load()
    }
  }
}

struct AISettings: View {
  @AppStorage(Defaults.ai) private var on = false
  @State private var provider = "off"
  @State private var url = "http://localhost:11434/v1"
  @State private var model = ""
  @State private var key = ""
  @State private var current = ""
  @State private var problem = ""

  var body: some View {
    Form {
      Section {
        Toggle("Name unknown folders with AI", isOn: $on)
      } footer: {
        Text(
          "The provider gets folder paths and sizes. What’s inside your files never leaves this Mac."
        )
        .foregroundStyle(.secondary)
      }
      Section(
        current.isEmpty || current.contains("knowledge base only")
          ? "Provider: not set up" : current
      ) {
        Picker("Use", selection: $provider) {
          Text("None").tag("off")
          Text("A server on this Mac").tag("local")
          Text("Groq").tag("groq")
          Text("Google Gemini").tag("gemini")
        }
        if provider == "local" {
          TextField("Server", text: $url)
          TextField("Model", text: $model)
        } else if provider != "off" {
          SecureField("API key", text: $key)
        }
        HStack {
          if !problem.isEmpty { Text(problem).foregroundStyle(.red) }
          Spacer()
          Button("Save") { save() }
        }
      }
    }
    .formStyle(.grouped).fixedSize(horizontal: false, vertical: true)
    .task { await load() }
  }

  private func load() async {
    current = (try? await Engine.report(Request("setup", ["value": "off"])).summary) ?? ""
  }

  private func save() {
    let values = ["value": provider, "url": url, "model": model, "secret": key]
    Task {
      do {
        try await Engine.change(Request("setup", values))
        problem = ""
        key = ""
      } catch { problem = error.localizedDescription }
      await load()
    }
  }
}
