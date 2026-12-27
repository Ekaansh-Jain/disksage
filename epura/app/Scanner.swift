import Darwin
import Foundation

/// What a part of the disk is for. The storage bar and the disk map share
/// these, so a color means the same thing everywhere.
enum Kind: Int, CaseIterable, Codable {
  case apps, developer, appData, documents, media, downloads, hidden, system

  var title: String {
    switch self {
    case .apps: return "Applications"
    case .developer: return "Developer"
    case .appData: return "App Data"
    case .documents: return "Documents"
    case .media: return "Photos & Media"
    case .downloads: return "Downloads"
    case .hidden: return "Private Data"
    case .system: return "macOS"
    }
  }

  var note: String {
    switch self {
    case .apps: return "Apps in both Applications folders"
    case .developer: return "Tools, SDKs, models and package caches"
    case .appData: return "Caches, settings and data your apps keep in Library"
    case .documents: return "Desktop, Documents and other folders in your home"
    case .media: return "Files in Pictures, Music and Movies"
    case .downloads: return "Your Downloads folder"
    case .hidden:
      return
        "Mail, Messages, your Photos and Music libraries, sandboxed apps, snapshots and the Trash. Epura doesn’t read these."
    case .system: return "The system itself, updates and virtual memory"
    }
  }
}

/// One folder (or one big file) on the disk. Sizes include everything inside.
final class Node {
  let name: String
  let isFile: Bool
  unowned let parent: Node?
  let root: Int  // which starting folder it came from, in a fixed order
  let base: String?  // full path, for starting folders only
  let identity: Int  // the same place in two scans has the same one
  fileprivate(set) var total: Int64 = 0
  fileprivate(set) var kids: [Node] = []
  var kind: Kind?

  init(_ name: String, parent: Node?, root: Int, base: String? = nil, isFile: Bool = false) {
    self.name = name
    self.parent = parent
    self.root = root
    self.base = base
    self.isFile = isFile
    var hasher = Hasher()
    hasher.combine(parent?.identity)
    hasher.combine(name)
    hasher.combine(base)
    identity = hasher.finalize()
  }

  var path: String? {
    if let base { return base }
    guard let above = parent?.path else { return nil }
    return above + "/" + name
  }
}

/// Reads folders in bulk (getattrlistbulk returns hundreds of names and sizes
/// per call) on several threads. It only ever reads names and sizes, never
/// follows links, never leaves the startup disk and never downloads iCloud files.
final class Scanner {
  /// Libraries that macOS guards with a question of its own ("Epura would like to
  /// access your photos"). Nothing in them can be cleaned, so they're never
  /// opened. Kept in step with is_guarded in scan.py.
  static func guarded(_ name: String, in folder: String) -> Bool {
    switch name {
    case "Photo Booth Library": return true
    // The Music and TV apps' own folders: macOS guards all of them.
    case "Music", "iTunes": return folder.hasSuffix("/Music")
    case "TV": return folder.hasSuffix("/Movies")
    case "com.apple.Music", "com.apple.TV": return folder.hasSuffix("/Library/Caches")
    case "Photos": return folder.hasSuffix("/Library")
    case "AddressBook", "CallHistoryDB", "CallHistoryTransactions":
      return folder.hasSuffix("/Library/Application Support")
    default:
      let name = name.lowercased()
      guard name.hasSuffix("library") else { return false }
      return [
        ".photoslibrary", ".photolibrary", ".aplibrary", ".migratedphotolibrary",
        ".musiclibrary", ".tvlibrary",
      ].contains { name.hasSuffix($0) }
    }
  }

  static let bigFile: Int64 = 5_000_000  // smaller files count toward their folder only

  private struct Link: Hashable {
    let device: Int32
    let inode: UInt64
  }

  private let state = NSCondition()
  private var queue: [(Node, String)] = []
  private var active = 0
  private var stopped = false
  private var links: [Link: (Node, String)] = [:]
  /// Asked what removing a folder frees, files that share their bytes with
  /// others (APFS clones, hard links) are counted apart, for each folder.
  private struct Shared: Hashable {
    let root: Int
    let id: UInt64
    let link: Bool
  }
  private struct Tally {
    var here = 0  // of its names or clones, how many are in this folder
    var alone: Int64 = 0  // what goes with them even when others stay
    var common: Int64 = 0  // what goes once all of them do
    let of: Int
  }
  private var tallies: [Shared: Tally] = [:]
  private var frees = false
  private(set) var files = 0
  private(set) var bytes: Int64 = 0
  private var stop: Set<String> = []
  private var keepsFiles = true

