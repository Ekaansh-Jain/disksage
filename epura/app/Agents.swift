import AppKit
import SwiftUI

extension Agent {
  @MainActor var icon: String {
    let names = tool == "codex" ? ["codex", "chatgpt"] : ["claude"]
    return names.lazy.compactMap(Icons.app).first ?? Icons.terminal
  }
}

@MainActor final class AgentsModel: ObservableObject {
  let list = ListModel("agents", ["agents"])  // what they deleted, with a way back
  let copies = ListModel("copies", ["copies"])  // copies of projects they made
  @Published private(set) var report: AgentsReport?
  @Published private(set) var work: [String: AgentWork] = [:]
  @Published private(set) var trouble = ""  // about the session that's open
  @Published private(set) var switching = false
  @Published var problem = ""
  @Published var focus: String? { didSet { if focus != oldValue { trouble = "" } } }
  private var read: [String: (Double, Date)] = [:]  // what `work` was read from, and when
  private var reading: Set<String> = []

  /// Nobody without an agent needs a screen about them.
  static let here = [".claude/projects", ".codex/sessions"].contains {
    FileManager.default.fileExists(atPath: NSHomeDirectory() + "/" + $0)
  }

  init() { take() }

  var waiting: Int { report?.sessions.filter { $0.state == "waiting" }.count ?? 0 }
  var focused: Agent? { focus.flatMap { id in report?.sessions.first { $0.id == id } } }

  func take() {
    guard let text = list.summaries["agents"],
      let next = try? JSONDecoder().decode(AgentsReport.self, from: Data(text.utf8))
    else { return }
    if next != report { withAnimation(.settle) { report = next } }
    look()
  }

  /// Reads what the open session did. Its log can be hundreds of megabytes, so
  /// only again when something happened, and not every few seconds.
  func look() {
    guard let agent = focused, !reading.contains(agent.id) else { return }
    if let (since, when) = read[agent.id], work[agent.id] != nil {
      let age = Date().timeIntervalSince(when)
      if since == agent.since && (!agent.live || age < 45) || age < 15 { return }
    }
    reading.insert(agent.id)
    Task {
      defer { reading.remove(agent.id) }
      do {
        let report = try await Engine.report(Request("agent", ["value": agent.id]))
        let next = try JSONDecoder().decode(AgentWork.self, from: Data(report.summary.utf8))
        read[agent.id] = (agent.since, Date())
        if work[agent.id] != next { withAnimation(.settle) { work[agent.id] = next } }
        if focus == agent.id { trouble = "" }
      } catch {
        if focus == agent.id, work[agent.id] == nil { trouble = error.localizedDescription }
      }
    }
  }

  func keep(_ on: Bool) {
    guard !switching else { return }
    switching = true
    problem = ""
    Task {
      do { try await Engine.change(Request("keeping", ["on": on])) } catch {
        problem = error.localizedDescription
      }
      list.load()
      switching = false
    }
  }
}

// MARK: - The screen

struct AgentsScreen: View {
  @EnvironmentObject var app: AppModel
  @ObservedObject var model: AgentsModel
  @ObservedObject var list: ListModel
  @ObservedObject var copies: ListModel
  @ObservedObject var health: Health
  @State private var all = false  // every earlier session
  @State private var stays = false  // the copies that can't go
  @State private var asking = false
  @State private var removing: [Finding] = []
  @State private var stopping: Load?
  @State private var showing: Agent?  // its changes, in a sheet
  private static let few = 6

