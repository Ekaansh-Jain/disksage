import QuickLook
import SwiftUI

struct Check: View {
  let ids: [String]
  @ObservedObject var list: ListModel
  let label: String
  var body: some View {
    let on = ids.filter(list.chosen.contains).count
    let state: NSControl.StateValue = on == 0 ? .off : on == ids.count ? .on : .mixed
    Box(state: state, label: label) { list.toggle(ids, state != .on) }
      .frame(width: 16, height: 16)
  }

  /// SwiftUI's own checkbox has no "some of these" state on macOS 13.
  private struct Box: NSViewRepresentable {
    let state: NSControl.StateValue
    let label: String
    let action: () -> Void
    final class Target: NSObject {
      var action: () -> Void = {}
      @objc func press(_ sender: NSButton) { action() }
    }
    func makeCoordinator() -> Target { Target() }
    func makeNSView(context: Context) -> NSButton {
      let button = NSButton(
        checkboxWithTitle: "", target: context.coordinator, action: #selector(Target.press))
      button.imagePosition = .imageOnly
      return button
    }
    func updateNSView(_ button: NSButton, context: Context) {
      context.coordinator.action = action
      button.allowsMixedState = state == .mixed
      button.state = state
      button.setAccessibilityLabel(label)
    }
  }
}

/// How a list words its rows. Anything longer waits in the inspector.
struct RowStyle {
  var title: @MainActor (Finding) -> String = { Icons.title($0) }
  var note: (Finding) -> String = { _ in "" }
  var amount: (Finding) -> String = { $0.size > 0 ? size($0.size) : "" }
  var tint: (Finding) -> Color = { _ in .primary }
  /// Whose icon to show: the file's own, unless an app's says more.
  var icon: @MainActor (Finding) -> String = { $0.path }
  /// A symbol that says something the words don't, instead of the file's icon.
  var mark: (Finding) -> (String, Color)? = { _ in nil }
  var facts: (Finding) -> [(String, String)] = { _ in [] }
  var actions: (Finding) -> [RowAction] = { _ in [] }
  /// A button right on the row. A row that has one gets no checkbox.
  var button: (Finding) -> RowAction? = { _ in nil }
}

struct RowAction: Identifiable {
  let id: String
  let run: () -> Void
}

struct Row: View {
  let row: Finding
  @ObservedObject var list: ListModel
  let style: RowStyle
  let ticks: Bool
  @State private var over = false
  var body: some View {
    let note = style.note(row)
    let button = style.button(row)
    HStack(spacing: 14) {
      if ticks {
        if row.canSelect && button == nil {
          Check(ids: [row.id], list: list, label: row.name)
        } else {
          Color.clear.frame(width: 16, height: 16)
        }
      }
      if let (symbol, color) = style.mark(row) {
        Image(systemName: symbol).font(.system(size: 17)).foregroundStyle(color)
          .frame(width: 26, height: 26)
      } else {
        FileIcon(path: style.icon(row), side: 26)
      }
      VStack(alignment: .leading, spacing: 3) {
        Text(style.title(row)).lineLimit(1).truncationMode(.middle)
        if !note.isEmpty {
          Text(note).font(.callout).foregroundStyle(.secondary)
            .lineLimit(2).fixedSize(horizontal: false, vertical: true)
        }
      }
      Spacer(minLength: 16)
      Text(style.amount(row)).fontWeight(.medium).monospacedDigit().fixedSize()
        .foregroundStyle(style.tint(row))
      if let button { Button(button.id, action: button.run).buttonStyle(Raised()) }
    }
    .padding(.horizontal, 20).padding(.vertical, 13)
    .background(
      list.focus == row.id
        ? Color.accentColor.opacity(0.16) : over ? Color.primary.opacity(0.04) : .clear
    )
    .contentShape(Rectangle())
    .onHover { over = $0 }
    .onTapGesture { list.focus = list.focus == row.id ? nil : row.id }
    .accessibilityElement(children: .contain)
    .accessibilityAction(named: "Show Details") { list.focus = row.id }
  }
}

/// Everything about one item, opened by clicking it.
struct Inspector: View {
  let row: Finding
  @ObservedObject var list: ListModel
  let style: RowStyle
  @EnvironmentObject var app: AppModel
  @State private var preview: URL?
  var body: some View {
    ScrollView {
      VStack(alignment: .leading, spacing: 20) {
        VStack(spacing: 8) {
          FileIcon(path: style.icon(row), side: 56)
          Text(style.title(row)).font(.headline).multilineTextAlignment(.center).textSelection(
            .enabled)
          Text(style.amount(row)).foregroundStyle(.secondary).monospacedDigit()
        }.frame(maxWidth: .infinity).padding(.top, 14)
        if !row.detail.isEmpty {
          Text(sentence(row.detail, after: row.name))
            .fixedSize(horizontal: false, vertical: true)
        }
        if !row.blocked.isEmpty {
          Label(row.blocked, systemImage: "lock.fill").foregroundStyle(.secondary)
            .fixedSize(horizontal: false, vertical: true)
        }
        if row.path.hasPrefix("/") { fact("Where", short(row.path)) }
        if !row.original.isEmpty { fact("The copy that stays", short(row.original)) }
        if let date = row.date { fact("Last used", ago(date)) }
        ForEach(style.facts(row), id: \.0) { fact($0.0, $0.1) }
        VStack(spacing: 8) {
          ForEach(style.actions(row)) { action in
            Button(action: action.run) { Text(action.id).frame(maxWidth: .infinity) }
          }
          if row.path.hasPrefix("/") {
            Button {
              reveal(row.path)
            } label: {
              Text("Show in Finder").frame(maxWidth: .infinity)
            }
            Button {
              preview = URL(fileURLWithPath: row.path)
            } label: {
              Text("Quick Look").frame(maxWidth: .infinity)
            }
            if list.name == "cleanup" {
              Button {
                app.ignore(row, in: list)
              } label: {
                Text("Never Suggest This").frame(maxWidth: .infinity)
              }.help("Adds it to Exclusions in Settings")
            }
          }
        }.buttonStyle(Raised())
      }.padding(20)
    }
    .overlay(alignment: .topTrailing) {
      Button {
        list.focus = nil
      } label: {
        Image(systemName: "xmark.circle.fill").font(.title3).foregroundStyle(.tertiary)
      }.buttonStyle(.plain).padding(10).help("Close").accessibilityLabel("Close details")
    }
    .quickLookPreview($preview)
  }