  func cancel() {
    state.lock()
    stopped = true
    state.broadcast()
    state.unlock()
  }

  var cancelled: Bool { locked { stopped } }

  func locked<T>(_ body: () -> T) -> T {
    state.lock()
    defer { state.unlock() }
    return body()
  }

  func run(
    _ roots: [Node], stop: Set<String> = [], keepsFiles: Bool = true, frees: Bool = false,
    quality: QualityOfService = .userInitiated
  ) {
    self.stop = stop
    self.frees = frees
    self.keepsFiles = keepsFiles
    queue = roots.reversed().compactMap { node in
      guard let path = node.base else { return nil }
      let place = path as NSString
      return Self.guarded(place.lastPathComponent, in: place.deletingLastPathComponent)
        ? nil : (node, path)
    }
    let workers = max(2, min(8, ProcessInfo.processInfo.activeProcessorCount - 1))
    let group = DispatchGroup()
    for _ in 0..<workers {
      group.enter()
      let thread = Thread {
        self.work()
        group.leave()
      }
      thread.qualityOfService = quality
      thread.start()
    }
    group.wait()
  }

  private func work() {
    let size = 256 * 1024
    let buffer = UnsafeMutableRawPointer.allocate(byteCount: size, alignment: 16)
    defer { buffer.deallocate() }
    // IOPOL_TYPE_VFS_MATERIALIZE_DATALESS_FILES, this thread, off.
    _ = setiopolicy_np(3, 1, 1)
    while true {
      state.lock()
      while queue.isEmpty && active > 0 && !stopped { state.wait() }
      if queue.isEmpty || stopped {
        state.broadcast()
        state.unlock()
        return
      }
      let (node, path) = queue.removeLast()
      active += 1
      state.unlock()
      let found = read(node, path, buffer, size)
      state.lock()
      node.kids.append(contentsOf: found.kids)
      node.kids.append(contentsOf: found.big)
      add(found.bytes, to: node)
      for (link, name, allocated) in found.links { count(link, node, path + "/" + name, allocated) }
      for (shared, alone, size, of) in found.shared {
        var tally = tallies[shared] ?? Tally(of: of)
        tally.here += 1
        tally.alone += alone
        tally.common = max(tally.common, size - alone)
        tallies[shared] = tally
      }
      files += found.files
      bytes += found.bytes
      for kid in found.kids { queue.append((kid, path + "/" + kid.name)) }
      active -= 1
      if !found.kids.isEmpty || active == 0 { state.broadcast() }
      state.unlock()
    }
  }

  /// What each folder shares with files elsewhere, after adding what it doesn't
  /// share to its size.
  func settle(_ roots: [Node]) -> [Int64] {
    var kept = [Int64](repeating: 0, count: roots.count)
    // One file under two names is still one file: the first folder has it.
    var first: [UInt64: Int] = [:]
    for shared in tallies.keys where shared.link {
      first[shared.id] = min(first[shared.id] ?? shared.root, shared.root)
    }
    for (shared, tally) in tallies {
      let all = tally.here >= tally.of
      roots[shared.root].total += tally.alone + (all ? tally.common : 0)
      if !all && (!shared.link || first[shared.id] == shared.root) {
        kept[shared.root] += tally.common
      }
    }
    return kept
  }

  private func add(_ size: Int64, to node: Node) {
    guard size != 0 else { return }
    var next: Node? = node
    while let current = next {
      current.total += size
      next = current.parent
    }
  }

  /// A file with several names counts once, always for the same name whichever
  /// thread meets it first. Otherwise two scans of the same disk would differ.
  private func count(_ link: Link, _ node: Node, _ path: String, _ size: Int64) {
    guard let (owner, name) = links[link] else {
      links[link] = (node, path)
      bytes += size
      return add(size, to: node)
    }
    if (node.root, path) < (owner.root, name) {
      links[link] = (node, path)
      add(-size, to: owner)
      add(size, to: node)
    }
  }

  private struct Found {
    var kids: [Node] = []
    var big: [Node] = []
    var links: [(Link, String, Int64)] = []
    var shared: [(Shared, Int64, Int64, Int)] = []
    var files = 0
    var bytes: Int64 = 0
  }

