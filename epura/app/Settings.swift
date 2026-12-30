import SwiftUI

struct SettingsWindow: View {
  var body: some View {
    TabView {
      GeneralSettings().tabItem { Label("General", systemImage: "gearshape") }
      AutomaticSettings().tabItem { Label("Automatic", systemImage: "clock.arrow.2.circlepath") }
      ExclusionSettings().tabItem { Label("Exclusions", systemImage: "eye.slash") }
      AISettings().tabItem { Label("AI", systemImage: "sparkle.magnifyingglass") }
    }.frame(width: 500)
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
          .foregroundStyle(.secondary).multilineTextAlignment(.leading)
          .frame(maxWidth: .infinity, alignment: .leading)
      }
      Section {
        Toggle("Delete caches right away instead of using the Trash", isOn: $direct)
      }
    }
    .formStyle(.grouped).fixedSize(horizontal: false, vertical: true)
    .task {
      await load()
    }
    .onChange(of: every) { value in
      guard known else { return }
      Task {
        do {
          try await Engine.change(Request("reminders", ["value": value]))
          problem = ""
        } catch {
          // Show what's really set, not what was asked for.
          await load()
          problem = error.localizedDescription
        }
      }
    }
  }

  private func load() async {
    known = false
    do {
      let summary = try await Engine.report(Request("reminders")).summary
      every = summary.contains("week") ? "week" : summary.contains("month") ? "month" : "off"
      // Let the picker take that value before its changes mean anything.
      DispatchQueue.main.async { known = true }
    } catch { problem = error.localizedDescription }
  }

  private func sizes(_ values: [Int]) -> some View {
    ForEach(values, id: \.self) { value in
      Text("From \(size(Int64(value) * 1_000_000))").tag(value)
    }
  }
}

/// Everything Epura may do by itself. All of it starts off.
struct AutomaticSettings: View {
  @State private var care: Care?
  @State private var problem = ""

  private func pick<T>(_ key: String, _ value: T) -> Binding<T> {
    Binding(get: { value }, set: { change([key: $0]) })
  }

  var body: some View {
    let now = care?.settings ?? Care.Settings()
    Form {
      Section("Downloads") {
        Picker(
          "Sort new files",
          selection: Binding(
            get: { now.sort ? now.wait : -1 },
            set: { change($0 < 0 ? ["sort": false] : ["sort": true, "wait": $0]) })
        ) {
          Text("Never").tag(-1)
          Care.waits(now.sort ? now.wait : 0)
        }
      }
      Section("Free space") {
        Picker(selection: pick("keep_free", now.keep_free)) {
          Text("Off").tag(Int64(0))
          ForEach([5, 10, 20, 50, 100], id: \.self) { gb in
            Text("\(gb) GB free").tag(Int64(gb) * 1_000_000_000)
          }
          if now.keep_free > 0 && ![5, 10, 20, 50, 100].contains(now.keep_free / 1_000_000_000) {
            Text("\(size(now.keep_free)) free").tag(now.keep_free)
          }
        } label: {
          Text("Keep at least")
          Text("Deletes only caches that apps make again")
        }
        Picker(selection: pick("trash_days", now.trash_days)) {
          Text("Never").tag(0)
          ForEach([7, 14, 30, 60, 90], id: \.self) { Text("After \($0) days").tag($0) }
          if now.trash_days > 0 && ![7, 14, 30, 60, 90].contains(now.trash_days) {
            Text("After \(now.trash_days) days").tag(now.trash_days)
          }
        } label: {
          Text("Empty from the Trash")
          Text("Only things Epura put there from now on")
        }
      }
      Section("Apps") {
        Toggle(isOn: pick("leftovers", now.leftovers)) {
          Text("When I remove an app")
          Text("Offer to clear what it leaves behind")
        }
      }
      Section("Tell me") {
        Toggle(isOn: pick("tell", now.tell)) {
          Text("When something was done")
          Text("With Undo, where it can be undone")
        }
      }
      let troubles = (problem.isEmpty ? [] : [problem]) + (care?.problems.values.sorted() ?? [])
      if !troubles.isEmpty {
        Section("Needs your help") {
          ForEach(troubles, id: \.self) { Text($0).foregroundStyle(Color.look) }
        }
      }
      if let done = care?.done, !done.isEmpty {
        Section("Done lately") {
          ForEach(done.prefix(5)) { event in
            LabeledContent {
              Text(ago(Date(timeIntervalSince1970: event.when)))
            } label: {
              Text(event.title)
              Text(event.body)
            }
          }
        }
      }
    }
    .formStyle(.grouped).fixedSize(horizontal: false, vertical: true).disabled(care == nil)
    .task { await load() }
  }

  private func load() async {
    do { care = try await Care.load() } catch { problem = error.localizedDescription }
  }

