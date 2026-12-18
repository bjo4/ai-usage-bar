// Token 用量：App 不自己讀對話記錄，而是執行 ai-usage 指令（ai-usage tokens --days 30 --json）再加總，
// 所以掃描方式與價格表只有指令那一份。指令每次執行都會把新的用量記進 token 記錄，只開 App 也會持續記錄。
// 關掉：設定檔最上層 "token_log": false（與指令共用），App 就不執行指令、也不顯示這一塊。
import Foundation

/// 指令輸出的一列：某一天、某個工具的某個帳號、某個模型
struct TokenRow {
    let day: String, tool: Tool, account: String, model: String
    let requests: Int, input: Int, cacheWrite: Int, cacheRead: Int, output: Int
    let cost: Double?        // 等同 API 價格（美元）；這個模型沒有價格 = nil
}

/// 幾列的合計。金額只加有價格的模型。
struct TokenSum {
    var requests = 0, input = 0, cacheWrite = 0, cacheRead = 0, output = 0
    var cost: Double?        // 一列有價格的都沒有 = nil
    var unpriced = false     // 裡面有沒有價格的模型（金額沒算到它）

    init(_ rows: [TokenRow] = []) { for r in rows { add(r) } }

    mutating func add(_ r: TokenRow) {
        requests += r.requests; input += r.input; cacheWrite += r.cacheWrite; cacheRead += r.cacheRead; output += r.output
        if let c = r.cost { cost = (cost ?? 0) + c } else { unpriced = true }
    }
}

enum TokenSpan: Int, CaseIterable, Identifiable {
    case today = 1, week = 7, month = 30
    var id: Int { rawValue }
    var title: String {
        switch self {
        case .today: L("今天", "Today")
        case .week: L("7 天", "7 days")
        case .month: L("30 天", "30 days")
        }
    }
    /// --dump 用的名稱
    var key: String { self == .today ? "today" : "\(rawValue)d" }
}

struct TokenModel: Identifiable { let name: String; let sum: TokenSum; var id: String { name } }
struct TokenAccount: Identifiable { let name: String; let sum: TokenSum; let models: [TokenModel]; var id: String { name } }
struct TokenGroup: Identifiable { let tool: Tool; let sum: TokenSum; let accounts: [TokenAccount]; var id: String { tool.prefix } }

struct TokenData {
    let to: String           // 指令算的「今天」（YYYY-MM-DD）。期間從這一天往回數，和 ai-usage tokens --days N 一樣
    let pricesAsOf: String   // 價格表是哪一天查的
    let rows: [TokenRow]

    private static let dayFormat: DateFormatter = {
        let f = DateFormatter()
        f.calendar = Calendar(identifier: .gregorian)
        f.locale = Locale(identifier: "en_US_POSIX")
        f.timeZone = TimeZone(identifier: "UTC")
        f.dateFormat = "yyyy-MM-dd"
        return f
    }()

    /// 期間的第一天
    func since(_ span: TokenSpan) -> String {
        guard let d = Self.dayFormat.date(from: to) else { return to }
        return Self.dayFormat.string(from: d.addingTimeInterval(-86400 * Double(span.rawValue - 1)))
    }

    func rows(_ span: TokenSpan) -> [TokenRow] {
        let first = since(span)
        return rows.filter { $0.day >= first && $0.day <= to }
    }

    func total(_ span: TokenSpan) -> TokenSum { TokenSum(rows(span)) }

    /// 工具 → 帳號（設定檔的順序，其餘依金額）→ 模型（依金額），和 ai-usage tokens 的表格同一個順序
    func groups(_ span: TokenSpan, config: AppConfig = AppConfig.load()) -> [TokenGroup] {
        func byCost(_ a: (String, TokenSum), _ b: (String, TokenSum)) -> Bool {
            let x = a.1.cost ?? -1, y = b.1.cost ?? -1
            return x != y ? x > y : a.1.output != b.1.output ? a.1.output > b.1.output : a.0 < b.0
        }
        let mine = rows(span)
        return Tool.allCases.compactMap { tool in
            let rs = mine.filter { $0.tool == tool }
            if rs.isEmpty { return nil }
            let order = config.tool(tool).order
            let accounts = Dictionary(grouping: rs, by: \.account).map { name, list -> (String, TokenSum, [TokenModel]) in
                let models = Dictionary(grouping: list, by: \.model).map { ($0.key, TokenSum($0.value)) }.sorted(by: byCost)
                return (name, TokenSum(list), models.map { TokenModel(name: $0.0, sum: $0.1) })
            }.sorted { a, b in
                let i = order.firstIndex(of: a.0) ?? order.count, j = order.firstIndex(of: b.0) ?? order.count
                return i != j ? i < j : byCost((a.0, a.1), (b.0, b.1))
            }
            return TokenGroup(tool: tool, sum: TokenSum(rs),
                              accounts: accounts.map { TokenAccount(name: $0.0, sum: $0.1, models: $0.2) })
        }
    }
}

enum TokenState {
    case off                 // 關掉了（設定檔 "token_log": false 或環境變數 AI_USAGE_NO_TOKEN_LOG）
    case loading             // 第一次還沒讀完
    case missing             // 這台電腦沒有 ai-usage 指令
    case failed(String)      // 指令沒給出看得懂的結果（原因）
    case ok(TokenData)
}

