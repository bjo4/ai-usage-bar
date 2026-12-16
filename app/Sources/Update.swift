// 檢查有沒有新版：看 GitHub 最新 Release 的版本號（releases/latest 轉址到哪個 tag），請求裡不帶任何資料。
// 一天最多查一次，快取 ~/.cache/ai-usage/update.json 與指令（ai-usage）共用。
// 關掉自動檢查：設定檔最上層加 "update_check": false（選單裡的「檢查更新」仍可手動查）。
import Foundation

enum UpdateStatus: Equatable {
    case idle, checking, upToDate, failed
    case available(String)
}

enum UpdateCheck {
    static let releases = "https://github.com/bjo4/ai-usage-bar/releases"
    static let cachePath = "\(home)/.cache/ai-usage/update.json"
    static let ttl: TimeInterval = 86400      // 查到之後一天內不再查
    static let retry: TimeInterval = 3600     // 查失敗：一小時後再試

    /// App 的版本（從 .app 執行才有；直接跑執行檔時是 nil，就不比較）
    static var current: String? { Bundle.main.infoDictionary?["CFBundleShortVersionString"] as? String }

    static var enabled: Bool {
        guard let d = FileManager.default.contents(atPath: configPath), let root = json(d) else { return true }
        return (root["update_check"] as? Bool) != false
    }

    /// "v1.4.0" → [1, 4]（尾端的 0 去掉，1.4 和 1.4.0 是同一版）；看不懂 → []
    static func parse(_ v: String) -> [Int] {
        var s = Substring(v.trimmingCharacters(in: .whitespacesAndNewlines))
        if s.hasPrefix("v") { s = s.dropFirst() }
        var out: [Int] = []
        for part in s.split(separator: ".", omittingEmptySubsequences: false) {
            guard let n = Int(part) else { break }
            out.append(n)
        }
        while out.count > 1, out.last == 0 { out.removeLast() }
        return out
    }

    static func isNewer(_ a: String, than b: String) -> Bool {
        let x = parse(a), y = parse(b)
        guard !x.isEmpty, !y.isEmpty else { return false }
        for i in 0..<max(x.count, y.count) {
            let p = i < x.count ? x[i] : 0, q = i < y.count ? y[i] : 0
            if p != q { return p > q }
        }
        return false
    }

    /// 問 GitHub 最新 Release 的版本號（不含 v）
    static func fetchLatest() -> String? {
        let r = run("/usr/bin/curl", ["-sI", "-m", "8", "-o", "/dev/null", "-w", "%{redirect_url}", "\(releases)/latest"], timeout: 12)
        let url = String(decoding: r.out, as: UTF8.self).trimmingCharacters(in: .whitespacesAndNewlines)
        guard let range = url.range(of: "/releases/tag/") else { return nil }
        var tag = url[range.upperBound...]
        if tag.hasPrefix("v") { tag = tag.dropFirst() }
        return parse(String(tag)).isEmpty || tag.contains("/") ? nil : String(tag)
    }

    private static func save(checked: Double, latest: String?) {
        try? FileManager.default.createDirectory(atPath: (cachePath as NSString).deletingLastPathComponent,
                                                 withIntermediateDirectories: true)
        let obj: [String: Any] = ["checked": Int(checked), "latest": orNull(latest)]
        if let d = try? JSONSerialization.data(withJSONObject: obj) {
            try? d.write(to: URL(fileURLWithPath: cachePath), options: .atomic)
        }
    }

    /// 最新版本號。force = 一定重查（查不到回 nil）；否則一天查一次，查失敗沿用上次查到的。
    static func latest(force: Bool) -> String? {
        let c = FileManager.default.contents(atPath: cachePath).flatMap(json) ?? [:]
        let old = c["latest"] as? String
        let now = Date().timeIntervalSince1970
        if !force, let t = num(c["checked"]), now - t >= 0, now - t < ttl { return old }
        if let v = fetchLatest() {
            save(checked: now, latest: v)
            return v
        }
        if force { return nil }
        save(checked: now - ttl + retry, latest: old)
        return old
    }

    /// 自動檢查用：有比目前新的版本就回傳版本號
    static func available() -> String? {
        guard let cur = current, let v = latest(force: false), isNewer(v, than: cur) else { return nil }
        return v
    }

    /// 手動檢查用：當場重查
    static func checkNow() -> UpdateStatus {
        guard let v = latest(force: true) else { return .failed }
        guard let cur = current else { return .upToDate }
        return isNewer(v, than: cur) ? .available(v) : .upToDate
    }
}
