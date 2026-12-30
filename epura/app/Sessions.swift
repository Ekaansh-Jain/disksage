import Foundation

/// One coding agent's session, as the engine read it from its log.
struct Agent: Decodable, Identifiable, Equatable {
  let id, tool, by, title, folder, root, project, copy, branch, state, why: String
  let since, started: Double
  let pid: Int32
  let shares: [String]

  var live: Bool { state != "finished" }
  var date: Date { Date(timeIntervalSince1970: since) }
  /// "reclaim", or "neat-app, a copy of reclaim".
  var place: String {
    copy.isEmpty ? project : project.isEmpty ? copy : "\(copy), a copy of \(project)"
  }
  /// What brings this session back in a terminal, in the right folder.
  var resume: String {
    "cd \(quoted(folder)) && " + (tool == "codex" ? "codex resume " : "claude --resume ") + quoted(id)
  }
}

/// One word for a shell, whatever is in it. This is read from logs, and gets pasted.
private func quoted(_ word: String) -> String {
  let plain = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_./"
  if !word.isEmpty, word.allSatisfy({ plain.contains($0) }) { return word }
  return "'" + word.replacingOccurrences(of: "'", with: "'\\''") + "'"
}

struct AgentsReport: Decodable, Equatable {
  struct Keeping: Decodable, Equatable {
    struct Tool: Decodable, Equatable {
      let id, name, problem: String
      let on: Bool
    }
    let on: Bool
    let tools: [Tool]
  }
  let sessions: [Agent]
  let keeping: Keeping
  let days: Int
}

/// What one session did, and whether its work is safe.
struct AgentWork: Decodable, Equatable {
  struct File: Decodable, Equatable, Identifiable {
    let path, name, what: String
    let when: Double
    var id: String { path }
  }
  struct Standing: Decodable, Equatable {
    let uncommitted, unpushed: Int
    let remote: Bool
    let branch: String
  }
  let id: String
  let files, outside: [File]
  let more, tests: Int
  let tested: Double
  let failed: Bool
  let both: [String]
  let git: Standing?
}

struct AgentChanges: Decodable {
  struct File: Decodable, Identifiable, Equatable {
    let path, what: String
    let added, removed: Int  // -1 for a file that isn't text
    var id: String { path }
  }
  let since: String
  let files: [File]
}

struct AgentLines: Decodable {
  let path: String
  let lines: [String]
  let cut: Bool
}

/// "18 min", for something that's going on.
func stretch(_ since: Date, to now: Date = Date()) -> String {
  let minutes = Int(max(0, now.timeIntervalSince(since)) / 60)
  if minutes < 1 { return "a moment" }
  if minutes < 60 { return "\(minutes) min" }
  if minutes < 48 * 60 { return "\(minutes / 60) h" }
  return "\(minutes / 1440) days"
}