  private func change(_ values: [String: Any]) {
    // Something was turned on, so there will be something to tell.
    let on = ["sort", "leftovers", "tell"].contains { values[$0] as? Bool == true }
      || (values["keep_free"] as? Int64 ?? 0) > 0 || (values["trash_days"] as? Int ?? 0) > 0
    if on { Notices.ask() }
    Task {
      do {
        try await Engine.change(Request("automatic", ["set": values]))
        problem = ""
      } catch { problem = error.localizedDescription }
      await load()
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
      Text("Epura never touches these, or a folder that holds one of them.")
        .foregroundStyle(.secondary)
      List(rules, selection: $chosen) { rule in
        Text(rule.name).lineLimit(1).truncationMode(.middle).tag(rule.id)
      }
      .listStyle(.bordered(alternatesRowBackgrounds: true)).frame(height: 190)
      .overlay { if rules.isEmpty { Text("No exclusions").foregroundStyle(.secondary) } }
      HStack {
        TextField("Path or pattern, like ~/Projects/*/data", text: $pattern)
          .textFieldStyle(.roundedBorder).onSubmit { add(pattern) }
        Button("Add") { add(pattern) }
          .disabled(pattern.trimmingCharacters(in: .whitespaces).isEmpty)
        Button("Choose") {
          let panel = NSOpenPanel()
          panel.canChooseDirectories = true
          if panel.runModal() == .OK, let url = panel.url { add(url.path) }
        }
        Button("Remove") {
          guard let rule = rules.first(where: { $0.id == chosen }) else { return }
          change(Request("ignore"), rule.name)
        }.disabled(chosen == nil)
      }
      .buttonStyle(Raised())
      if !problem.isEmpty { Text(problem).foregroundStyle(.red) }
    }
    .padding(20).task { await load() }
  }

  private func load() async {
    rules = (try? await Engine.report(Request("ignore")).rows) ?? []
  }

  private func add(_ path: String) {
    let path = path.trimmingCharacters(in: .whitespaces)
    guard !path.isEmpty else { return }
    change(Request("ignore", ["value": path]), path)
  }

  private func change(_ request: Request, _ path: String) {
    Task {
      do {
        try await Engine.change(request, only: path)
        problem = ""
        NotificationCenter.default.post(name: .exclusions, object: nil)
        if pattern.trimmingCharacters(in: .whitespaces) == path { pattern = "" }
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
  @State private var saved: Choice?
  @State private var problem = ""

  /// What's saved now, as the engine tells it. Never the key itself.
  private struct Choice: Decodable {
    let provider, url, model: String
    let saved, works: Bool
  }
  private static let names = ["local": "A server on this Mac", "groq": "Groq", "gemini": "Google Gemini"]

  private var title: String {
    guard let saved, let name = Self.names[saved.provider] else { return "Provider: not set up" }
    guard saved.works else {
      return "Provider: \(name), " + (saved.provider == "local" ? "not answering" : "no key")
    }
    return "Provider: \(name)" + (saved.model.isEmpty ? "" : ", \(saved.model)")
  }

  /// Saving what's there already could only lose something.
  private var changed: Bool {
    guard let saved else { return false }
    if provider != saved.provider { return provider == "off" || provider == "local" || !key.isEmpty }
    return provider == "local" ? url != saved.url || model != saved.model : !key.isEmpty
  }

  var body: some View {
    Form {
      Section {
        Toggle("Name unknown folders with AI", isOn: $on)
      } footer: {
        Text(
          "The provider gets folder paths and sizes. What’s inside your files never leaves this Mac."
        )
        .foregroundStyle(.secondary).multilineTextAlignment(.leading)
        .frame(maxWidth: .infinity, alignment: .leading)
      }
      Section(title) {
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
          SecureField(
            "API key", text: $key,
            prompt: Text(saved?.provider == provider && saved?.saved == true ? "Saved" : ""))
        }
        HStack {
          if !problem.isEmpty { Text(problem).foregroundStyle(.red) }
          Spacer()
          Button("Save") { save() }.buttonStyle(Raised()).disabled(!changed)
        }
      }
    }
    .formStyle(.grouped).fixedSize(horizontal: false, vertical: true)
    .task { await load() }
  }

  private func load() async {
    do {
      let summary = try await Engine.report(Request("setup", ["value": "off"])).summary
      let now = try JSONDecoder().decode(Choice.self, from: Data(summary.utf8))
      provider = now.provider
      if !now.url.isEmpty { url = now.url }
      if now.provider == "local" { model = now.model }
      saved = now
    } catch { problem = error.localizedDescription }
  }

  private func save() {
    let values = ["value": provider, "url": url, "model": model, "secret": key]
    Task {
      do {
        try await Engine.change(Request("setup", values))
        problem = ""
        key = ""
        await load()
      } catch { problem = error.localizedDescription }
    }
  }
}