  var body: some View {
    Group {
      if let report = model.report {
        content(report)
      } else if !list.problem.isEmpty {
        Nothing(
          symbol: "exclamationmark.triangle", title: "Epura couldn’t look", note: list.problem,
          button: "Try Again"
        ) { list.load() }
      } else {
        Scanning(title: "Looking for your agents", progress: Progress())
      }
    }
    .frame(maxWidth: .infinity, maxHeight: .infinity)
    .overlay(alignment: .bottom) {
      ActionBar(list: copies.applying || copies.outcome != nil ? copies : list, items: [], verb: "")
      { _ in }
    }
    .onExitCommand { model.focus = nil }
    .task {
      while !Task.isCancelled {
        if NSApp.isActive, !list.busy, !list.applying { list.load() }
        try? await Task.sleep(nanoseconds: 10_000_000_000)
      }
    }
    .onAppear {
      copies.expire()
      copies.appear()
    }
    .onChange(of: model.focus) { _ in model.look() }
    .sheet(item: $showing) { AgentChangesSheet(agent: $0) }
    .asks($removing) { items in
      Confirm(
        items: items,
        title: items.count == 1
          ? "Remove the copy “\(items[0].name)”?" : "Remove \(items.count) copies?",
        button: "Move to Trash",
        note:
          "Everything in \(items.count == 1 ? "it" : "them") is committed. The branch stays in the project, and History can put the folder back.",
        name: { $0.name }
      ) { items, _ in copies.apply(items) }
    }
    .stops($stopping, with: health)
    .confirmationDialog("Keep what agents delete?", isPresented: $asking) {
      Button("Turn On") { model.keep(true) }
    } message: {
      Text(terms)
    }
  }

  private var terms: String {
    let tools = model.report?.keeping.tools ?? []
    let names = tools.map(\.name).formatted(.list(type: .and))
    return
      "Before a command of \(names.isEmpty ? "an agent" : names) deletes files or throws away changes, Epura makes a copy. "
      + "It keeps copies for a week, up to 10 GB, and the agent works as before.\n\n"
      + "For this it adds a small script to the agent’s settings. Turning it off takes the script out again. "
      + "It can’t see what a program deletes by itself."
      + (tools.contains { $0.id == "codex" }
        ? "\n\nCodex asks you to approve the script once, under Settings › Hooks." : "")
  }

  @ViewBuilder private func content(_ report: AgentsReport) -> some View {
    let query = list.query
    let found = report.sessions.filter { agent in
      query.isEmpty
        || [agent.title, agent.project, agent.copy, agent.by].contains {
          $0.localizedCaseInsensitiveContains(query)
        }
    }
    let past = found.filter { !$0.live }
    if !AgentsModel.here && report.sessions.isEmpty {
      Nothing(
        symbol: "sparkles", title: "No coding agents here",
        note: "When you use Claude Code or Codex on this Mac, you’ll see what they’re doing here.")
    } else {
      WithPane(shows: model.focused != nil) {
        Page {
          if query.isEmpty { headline(report.sessions) }
          if !list.problem.isEmpty || !model.problem.isEmpty {
            Banner(
              title: "That didn’t work", note: model.problem.isEmpty ? list.problem : model.problem
            ) {
              Image(systemName: "exclamationmark.triangle").foregroundStyle(Color.look)
            }
          }
          // One list for all that run, those that need you on top. Each row says which it is.
          section(
            "Now",
            ["waiting", "working", "open"].flatMap { state in found.filter { $0.state == state } })
          if query.isEmpty { deleted(report) }
          section("Finished", all || !query.isEmpty ? past : Array(past.prefix(Self.few))) {
            if past.count > Self.few && query.isEmpty {
              Button(all ? "Show Fewer" : "Show All \(past.count)") {
                withAnimation(.settle) { all.toggle() }
              }.buttonStyle(Raised())
            }
          }
          if found.isEmpty {
            Nothing(
              symbol: query.isEmpty ? "sparkles" : "magnifyingglass",
              title: query.isEmpty
                ? "No sessions in the last two weeks" : "Nothing called “\(query)”"
            ).frame(minHeight: 200)
          }
          if query.isEmpty { leftovers }
        }
      } side: {
        if let agent = model.focused { pane(agent) }
      }
    }
  }

  private func headline(_ all: [Agent]) -> some View {
    let waiting = all.filter { $0.state == "waiting" }.count
    let working = all.filter { $0.state == "working" }.count
    let open = all.filter { $0.state == "open" }.count
    let title =
      waiting > 0
      ? "\(plural(waiting, "agent")) \(waiting == 1 ? "needs" : "need") you"
      : working > 0 ? "\(plural(working, "agent")) working" : "No agent is working"
    var note: [String] = []
    if waiting > 0 && working > 0 { note.append("\(working) working") }
    if open > 0 {
      note.append(
        waiting + working > 0 ? "\(open) open" : "\(open) open, waiting for your next message")
    }
    return Headline(
      title,
      note: note.isEmpty
        ? "Claude Code and Codex on this Mac, from the last two weeks."
        : sentence(note.joined(separator: ", ")) + ".")
  }

