import SwiftUI

struct MapScreen: View {
  @ObservedObject var model: MapModel
  @ObservedObject var item: ListModel
  @Environment(\.room) private var room
  @EnvironmentObject var app: AppModel

  var body: some View {
    Group {
      if let map = model.map {
        drawn(map)
      } else {
        Scanning(title: "Opening the map", progress: Progress())
      }
    }
    .overlay(alignment: .bottom) {
      ActionBar(list: item, items: [], verb: "") { _ in }.padding(.bottom, 30)
    }
    .asks($app.picked) { items in
      Confirm(
        items: items, title: "Move “\(items[0].name)” to the Trash?", button: "Move to Trash",
        note: "Epura doesn’t know what this is for. You can put it back from History.",
        name: { $0.name }
      ) { items, _ in item.apply(items) }
    }
    .alert(
      "“\(app.refused?.name ?? "")” stays",
      isPresented: Binding(get: { app.refused != nil }, set: { if !$0 { app.refused = nil } }),
      presenting: app.refused
    ) { _ in
      Button("OK") {}
    } message: {
      Text(sentence($0.blocked) + ".")
    }
    .alert(
      "That didn’t work",
      isPresented: Binding(get: { !item.problem.isEmpty }, set: { if !$0 { item.problem = "" } })
    ) {
      Button("OK") {}
    } message: {
      Text(item.problem)
    }
  }

  @ViewBuilder private func drawn(_ map: DiskMap) -> some View {
    let focus = model.focus ?? map.top
    let (slices, items) = map.scanner.locked {
      (Rings.slices(focus), focus.kids.filter { $0.total > 0 }.sorted { $0.total > $1.total })
    }
    VStack(spacing: 0) {
      HStack(spacing: 0) {
        VStack(spacing: 14) {
          Sunburst(model: model, version: model.version, slices: slices, focus: focus) {
            app.pick($0)
          }
          if model.scanning || model.asked {
            HStack(spacing: 10) {
              SwiftUI.ProgressView(value: model.fraction).frame(width: 160)
              Rolling(
                text: "\(model.files.formatted()) files", value: Double(model.files), rolls: false
              )
              .foregroundStyle(.secondary)
            }
          } else if !app.checking.isEmpty {
            // Looking for Git projects in a big folder takes a moment.
            HStack(spacing: 10) {
              SwiftUI.ProgressView().controlSize(.small)
              Text("Checking “\(app.checking)”").foregroundStyle(.secondary).lineLimit(1)
                .truncationMode(.middle)
            }
          }
        }
        .padding(20).frame(minWidth: 340, maxWidth: .infinity, maxHeight: .infinity)
        .overlay(alignment: .topLeading) {
          if let above = model.above {
            Button {
              model.up()
            } label: {
              Label(
                above.name.count > 28 ? above.name.prefix(27) + "…" : above.name,
                systemImage: "chevron.left")
            }.buttonStyle(Raised()).padding(.leading, 20).padding(.top, 14)
              .help("Out to \(above.name) (Esc)")
          }
        }
        contents(items, of: focus).frame(width: room.wide ? 400 : 300)
      }
      Divider()
      path(focus)
    }
    .onExitCommand { model.up() }
  }

  private func contents(_ items: [Node], of focus: Node) -> some View {
    let rest = focus.total - items.prefix(Self.most).reduce(0) { $0 + $1.total }
    return GeometryReader { geo in
      ScrollView {
        VStack(spacing: 0) {
          LazyVStack(spacing: 0) {
            let peak = Double(items.first?.total ?? 1)
            ForEach(items.prefix(Self.most), id: \.self.identity) { node in
              let kind = Rings.kind(of: node)
              let lit = model.hover == node.identity
              if node !== items.first { Rule() }
              Button {
                // Nothing in it to draw: Finder shows it better.
                if node.isFile || node.kids.isEmpty, let path = node.path {
                  reveal(path)
                } else {
                  model.enter(node)
                }
              } label: {
                HStack(spacing: 11) {
                  if let path = node.path {
                    FileIcon(path: path, side: 22)
                  } else {
                    RoundedRectangle(cornerRadius: 4).fill(kind.color).frame(width: 14, height: 14)
                      .frame(width: 22)
                  }
                  VStack(alignment: .leading, spacing: 6) {
                    HStack {
                      Text(node.name).lineLimit(1).truncationMode(.middle)
                      Spacer(minLength: 6)
                      Text(size(node.total)).monospacedDigit().foregroundStyle(.secondary)
                    }
                    Meter(
                      value: Double(node.total), of: peak, color: kind.color, height: 2,
                      track: false)
                  }
                  Image(systemName: "chevron.right").font(.caption2.weight(.bold))
                    .foregroundStyle(.tertiary).opacity(node.kids.isEmpty ? 0 : 1)
                }
                .inRow().lit(over: lit)
              }
              .buttonStyle(.plain).help(node.kind?.note ?? node.path.map(short) ?? node.name)
              .onHover { inside in
                guard !model.scanning else { return }
                model.hover = inside ? node.identity : lit ? nil : model.hover
              }
              .contextMenu {
                if let path = node.path {
                  Button("Show in Finder") { reveal(path) }
                  Button("Copy Path") { copy(path) }
                  Divider()
                  Button("Move to Trash…") { app.pick(node) }
                    .disabled(item.applying || !app.checking.isEmpty)
                }
              }
            }
            // Otherwise the list doesn't add up to the number in the middle.
            if rest > 1_000_000 && !items.isEmpty && !model.scanning {
              Rule()
              HStack {
                Text(items.count > Self.most ? "Smaller items" : "Smaller files here")
                Spacer(minLength: 6)
                Text(size(rest)).monospacedDigit()
              }.foregroundStyle(.secondary).padding(.leading, 33).padding(.trailing, 17).inRow()
            }
            if items.isEmpty {
              Text(
                focus.kind?.note
                  ?? (focus.total > 0
                    ? "Only small files, \(size(focus.total)) in all." : "Nothing in here.")
              )
              .foregroundStyle(.secondary).padding()
            }
          }.listed()
        }.padding(.vertical, 14).padding(.trailing, Room.edge)
          .frame(minHeight: geo.size.height)  // a short list sits beside the ring's middle
      }
    }
  }

  private static let most = 200

  /// Where you are, like Finder's path bar.
  private func path(_ focus: Node) -> some View {
    var trail: [Node] = [focus]
    while let above = trail[0].parent {
      // "Applications › Applications" is the kind and the only folder in it.
      if above.parent != nil && above.kids.count == 1 && above.name == trail[0].name {
        trail[0] = above
      } else {
        trail.insert(above, at: 0)
      }
    }
    return ScrollView(.horizontal, showsIndicators: false) {
      HStack(spacing: 5) {
        ForEach(trail, id: \.self.identity) { node in
          if node.parent != nil {
            Image(systemName: "chevron.right").font(.caption2).foregroundStyle(.tertiary)
          }
          Button(node.name) { model.zoom(node) }.buttonStyle(Words())
            .foregroundStyle(node === trail.last ? .primary : .secondary)
        }
      }.font(.note).padding(.horizontal, 20)
    }.frame(height: 30)
  }
}