enum TokenLog {
    static let needs = "1.7.0"       // ai-usage 指令從這一版起有 token 記錄

    static var enabled: Bool {
        if !(ProcessInfo.processInfo.environment["AI_USAGE_NO_TOKEN_LOG"] ?? "").isEmpty { return false }
        guard let d = FileManager.default.contents(atPath: configPath), let root = json(d) else { return true }
        return (root["token_log"] as? Bool) != false
    }

    /// ai-usage 指令的位置：一行安裝、uv、pipx 放在 ~/.local/bin，Homebrew 放在 /opt/homebrew/bin 或 /usr/local/bin。
    /// 環境變數 AI_USAGE_CLI 可以指定別的（測試用）；指定了就只看那一個。
    static var command: String? {
        let fm = FileManager.default
        if let forced = ProcessInfo.processInfo.environment["AI_USAGE_CLI"], !forced.isEmpty {
            return fm.isExecutableFile(atPath: forced) ? forced : nil
        }
        return ["\(home)/.local/bin/ai-usage", "/opt/homebrew/bin/ai-usage", "/usr/local/bin/ai-usage"]
            .first { fm.isExecutableFile(atPath: $0) }
    }

    /// 指令的 JSON → 資料；不是預期的形狀 → nil。不認得的工具（比 App 新的指令）略過。
    static func parse(_ d: Data) -> TokenData? {
        guard let root = json(d), let to = root["to"] as? String, let list = root["rows"] as? [[String: Any]] else { return nil }
        func int(_ v: Any?) -> Int { num(v).map { Int($0) } ?? 0 }
        let rows = list.compactMap { r -> TokenRow? in
            guard let day = r["day"] as? String, let name = r["tool"] as? String,
                  let tool = Tool.allCases.first(where: { $0.prefix == name }),
                  let account = r["account"] as? String, let model = r["model"] as? String else { return nil }
            let variant = r["variant"] as? String ?? ""
            return TokenRow(day: day, tool: tool, account: account, model: variant.isEmpty ? model : "\(model) [\(variant)]",
                            requests: int(r["requests"]), input: int(r["input"]),
                            cacheWrite: int(r["cache_write"]) + int(r["cache_write_1h"]), cacheRead: int(r["cache_read"]),
                            output: int(r["output"]), cost: num(r["cost"]))
        }
        return TokenData(to: to, pricesAsOf: root["prices_as_of"] as? String ?? "", rows: rows)
    }

    /// 執行指令（順便讓它把新的用量記下來），讀最近 30 天。
    static func load() -> TokenState {
        guard enabled else { return .off }
        guard let cli = command else { return .missing }
        // 帳號認不出來時指令會寫「未知 / unknown」：跟 App 用同一種語言。新版檢查 App 自己會做。
        let r = run(cli, ["tokens", "--days", "30", "--json"], timeout: 300,
                    env: ["AI_USAGE_LANG": isZH ? "zh" : "en", "AI_USAGE_NO_UPDATE_CHECK": "1"])
        if r.code == 0, let data = parse(r.out) { return .ok(data) }
        if let v = version(cli), UpdateCheck.isNewer(needs, than: v) {
            return .failed(L("ai-usage 指令是 \(v) 版，token 用量要 \(needs) 以上，請更新指令",
                             "the ai-usage command is version \(v); token usage needs \(needs) or newer, please update it"))
        }
        if r.code == 0 { return .failed(L("看不懂 ai-usage 指令的輸出", "the output of the ai-usage command was not understood")) }
        let last = r.err.split(separator: "\n").last.map(String.init) ?? ""
        return .failed(last.isEmpty ? L("ai-usage 指令結束代碼 \(r.code)", "the ai-usage command ended with code \(r.code)")
                                    : String(last.prefix(160)))
    }
}

extension TokenLog {
    /// 指令的版本（ai-usage --version 印出「ai-usage 1.7.0」，不連網）；問不到 → nil
    static func version(_ cli: String) -> String? {
        let r = run(cli, ["--version"], timeout: 20)
        let words = String(decoding: r.out, as: UTF8.self).split(whereSeparator: { $0 == " " || $0 == "\n" })
        guard r.code == 0, words.count >= 2, !UpdateCheck.parse(String(words[1])).isEmpty else { return nil }
        return String(words[1])
    }
}

// MARK: - 顯示用的格式（和 ai-usage tokens 的表格相同）

/// 1234567 → 1.2M；0 → —
func tokenCount(_ v: Int) -> String {
    if v <= 0 { return "—" }
    let d = Double(v)
    if d < 999.95 { return String(v) }
    if d < 999.95e3 { return String(format: "%.1fK", d / 1e3) }
    if d < 999.95e6 { return String(format: "%.1fM", d / 1e6) }
    return String(format: "%.1fB", d / 1e9)
}

/// 12345.678 → $12,345.68；沒有價格 → —；不到一分錢 → <$0.01
func money(_ v: Double?) -> String {
    guard let v else { return "—" }
    if v > 0, v < 0.005 { return "<$0.01" }
    let parts = String(format: "%.2f", v).split(separator: ".")
    var whole = String(parts[0]), out = ""
    while whole.count > 3 {
        out = "," + whole.suffix(3) + out
        whole = String(whole.dropLast(3))
    }
    return "$" + whole + out + "." + (parts.count > 1 ? parts[1] : "00")
}