  @ViewBuilder private func section(
    _ title: String, _ agents: [Agent], @ViewBuilder trailing: () -> some View = { EmptyView() }
  ) -> some View {
    if !agents.isEmpty {
      VStack(alignment: .leading, spacing: 10) {
        Title(title, trailing: trailing)
        Rows(agents) { agent in
          AgentRow(agent: agent, chosen: model.focus == agent.id) {
            model.focus = model.focus == agent.id ? nil : agent.id
          }
          .contextMenu { menu(agent) }
        }
      }
    }
  }

  @ViewBuilder private func menu(_ agent: Agent) -> some View {
    if !agent.root.isEmpty { Button("See Changes") { showing = agent } }
    if FileManager.default.fileExists(atPath: agent.folder) {
      Button("Show Folder in Finder") { reveal(agent.folder) }
    }
    Button("Copy Resume Command") { copy(agent.resume) }
  }

  // MARK: What they deleted

  @ViewBuilder private func deleted(_ report: AgentsReport) -> some View {
    let keeping = report.keeping
    let trouble = keeping.tools.first { !$0.problem.isEmpty }?.problem ?? ""
    VStack(alignment: .leading, spacing: 10) {
      Title("What they delete")
      VStack(spacing: 0) {
        HStack(spacing: 12) {
          VStack(alignment: .leading, spacing: 2) {
            Text("Keep what agents delete")
            Text(
              !trouble.isEmpty
                ? trouble
                : keeping.on
                  ? "On. Copies stay for \(report.days) days."
                    + (list.rows.isEmpty ? " Nothing deleted yet." : "")
                  : "Epura copies files before an agent’s command deletes them, so you can put them back."
            ).font(.note)
              .foregroundStyle(
                trouble.isEmpty ? AnyShapeStyle(.secondary) : AnyShapeStyle(Color.look)
              )
              .fixedSize(horizontal: false, vertical: true)
          }
          Spacer(minLength: 12)
          if model.switching {
            SwiftUI.ProgressView().controlSize(.small)
          } else {
            Toggle(
              "Keep what agents delete",
              isOn: Binding(
                get: { keeping.on }, set: { if $0 { asking = true } else { model.keep(false) } })
            ).labelsHidden().toggleStyle(.switch).disabled(keeping.tools.isEmpty)
          }
        }.inRow()
        ForEach(list.rows) { row in
          Rule()
          KeptRow(row: row, list: list)
        }
      }.listed()
    }
  }

  // MARK: Copies

  @ViewBuilder private var leftovers: some View {
    let able = copies.rows.filter(\.canSelect)
    let held = copies.rows.filter { !$0.canSelect }
    if !copies.rows.isEmpty {
      VStack(alignment: .leading, spacing: 10) {
        Title(
          "Copies of your projects",
          note: able.isEmpty
            ? "Agents made these to work in" : size(able.reduce(0) { $0 + $1.size }) + " can go"
        ) {
          if able.count > 1 {
            Button("Remove \(able.count)") { removing = able }.buttonStyle(Raised())
              .disabled(copies.isMoving(able))
          }
        }
        Rows(items: able) { row in
          CopyRow(row: row) {
            Button("Remove") { removing = [row] }.buttonStyle(Raised()).disabled(
              copies.isMoving([row]))
          }
        } last: {
          if !held.isEmpty {
            if !able.isEmpty { Rule() }
            Button {
              withAnimation(.easeOut(duration: 0.18)) { stays.toggle() }
            } label: {
              HStack(spacing: 7) {
                Text(
                  plural(
                    held.count, able.isEmpty ? "copy" : "more", able.isEmpty ? "copies" : "more")
                    + " can’t go yet")
                Image(systemName: "chevron.right").font(.caption.weight(.bold))
                  .rotationEffect(.degrees(stays ? 90 : 0))
                Spacer(minLength: 0)
              }.foregroundStyle(.secondary).inRow()
            }.buttonStyle(Lit(radius: 0))
            if stays {
              ForEach(held) { row in
                Rule()
                CopyRow(row: row) { EmptyView() }
              }
            }
          }
        }
      }
    }
  }