  private func fact(_ name: String, _ value: String) -> some View {
    VStack(alignment: .leading, spacing: 2) {
      Text(name).font(.caption).foregroundStyle(.secondary)
      Text(value).textSelection(.enabled).fixedSize(horizontal: false, vertical: true)
    }
  }
}

/// The top of every screen: the number that matters, what it means, and what
/// it's made of.
struct Summary: View {
  let amount: String
  let title: String
  let note: String
  var value = 0.0
  var busy = false
  var parts: [Part] = []
  @Environment(\.aside) private var aside
  var body: some View {
    VStack(alignment: .leading, spacing: 22) {
      VStack(alignment: .leading, spacing: 8) {
        let line =
          aside
          ? AnyLayout(VStackLayout(alignment: .leading, spacing: 4))
          : AnyLayout(HStackLayout(alignment: .firstTextBaseline, spacing: 10))
        line {
          if !amount.isEmpty {
            Rolling(text: amount, value: value)
              .font(.system(size: aside ? 44 : 34, weight: .bold))
          }
          HStack(spacing: 10) {
            Text(title).font(.title2.weight(.medium)).foregroundStyle(
              amount.isEmpty ? .primary : .secondary
            ).fixedSize(horizontal: false, vertical: true)
            if busy { SwiftUI.ProgressView().controlSize(.small).help("Checking again") }
          }
        }
        Text(note).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
      }
      if parts.contains(where: { $0.bytes > 0 }) { SplitBar(parts: parts) }
    }
  }
}

/// Something Epura can do, and what that means. When it can't be done now it
/// stays, without its button, and the note says why.
struct Feature: View {
  let title: String
  let note: String
  var button = ""
  var prominent = false
  var action: () -> Void = {}
  @Environment(\.aside) private var aside
  var body: some View {
    let line =
      aside
      ? AnyLayout(VStackLayout(alignment: .leading, spacing: 12))
      : AnyLayout(HStackLayout(spacing: 24))
    line {
      VStack(alignment: .leading, spacing: 4) {
        Text(title).fontWeight(.semibold)
        Text(note).font(.callout).foregroundStyle(.secondary)
          .fixedSize(horizontal: false, vertical: true)
      }
      if !aside { Spacer(minLength: 0) }
      if button.isEmpty {
        EmptyView()
      } else if prominent {
        Button(button, action: action).buttonStyle(.borderedProminent)
      } else {
        Button(button, action: action).buttonStyle(Raised())
      }
    }.padding(.horizontal, 20).padding(.vertical, 17)
      .frame(maxWidth: .infinity, alignment: .leading)
  }
}

/// Counting up while the first scan runs, instead of a spinner and a promise.
struct Scanning: View {
  let title: String
  let progress: Progress
  @State private var turning = false
  @Environment(\.accessibilityReduceMotion) private var still
  var body: some View {
    VStack(spacing: 18) {
      ZStack {
        ForEach(0..<3) { ring in
          Circle().trim(from: 0, to: [0.72, 0.5, 0.32][ring])
            .stroke(
              [Kind.apps, .appData, .documents][ring].color,
              style: StrokeStyle(lineWidth: 7, lineCap: .round)
            )
            .frame(width: 104 - CGFloat(ring) * 26, height: 104 - CGFloat(ring) * 26)
            .rotationEffect(.degrees(turning ? 360 : 0))
            .animation(
              still
                ? nil
                : .linear(duration: [3.2, 2.3, 1.7][ring]).repeatForever(autoreverses: false),
              value: turning)
        }
      }
      VStack(spacing: 4) {
        Text(title).font(.title3.weight(.semibold))
        if let of = progress.of, let done = progress.done, of > 0 {
          SwiftUI.ProgressView(value: Double(done), total: Double(of)).frame(width: 220)
          Text(progress.note ?? "").foregroundStyle(.secondary).lineLimit(1)
        } else if let files = progress.files, files > 0 {
          Rolling(
            text: "\(files.formatted()) files · \(size(progress.bytes ?? 0))", value: Double(files)
          ).foregroundStyle(.secondary)
        } else {
          Text("Getting ready").foregroundStyle(.secondary)
        }
      }
    }
    .frame(maxWidth: .infinity, maxHeight: .infinity)
    .onAppear { turning = true }
  }
}

struct Nothing: View {
  let symbol: String
  let title: String
  let note: String
  var body: some View {
    VStack(spacing: 8) {
      Image(systemName: symbol).font(.system(size: 34, weight: .light)).foregroundStyle(.tertiary)
      Text(title).font(.title3.weight(.semibold))
      Text(note).foregroundStyle(.secondary).multilineTextAlignment(.center).frame(maxWidth: 340)
    }.frame(maxWidth: .infinity, maxHeight: .infinity).padding(40)
  }
}

/// Every list in the app: a summary, what you can do, then cards of items, and
/// one floating bar for what happens to the ticked ones.
struct ListScreen<Header: View>: View {
  @ObservedObject var list: ListModel
  let headings: [Heading]
  let style: RowStyle
  var verb = ""
  let scanning: String
  let empty: Nothing
  /// Off where each row has its own button, or nothing to remove.
  var ticks = true
  var few = 8
  var act: ([Finding]) -> Void = { _ in }
  @ViewBuilder var header: Header
  @EnvironmentObject var app: AppModel
  @State private var open: Set<String> = []
  @State private var full: Set<String> = []
  @Environment(\.room) private var room

