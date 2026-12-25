import SwiftUI

struct MapScreen: View {
  @ObservedObject var model: MapModel
  @Environment(\.room) private var room
  @EnvironmentObject var app: AppModel

  var body: some View {
    if let map = model.map {
      let focus = model.focus ?? map.top
      let (slices, items) = map.scanner.locked {
        (Rings.slices(focus), focus.kids.filter { $0.total > 0 }.sorted { $0.total > $1.total })
      }
      VStack(spacing: 0) {
        HStack(spacing: 0) {
          VStack(spacing: 14) {
            Sunburst(model: model, version: model.version, slices: slices, focus: focus)
            if model.scanning {
              HStack(spacing: 10) {
                SwiftUI.ProgressView(value: model.fraction).frame(width: 160)
                Rolling(text: "\(model.files.formatted()) files", value: Double(model.files))
                  .foregroundStyle(.secondary)
              }
            }
          }
          .padding(20).frame(minWidth: 340, maxWidth: .infinity, maxHeight: .infinity)
          contents(items, of: focus).frame(width: room.wide ? 400 : 300)
        }
        Divider()
        path(focus)
      }
      .onExitCommand { model.up() }
    }
  }

  private func contents(_ items: [Node], of focus: Node) -> some View {
    ScrollView {
      LazyVStack(spacing: 0) {
        let peak = Double(items.first?.total ?? 1)
        ForEach(items.prefix(200), id: \.self.identity) { node in
          let kind = Rings.kind(of: node)
          let lit = model.hover == node.identity
          Button {
            if node.isFile, let path = node.path { reveal(path) } else { model.enter(node) }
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
                Meter(value: Double(node.total), of: peak, color: kind.color)
              }
              Image(systemName: "chevron.right").font(.caption2.weight(.bold))
                .foregroundStyle(.tertiary).opacity(node.kids.isEmpty ? 0 : 1)
            }
            .padding(.horizontal, 12).padding(.vertical, 9).contentShape(Rectangle())
            .background(.quaternary.opacity(lit ? 0.7 : 0), in: RoundedRectangle(cornerRadius: 7))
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
            }
          }
        }
        if let kind = focus.kind, items.isEmpty {
          Text(kind.note).foregroundStyle(.secondary).padding()
        }
      }.padding(8)
    }
  }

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
          Button(node.name) { model.enter(node) }.buttonStyle(.plain)
            .foregroundStyle(node === trail.last ? .primary : .secondary)
        }
      }.font(.callout).padding(.horizontal, 20)
    }.frame(height: 30)
  }
}

extension Node {
  var identity: ObjectIdentifier { ObjectIdentifier(self) }
}