  // MARK: One agent

  private func pane(_ agent: Agent) -> some View {
    let work = model.work[agent.id]
    let load = health.loads.first { agent.pid > 0 && $0.kind == .agent && $0.root == agent.pid }
    let jobs = health.loads.filter { agent.pid > 0 && $0.agent == agent.pid && $0.canStop }
    let kept = list.rows.filter { $0.parent == agent.id }
    let others = (model.report?.sessions ?? []).filter { agent.shares.contains($0.id) }
    return Pane(close: { model.focus = nil }) {
      VStack(alignment: .leading, spacing: 4) {
        Text(agent.title).font(.title3.weight(.semibold)).fixedSize(
          horizontal: false, vertical: true
        )
        .textSelection(.enabled).padding(.trailing, 26)
        Text(story(agent)).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
      }
      if let other = others.first { clash(agent, other, work?.both ?? []) }
      VStack(alignment: .leading, spacing: 0) {
        if !agent.place.isEmpty {
          let branch = work?.git?.branch ?? agent.branch
          PaneFact(agent.place, ["", "HEAD"].contains(branch) ? "" : "On the branch \(branch)") {
            EmptyView()
          }
        }
        if let work {
          facts(agent, work)
        } else if !model.trouble.isEmpty {
          PaneFact("Epura couldn’t read what it did", model.trouble, alert: true) { EmptyView() }
        } else {
          HStack(spacing: 10) {
            SwiftUI.ProgressView().controlSize(.small)
            Text("Reading what it did").foregroundStyle(.secondary)
          }.padding(.vertical, 12)
        }
        if !kept.isEmpty {
          PaneFact(
            kept.count == 1 ? "Deleted \(kept[0].name)" : "Deleted \(kept.count) things",
            kept.count == 1 ? "Epura has a copy" : "Epura has copies, listed on the left"
          ) {
            if kept.count == 1, kept[0].canSelect {
              Button("Put Back") { list.apply(kept) }.buttonStyle(Raised()).disabled(
                list.isMoving(kept))
            }
          }
        }
        if let load {
          PaneFact(
            "Uses \(ram(load.memory)) of memory",
            health.share(load) >= 0.35 ? "And most of the power right now" : ""
          ) { EmptyView() }
        }
        ForEach(jobs) { job in
          PaneFact(job.title, "Started " + ago(job.born)) {
            if health.stopping.contains(job.id) {
              SwiftUI.ProgressView().controlSize(.small)
            } else {
              Button("Stop") { stopping = job }.buttonStyle(Raised())
            }
          }
        }
      }
      buttons(agent, load)
    }
  }

  @ViewBuilder private func facts(_ agent: Agent, _ work: AgentWork) -> some View {
    if let git = work.git {
      let clean = git.uncommitted == 0
      let ahead = git.remote && git.unpushed > 0
      PaneFact(
        clean
          ? "Everything is committed"
          : "The folder has \(plural(git.uncommitted, "uncommitted change"))",
        !git.remote
          ? "The project is only on this Mac"
          : ahead
            ? "\(plural(git.unpushed, "commit")) only on this Mac"
            : clean ? "And pushed" : "Earlier commits are pushed",
        alert: ahead || (!git.remote && !agent.live)
      ) {
        Button("See") { showing = agent }.buttonStyle(Raised()).accessibilityLabel("See Changes")
      }
    } else if !agent.folder.isEmpty && !FileManager.default.fileExists(atPath: agent.folder) {
      PaneFact("Its folder is gone", short(agent.folder)) { EmptyView() }
    }
    let count = work.files.count + work.more
    if count > 0 {
      let deleted = work.files.filter { $0.what == "deleted" }.count
      let made = work.files.filter { $0.what == "made" }.count
      PaneFact(
        "The agent changed \(plural(count, "file"))",
        [(made, "new"), (deleted, "deleted")].filter { $0.0 > 0 }.map { "\($0.0) \($0.1)" }
          .joined(separator: ", ")
      ) { FilesButton(files: work.files, more: work.more) }
    }
    if !work.outside.isEmpty {
      PaneFact(
        "It changed \(plural(work.outside.count, "file")) outside the project", "Worth a look",
        alert: true
      ) { FilesButton(files: work.outside, more: 0) }
    }
    if work.tests > 0 {
      PaneFact(
        work.tests == 1 ? "Ran the tests once" : "Ran the tests \(work.tests) times",
        [
          work.failed ? "The last run failed" : "",
          work.tested > 0 ? ago(Date(timeIntervalSince1970: work.tested)) : "",
        ]
        .filter { !$0.isEmpty }.joined(separator: ", "),
        alert: work.failed
      ) { EmptyView() }
    }
  }