  /// Neighboring groups with the same `part` share a card.
  private var sections: [[Heading]] {
    var out: [[Heading]] = []
    for heading in headings {
      if !heading.part.isEmpty, out.last?.first?.part == heading.part {
        out[out.count - 1].append(heading)
      } else {
        out.append([heading])
      }
    }
    return out
  }

  var body: some View {
    HStack(spacing: 0) {
      Group {
        if list.first {
          Scanning(title: scanning, progress: list.progress)
        } else {
          content
        }
      }
      .frame(maxWidth: .infinity, maxHeight: .infinity)
      .overlay(alignment: .bottom) { bar }
      if let row = list.focused {
        HStack(spacing: 0) {
          Divider()
          Inspector(row: row, list: list, style: style).frame(width: room.wide ? 300 : 260)
            .background(Color.card)
        }.transition(.move(edge: .trailing).combined(with: .opacity))
      }
    }
    .clipped()
    .animation(.settle, value: list.focus == nil)
    .animation(.settle, value: list.first)
    .onExitCommand { list.focus = nil }
  }

  @ViewBuilder private var content: some View {
    if room.wide {
      HStack(alignment: .top, spacing: 0) {
        ScrollView {
          top.padding(.vertical, 28).padding(.leading, room.gutter)
        }.frame(width: room.gutter + 350).environment(\.aside, true)
        ScrollView {
          groups.padding(.leading, 48).padding(.trailing, room.gutter)
            .padding(.top, 32).padding(.bottom, 96)
        }
      }
    } else {
      ScrollView {
        VStack(alignment: .leading, spacing: 36) {
          top
          groups
        }
        .padding(.horizontal, Room.edge).padding(.top, 24).padding(.bottom, 96)
        .frame(maxWidth: 900).frame(maxWidth: .infinity)
      }
    }
  }