  private static let device: Int32 = {
    var info = stat()
    return stat(NSHomeDirectory(), &info) == 0 ? info.st_dev : 0
  }()

  private func read(
    _ node: Node, _ path: String, _ buffer: UnsafeMutableRawPointer, _ size: Int
  ) -> Found {
    var found = Found()
    let fd = open(path, O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC)
    guard fd >= 0 else { return single(node, path) }
    defer { close(fd) }
    var info = stat()
    guard fstat(fd, &info) == 0, info.st_dev == Self.device else { return found }

    var wanted = attrlist()
    wanted.bitmapcount = u_short(ATTR_BIT_MAP_COUNT)
    wanted.commonattr =
      attrgroup_t(ATTR_CMN_RETURNED_ATTRS) | attrgroup_t(bitPattern: ATTR_CMN_NAME)
      | attrgroup_t(ATTR_CMN_DEVID) | attrgroup_t(ATTR_CMN_OBJTYPE) | attrgroup_t(ATTR_CMN_FILEID)
    wanted.fileattr = attrgroup_t(ATTR_FILE_LINKCOUNT) | attrgroup_t(ATTR_FILE_ALLOCSIZE)
    let clones = [ATTR_CMNEXT_PRIVATESIZE, ATTR_CMNEXT_CLONEID, ATTR_CMNEXT_CLONE_REFCNT]
      .map { attrgroup_t($0) }
    var options: UInt64 = 0
    if frees {
      wanted.commonattr |= attrgroup_t(ATTR_CMN_FLAGS)
      wanted.forkattr = clones.reduce(0, |)
      options = UInt64(FSOPT_ATTR_CMN_EXTENDED)
    }
    while !stopped {
      let entries = getattrlistbulk(fd, &wanted, buffer, size, options)
      if entries < 0 && options != 0 {
        // A disk that can't say. Its files count in full.
        wanted.forkattr = 0
        options = 0
        continue
      }
      if entries <= 0 { break }
      var entry = buffer
      for _ in 0..<entries {
        let length = Int(entry.loadUnaligned(as: UInt32.self))
        var at = entry + 4
        let returned = at.loadUnaligned(as: attribute_set_t.self)
        at += MemoryLayout<attribute_set_t>.size
        let reference = at.loadUnaligned(as: attrreference_t.self)
        let text = at + Int(reference.attr_dataoffset)
        at += MemoryLayout<attrreference_t>.size
        let device = at.loadUnaligned(as: Int32.self)
        at += 4
        let type = at.loadUnaligned(as: UInt32.self)
        at += 4
        var flags: UInt32 = 0
        if returned.commonattr & attrgroup_t(ATTR_CMN_FLAGS) != 0 {
          flags = at.loadUnaligned(as: UInt32.self)
          at += 4
        }
        let inode = at.loadUnaligned(as: UInt64.self)
        at += 8
        entry += length
        func name() -> String { String(cString: text.assumingMemoryBound(to: CChar.self)) }
        if type == VDIR.rawValue {
          let name = name()
          if !stop.isEmpty && stop.contains(path + "/" + name) { continue }
          if Self.guarded(name, in: path) { continue }
          found.kids.append(Node(name, parent: node, root: node.root))
        } else if type != VLNK.rawValue,
          returned.fileattr & attrgroup_t(ATTR_FILE_ALLOCSIZE) != 0
        {
          let names = at.loadUnaligned(as: UInt32.self)
          let allocated = (at + 4).loadUnaligned(as: Int64.self)
          found.files += 1
          if frees {
            at += 12
            let has = clones.map { returned.forkattr & $0 != 0 }
            let alone = has[0] ? at.loadUnaligned(as: Int64.self) : allocated
            if has[0] { at += 8 }
            let id = has[1] ? at.loadUnaligned(as: UInt64.self) : 0
            if has[1] { at += 8 }
            let sharing = has[2] ? Int(at.loadUnaligned(as: UInt32.self)) : 1
            if names > 1 {
              found.shared.append(
                (Shared(root: node.root, id: inode, link: true), 0, allocated, Int(names)))
            } else if has[0] && has[1],
              sharing > 1 || (alone < allocated && flags & UInt32(UF_COMPRESSED) == 0)
            {
              // A copy that was changed since shares the rest, and macOS no longer
              // counts who with: at least one other. (Compressed files always
              // seem to have nothing of their own.)
              found.shared.append(
                (
                  Shared(root: node.root, id: id, link: false), min(max(0, alone), allocated),
                  allocated, max(2, sharing)
                ))
            } else {
              found.bytes += allocated
            }
          } else if names > 1 {
            found.links.append((Link(device: device, inode: inode), name(), allocated))
          } else {
            found.bytes += allocated
            if keepsFiles && allocated >= Self.bigFile {
              let file = Node(name(), parent: node, root: node.root, isFile: true)
              file.total = allocated
              found.big.append(file)
            }
          }
        }
      }
    }
    return found
  }