  private func story(_ agent: Agent) -> String {
    switch agent.state {
    case "waiting": return "\(agent.by). \(agent.why), for \(stretch(agent.date))."
    case "working": return "\(agent.by), working for \(stretch(agent.date))"
    case "open": return "\(agent.by), finished its turn \(ago(agent.date))"
    default: return "\(agent.by), \(ago(agent.date))"
    }
  }

  /// Two agents in one folder: the one thing here that can cost you work.
  private func clash(_ agent: Agent, _ other: Agent, _ both: [String]) -> some View {
    let who = other.by == agent.by ? "Another \(other.by) session" : other.by
    let what =
      both.isEmpty
      ? "is working in this folder too, so one could undo the other’s changes."
      : "is working here too, and both changed \(both.prefix(2).formatted(.list(type: .and)))"
        + (both.count > 2 ? " and \(both.count - 2) more" : "")
        + ". One could undo the other’s changes."
    return Text(who + " " + what).fixedSize(horizontal: false, vertical: true)
      .padding(14).frame(maxWidth: .infinity, alignment: .leading)
      .background(
        Color.look.opacity(0.16), in: RoundedRectangle(cornerRadius: 12, style: .continuous))
  }

  @ViewBuilder private func buttons(_ agent: Agent, _ load: Load?) -> some View {
    VStack(spacing: 8) {
      if let load, load.app > 0, !load.icon.isEmpty {
        WideButton("Show in \(Who.title(load.icon))", prominent: agent.state == "waiting") {
          health.show(load)
        }
      } else if agent.live, agent.icon != Icons.terminal {
        WideButton("Open \(Who.title(agent.icon))", prominent: agent.state == "waiting") {
          NSWorkspace.shared.open(URL(fileURLWithPath: agent.icon))
        }
      }
      HStack(spacing: 8) {
        if FileManager.default.fileExists(atPath: agent.folder) {
          WideButton("Show Folder") { reveal(agent.folder) }.help(short(agent.folder))
        }
        if !agent.live { CopyButton(title: "Copy Resume", text: agent.resume).help(agent.resume) }
      }
    }
  }
}

private struct AgentRow: View {
  let agent: Agent
  let chosen: Bool
  let open: () -> Void
  var body: some View {
    Button(action: open) {
      HStack(spacing: 12) {
        FileIcon(path: agent.icon, side: 26)
        VStack(alignment: .leading, spacing: 2) {
          Text(agent.title).truncationMode(.tail)
          Text(note).font(.note)
            .foregroundStyle(
              agent.shares.isEmpty ? AnyShapeStyle(.secondary) : AnyShapeStyle(Color.look))
        }.lineLimit(1)
        Spacer(minLength: 12)
        VStack(alignment: .trailing, spacing: 2) {
          switch agent.state {
          case "waiting":
            Text("Needs you").fontWeight(.semibold).foregroundStyle(Color.look)
            Text("for " + stretch(agent.date)).font(.note).foregroundStyle(.secondary)
          case "working":
            Text("Working").foregroundStyle(Color.safe)
            Text("for " + stretch(agent.date)).font(.note).foregroundStyle(.secondary)
          case "open":
            Text("Open")
            Text(ago(agent.date)).font(.note).foregroundStyle(.secondary)
          default: Text(ago(agent.date)).foregroundStyle(.secondary)
          }
        }.monospacedDigit().fixedSize()
      }.inRow()
    }
    .buttonStyle(Lit(radius: 0, lit: chosen))
    .accessibilityAddTraits(chosen ? .isSelected : [])
  }
  private var note: String {
    if agent.state == "waiting" {
      return "\(agent.by): \(agent.why.prefix(1).lowercased() + agent.why.dropFirst())"
    }
    let place = agent.copy.isEmpty ? agent.project : agent.project + " / " + agent.copy
    let where_ = place.isEmpty ? "" : ", " + place
    return agent.by + where_
      + (agent.shares.isEmpty ? "" : ", with another agent in the same folder")
  }
}