  private var top: some View {
    VStack(alignment: .leading, spacing: 28) {
      if !list.problem.isEmpty { Problem(text: list.problem) { list.load() } }
      header
    }.frame(maxWidth: .infinity, alignment: .leading)
  }

  private var groups: some View {
    LazyVStack(alignment: .leading, spacing: 36) {
      if headings.isEmpty {
        Group {
          if list.query.isEmpty {
            empty
          } else {
            Nothing(
              symbol: "magnifyingglass", title: "No results",
              note: "Nothing here matches “\(list.query)”.")
          }
        }.padding(.vertical, 30)
      }
      ForEach(sections, id: \.first!.id) { section($0) }
    }
  }

  @ViewBuilder private func section(_ groups: [Heading]) -> some View {
    let first = groups[0]
    let alone = first.part.isEmpty
    VStack(alignment: .leading, spacing: 14) {
      HStack(spacing: 10) {
        let able = tickable(first)
        if alone && !able.isEmpty {
          Check(ids: able, list: list, label: "All of \(first.title)")
        }
        if let color = first.color, groups.allSatisfy({ $0.color == color }) {
          Swatch(color: color)
        }
        Text(alone ? first.title : first.part).font(.title3.weight(.semibold))
        if alone && !first.note.isEmpty { Text(first.note).foregroundStyle(.secondary) }
        Spacer()
        let total = groups.reduce(Int64(0)) { $0 + $1.size }
        if total > 0 { Text(size(total)).foregroundStyle(.secondary).monospacedDigit() }
      }.padding(.horizontal, 2)
      VStack(spacing: 0) {
        ForEach(groups) { heading in
          if heading.id != first.id { Divider().padding(.leading, 20) }
          if alone {
            rows(heading)
          } else {
            title(heading, swatch: groups.contains { $0.color != first.color })
            if isOpen(heading) {
              VStack(spacing: 0) {
                Divider()
                rows(heading)
              }.background(Color.primary.opacity(0.025))
            }
          }
        }
      }
      .clipShape(RoundedRectangle(cornerRadius: 12, style: .continuous)).card()
    }
  }

  @ViewBuilder private func rows(_ heading: Heading) -> some View {
    let all = full.contains(heading.id) || heading.rows.count <= few + 2
    let shown = all ? heading.rows : Array(heading.rows.prefix(few))
    ForEach(shown) { row in
      if row.id != shown.first?.id { Divider().padding(.leading, boxes ? 90 : 60) }
      Row(row: row, list: list, style: style, ticks: boxes).contextMenu { menu(row) }
    }
    if !all {
      Divider()
      Button("Show All \(heading.rows.count)") {
        withAnimation(.settle) { _ = full.insert(heading.id) }
      }
      .buttonStyle(.link).padding(.vertical, 14).frame(maxWidth: .infinity)
    }
  }

  /// Leave no gap for checkboxes where nothing can be ticked.
  private var boxes: Bool { headings.contains { !tickable($0).isEmpty } }

  private func tickable(_ heading: Heading) -> [String] {
    ticks ? heading.rows.filter { $0.canSelect && style.button($0) == nil }.map(\.id) : []
  }

  private func isOpen(_ heading: Heading) -> Bool {
    !list.query.isEmpty || open.contains(heading.id)
  }

  /// The apps inside, by their own icons: quicker to read than a count.
  private func apps(_ heading: Heading) -> [String] {
    var seen: [String] = []
    for row in heading.rows.prefix(40) where seen.count < 5 {
      if let app = Icons.owner(row.path), !seen.contains(app) { seen.append(app) }
    }
    return seen
  }

