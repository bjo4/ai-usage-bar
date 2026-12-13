// 資料模型與設定檔
import SwiftUI
import AppKit

struct Win: Identifiable {
    var id: String { (group ?? "") + label }
    let group: String?       // Agy：Gemini / Claude·GPT
    let label: String        // 5h / 7d
    let left: Double?        // 剩餘百分比；nil = 不明
    let resetsAt: Date?
    var span: TimeInterval { label == "5h" ? 5 * 3600 : 7 * 86400 }   // 窗口長度
    /// 時間進度 0…1（窗口已過多少）；沒有進行中的窗口 = nil
    func elapsed(_ now: Date) -> Double? {
        guard let r = resetsAt, r > now else { return nil }
        return min(1, max(0, 1 - r.timeIntervalSince(now) / span))
    }
}

struct Account: Identifiable {
    var id: String { name }
    let name: String
    let current: Bool
    let plan: String?
    let note: String?        // 例如「2時前的記錄」
    let error: String?
    let windows: [Win]

    var groups: [(String?, [Win])] {
        var out: [(String?, [Win])] = []
        for w in windows {
            if let i = out.firstIndex(where: { $0.0 == w.group }) { out[i].1.append(w) } else { out.append((w.group, [w])) }
        }
        return out
    }
    /// 主要額度（Agy 用 Gemini）
    var h5: Win? { windows.first { $0.label == "5h" } }
    var d7: Win? { windows.first { $0.label == "7d" } }
    /// 實際可用 = 5h 與 7d 較少者
    var effective: Double? { [h5?.left, d7?.left].compactMap { $0 }.min() }
}

enum Tool: String, CaseIterable {
    case claude = "Claude", codex = "Codex", agy = "Antigravity"
    var prefix: String { switch self { case .claude: "claude"; case .codex: "codex"; case .agy: "agy" } }
    /// Claude 結果快取 10 分鐘（與 claude-usage 共用快取檔）；Codex / Agy 每 3 分鐘
    var interval: TimeInterval { self == .claude ? 600 : 180 }
    var logo: String { switch self { case .claude: "claude"; case .codex: "codex"; case .agy: "antigravity" } }
    var symbol: String { switch self { case .claude: "sparkle"; case .codex: "chevron.left.forwardslash.chevron.right"; case .agy: "atom" } }
    var tint: Color {
        switch self {
        case .claude: Color(red: 0.85, green: 0.47, blue: 0.34)
        case .codex: Color(red: 0.25, green: 0.65, blue: 0.55)
        case .agy: Color(red: 0.30, green: 0.52, blue: 0.95)
        }
    }
}

struct ToolState {
    var available = true     // 這台電腦有沒有這個工具的登入
    var accounts: [Account] = []
    var error: String?
    var updated: Date?
    var loading = false

    /// 與 *-auto 相同的評分：倍數 × 7d 剩餘 / 距 7d 重置小時 × min(1, 5h 剩餘/40)
    func best(_ tool: Tool, weights: [String: Double]) -> String? {
        var top: (String, Double)?
        for a in accounts where a.error == nil {
            let d7 = a.d7?.left ?? 100, h5 = a.h5?.left ?? 100
            if d7 < 3 { continue }
            let h5soon = (a.h5?.resetsAt?.timeIntervalSinceNow ?? .infinity) < 1800
            if h5 < 10, !h5soon { continue }
            let hrs = max(1, (a.d7?.resetsAt?.timeIntervalSinceNow ?? 7 * 86400) / 3600)
            let s = (weights[a.name] ?? 1) * d7 / hrs * (h5soon ? 1 : min(1, h5 / 40))
            if s > (top?.1 ?? -1) { top = (a.name, s) }
        }
        return top?.0
    }
}

// MARK: - 設定檔 ~/.config/ai-usage/config.json（與 CLI 共用）

let home = FileManager.default.homeDirectoryForCurrentUser.path
let configPath = ProcessInfo.processInfo.environment["AI_USAGE_CONFIG"] ?? "\(home)/.config/ai-usage/config.json"

struct ToolConfig {
    var defaultName = "personal"     // 原生登入（~/.claude、~/.codex）的名稱
    var order: [String] = []
    var weights: [String: Double] = [:]

    func ordered(_ names: [String]) -> [String] {
        order.filter(names.contains) + names.filter { !order.contains($0) }
    }
}

struct AppConfig {
    var tools: [String: ToolConfig] = [:]
    func tool(_ t: Tool) -> ToolConfig { tools[t.prefix] ?? ToolConfig() }

    static func load() -> AppConfig {
        var c = AppConfig()
        guard let d = FileManager.default.contents(atPath: configPath),
              let root = try? JSONSerialization.jsonObject(with: d) as? [String: Any] else { return c }
        for t in Tool.allCases {
            guard let x = root[t.prefix] as? [String: Any] else { continue }
            var tc = ToolConfig()
            if let v = x["default"] as? String { tc.defaultName = v }
            if let v = x["order"] as? [String] { tc.order = v }
            if let v = x["weights"] as? [String: Any] { tc.weights = v.compactMapValues { num($0) } }
            c.tools[t.prefix] = tc
        }
        return c
    }
}

let configTemplate = """
{
  "claude": { "default": "personal", "order": ["personal"], "weights": {} },
  "codex":  { "default": "personal", "order": ["personal"], "weights": {} },
  "agy":    { "order": [], "weights": {} }
}

"""

func openConfig() {
    if !FileManager.default.fileExists(atPath: configPath) {
        try? FileManager.default.createDirectory(atPath: (configPath as NSString).deletingLastPathComponent,
                                                 withIntermediateDirectories: true)
        try? configTemplate.write(toFile: configPath, atomically: true, encoding: .utf8)
    }
    NSWorkspace.shared.open([URL(fileURLWithPath: configPath)],
                            withApplicationAt: URL(fileURLWithPath: "/System/Applications/TextEdit.app"),
                            configuration: NSWorkspace.OpenConfiguration())
}

// MARK: - 小工具

func date(_ v: Any?) -> Date? { num(v).map { Date(timeIntervalSince1970: $0) } }
func num(_ v: Any?) -> Double? { (v as? Double) ?? (v as? Int).map(Double.init) ?? (v as? NSNumber)?.doubleValue }

func rel(_ d: Date, from now: Date = Date()) -> String {
    let s = Int(abs(d.timeIntervalSince(now)))
    if s < 3600 { return "\(max(1, s / 60))分" }
    if s < 86400 { return "\(s / 3600)時\(s % 3600 / 60)分" }
    return "\(s / 86400)天\(s % 86400 / 3600)時"
}