private struct KeptRow: View {
  let row: Finding
  @ObservedObject var list: ListModel
  var body: some View {
    let changes = row.step == "changes"
    HStack(spacing: 12) {
      RowIcon(path: row.path, side: 26)
      VStack(alignment: .leading, spacing: 2) {
        Text(changes ? "\(plural(Int(row.part), "changed file")) in \(row.name)" : row.name)
          .truncationMode(.middle)
        Text(
          row.blocked.isEmpty
            ? (changes ? "Thrown away with Git " : "Deleted from \(row.detail) ")
              + (row.date.map(ago) ?? "")
            : row.blocked
        ).font(.note).foregroundStyle(.secondary).truncationMode(.middle)
      }.lineLimit(1)
      Spacer(minLength: 12)
      if row.canSelect {
        Button("Put Back") { list.apply([row]) }.buttonStyle(Raised()).disabled(
          list.isMoving([row]))
      }
      Text(size(row.size)).fontWeight(.semibold).monospacedDigit().frame(
        minWidth: 66, alignment: .trailing)
    }
    .inRow().hovers()
    .contextMenu { Button("Copy Path") { copy(row.path) } }
  }
}

private struct CopyRow<Action: View>: View {
  let row: Finding
  @ViewBuilder var action: Action
  var body: some View {
    HStack(spacing: 12) {
      RowIcon(path: row.path, side: 26)
      VStack(alignment: .leading, spacing: 2) {
        Text(row.name)
        Text(
          row.blocked.isEmpty
            ? "Of \(row.group), last used " + (row.date.map(ago) ?? "a while ago")
            : row.blocked == "Synced across devices"
              ? "In iCloud, so remove it in Finder" : sentence(row.blocked)
        ).font(.note).foregroundStyle(.secondary)
      }.lineLimit(1).truncationMode(.middle)
      Spacer(minLength: 12)
      action
      Text(size(row.size)).fontWeight(.semibold).monospacedDigit().frame(
        minWidth: 66, alignment: .trailing)
    }
    .inRow().hovers().help(short(row.path))
    .contextMenu {
      Button("Show in Finder") { reveal(row.path) }
      Button("Copy Path") { copy(row.path) }
    }
  }
}

/// One thing about an agent, a few words on it, and what you can do.
private struct PaneFact<Action: View>: View {
  let title, note: String
  let alert: Bool
  let action: Action
  init(_ title: String, _ note: String, alert: Bool = false, @ViewBuilder action: () -> Action) {
    (self.title, self.note, self.alert) = (title, note, alert)
    self.action = action()
  }
  var body: some View {
    VStack(spacing: 0) {
      HStack(spacing: 10) {
        VStack(alignment: .leading, spacing: 2) {
          Text(title).fixedSize(horizontal: false, vertical: true)
          if !note.isEmpty {
            Text(note).font(.note).fixedSize(horizontal: false, vertical: true)
              .foregroundStyle(alert ? AnyShapeStyle(Color.look) : AnyShapeStyle(.secondary))
          }
        }
        Spacer(minLength: 6)
        action
      }.padding(.vertical, 10)
      Divider()
    }
  }
}

