// 評分：「建議」徽章用。規則與指令（Python 的 common.score / window_left / score_account）相同：
//   分數 = 倍數 × 7 天剩餘 % ÷ 距 7 天重置的小時數 × min(1, 5 小時剩餘 % ÷ 40)
// 兩邊各有一份實作，靠同一組案例保持一致：tests/score_vectors.json
//   Python：pytest tests/test_score.py　　App：AIUsage --selftest tests/score_vectors.json
// 改規則時兩邊一起改，並更新那個檔案。
import Foundation

enum Score {
    static let min5hLeft = 10.0    // 5 小時窗剩不到 10% → 排除（除非 30 分鐘內重置）
    static let min7dLeft = 3.0     // 週額度剩不到 3% → 排除
    static let full5h = 40.0       // 5 小時剩 ≥ 40% 視為不打折，以下線性打折

    /// 一個窗口：已用 %（nil = 沒有資料）、重置時間（epoch 秒）
    struct Window {
        var pct: Double?
        var resetsAt: Double?
    }

    /// (剩餘 %, 距重置小時)。
    /// - 沒有這個窗口，或已過重置時間（窗口換新了）：全滿、整個窗口的長度
    /// - 有用量但沒有重置時間：照用量算，時間當成整個窗口的長度
    static func windowLeft(_ w: Window?, hours: Double, now: Double) -> (left: Double, hours: Double) {
        guard let w, let pct = w.pct else { return (100, hours) }
        guard let reset = w.resetsAt else { return (100 - pct, hours) }
        if reset <= now { return (100, hours) }
        return (100 - pct, (reset - now) / 3600)
    }

    /// 分數；nil = 不可用。left 為剩餘 %，h 為距重置小時。
    static func score(left5: Double, h5: Double, left7: Double, h7: Double, weight: Double) -> Double? {
        if left7 < min7dLeft { return nil }
        if left5 < min5hLeft, h5 > 0.5 { return nil }
        let f5 = h5 <= 0.5 ? 1.0 : min(1.0, left5 / full5h)
        return weight * left7 / max(h7, 1) * f5
    }

    static func account(h5: Window?, d7: Window?, weight: Double, now: Double) -> Double? {
        let a = windowLeft(h5, hours: 5, now: now), b = windowLeft(d7, hours: 168, now: now)
        return score(left5: a.left, h5: a.hours, left7: b.left, h7: b.hours, weight: weight)
    }

    /// 設定檔裡的倍數：要是 ≥ 0 的數字，其他（字串、true/false、負數）當成 1
    static func weight(_ v: Any?) -> Double {
        guard let n = v as? NSNumber, CFGetTypeID(n) != CFBooleanGetTypeID() else { return 1 }
        let x = n.doubleValue
        return x >= 0 && x.isFinite ? x : 1
    }
}

extension Win {
    /// 評分用的形式；剩餘不明 = 沒有這個窗口的資料
    var scoreWindow: Score.Window? {
        left.map { Score.Window(pct: 100 - $0, resetsAt: resetsAt?.timeIntervalSince1970) }
    }
}

// MARK: - 自我測試

/// `AIUsage --selftest <tests/score_vectors.json>`：用和 Python 同一組案例驗證評分。回傳結束碼。
/// cases 直接驗算分數；rankings 走 App 實際的路徑（usedWin → ToolState.best）驗「建議」選誰；
/// backoffs 驗被 429 之後要等多久（ClaudeFetch.backoff）。
func selftest(_ path: String) -> Int32 {
    guard let d = FileManager.default.contents(atPath: path), let root = json(d) else {
        print("cannot read \(path)")
        return 2
    }
    func window(_ v: Any?) -> Score.Window? {
        guard let w = v as? [String: Any] else { return nil }
        return Score.Window(pct: num(w["pct"]), resetsAt: num(w["resetsAt"]))
    }
    func show(_ v: Double?) -> String { v.map { String($0) } ?? "null" }
    var failed = 0, total = 0

    for c in root["cases"] as? [[String: Any]] ?? [] {
        total += 1
        let got = Score.account(h5: window(c["h5"]), d7: window(c["d7"]),
                                weight: Score.weight(c["weight"]), now: num(c["now"]) ?? 0)
        let want = num(c["score"])
        let same: Bool
        if let got, let want { same = abs(got - want) <= 1e-9 * max(1, abs(want)) } else { same = got == nil && want == nil }
        if !same {
            failed += 1
            print("FAIL case \(c["name"] as? String ?? "?"): got \(show(got)), want \(show(want))")
        }
    }

    for r in root["rankings"] as? [[String: Any]] ?? [] {
        total += 1
        let now = Date(timeIntervalSince1970: num(r["now"]) ?? 0)
        var weights: [String: Double] = [:]
        let accounts = (r["accounts"] as? [[String: Any]] ?? []).map { a -> Account in
            let name = a["name"] as? String ?? "?"
            if a["weight"] != nil { weights[name] = Score.weight(a["weight"]) }
            return Account(name: name, current: false, plan: nil, note: nil, error: a["error"] as? String,
                           windows: [usedWin("5h", a["h5"]), usedWin("7d", a["d7"])])
        }
        let got = ToolState(accounts: accounts).best(.claude, weights: weights, now: now)
        let want = r["best"] as? String
        if got != want {
            failed += 1
            print("FAIL ranking \(r["name"] as? String ?? "?"): got \(got ?? "null"), want \(want ?? "null")")
        }
    }

    for c in root["backoffs"] as? [[String: Any]] ?? [] {
        total += 1
        let got = ClaudeFetch.backoff(c["retry_after"] as? String)
        if got != num(c["wait"]) {
            failed += 1
            print("FAIL backoff \(c["name"] as? String ?? "?"): got \(got), want \(show(num(c["wait"])))")
        }
    }

    if total == 0 {
        print("no cases in \(path)")
        return 2
    }
    print(failed == 0 ? "ok: \(total) checks" : "\(failed) of \(total) checks failed")
    return failed == 0 ? 0 : 1
}