  /// A starting point that is a file, not a folder.
  private func single(_ node: Node, _ path: String) -> Found {
    var found = Found()
    var info = stat()
    guard node.base != nil, lstat(path, &info) == 0, info.st_mode & S_IFMT == S_IFREG else {
      return found
    }
    let allocated = Int64(info.st_blocks) * 512
    found.files = 1
    if info.st_nlink > 1 && frees {
      let shared = Shared(root: node.root, id: UInt64(info.st_ino), link: true)
      found.shared.append((shared, 0, allocated, Int(info.st_nlink)))
    } else if info.st_nlink > 1 {
      let link = Link(device: info.st_dev, inode: UInt64(info.st_ino))
      found.links.append((link, "", allocated))
    } else {
      found.bytes = allocated
    }
    return found
  }
}

/// The whole startup disk: what Epura may read, sorted into kinds, plus what
/// it can only weigh from outside.
final class DiskMap {
  // Other apps' private data. macOS asks before letting anyone in, so stay out.
  // Kept in step with PRIVATE_LIBRARY in space.py.
  static let privateLibrary: Set<String> = [
    "Containers", "Group Containers", "Mail", "Messages", "Safari", "Cookies", "Calendars",
    "Accounts", "IdentityServices", "Suggestions", "Reminders", "Passes",
    "PersonalizationPortrait", "HomeKit", "Sharing", "Metadata", "Biome", "Daemon Containers",
  ]

  let scanner = Scanner()
  let top: Node
  private let home = NSHomeDirectory()
  private var roots: [Node] = []
  private(set) var kinds: [Kind: Node] = [:]

  init() {
    top = Node(FileManager.default.displayName(atPath: "/"), parent: nil, root: 0)
    for kind in Kind.allCases {
      let node = Node(kind.title, parent: top, root: 0)
      node.kind = kind
      kinds[kind] = node
      top.kids.append(node)
    }
    let manager = FileManager.default
    func list(_ folder: String) -> [String] {
      ((try? manager.contentsOfDirectory(atPath: folder)) ?? []).sorted()
    }
    for name in list(home) where name != "Library" && name != ".Trash" {
      let kind: Kind
      switch name {
      case "Applications": kind = .apps
      case "Downloads": kind = .downloads
      case "Movies", "Music", "Pictures": kind = .media
      default: kind = name.hasPrefix(".") ? .developer : .documents
      }
      start(home + "/" + name, name, kind)
    }
    for name in list(home + "/Library") where !Self.privateLibrary.contains(name) {
      let developer = ["Developer", "Android", "pnpm", "Python"].contains(name)
      start(home + "/Library/" + name, name, developer ? .developer : .appData)
    }
    start("/Applications", "Applications", .apps)
    start("/opt/homebrew", "Homebrew", .developer)
    start("/usr/local", "/usr/local", .developer)
    start("/Library", "Shared Library", .appData)
  }

  /// Around folders that were read before.
  private init(_ top: Node) {
    self.top = top
    for node in top.kids { if let kind = node.kind { kinds[kind] = node } }
  }

  private func start(_ path: String, _ name: String, _ kind: Kind) {
    guard let parent = kinds[kind] else { return }
    let node = Node(name, parent: parent, root: roots.count, base: path)
    parent.kids.append(node)
    roots.append(node)
  }

  /// `quietly` leaves the processor and the disk to whatever you're doing.
  func scan(quietly: Bool = false) {
    scanner.run(roots, quality: quietly ? .utility : .userInitiated)
    weighTheRest()
  }