  private func title(_ heading: Heading, swatch: Bool) -> some View {
    let able = tickable(heading)
    let opens = isOpen(heading)
    return HStack(spacing: 14) {
      if !able.isEmpty {
        Check(ids: able, list: list, label: "All of \(heading.title)")
      } else if boxes {
        Color.clear.frame(width: 16, height: 16)
      }
      Button {
        withAnimation(.settle) {
          if open.remove(heading.id) == nil { open.insert(heading.id) }
        }
      } label: {
        HStack(spacing: 14) {
          if swatch, let color = heading.color { Swatch(color: color) }
          VStack(alignment: .leading, spacing: 4) {
            Text(heading.title).font(.body.weight(.semibold))
            Text(heading.note).font(.callout).foregroundStyle(.secondary)
          }.lineLimit(1)
          Spacer(minLength: 8)
          HStack(spacing: 5) {
            ForEach(apps(heading), id: \.self) { FileIcon(path: $0, side: 20) }
          }
          Text(size(heading.size)).font(.title3.weight(.semibold)).monospacedDigit()
            .frame(minWidth: 78, alignment: .trailing)
          Image(systemName: "chevron.right").font(.caption.weight(.bold))
            .foregroundStyle(.secondary).rotationEffect(.degrees(opens ? 90 : 0)).frame(width: 10)
        }.padding(.vertical, 16).contentShape(Rectangle())
      }
      .buttonStyle(.plain)
      .accessibilityLabel("\(heading.title), \(size(heading.size))")
      .accessibilityValue(opens ? "Open" : "Closed")
    }.padding(.horizontal, 20)
  }

  @ViewBuilder private func menu(_ row: Finding) -> some View {
    ForEach(style.actions(row)) { Button($0.id, action: $0.run) }
    if row.path.hasPrefix("/") {
      Button("Show in Finder") { reveal(row.path) }
      Button("Copy Path") { copy(row.path) }
    }
    if ticks && row.canSelect && style.button(row) == nil {
      Button(list.chosen.contains(row.id) ? "Untick" : "Tick") {
        list.toggle([row.id], !list.chosen.contains(row.id))
      }
      Button("Tick Only This") { list.choose([row.id]) }
    }
    if list.name == "cleanup" && row.path.hasPrefix("/") {
      Divider()
      Button("Never Suggest This") { app.ignore(row, in: list) }
    }
  }

  @ViewBuilder private var bar: some View {
    let items = list.selected
    ZStack {
      if list.applying {
        FloatingBar {
          SwiftUI.ProgressView(
            value: Double(list.progress.done ?? 0), total: Double(max(1, list.progress.of ?? 1))
          ).frame(width: 130)
          Text(list.progress.note ?? "Checking each item again…").lineLimit(1)
            .frame(maxWidth: 220, alignment: .leading)
        }
      } else if let outcome = list.outcome {
        Done(outcome: outcome, list: list)
      } else if ticks && !items.isEmpty {
        FloatingBar {
          Text(plural(items.count, "item")).fontWeight(.medium)
          if list.selectedBytes > 0 {
            Rolling(text: size(list.selectedBytes), value: Double(list.selectedBytes))
              .foregroundStyle(.secondary)
          }
          Button(verb) { act(items) }.buttonStyle(.borderedProminent).controlSize(.large)
            .keyboardShortcut(.return, modifiers: .command)
        }
      }
    }
    .padding(.bottom, 16)
    .animation(.settle, value: items.isEmpty)
    .animation(.settle, value: list.applying)
    .animation(.settle, value: list.outcome?.result)
  }
}

struct FloatingBar<Content: View>: View {
  @ViewBuilder var content: Content
  var body: some View {
    HStack(spacing: 14) { content }
      .fixedSize().padding(.leading, 20).padding(.trailing, 10).frame(height: 50)
      .background(Glass(radius: 25))
      .shadow(color: .black.opacity(0.14), radius: 12, y: 4)
      .transition(.move(edge: .bottom).combined(with: .opacity))
  }
}

struct Problem: View {
  let text: String
  var retry: () -> Void
  var body: some View {
    HStack(alignment: .firstTextBaseline) {
      Label(text, systemImage: "exclamationmark.triangle").textSelection(.enabled)
        .fixedSize(horizontal: false, vertical: true)
      Spacer()
      Button("Try Again", action: retry)
    }
    .padding(12).background(.quaternary.opacity(0.5), in: RoundedRectangle(cornerRadius: 8))
  }
}

/// How it went, with the next sensible step.
struct Done: View {
  let outcome: Outcome
  @ObservedObject var list: ListModel
  @EnvironmentObject var app: AppModel
  @State private var drawn = false
  @State private var showsProblems = false
  var body: some View {
    let count = Int(outcome.result) ?? 0
    FloatingBar {
      Image(systemName: count > 0 ? "checkmark.circle.fill" : "exclamationmark.triangle.fill")
        .font(.title2).foregroundStyle(count > 0 ? Color.freed : .orange)
        .scaleEffect(drawn ? 1 : 0.3)
      Text(list.told).fontWeight(.medium)
      if !outcome.problems.isEmpty {
        Button(plural(outcome.problems.count, "problem")) { showsProblems = true }
          .buttonStyle(.link)
          .popover(isPresented: $showsProblems) {
            ScrollView {
              Text(outcome.problems.joined(separator: "\n\n")).textSelection(.enabled).padding()
                .frame(maxWidth: .infinity, alignment: .leading)
            }.frame(width: 360, height: 180)
          }
      }
      if !outcome.done.isEmpty && list.name != "history" {
        Button("Show in History") {
          list.outcome = nil
          app.place = .history
        }
      }
      Button {
        list.outcome = nil
      } label: {
        Image(systemName: "xmark").font(.caption.weight(.bold))
      }.buttonStyle(.plain).foregroundStyle(.secondary).padding(.trailing, 8)
        .accessibilityLabel("Dismiss")
    }
    .onAppear { withAnimation(.spring(response: 0.4, dampingFraction: 0.55)) { drawn = true } }
  }
}

/// The last look before anything happens. A plain click for the Trash; items
/// that can't come back are named, in red, and Return doesn't confirm them.
struct Confirm: View {
  let items: [Finding]
  let title: String
  let button: String
  var note = ""
  var allowsDirect = false
  var name: @MainActor (Finding) -> String = { Icons.title($0) }
  /// Gets the items it showed: closing the sheet clears the screen's own copy.
  let run: ([Finding], Bool) -> Void
  @Environment(\.dismiss) private var dismiss
  @AppStorage("deleteCachesDirectly") private var direct = false

