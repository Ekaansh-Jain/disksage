import QuickLook
import SwiftUI

struct Check: View {
  let ids: [String]
  @ObservedObject var list: ListModel
  let label: String
  var body: some View {
    let on = ids.filter(list.chosen.contains).count
    let state: NSControl.StateValue = on == 0 ? .off : on == ids.count ? .on : .mixed
    if !ids.isEmpty && ids.allSatisfy(list.moving.contains) {
      SwiftUI.ProgressView().controlSize(.small).scaleEffect(0.8).frame(width: 16, height: 16)
        .accessibilityLabel(label + ", in progress")
    } else {
      Box(state: state, label: label) { list.toggle(ids, state != .on) }
        .frame(width: 16, height: 16)
    }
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

/// How a list words its rows. Anything longer waits in the details pane.
struct RowStyle {
  var title: @MainActor (Finding) -> String = { Icons.title($0) }
  var note: (Finding) -> String = { _ in "" }
  var warns: (Finding) -> Bool = { _ in false }
  var amount: (Finding) -> String = { $0.size > 0 ? size($0.size) : "" }
  /// A fixed width for the name, where charts beside it have to line up.
  var lead: CGFloat?
  /// Whose icon to show: the file's own, unless an app's says more.
  var icon: @MainActor (Finding) -> String = { $0.path }
  var facts: (Finding) -> [(String, String)] = { _ in [] }
  var actions: (Finding) -> [RowAction] = { _ in [] }
}

struct RowAction: Identifiable {
  let id: String
  var prominent = false
  let run: () -> Void
}

/// One item: tick it, click it for more, right-click it for the rest.
struct Row<Trailing: View>: View {
  let row: Finding
  @ObservedObject var list: ListModel
  var style = RowStyle()
  var ticks = true
  /// What a plain click does, when it isn't opening the details.
  var press: (() -> Void)?
  @ViewBuilder var trailing: Trailing
  @EnvironmentObject var app: AppModel
  @State private var over = false
  @State private var preview: URL?
  var body: some View {
    let note = style.note(row)
    HStack(spacing: 12) {
      if ticks {
        if row.canSelect {
          Check(ids: [row.id], list: list, label: row.name)
        } else {
          Color.clear.frame(width: 16, height: 16)
        }
      }
      RowIcon(path: style.icon(row), side: 26)
      VStack(alignment: .leading, spacing: 2) {
        Text(style.title(row)).lineLimit(1).truncationMode(.middle)
        if !note.isEmpty {
          Text(note).font(.callout).lineLimit(1).truncationMode(.tail)
            .foregroundStyle(style.warns(row) ? AnyShapeStyle(Color.look) : AnyShapeStyle(.secondary))
        }
      }.frame(width: style.lead, alignment: .leading)
      if style.lead == nil { Spacer(minLength: 12) }
      trailing
      let amount = style.amount(row)
      if !amount.isEmpty {
        Text(amount).fontWeight(.semibold).monospacedDigit().fixedSize()
          .frame(minWidth: 66, alignment: .trailing)
      }
    }
    .padding(.horizontal, 14).padding(.vertical, 9)
    .background(
      list.focus == row.id
        ? Color.primary.opacity(0.13) : over ? Color.primary.opacity(0.05) : .clear,
      in: RoundedRectangle(cornerRadius: 9)
    )
    .opacity(list.moving.contains(row.id) ? 0.5 : 1)
    .contentShape(Rectangle())
    .onHover { over = $0 }
    .onTapGesture {
      if let press { press() } else { list.focus = list.focus == row.id ? nil : row.id }
    }
    .contextMenu { RowMenu(row: row, list: list, style: style, ticks: ticks, preview: $preview) }
    .quickLookPreview($preview)
    .accessibilityElement(children: .contain)
    .accessibilityAction(named: "Show Details") { list.focus = row.id }
  }
}

extension Row where Trailing == EmptyView {
  init(
    row: Finding, list: ListModel, style: RowStyle = RowStyle(), ticks: Bool = true,
    press: (() -> Void)? = nil
  ) {
    self.init(row: row, list: list, style: style, ticks: ticks, press: press) { EmptyView() }
  }
}

struct RowMenu: View {
  let row: Finding
  @ObservedObject var list: ListModel
  var style = RowStyle()
  var ticks = true
  @Binding var preview: URL?
  @EnvironmentObject var app: AppModel
  var body: some View {
    ForEach(style.actions(row)) { Button($0.id, action: $0.run) }
    if row.path.hasPrefix("/") {
      Button("Show in Finder") { reveal(row.path) }
      Button("Show in Disk Map") { app.show(row.path) }
      Button("Quick Look") { preview = URL(fileURLWithPath: row.path) }
      Button("Copy Path") { copy(row.path) }
    }
    if ticks && row.canSelect {
      Divider()
      Button(list.chosen.contains(row.id) ? "Untick" : "Tick") {
        list.toggle([row.id], !list.chosen.contains(row.id))
      }
      Button("Tick Only This") { list.choose([row.id]) }
    }
    if ["cleanup", "downloads"].contains(list.name) && row.path.hasPrefix("/") {
      Divider()
      Button("Never Suggest This") { app.ignore(row, in: list) }
    }
  }
}

/// A command-line tool's folder says nothing as a blue folder: show Terminal.
struct RowIcon: View {
  let path: String
  var side: CGFloat = 26
  var body: some View {
    if path.hasPrefix("/") && !Icons.tool(path) {
      FileIcon(path: path, side: side)
    } else {
      FileIcon(path: Icons.terminal, side: side)
    }
  }
}

/// Everything about one item, in a card beside the list.
struct Details: View {
  let row: Finding
  @ObservedObject var list: ListModel
  let style: RowStyle
  var used = "Last used"
  @EnvironmentObject var app: AppModel
  @State private var preview: URL?
  var body: some View {
    Pane(close: { list.focus = nil }) {
      VStack(spacing: 4) {
        RowIcon(path: style.icon(row), side: 64).padding(.bottom, 6)
        Text(style.title(row)).font(.title3.weight(.semibold)).multilineTextAlignment(.center)
          .textSelection(.enabled)
        Text(style.amount(row)).foregroundStyle(.secondary).monospacedDigit()
      }.frame(maxWidth: .infinity)
      VStack(alignment: .leading, spacing: 14) {
        if !row.detail.isEmpty { Fact("Why it’s here", sentence(row.detail, after: row.name)) }
        if !row.blocked.isEmpty { Fact("Why it stays", sentence(row.blocked)) }
        if row.path.hasPrefix("/") { Fact("Where", short(row.path)) }
        if row.original.hasPrefix("/") { Fact("The copy that stays", short(row.original)) }
        if let date = row.date { Fact(used, ago(date)) }
        ForEach(style.facts(row), id: \.0) { Fact($0.0, $0.1) }
      }
      VStack(spacing: 8) {
        ForEach(style.actions(row)) { action in
          if action.prominent {
            WideButton(action.id, prominent: true, action: action.run)
          } else {
            WideButton(action.id, action: action.run)
          }
        }
        if row.path.hasPrefix("/") {
          WideButton("Show in Finder") { reveal(row.path) }
          WideButton("Quick Look") { preview = URL(fileURLWithPath: row.path) }
          if list.name == "cleanup" {
            WideButton("Never Suggest This") { app.ignore(row, in: list) }
              .help("Adds it to Exclusions in Settings")
          }
        }
      }
    }.quickLookPreview($preview)
  }
}

struct Fact: View {
  let name: String
  let value: String
  init(_ name: String, _ value: String) {
    self.name = name
    self.value = value
  }
  var body: some View {
    VStack(alignment: .leading, spacing: 2) {
      Text(name).font(.callout).foregroundStyle(.secondary)
      Text(value).textSelection(.enabled).fixedSize(horizontal: false, vertical: true)
    }
  }
}

struct WideButton: View {
  let title: String
  var prominent = false
  let action: () -> Void
  init(_ title: String, prominent: Bool = false, action: @escaping () -> Void) {
    self.title = title
    self.prominent = prominent
    self.action = action
  }
  var body: some View {
    Button(action: action) {
      Text(title).fontWeight(.medium).frame(maxWidth: .infinity).padding(.vertical, 7)
        .foregroundStyle(prominent ? .white : .primary)
        .background(
          prominent ? Color.accentColor : Color.primary.opacity(0.12), in: Capsule()
        ).contentShape(Capsule())
    }.buttonStyle(.plain)
  }
}

/// The card on the right that a list opens its details in.
struct Pane<Content: View>: View {
  var close: (() -> Void)?
  @ViewBuilder var content: Content
  var body: some View {
    ScrollView {
      VStack(alignment: .leading, spacing: 20) { content }
        .padding(.horizontal, 20).padding(.vertical, 26)
    }
    .frame(width: 290)
    .background(Color.card, in: RoundedRectangle(cornerRadius: 14, style: .continuous))
    .overlay(
      RoundedRectangle(cornerRadius: 14, style: .continuous).strokeBorder(Color.edge)
    )
    .overlay(alignment: .topTrailing) {
      if let close {
        Button(action: close) {
          Image(systemName: "xmark").font(.caption.weight(.bold)).frame(width: 24, height: 24)
            .background(Color.primary.opacity(0.1), in: Circle())
        }.buttonStyle(.plain).padding(12).help("Close").accessibilityLabel("Close details")
      }
    }
    .padding(.trailing, 14).padding(.bottom, 14).padding(.top, 6)
  }
}

/// A list with its details beside it, or over it when there isn't the room.
struct WithPane<Main: View, Side: View>: View {
  let shows: Bool
  @ViewBuilder var main: Main
  @ViewBuilder var side: Side
  @Environment(\.room) private var room
  var body: some View {
    let fits = room.width >= 900
    ZStack(alignment: .trailing) {
      HStack(spacing: 0) {
        main.frame(maxWidth: .infinity, maxHeight: .infinity)
        if shows && fits { Color.clear.frame(width: 304) }
      }
      if shows {
        side.shadow(color: .black.opacity(fits ? 0 : 0.4), radius: 20)
          .transition(.move(edge: .trailing).combined(with: .opacity))
      }
    }.animation(.settle, value: shows)
  }
}

/// A heading over a card or a list.
struct Title<Trailing: View>: View {
  let text: String
  var note = ""
  var color: Color?
  @ViewBuilder var trailing: Trailing
  init(
    _ text: String, note: String = "", color: Color? = nil,
    @ViewBuilder trailing: () -> Trailing
  ) {
    self.text = text
    self.note = note
    self.color = color
    self.trailing = trailing()
  }
  var body: some View {
    HStack(alignment: .firstTextBaseline, spacing: 10) {
      Text(text).font(.headline).foregroundStyle(color ?? .primary)
      if !note.isEmpty { Text(note).font(.callout).foregroundStyle(.secondary).lineLimit(1) }
      Spacer(minLength: 8)
      trailing
    }
  }
}

extension Title where Trailing == EmptyView {
  init(_ text: String, note: String = "", color: Color? = nil) {
    self.init(text, note: note, color: color) { EmptyView() }
  }
}

/// The big line a screen opens with: what it's about, in one number, and a
/// sentence under it. Every screen starts the same way, so they read alike.
struct Headline<Trailing: View>: View {
  let title: String
  var note = ""
  @ViewBuilder var trailing: Trailing
  init(_ title: String, note: String = "", @ViewBuilder trailing: () -> Trailing) {
    self.title = title
    self.note = note
    self.trailing = trailing()
  }
  var body: some View {
    HStack(alignment: .center, spacing: 16) {
      VStack(alignment: .leading, spacing: 2) {
        Text(title).font(.system(size: 26, weight: .bold)).monospacedDigit().lineLimit(1)
        if !note.isEmpty {
          Text(note).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
        }
      }
      Spacer(minLength: 12)
      trailing
    }
  }
}

extension Headline where Trailing == EmptyView {
  init(_ title: String, note: String = "") {
    self.init(title, note: note) { EmptyView() }
  }
}

/// The one blue button beside a headline.
struct Prominent: ButtonStyle {
  @Environment(\.isEnabled) private var enabled
  func makeBody(configuration: Configuration) -> some View {
    configuration.label.fontWeight(.semibold).lineLimit(1).fixedSize()
      .padding(.horizontal, 18).padding(.vertical, 9).foregroundStyle(.white)
      .background(Color.accentColor.opacity(configuration.isPressed ? 0.8 : 1), in: Capsule())
      .contentShape(Capsule()).opacity(enabled ? 1 : 0.4)
  }
}

/// A screen that scrolls, with room at the end for the floating bar.
struct Page<Content: View>: View {
  var spacing: CGFloat = 26
  @ViewBuilder var content: Content
  @Environment(\.room) private var room
  var body: some View {
    ScrollView {
      VStack(alignment: .leading, spacing: spacing) { content }
        .frame(maxWidth: 1240, alignment: .leading)
        .padding(.horizontal, Room.edge).padding(.top, 14).padding(.bottom, 96)
        .frame(maxWidth: .infinity)
    }
  }
}

/// What a list shows before it has anything, and when it stays empty.
struct Filled<Content: View>: View {
  @ObservedObject var list: ListModel
  let scanning: String
  let empty: Nothing
  var isEmpty: Bool?
  @ViewBuilder var content: Content
  var body: some View {
    ZStack {
      if list.first {
        Scanning(title: scanning, progress: list.progress)
      } else if !list.problem.isEmpty && list.rows.isEmpty {
        Nothing(
          symbol: "exclamationmark.triangle", title: "Epura couldn’t look", note: list.problem,
          button: list.root.isEmpty ? "Try Again" : "Look Everywhere"
        ) { if list.root.isEmpty { list.load() } else { list.look(in: "") } }
      } else if isEmpty ?? list.rows.isEmpty {
        if list.query.isEmpty && !list.root.isEmpty {
          Nothing(
            symbol: empty.symbol, title: empty.title,
            note: "Epura only looked in \(short(list.root)).", button: "Look Everywhere"
          ) { list.look(in: "") }
        } else if list.query.isEmpty {
          empty
        } else {
          Nothing(symbol: "magnifyingglass", title: "Nothing called “\(list.query)”")
        }
      } else {
        content
      }
    }
    .frame(maxWidth: .infinity, maxHeight: .infinity)
    .animation(.settle, value: list.first)
    .onExitCommand { list.focus = nil }
  }
}

/// Small words beside a screen's title while it looks again.
struct Checking: ToolbarContent {
  @ObservedObject var list: ListModel
  var body: some ToolbarContent {
    ToolbarItem {
      if list.busy && !list.rows.isEmpty {
        HStack(spacing: 6) {
          SwiftUI.ProgressView().controlSize(.small)
          Text("Checking").font(.callout).foregroundStyle(.secondary)
        }.padding(.horizontal, 8)
      }
    }
  }
}

/// One bar that fills, and how far it got.
struct Scanning: View {
  let title: String
  let progress: Progress
  @EnvironmentObject var app: AppModel
  var body: some View {
    VStack(spacing: 14) {
      Text(title).font(.title3.weight(.semibold))
      Group {
        if let of = progress.of, let done = progress.done, of > 0 {
          SwiftUI.ProgressView(value: Double(done), total: Double(of))
        } else if let bytes = progress.bytes, bytes > 0 {
          SwiftUI.ProgressView(value: min(0.97, Double(bytes) / Double(max(1, app.disk.used))))
        } else {
          SwiftUI.ProgressView().progressViewStyle(.linear)
        }
      }.frame(width: 260)
      Group {
        if let note = progress.note, progress.of ?? 0 > 0 {
          Text(note).lineLimit(1)
        } else if let files = progress.files, files > 0 {
          Rolling(
            text: "\(files.formatted()) files, \(size(progress.bytes ?? 0))", value: Double(files),
            rolls: false)
        } else {
          Text(" ")
        }
      }.foregroundStyle(.secondary)
    }.frame(maxWidth: .infinity, maxHeight: .infinity)
  }
}

struct Nothing: View {
  let symbol: String
  let title: String
  var note = ""
  var button = ""
  var action: () -> Void = {}
  var body: some View {
    VStack(spacing: 8) {
      Image(systemName: symbol).font(.system(size: 38, weight: .light))
        .foregroundStyle(symbol.hasPrefix("checkmark") ? AnyShapeStyle(Color.safe) : AnyShapeStyle(.tertiary))
        .padding(.bottom, 4)
      Text(title).font(.title3.weight(.semibold))
      if !note.isEmpty {
        Text(note).foregroundStyle(.secondary).multilineTextAlignment(.center).frame(maxWidth: 340)
      }
      if !button.isEmpty { Button(button, action: action).buttonStyle(Raised()).padding(.top, 6) }
    }.frame(maxWidth: .infinity, maxHeight: .infinity).padding(40)
  }
}

/// Something worth knowing at the top of a screen, with what to do about it.
struct Banner<Icon: View>: View {
  let title: String
  var note = ""
  var amount = ""
  var button = ""
  var color: Color = .edge
  var action: () -> Void = {}
  @ViewBuilder var icon: Icon
  var body: some View {
    HStack(spacing: 14) {
      icon
      VStack(alignment: .leading, spacing: 2) {
        Text(title).fontWeight(.semibold)
        if !note.isEmpty {
          Text(note).font(.callout).foregroundStyle(.secondary)
            .fixedSize(horizontal: false, vertical: true)
        }
      }
      Spacer(minLength: 12)
      if !amount.isEmpty {
        Text(amount).font(.title3.weight(.semibold)).foregroundStyle(Color.safe).monospacedDigit()
      }
      if !button.isEmpty { Button(button, action: action).buttonStyle(Raised()) }
    }
    .padding(.horizontal, 16).padding(.vertical, 13)
    .background(Color.card, in: RoundedRectangle(cornerRadius: 12, style: .continuous))
    .overlay(RoundedRectangle(cornerRadius: 12, style: .continuous).strokeBorder(color))
  }
}

/// The one bar that floats over a list: what's ticked, then how far along it
/// is, then how it went.
struct ActionBar: View {
  @ObservedObject var list: ListModel
  var items: [Finding]?  // what's ticked here, when it isn't the whole list
  var noun = "item"
  let verb: String
  var suffix = ""
  let act: ([Finding]) -> Void
  @EnvironmentObject var app: AppModel
  var body: some View {
    let items = items ?? list.selected
    let bytes = items.reduce(Int64(0)) { $0 + $1.size }
    ZStack {
      if list.applying {
        let done = list.progress.done ?? 0
        let of = max(1, list.progress.of ?? 1)
        FloatingBar {
          SwiftUI.ProgressView(value: Double(min(done, of)), total: Double(of)).frame(width: 110)
          Text("\(done.formatted()) of \(of.formatted())").monospacedDigit()
            .help(list.progress.note ?? "")
          if list.waiting > 0 {
            Button("Cancel \(list.waiting.formatted()) Waiting") { list.stopWaiting() }
              .buttonStyle(Raised())
          }
          // More can be ticked meanwhile; it goes right after.
          if !items.isEmpty && !verb.isEmpty {
            Button {
              act(items)
            } label: {
              Text("Add \(items.count.formatted())" + (bytes > 0 ? ", " + size(bytes) : ""))
                .fontWeight(.semibold).monospacedDigit().padding(.horizontal, 16)
                .padding(.vertical, 8).foregroundStyle(.white)
                .background(Color.accentColor, in: Capsule())
            }.buttonStyle(.plain).keyboardShortcut(.return, modifiers: .command)
          } else {
            Color.clear.frame(width: 4, height: 1)
          }
        }
      } else if list.outcome != nil {
        Done(list: list)
      } else if !items.isEmpty && !verb.isEmpty {
        FloatingBar {
          HStack(spacing: 0) {
            Text(plural(items.count, noun) + (bytes > 0 ? ", " : ""))
            if bytes > 0 {
              Rolling(text: size(bytes), value: Double(bytes)).fontWeight(.semibold)
              Text(suffix)
            }
          }
          Button {
            act(items)
          } label: {
            Text(verb).fontWeight(.semibold).padding(.horizontal, 16).padding(.vertical, 8)
              .foregroundStyle(.white).background(Color.accentColor, in: Capsule())
          }.buttonStyle(.plain).keyboardShortcut(.return, modifiers: .command)
        }
      }
    }
    .padding(.bottom, 18)
    .animation(.settle, value: items.isEmpty)
    .animation(.settle, value: list.applying)
    .animation(.settle, value: list.outcome?.result)
  }
}

struct FloatingBar<Content: View>: View {
  @ViewBuilder var content: Content
  var body: some View {
    HStack(spacing: 14) { content }
      .fixedSize().padding(.leading, 20).padding(.trailing, 8).frame(height: 52)
      .background(Glass(radius: 26))
      .shadow(color: .black.opacity(0.25), radius: 14, y: 5)
      .transition(.move(edge: .bottom).combined(with: .opacity))
  }
}

/// How it went, with the next sensible step.
struct Done: View {
  @ObservedObject var list: ListModel
  var undo: (() -> Void)?
  @EnvironmentObject var app: AppModel
  @State private var shows = false
  var body: some View {
    let bad = !list.stayed.isEmpty
    FloatingBar {
      Image(systemName: bad ? "exclamationmark.triangle" : "checkmark.circle.fill")
        .font(.title3).foregroundStyle(bad ? Color.look : .safe)
      Text(list.told).fontWeight(.medium).lineLimit(1)
      HStack(spacing: 8) {
        if bad {
          Button(shows ? "Hide" : "Why") { shows.toggle() }.buttonStyle(Raised())
            .popover(isPresented: $shows, arrowEdge: .top) { reasons }
          if !list.stuck.isEmpty {
            Button("Try Again") { list.apply(list.stuck) }.buttonStyle(Raised())
          }
        }
        if let undo { Button("Undo", action: undo).buttonStyle(Raised()) }
        if list.trashed > 0 {
          Button("Empty Trash") { app.askToEmpty() }.buttonStyle(Raised())
        }
        if list.outcome?.done.isEmpty == false && !["history", "sorting", "sort", "downloads"].contains(list.name) {
          Button("Show in History") {
            list.outcome = nil
            app.go(.history)
          }.buttonStyle(Raised())
        }
        Button("Done") { list.outcome = nil }.buttonStyle(Raised())
      }
    }
  }

  /// As tall as its words, and only scrolls when there are many.
  @ViewBuilder private var reasons: some View {
    let words = VStack(alignment: .leading, spacing: 12) {
      ForEach(list.stayed) { item in
        VStack(alignment: .leading, spacing: 2) {
          if !item.name.isEmpty { Text(item.name).fontWeight(.medium) }
          Text(sentence(item.why)).font(.callout).foregroundStyle(.secondary)
            .textSelection(.enabled).fixedSize(horizontal: false, vertical: true)
        }
      }
    }.padding(16).frame(width: 340, alignment: .leading)
    if list.stayed.count > 4 { ScrollView { words }.frame(height: 300) } else { words }
  }
}

/// The last look before anything happens: what goes, in a short list. Items
/// that can't come back are said so in red, and Return doesn't confirm them.
struct Confirm: View {
  let items: [Finding]
  let title: String
  let button: String
  var note = ""
  var allowsDirect = false
  var name: @MainActor (Finding) -> String = { Icons.title($0) }
  var icon: @MainActor (Finding) -> String = { $0.path }
  /// Gets the items it showed: closing the sheet clears the screen's own copy.
  let run: ([Finding], Bool) -> Void
  @Environment(\.dismiss) private var dismiss
  @AppStorage("deleteCachesDirectly") private var direct = false

  private struct Line: Identifiable {
    let id, icon, name, count: String
    let size: Int64
  }

  /// Forty caches are one line. Eight things are eight.
  private var lines: [Line] {
    let groups = Dictionary(grouping: items, by: \.group)
    if items.count > 8 && groups.count > 1 {
      return groups.map { group, rows in
        Line(
          id: group, icon: rows.max { $0.size < $1.size }.map(icon) ?? "", name: group,
          count: plural(rows.count, "item"), size: rows.reduce(0) { $0 + $1.size })
      }.sorted { $0.size > $1.size }
    }
    return items.map { Line(id: $0.id, icon: icon($0), name: name($0), count: "", size: $0.size) }
  }

  var body: some View {
    let quick = items.filter { !$0.direct.isEmpty }
    let gone = items.filter(\.permanent)
    let now = allowsDirect && direct && !quick.isEmpty
    let all = now && quick.count == items.count
    let lines = lines
    VStack(alignment: .leading, spacing: 14) {
      Text(title).font(.title3.weight(.semibold))
      ScrollView {
        VStack(spacing: 0) {
          ForEach(lines) { line in
            HStack(spacing: 10) {
              RowIcon(path: line.icon, side: 20)
              Text(line.name).lineLimit(1).truncationMode(.middle)
              Spacer()
              Text(line.count).foregroundStyle(.secondary)
              if line.size > 0 {
                Text(size(line.size)).fontWeight(.semibold).monospacedDigit()
                  .frame(minWidth: 70, alignment: .trailing)
              }
            }.padding(.vertical, 8)
            if line.id != lines.last?.id { Divider() }
          }
        }
      }
      .frame(height: min(300, CGFloat(lines.count) * 37))
      if allowsDirect && !quick.isEmpty {
        Toggle("Delete right away instead of using the Trash", isOn: $direct)
      }
      let words =
        all
        ? "You can’t put these back." : now
          ? "You can’t put the caches back. The rest goes to the Trash." : note
      if !words.isEmpty {
        Text(words).foregroundStyle(gone.isEmpty && !now ? .secondary : Color.red)
          .fixedSize(horizontal: false, vertical: true)
      }
      HStack(spacing: 10) {
        Spacer()
        Button("Cancel", role: .cancel) { dismiss() }.keyboardShortcut(.cancelAction)
        let action = {
          run(items, now)
          dismiss()
        }
        if gone.isEmpty && !now {
          Button(button, action: action).keyboardShortcut(.defaultAction)
        } else {
          Button(all ? "Delete" : button, role: .destructive, action: action).tint(.red)
            .buttonStyle(.borderedProminent)
        }
      }.controlSize(.large).padding(.top, 4)
    }
    .padding(22).frame(width: 440)
  }
}

extension View {
  /// Opens `sheet` while there are items to ask about.
  func asks<S: View>(_ items: Binding<[Finding]>, @ViewBuilder sheet: @escaping ([Finding]) -> S)
    -> some View
  {
    self.sheet(
      isPresented: Binding(
        get: { !items.wrappedValue.isEmpty }, set: { if !$0 { items.wrappedValue = [] } })
    ) { sheet(items.wrappedValue) }
  }
}