  private func weighTheRest() {
    let used = Disk.now().used
    scanner.locked {
      let system = ["/", "/System/Volumes/Preboot", "/System/Volumes/VM", "/System/Volumes/Update"]
        .reduce(Int64(0)) { $0 + Disk.used(by: $1) }
      let measured = top.total
      let rest = max(0, used - measured)
      kinds[.system]?.total = min(system, rest)
      kinds[.hidden]?.total = max(0, rest - system)
      top.total = measured + rest
    }
  }

  var sizes: [Kind: Int64] { kinds.mapValues(\.total) }

  /// The same places, one level deep, that `epura grew` compares.
  /// `shared` adds /Library, for what the whole disk is used for.
  func snapshot(shared: Bool = false) -> [String: Any] {
    var places: [String: Int64] = [:]
    var children: [String: [String: Int64]] = [:]
    scanner.locked {
      // Not `roots`: a map opened from disk has none.
      for root in top.kids.flatMap(\.kids) where shared || root.base != "/Library" {
        guard let path = root.base else { continue }
        places[path] = root.total
        let kids = root.kids.filter { $0.total >= 10_000_000 }
        if !kids.isEmpty {
          children[path] = Dictionary(kids.map { ($0.name, $0.total) }, uniquingKeysWith: +)
        }
      }
    }
    return ["places": places, "children": children]
  }
}

/// A finished map on disk, so the next launch opens with it. Every folder comes
/// right before what's inside it: flags, name, size, how many items follow.
extension DiskMap {
  private static let mark = Array("EpuraMap1".utf8)
  static let smallest: Int64 = 100_000  // smaller things stay part of their folder's size

  func saved() -> Data {
    var out = Self.mark
    func put(_ value: UInt64) {
      var value = value
      while value >= 0x80 {
        out.append(UInt8(value & 0x7f) | 0x80)
        value >>= 7
      }
      out.append(UInt8(value))
    }
    func put(_ text: String) {
      put(UInt64(text.utf8.count))
      out.append(contentsOf: text.utf8)
    }
    scanner.locked {
      var next = [top]
      while let node = next.popLast() {
        let kids = node.kids.filter { $0.total >= Self.smallest || $0.kind != nil }
        out.append(
          (node.isFile ? 1 : 0) | (node.base != nil ? 2 : 0) | (node.kind != nil ? 4 : 0))
        put(node.name)
        if let base = node.base { put(base) }
        if let kind = node.kind { put(UInt64(kind.rawValue)) }
        put(UInt64(max(0, node.total)))
        put(UInt64(kids.count))
        next.append(contentsOf: kids.reversed())
      }
    }
    return Data(out)
  }

  /// Nothing, rather than half a map, when the file isn't exactly right.
  convenience init?(saved data: Data) {
    let bytes = [UInt8](data)
    guard bytes.starts(with: Self.mark) else { return nil }
    var at = Self.mark.count
    func number() -> UInt64? {
      var value: UInt64 = 0
      var shift: UInt64 = 0
      while at < bytes.count, shift < 63 {
        let byte = bytes[at]
        at += 1
        value |= UInt64(byte & 0x7f) << shift
        if byte < 0x80 { return value }
        shift += 7
      }
      return nil
    }
    func text() -> String? {
      guard let count = number(), count <= UInt64(bytes.count - at) else { return nil }
      defer { at += Int(count) }
      return String(decoding: bytes[at..<at + Int(count)], as: UTF8.self)
    }
    func node(in parent: Node?) -> (Node, UInt64)? {
      guard at < bytes.count else { return nil }
      let flags = bytes[at]
      at += 1
      guard flags < 8, let name = text() else { return nil }
      var base: String?
      var kind: Kind?
      if flags & 2 != 0 {
        guard let path = text() else { return nil }
        base = path
      }
      if flags & 4 != 0 {
        guard let raw = number(), let known = Kind(rawValue: Int(raw)) else { return nil }
        kind = known
      }
      guard let total = number(), let kids = number() else { return nil }
      let node = Node(name, parent: parent, root: 0, base: base, isFile: flags & 1 != 0)
      node.kind = kind
      node.total = Int64(total)
      return (node, kids)
    }
    guard let (top, count) = node(in: nil) else { return nil }
    var open = [(top, count)]
    while let (parent, left) = open.last {
      guard left > 0 else {
        open.removeLast()
        continue
      }
      open[open.count - 1].1 -= 1
      guard let (kid, inside) = node(in: parent) else { return nil }
      parent.kids.append(kid)
      open.append((kid, inside))
    }
    guard at == bytes.count, Set(top.kids.compactMap(\.kind)).count == Kind.allCases.count else {
      return nil
    }
    self.init(top)
  }