private struct FilesButton: View {
  let files: [AgentWork.File]
  let more: Int
  @State private var shows = false
  var body: some View {
    Button("List") { shows = true }.buttonStyle(Raised())
      .popover(isPresented: $shows, arrowEdge: .leading) {
        ScrollView {
          LazyVStack(alignment: .leading, spacing: 0) {
            ForEach(files) { file in
              let there = FileManager.default.fileExists(atPath: file.path)
              Button {
                if there { reveal(file.path) }
              } label: {
                HStack(spacing: 10) {
                  FileIcon(path: file.path, side: 20)
                  VStack(alignment: .leading, spacing: 1) {
                    Text((file.name as NSString).lastPathComponent)
                    Text(Self.words(file)).font(.note).foregroundStyle(.secondary)
                  }.lineLimit(1).truncationMode(.middle)
                  Spacer(minLength: 0)
                }.padding(.vertical, 6).padding(.horizontal, 8).contentShape(Rectangle())
              }.buttonStyle(Lit(radius: 8)).help(
                short(file.path) + (there ? "\nClick to show it in Finder" : ""))
            }
            if more > 0 {
              Text("And \(more) more its log only counts").font(.note).foregroundStyle(.secondary)
                .padding(8)
            }
          }.padding(10)
        }.frame(width: 330, height: min(380, CGFloat(files.count) * 46 + (more > 0 ? 54 : 22)))
      }
  }
  static func words(_ file: AgentWork.File) -> String {
    let folder = (file.name as NSString).deletingLastPathComponent
    let what = ["made": "New", "deleted": "Deleted"][file.what] ?? "Changed"
    return folder.isEmpty ? what : what + " in " + short(folder)
  }
}

/// Says that it copied, because nothing else would show it.
private struct CopyButton: View {
  let title, text: String
  @State private var done = false
  var body: some View {
    WideButton(done ? "Copied" : title) {
      copy(text)
      done = true
      Task {
        try? await Task.sleep(nanoseconds: 1_600_000_000)
        done = false
      }
    }
  }
}

// MARK: - Changes

/// Every file that's different in an agent's folder, and the lines.
struct AgentChangesSheet: View {
  let agent: Agent
  @Environment(\.dismiss) private var dismiss
  @State private var found: AgentChanges?
  @State private var lines: AgentLines?
  @State private var chosen: String?
  @State private var problem = ""

  var body: some View {
    VStack(spacing: 0) {
      HStack(alignment: .firstTextBaseline) {
        VStack(alignment: .leading, spacing: 2) {
          Text("What changed in \(agent.copy.isEmpty ? agent.project : agent.copy)")
            .font(.title3.weight(.semibold))
          Text(note).foregroundStyle(.secondary)
            .help("Everything that’s different in this folder. Git doesn’t say who changed it.")
        }.lineLimit(1)
        Spacer()
        Button("Done") { dismiss() }.keyboardShortcut(.defaultAction)
          .buttonStyle(Prominent(small: true))
      }.padding(20)
      Divider()
      if let found, !found.files.isEmpty {
        HStack(spacing: 0) {
          files(found.files).frame(width: 270)
          Divider()
          text.frame(maxWidth: .infinity, maxHeight: .infinity)
        }
      } else if found != nil {
        Nothing(
          symbol: "checkmark.circle", title: "Nothing is different",
          note: "Every change is committed and in the main branch.")
      } else if !problem.isEmpty {
        Nothing(symbol: "exclamationmark.triangle", title: "Epura couldn’t look", note: problem)
      } else {
        SwiftUI.ProgressView().frame(maxWidth: .infinity, maxHeight: .infinity)
      }
    }
    .font(.words).frame(width: 900, height: 600)
    .task { await load() }
    .task(id: chosen) { await read() }
  }

  private var note: String {
    guard let found else { return agent.by }
    let counted = found.files.filter { $0.added >= 0 }
    let more = counted.reduce(0) { $0 + $1.added }
    let less = counted.reduce(0) { $0 + $1.removed }
    if found.files.isEmpty { return found.since }
    return
      "\(found.since). \(plural(found.files.count, "file")), \(plural(more, "line")) added, \(less.formatted()) removed."
  }