  var body: some View {
    let quick = items.filter { !$0.direct.isEmpty }
    let gone = items.filter(\.permanent)
    let now = allowsDirect && direct && !quick.isEmpty
    let all = now && quick.count == items.count
    let note =
      !now
      ? self.note
      : all
        ? "They’re deleted right away and can’t be put back. Apps rebuild them."
        : "\(plural(quick.count, "cache")) will be deleted right away. The rest goes to the Trash."
    let button = all ? "Delete" : self.button
    VStack(alignment: .leading, spacing: 14) {
      HStack(alignment: .top, spacing: 14) {
        Image(nsImage: NSApp.applicationIconImage).resizable().frame(width: 52, height: 52)
        VStack(alignment: .leading, spacing: 4) {
          Text(title).font(.headline)
          if !note.isEmpty {
            Text(note).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
          }
        }
      }
      ScrollView {
        LazyVStack(spacing: 0) {
          ForEach(items) { row in
            HStack(spacing: 8) {
              FileIcon(path: row.path, side: 18)
              Text(name(row)).lineLimit(1).truncationMode(.middle)
              Spacer()
              if row.permanent || now && !row.direct.isEmpty {
                Text("Can’t be undone").font(.caption).foregroundStyle(.red)
              }
              if row.size > 0 {
                Text(size(row.size)).foregroundStyle(.secondary).monospacedDigit()
              }
            }.padding(.horizontal, 10).padding(.vertical, 5)
          }
        }.padding(.vertical, 4)
      }
      .frame(height: min(220, CGFloat(items.count) * 28 + 10))
      .background(.quaternary.opacity(0.4), in: RoundedRectangle(cornerRadius: 8))
      if allowsDirect && !quick.isEmpty {
        Toggle(isOn: $direct) {
          Text("Delete \(plural(quick.count, "cache")) right away")
          Text(
            "Skips the Trash, so \(size(quick.reduce(0) { $0 + $1.size })) is free at once. Apps rebuild these."
          )
          .font(.caption).foregroundStyle(.secondary)
        }
      }
      HStack {
        Spacer()
        Button("Cancel", role: .cancel) { dismiss() }.keyboardShortcut(.cancelAction)
        let action = {
          run(items, now)
          dismiss()
        }
        if gone.isEmpty && !now {
          Button(button, action: action).keyboardShortcut(.defaultAction)
        } else {
          Button(button, role: .destructive, action: action).tint(.red)
            .buttonStyle(.borderedProminent)
        }
      }.controlSize(.large)
    }
    .padding(20).frame(width: 460)
  }
}