  /// The way to a place from the top, which holds in the next map too.
  static func trail(to node: Node?) -> [Int] {
    var trail: [Int] = []
    var next = node
    while let current = next, current.parent != nil {
      trail.append(current.identity)
      next = current.parent
    }
    return trail.reversed()
  }

  /// The same place in this map, or the closest folder around it that's still there.
  func same(as node: Node) -> Node { place(at: Self.trail(to: node)) }

  func place(at trail: [Int]) -> Node {
    var found = top
    for identity in trail {
      guard let kid = found.kids.first(where: { $0.identity == identity }) else { break }
      found = kid
    }
    return found
  }

  /// The item at a path, or the closest folder around it that the map has.
  func node(at path: String) -> Node? {
    let starts = top.kids.flatMap(\.kids).filter { start in
      start.base.map { path == $0 || path.hasPrefix($0 + "/") } ?? false
    }
    guard var found = starts.max(by: { $0.base!.count < $1.base!.count }) else { return nil }
    for name in path.dropFirst(found.base!.count).split(separator: "/") {
      guard let kid = found.kids.first(where: { $0.name == name }) else { break }
      found = kid
    }
    return found
  }

  /// Something went to the Trash: it's off the map, and still on the disk.
  func drop(_ node: Node) {
    scanner.locked {
      guard let parent = node.parent else { return }
      parent.kids.removeAll { $0 === node }
      var next: Node? = parent
      while let current = next, current.parent != nil {
        current.total -= node.total
        next = current.parent
      }
      kinds[.hidden]?.total += node.total
    }
  }
}

struct Disk: Codable, Equatable {
  var total: Int64
  var free: Int64
  var used: Int64 { max(0, total - free) }

  static func now() -> Disk {
    var info = statfs()
    guard statfs(NSHomeDirectory(), &info) == 0 else { return Disk(total: 1, free: 0) }
    let block = Int64(info.f_bsize)
    return Disk(total: Int64(info.f_blocks) * block, free: Int64(info.f_bavail) * block)
  }

  /// Bytes one volume uses. Volumes share the disk's free space, so statfs can't say.
  static func used(by volume: String) -> Int64 {
    var wanted = attrlist()
    wanted.bitmapcount = u_short(ATTR_BIT_MAP_COUNT)
    wanted.volattr = attrgroup_t(ATTR_VOL_INFO) | attrgroup_t(ATTR_VOL_SPACEUSED)
    var answer = [UInt8](repeating: 0, count: 16)
    guard getattrlist(volume, &wanted, &answer, answer.count, 0) == 0 else { return 0 }
    return answer.withUnsafeBytes { $0.loadUnaligned(fromByteOffset: 4, as: Int64.self) }
  }
}

/// `Epura --measure`: the engine asks for the sizes of exact folders on stdin.
enum Measure {
  struct Job: Decodable {
    let paths: [String]
    let stop: [String]
  }

  static func main() throws {
    let job = try JSONDecoder().decode(
      Job.self, from: FileHandle.standardInput.readDataToEndOfFile())
    let roots = job.paths.enumerated().map { Node($1, parent: nil, root: $0, base: $1) }
    let scanner = Scanner()
    let output = FileHandle.standardOutput
    func send(_ value: [String: Any]) {
      guard var line = try? JSONSerialization.data(withJSONObject: value) else { return }
      line.append(10)
      try? output.write(contentsOf: line)
    }
    let done = DispatchSemaphore(value: 0)
    Thread.detachNewThread {
      scanner.run(roots, stop: Set(job.stop), keepsFiles: false, frees: true)
      done.signal()
    }
    while done.wait(timeout: .now() + 0.15) == .timedOut {
      let (files, bytes) = scanner.locked { (scanner.files, scanner.bytes) }
      send(["files": files, "bytes": bytes])
    }
    send(["files": scanner.files, "bytes": scanner.bytes])
    let shared = scanner.settle(roots)
    send(["sizes": roots.map(\.total), "shared": shared])
  }
}