  private func files(_ files: [AgentChanges.File]) -> some View {
    ScrollView {
      LazyVStack(spacing: 1) {
        ForEach(files) { file in
          let folder = (file.path as NSString).deletingLastPathComponent
          Button {
            chosen = file.path
          } label: {
            HStack(spacing: 8) {
              VStack(alignment: .leading, spacing: 1) {
                Text((file.path as NSString).lastPathComponent).strikethrough(
                  file.what == "deleted")
                if !folder.isEmpty { Text(folder).font(.note).foregroundStyle(.secondary) }
              }.lineLimit(1).truncationMode(.middle)
              Spacer(minLength: 4)
              HStack(spacing: 5) {
                if file.added > 0 { Text("+\(file.added)").foregroundStyle(Color.safe) }
                if file.removed > 0 { Text("−\(file.removed)").foregroundStyle(Color.grew) }
              }.font(.note).monospacedDigit().fixedSize()
            }.padding(.horizontal, 10).padding(.vertical, 6).contentShape(Rectangle())
          }.buttonStyle(Lit(radius: 8, lit: chosen == file.path)).help(file.path)
            .accessibilityAddTraits(chosen == file.path ? .isSelected : [])
            .contextMenu {
              Button("Show in Finder") { reveal(agent.root + "/" + file.path) }
              Button("Copy Path") { copy(agent.root + "/" + file.path) }
            }
        }
      }.padding(8)
    }
  }

  @ViewBuilder private var text: some View {
    if !problem.isEmpty {
      Nothing(symbol: "exclamationmark.triangle", title: "Epura couldn’t read it", note: problem)
    } else if let lines, lines.path == chosen {
      if lines.lines.isEmpty {
        Nothing(symbol: "doc", title: "No lines to show", note: "It isn’t text, or it’s empty.")
      } else {
        GeometryReader { geo in
          ScrollView([.vertical, .horizontal]) {
            LazyVStack(alignment: .leading, spacing: 0) {
              ForEach(Array(lines.lines.enumerated()), id: \.offset) {
                line($1).frame(minWidth: geo.size.width, alignment: .leading)
              }
              if lines.cut {
                Text("It goes on. Open the file to see the rest.").foregroundStyle(.secondary)
                  .padding(14)
              }
            }.textSelection(.enabled).padding(.vertical, 8)
              .frame(minHeight: geo.size.height, alignment: .topLeading)
          }
        }
      }
    } else {
      SwiftUI.ProgressView().controlSize(.small).frame(maxWidth: .infinity, maxHeight: .infinity)
    }
  }

  private func line(_ text: String) -> some View {
    let mark = text.first
    let part = text.hasPrefix("@@")
    return Text(part ? Self.part(text) : text.isEmpty ? " " : text).lineLimit(1).fixedSize()
      .font(.system(size: 12, design: .monospaced))
      .foregroundStyle(part ? AnyShapeStyle(.secondary) : AnyShapeStyle(.primary))
      .padding(.horizontal, 14).padding(.vertical, part ? 7 : 1.5)
      .frame(maxWidth: .infinity, alignment: .leading)
      .background(
        part
          ? .clear
          : mark == "+" ? Color.safe.opacity(0.15) : mark == "-" ? Color.grew.opacity(0.15) : .clear
      )
  }

  /// "@@ -10,7 +12,9 @@ func save()" in words.
  static func part(_ text: String) -> String {
    let words = text.split(separator: " ", maxSplits: 4).map(String.init)
    func start(_ word: String) -> Substring? { word.dropFirst().split(separator: ",").first }
    // A deleted file has no lines any more, so it's told by the old ones.
    guard words.count >= 3, let new = start(words[2]), let old = start(words[1]) else {
      return text
    }
    let line = new == "0" ? old : new
    return "Line \(line)" + (words.count > 4 ? "  " + words[4] : "")
  }

  private func load() async {
    do {
      let report = try await Engine.report(Request("changes", ["value": agent.id]))
      let next = try JSONDecoder().decode(AgentChanges.self, from: Data(report.summary.utf8))
      found = next
      chosen = next.files.first { $0.added > 0 || $0.removed > 0 }?.path ?? next.files.first?.path
    } catch { if !(error is CancellationError) { problem = error.localizedDescription } }
  }

  private func read() async {
    guard let chosen else { return }
    problem = ""
    do {
      let report = try await Engine.report(Request("changes", ["value": agent.id, "file": chosen]))
      let next = try JSONDecoder().decode(AgentLines.self, from: Data(report.summary.utf8))
      if self.chosen == chosen { lines = next }
    } catch {
      if !(error is CancellationError), !Task.isCancelled { problem = error.localizedDescription }
    }
  }
}
