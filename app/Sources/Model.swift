// 資料模型與設定檔
import SwiftUI
import AppKit

struct Win: Identifiable {
    var id: String { (group ?? "") + label }
    let group: String?       // Agy：Gemini / Claude·GPT
    let label: String        // 5h / 7d
    let left: Double?        // 剩餘百分比；nil = 不明
    let resetsAt: Date?
    var noLimit = false      // 這個方案沒有這種額度（Claude：有的方案沒有 5 小時額度）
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
    let note: String?        // 例如「2時前的記錄」/ "recorded 2h ago"
    let error: String?
    let windows: [Win]
    var hint: String? = nil  // 數字是舊的時，為什麼查不到新的（顯示在額度下面）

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

    /// *-auto 會選的帳號（評分規則在 Score.swift，與指令相同）；同分取排前面的。Agy 看 Gemini 額度。
    func best(_ tool: Tool, weights: [String: Double], now: Date = Date()) -> String? {
        var top: (String, Double)?
        for a in accounts where a.error == nil {
            let h5 = a.h5?.scoreWindow, d7 = a.d7?.scoreWindow
            if tool == .agy, h5 == nil, d7 == nil { continue }      // 這個帳號還沒有用量記錄
            guard let s = Score.account(h5: h5, d7: d7, weight: weights[a.name] ?? 1,
                                        now: now.timeIntervalSince1970) else { continue }
            if s > (top?.1 ?? -1) { top = (a.name, s) }
        }
        return top?.0
    }
}

// MARK: - 介面語言

/// 中文或英文。順序：環境變數 AI_USAGE_LANG → 設定檔最上層的 "lang"（"zh" / "en"）→ macOS 的偏好語言 → 英文。
/// 啟動時決定一次；改了設定檔要重開 App。
let isZH: Bool = {
    func pick(_ v: String?) -> Bool? {
        guard let s = v?.trimmingCharacters(in: .whitespaces).lowercased() else { return nil }
        return s.hasPrefix("zh") ? true : s.hasPrefix("en") ? false : nil
    }
    if let forced = pick(ProcessInfo.processInfo.environment["AI_USAGE_LANG"]) { return forced }
    if let d = FileManager.default.contents(atPath: configPath), let root = json(d),
       let forced = pick(root["lang"] as? String) { return forced }
    return (Locale.preferredLanguages.first ?? "").lowercased().hasPrefix("zh")
}()

/// 依介面語言回傳中文或英文。兩種寫在一起，改文字時不會漏掉另一種。
func L(_ zh: String, _ en: String) -> String { isZH ? zh : en }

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
            if let v = x["weights"] as? [String: Any] { tc.weights = v.mapValues { Score.weight($0) } }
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

/// 時間單位：「2時34分」或 "2h34m"
let unitMin = L("分", "m"), unitHour = L("時", "h"), unitDay = L("天", "d")

func rel(_ d: Date, from now: Date = Date()) -> String {
    let s = Int(abs(d.timeIntervalSince(now)))
    if s < 3600 { return "\(max(1, s / 60))\(unitMin)" }
    if s < 86400 { return "\(s / 3600)\(unitHour)\(s % 3600 / 60)\(unitMin)" }
    return "\(s / 86400)\(unitDay)\(s % 86400 / 3600)\(unitHour)"
}

/// 「3分前」/ "3m ago"
func ago(_ d: Date, from now: Date = Date()) -> String {
    let t = rel(d, from: now)
    return L("\(t)前", "\(t) ago")
}
