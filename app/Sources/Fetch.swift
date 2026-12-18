// 抓用量：直接讀 Keychain / auth.json，用 curl 查 API（走系統憑證庫，公司內部 CA 也能用）。
// 額度不依賴任何 CLI 腳本；Claude 的快取檔、agy 的用量記錄與 CLI（claude-usage / agy-account）格式相同、可共用。
// （token 用量是另一回事：那一塊由 ai-usage 指令算，見 Tokens.swift。）
// token 只經過 stdin 傳給 curl（-K -），不出現在指令列，也不寫進任何記錄（指令那邊的 common.curl 也是）。
import Foundation

// MARK: - Shell

struct RunResult { let out: Data; let err: String; let code: Int32 }

/// 執行外部程式；輸出寫到暫存檔（避免孫程序佔住 pipe 卡死），逾時就結束。env = 另外加上的環境變數。
func run(_ path: String, _ args: [String], input: String? = nil, timeout: TimeInterval = 60,
         env extra: [String: String] = [:]) -> RunResult {
    let p = Process()
    p.executableURL = URL(fileURLWithPath: path)
    p.arguments = args
    var env = ProcessInfo.processInfo.environment
    env["PATH"] = "\(home)/.local/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
    for (k, v) in extra { env[k] = v }
    p.environment = env
    p.currentDirectoryURL = URL(fileURLWithPath: home)
    let tmp = FileManager.default.temporaryDirectory
    let outURL = tmp.appendingPathComponent(UUID().uuidString), errURL = tmp.appendingPathComponent(UUID().uuidString)
    FileManager.default.createFile(atPath: outURL.path, contents: nil, attributes: [.posixPermissions: 0o600])
    FileManager.default.createFile(atPath: errURL.path, contents: nil, attributes: [.posixPermissions: 0o600])
    defer { try? FileManager.default.removeItem(at: outURL); try? FileManager.default.removeItem(at: errURL) }
    guard let outH = try? FileHandle(forWritingTo: outURL), let errH = try? FileHandle(forWritingTo: errURL) else {
        return RunResult(out: Data(), err: L("無法建立暫存檔", "cannot create a temporary file"), code: -1)
    }
    p.standardOutput = outH
    p.standardError = errH
    let inPipe = Pipe()
    p.standardInput = input == nil ? FileHandle.nullDevice : inPipe
    let done = DispatchSemaphore(value: 0)
    p.terminationHandler = { _ in done.signal() }
    do { try p.run() } catch { return RunResult(out: Data(), err: "\(error.localizedDescription)", code: -1) }
    if let input {
        inPipe.fileHandleForWriting.write(Data(input.utf8))
        try? inPipe.fileHandleForWriting.close()
    }
    if done.wait(timeout: .now() + timeout) == .timedOut {
        p.terminate()
        _ = done.wait(timeout: .now() + 2)
        return RunResult(out: Data(), err: L("逾時", "timed out"), code: -1)
    }
    try? outH.close(); try? errH.close()
    let out = (try? Data(contentsOf: outURL)) ?? Data()
    let err = (try? String(contentsOf: errURL, encoding: .utf8)) ?? ""
    return RunResult(out: out, err: err.trimmingCharacters(in: .whitespacesAndNewlines), code: p.terminationStatus)
}

enum Keychain {
    static func read(_ service: String, account: String? = nil) -> String? {
        var a = ["find-generic-password", "-s", service]
        if let account { a += ["-a", account] }
        let r = run("/usr/bin/security", a + ["-w"], timeout: 15)
        guard r.code == 0 else { return nil }
        let s = String(decoding: r.out, as: UTF8.self).trimmingCharacters(in: .whitespacesAndNewlines)
        return s.isEmpty ? nil : s
    }
    static func exists(_ service: String) -> Bool {
        run("/usr/bin/security", ["find-generic-password", "-s", service], timeout: 15).code == 0
    }
    /// Keychain 裡符合 `"svce"<blob>="<prefix>名稱"` 的名稱（只讀屬性，不讀密碼）
    static func services(prefix: String) -> [String] {
        let r = run("/usr/bin/security", ["dump-keychain"], timeout: 30)
        let text = String(decoding: r.out, as: UTF8.self)
        let re = try! NSRegularExpression(pattern: "\"svce\"<blob>=\"" + NSRegularExpression.escapedPattern(for: prefix) + "([^\"]+)\"")
        let names = re.matches(in: text, range: NSRange(text.startIndex..., in: text)).compactMap {
            Range($0.range(at: 1), in: text).map { String(text[$0]) }
        }
        return Array(Set(names)).sorted()
    }
}

/// curl：header（含 token）經 stdin 的設定檔傳入。回傳 (HTTP 狀態碼, body, 回應 header)
func curl(_ url: String, headers: [String: String], body: String? = nil, timeout: Int = 30) -> (code: Int, body: Data, headers: [String: String], err: String) {
    // 設定檔的字串：\ 和 " 要跳脫；換行會變成另一行設定，所以直接拒絕
    func quoted(_ s: String) -> String {
        "\"" + s.replacingOccurrences(of: "\\", with: "\\\\").replacingOccurrences(of: "\"", with: "\\\"") + "\""
    }
    if headers.contains(where: { ($0.key + $0.value).contains(where: \.isNewline) }) {
        return (0, Data(), [:], "header contains a line break")
    }
    var cfg = headers.map { "header = " + quoted("\($0.key): \($0.value)") }
    if let body { cfg.append("data = " + quoted(body)) }
    let hdrFile = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString).path
    defer { try? FileManager.default.removeItem(atPath: hdrFile) }
    let r = run("/usr/bin/curl", ["-sS", "-m", "\(timeout)", "-K", "-", "-D", hdrFile, "-w", "\n%{http_code}", url],
                input: cfg.joined(separator: "\n") + "\n", timeout: TimeInterval(timeout + 10))
    var text = String(decoding: r.out, as: UTF8.self)
    var code = 0
    if let nl = text.lastIndex(of: "\n") {
        code = Int(text[text.index(after: nl)...]) ?? 0
        text = String(text[..<nl])
    }
    var h: [String: String] = [:]
    if let raw = try? String(contentsOfFile: hdrFile, encoding: .utf8) {
        for line in raw.split(whereSeparator: \.isNewline) {
            guard let i = line.firstIndex(of: ":") else { continue }
            h[line[..<i].trimmingCharacters(in: .whitespaces).lowercased()] = line[line.index(after: i)...].trimmingCharacters(in: .whitespaces)
        }
    }
    return (code, Data(text.utf8), h, r.err)
}

/// 同時執行（各自連網，互不等待），結果照原本的順序
func concurrentMap<T, R>(_ items: [T], _ work: (T) -> R) -> [R] {
    guard items.count > 1 else { return items.map(work) }
    var out = [R?](repeating: nil, count: items.count)
    let lock = NSLock()
    DispatchQueue.concurrentPerform(iterations: items.count) { i in
        let r = work(items[i])
        lock.lock(); out[i] = r; lock.unlock()
    }
    return out.map { $0! }
}

/// 握著檔案鎖（flock，與 Python 那邊同一把）執行 body
func locked<T>(_ path: String, _ body: () -> T) -> T {
    try? FileManager.default.createDirectory(atPath: (path as NSString).deletingLastPathComponent,
                                             withIntermediateDirectories: true)
    let fd = open(path, O_CREAT | O_WRONLY, 0o644)
    if fd >= 0 { flock(fd, LOCK_EX) }
    defer { if fd >= 0 { flock(fd, LOCK_UN); close(fd) } }
    return body()
}

/// JSONSerialization 不接受 Optional：nil → NSNull
func orNull<T>(_ v: T?) -> Any { v.map { $0 as Any } ?? NSNull() }

func json(_ d: Data) -> [String: Any]? { try? JSONSerialization.jsonObject(with: d) as? [String: Any] }

/// ISO 8601（可能帶 6 位小數秒）或數字 → epoch 秒
func epoch(_ v: Any?) -> Double? {
    if let n = num(v) { return n }
    guard var s = v as? String, !s.isEmpty else { return nil }
    if let n = Double(s) { return n }
    s = s.replacingOccurrences(of: "\\.\\d+", with: "", options: .regularExpression)
    return ISO8601DateFormatter().date(from: s)?.timeIntervalSince1970
}

/// Claude / Codex 的窗口：pct = 已用 %。沒有窗口資料 = 目前沒有進行中的窗口（全部剩餘）。
func usedWin(_ label: String, _ v: Any?) -> Win {
    guard let d = v as? [String: Any] else { return Win(group: nil, label: label, left: 100, resetsAt: nil) }
    return Win(group: nil, label: label, left: num(d["pct"]).map { max(0, 100 - $0) }, resetsAt: date(d["resetsAt"]))
}

func currentName(_ path: String, fallback: String) -> String {
    let s = (try? String(contentsOfFile: path, encoding: .utf8))?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
    return s.isEmpty ? fallback : s
}

// MARK: - 用量記錄（與 Python 的 common.log_usage 同一個檔、同一把鎖、同樣的格式）

enum UsageLog {
    static let dir = "\(home)/.local/state/ai-usage"
    static let heartbeat = 1800     // 數字沒變時，最多每 30 分鐘記一筆

    /// h5 / d7：(已用 %, 重置時間)
    static func record(_ tool: String, _ account: String, family: String? = nil,
                       h5: (Double, Int?)?, d7: (Double, Int?)?) {
        guard h5 != nil || d7 != nil else { return }
        let now = Int(Date().timeIntervalSince1970)
        var rec: [String: Any] = ["t": now, "tool": tool, "account": account, "src": "app"]
        if let family { rec["family"] = family }
        var sig: [Any] = []
        for (k, w) in [("h5", h5), ("d7", d7)] {
            guard let w else { sig.append(NSNull()); continue }
            let p = (w.0 * 10).rounded() / 10
            rec[k] = p
            rec[k + "_reset"] = orNull(w.1)
            sig.append(p)    // 只比已用 %：5 小時窗還沒開始時，回報的重置時間會一直往後推
        }
        let key = [tool, account, family].compactMap { $0 }.joined(separator: "/")
        try? FileManager.default.createDirectory(atPath: dir, withIntermediateDirectories: true)
        let fd = open("\(dir)/.lock", O_CREAT | O_WRONLY, 0o644)
        guard fd >= 0 else { return }
        flock(fd, LOCK_EX)
        defer { flock(fd, LOCK_UN); close(fd) }
        var last = FileManager.default.contents(atPath: "\(dir)/last.json").flatMap(json) ?? [:]
        if let prev = last[key] as? [String: Any], let t = num(prev["t"]), now - Int(t) < heartbeat,
           (prev["sig"] as? NSArray)?.isEqual(to: sig) == true { return }
        let month = DateFormatter()
        month.dateFormat = "yyyy-MM"
        let path = "\(dir)/usage-\(month.string(from: Date())).jsonl"
        guard var line = try? JSONSerialization.data(withJSONObject: rec) else { return }
        line.append(0x0A)
        if !FileManager.default.fileExists(atPath: path) { FileManager.default.createFile(atPath: path, contents: nil) }
        guard let fh = FileHandle(forWritingAtPath: path) else { return }
        fh.seekToEndOfFile()
        fh.write(line)
        fh.closeFile()
        last[key] = ["t": now, "sig": sig]
        if let d = try? JSONSerialization.data(withJSONObject: last) {
            try? d.write(to: URL(fileURLWithPath: "\(dir)/last.json"), options: .atomic)
        }
    }

    /// {"pct", "resetsAt"} 形式的窗口（Claude 快取格式）
    static func win(_ v: Any?) -> (Double, Int?)? {
        guard let w = v as? [String: Any], let p = num(w["pct"]) else { return nil }
        return (p, num(w["resetsAt"]).map { Int($0) })
    }
}

// MARK: - Claude Code

enum ClaudeFetch {
    static let cacheDir = "\(home)/.cache/ai-usage"
    static let cachePath = "\(cacheDir)/claude-usage.json"
    static let probeModel = "claude-haiku-5-5"

    /// 被 429 之後幾秒內不再查：照回應的 retry-after（整數秒），最少 1 分鐘、最多 6 小時；
    /// 沒有這個 header、或不是整數秒 = 15 分鐘。
    /// 規則同 claude.py 的 backoff，共用案例在 tests/score_vectors.json 的 backoffs（AIUsage --selftest 會驗）。
    static func backoff(_ retryAfter: String?) -> TimeInterval {
        guard let s = retryAfter?.trimmingCharacters(in: .whitespacesAndNewlines), !s.isEmpty,
              s.utf8.allSatisfy({ $0 >= 48 && $0 <= 57 }) else { return 900 }
        return min(21600, max(60, Double(s) ?? 21600))
    }

    /// 沿用舊數字的原因（cached() 結果裡的 stale）→ 給人看的說明
    static func staleReason(_ name: String, _ stale: String?) -> String? {
        switch stale {
        case "expired": return L("登入的 token 過期了，執行 claude-as \(name) 一次就會更新",
                                 "login token expired; run claude-as \(name) once to renew it")
        case "429": return L("HTTP 429，晚點再查", "HTTP 429, will ask again later")
        default: return nil
        }
    }

    /// Claude Code 記的到期時間（毫秒）→ epoch 秒；沒記或看不懂 = nil（照常去查）
    static func expiry(_ v: Any?) -> Double? {
        guard let n = v as? NSNumber, CFGetTypeID(n) != CFBooleanGetTypeID() else { return nil }
        let x = n.doubleValue
        guard x > 0 else { return nil }
        return x > 1e11 ? x / 1000 : x
    }

    /// Claude Code 的原生登入 → (access token, 是否已過期)。只讀 Keychain、不寫：這個 token 只有 Claude Code 自己會更新。
    static func nativeLogin() -> (token: String, expired: Bool)? {
        guard let raw = Keychain.read("Claude Code-credentials"),
              let cred = json(Data(raw.utf8)), let oauth = cred["claudeAiOauth"] as? [String: Any],
              let token = oauth["accessToken"] as? String else { return nil }
        return (token, expiry(oauth["expiresAt"]).map { $0 <= Date().timeIntervalSince1970 } ?? false)
    }

    /// 用量查詢回報的狀態，代表這個帳號現在不能用嗎？allowed_warning = 還能用，只是快到上限（同 common.status_blocks）
    static func statusBlocks(_ status: String?) -> Bool {
        guard let status, !status.isEmpty else { return false }
        return !status.hasPrefix("allowed")
    }

    static func personal(_ name: String) -> [String: Any] {
        guard let (token, isExpired) = nativeLogin() else {
            return ["error": L("找不到 Claude Code 登入（先執行 claude 登入）", "No Claude Code login found (run claude and sign in first)")]
        }
        let expired = staleReason(name, "expired") ?? ""
        if isExpired {
            // 過期的 token 送出去只會換來 429（看起來像被限流），而且只有 Claude Code 會更新它：不送
            return ["expired": true, "error": expired]
        }
        let r = curl("https://api.anthropic.com/api/oauth/usage",
                     headers: ["Authorization": "Bearer \(token)", "anthropic-beta": "oauth-2025-04-20"])
        if r.code == 401 { return ["expired": true, "error": "HTTP 401" + L("（", " (") + expired + L("）", ")")] }
        if r.code == 429 {
            var e: [String: Any] = ["error": "HTTP 429"]
            if let wait = r.headers["retry-after"] { e["retry_after"] = wait }
            return e
        }
        guard r.code == 200, let d = json(r.body) else { return ["error": "HTTP \(r.code)"] }
        var res: [String: Any] = [:]
        for (key, name) in [("five_hour", "h5"), ("seven_day", "d7")] {
            if let w = d[key] as? [String: Any], let u = num(w["utilization"]) {
                res[name] = ["pct": u, "resetsAt": orNull(epoch(w["resets_at"]).map { Int($0) })]
            }
        }
        return res
    }

    /// setup-token 帳號：送 1 token 的請求，從回應 header 讀使用率
    static func probe(_ name: String) -> [String: Any] {
        guard let token = Keychain.read("claude-token-\(name)") else {
            return ["error": L("沒有 claude-token-\(name)（claude-add \(name)）", "No claude-token-\(name) (run claude-add \(name))")]
        }
        let payload = #"{"model":"\#(probeModel)","max_tokens":1,"system":"You are Claude Code, Anthropic's official CLI for Claude.","messages":[{"role":"user","content":"hi"}]}"#
        let r = curl("https://api.anthropic.com/v1/messages",
                     headers: ["Authorization": "Bearer \(token)", "anthropic-beta": "oauth-2025-04-20",
                               "anthropic-version": "2023-06-01", "content-type": "application/json"], body: payload)
        let p = "anthropic-ratelimit-unified-"
        guard let status = r.headers[p + "status"] else {
            var e: [String: Any] = ["error": "HTTP \(r.code) \(r.err)".trimmingCharacters(in: .whitespaces)]
            if r.code == 429, let wait = r.headers["retry-after"] { e["retry_after"] = wait }
            return e
        }
        var res: [String: Any] = [:]
        for (w, key) in [("5h", "h5"), ("7d", "d7")] {
            if let u = r.headers["\(p)\(w)-utilization"].flatMap(Double.init) {
                res[key] = ["pct": u * 100, "resetsAt": orNull(epoch(r.headers["\(p)\(w)-reset"]).map { Int($0) })]
            }
        }
        // 回應裡完全沒有 5 小時的 header = 這個方案沒有 5 小時額度。
        // 有的話一定會回報：剛送出的這個請求本身就會讓 5 小時窗開始。
        res["no5h"] = !r.headers.keys.contains(where: { $0.hasPrefix(p + "5h-") })
        if status != "allowed" { res["status"] = status }
        return res
    }

    // 快取與 claude-usage 共用（同一個檔案、同樣的鎖，見 claude.py）。兩種鎖：
    // - 資料鎖 cachePath.lock：只在讀、寫快取檔的那一下握著。Claude Code 的狀態列每次更新也要拿這把鎖，
    //   所以連網時不能握著它，否則查詢的那幾秒狀態列會卡住。
    // - 查詢鎖（每個帳號一把）：連網查詢的期間握著，讓同一個帳號同時只有一個行程去查；
    //   其他行程等它查完、直接用它寫進快取的結果。
    static var dataLock: String { cachePath + ".lock" }
    static func queryLock(_ name: String) -> String {
        "\(cacheDir)/claude-query-\(name.replacingOccurrences(of: "/", with: "_")).lock"
    }
    static func readCache() -> [String: Any] { FileManager.default.contents(atPath: cachePath).flatMap(json) ?? [:] }
    static func writeCache(_ cache: [String: Any]) {
        if let d = try? JSONSerialization.data(withJSONObject: cache) {
            try? d.write(to: URL(fileURLWithPath: cachePath), options: .atomic)
        }
    }

    /// 快取還新，但看不出這個方案有沒有 5 小時額度 → 值得查一次問清楚（問不到就隔一小時再問）。
    /// 帳號使用中的時候，快取一直由狀態列更新，輪不到查詢；而 Claude Code 給狀態列的資料分不出
    /// 「沒有 5 小時額度」和「5 小時窗還沒開始」。查到之後 no5h 留在結果裡，狀態列會沿用（cli.record_live）。
    /// 原生登入不問：它的回應一樣分不出來。規則同 claude.py 的 _ask_5h。
    static func ask5h(_ e: [String: Any], _ good: [String: Any], isDefault: Bool, now: Double) -> Bool {
        if isDefault || good["h5"] is [String: Any] || good["no5h"] != nil { return false }
        if let asked = num(e["asked5h"]), now - asked < 3600 { return false }
        return true
    }

    /// 不用連網就有答案 → (結果, 快取時間)；需要重查 → nil
    static func peek(_ name: String, isDefault: Bool, ttl: TimeInterval) -> ([String: Any], Double?)? {
        let now = Date().timeIntervalSince1970
        let e = locked(dataLock) { readCache()[name] as? [String: Any] ?? [:] }
        let at = num(e["at"])
        let good = at != nil ? e["r"] as? [String: Any] : nil
        let until = num(e["backoff_until"]) ?? 0
        let waiting = until > now
        if let good, let at, now - at < ttl {
            if waiting || !ask5h(e, good, isDefault: isDefault, now: now) { return (good, at) }
            return nil
        }
        if waiting {
            if isDefault, nativeLogin()?.expired == true {
                // 還在等，但真正的原因是 token 過期（過期的 token 每送一次就換來一個 429）：說這個，使用者才有辦法處理
                if var good { good["stale"] = "expired"; return (good, at) }
                return (["expired": true, "error": staleReason(name, "expired") ?? ""], nil)
            }
            if var good { good["stale"] = "429"; return (good, at) }
            let mins = Int((until - now) / 60) + 1
            return (["error": L("HTTP 429（約 \(mins) 分鐘後再查）", "HTTP 429 (next try in about \(mins) min)")], nil)
        }
        return nil
    }

    /// 回傳 (結果, 快取時間或 nil)。成功的結果寫入快取。
    /// 查不到新的（被 429、原生登入的 token 過期）而手上有上次成功的結果：回傳那份，多一個
    /// stale = "429" | "expired" 說明原因（只在回傳值裡，不寫進快取）。
    static func cached(_ name: String, isDefault: Bool, ttl: TimeInterval) -> ([String: Any], Double?) {
        if let hit = peek(name, isDefault: isDefault, ttl: ttl) { return hit }
        return locked(queryLock(name)) { () -> ([String: Any], Double?) in
            if let hit = peek(name, isDefault: isDefault, ttl: ttl) { return hit }       // 等查詢鎖的時候，別的行程可能已經查好了
            let r = isDefault ? personal(name) : probe(name)
            let now = Date().timeIntervalSince1970
            let failed = r["error"] as? String
            let stale = locked(dataLock) { () -> ([String: Any], Double?)? in
                var cache = readCache()
                var e = cache[name] as? [String: Any] ?? [:]
                guard let failed else {
                    cache[name] = ["at": now, "r": r]
                    writeCache(cache)
                    return nil
                }
                let at = num(e["at"])
                var good = at != nil ? e["r"] as? [String: Any] : nil
                let expired = r["expired"] as? Bool == true
                let fresh = good != nil && now - (at ?? 0) < ttl
                let limited = failed.contains("429") && !expired
                if limited { e["backoff_until"] = now + backoff(r["retry_after"] as? String) }
                if fresh { e["asked5h"] = now }            // 數字還新，這次只是想問方案有沒有 5 小時額度（ask5h）
                if limited || fresh {
                    cache[name] = e
                    writeCache(cache)
                }
                if fresh { return good.map { ($0, at) } }
                guard expired || limited else { return nil }   // 其他錯誤：照實回報
                good?["stale"] = expired ? "expired" : "429"   // expired 不記等待時間：Claude Code 一更新 token，下一次就查得到
                return good.map { ($0, at) }
            }
            if let stale { return stale }
            if failed == nil { UsageLog.record("claude", name, h5: UsageLog.win(r["h5"]), d7: UsageLog.win(r["d7"])) }
            return (r, nil)
        }
    }

    static func fetch(_ cfg: ToolConfig, ttl: TimeInterval) -> (available: Bool, accounts: [Account]) {
        let tokens = Keychain.services(prefix: "claude-token-").filter { $0 != cfg.defaultName }
        let hasNative = Keychain.exists("Claude Code-credentials")
        guard hasNative || !tokens.isEmpty else { return (false, []) }
        let names = cfg.ordered((hasNative ? [cfg.defaultName] : []) + tokens)
        let current = currentName("\(home)/.claude/.current-account", fallback: cfg.defaultName)
        let accounts = concurrentMap(names) { n -> Account in      // 帳號之間同時查
            let (r, at) = cached(n, isDefault: n == cfg.defaultName, ttl: ttl)
            var err = r["error"] as? String
            let status = r["status"] as? String
            if err == nil, let status, statusBlocks(status) { err = L("狀態 \(status)", "status \(status)") }
            // allowed_warning（還能用，只是接近上限）不是錯誤：數字照常顯示，接近上限由數字的顏色表達
            let note = at.flatMap { t -> String? in
                guard Date().timeIntervalSince1970 - t > 90 else { return nil }
                let age = rel(Date(timeIntervalSince1970: t))
                return L("\(age)前的資料", "data from \(age) ago")
            }
            var h5 = usedWin("5h", r["h5"])
            if r["h5"] == nil, r["no5h"] as? Bool == true {        // 沒有 5 小時額度：不顯示成「用了 0%」
                h5 = Win(group: nil, label: "5h", left: nil, resetsAt: nil, noLimit: true)
            }
            return Account(name: n, current: n == current, plan: nil, note: note, error: err,
                           windows: [h5, usedWin("7d", r["d7"])], hint: staleReason(n, r["stale"] as? String))
        }
        return (true, accounts)
    }
}

// MARK: - Codex

enum CodexFetch {
    static let accountsDir = "\(home)/.codex-accounts"

    static func query(_ dir: String, _ name: String) -> Account? {
        guard let d = FileManager.default.contents(atPath: "\(dir)/auth.json"), let auth = json(d),
              let tok = auth["tokens"] as? [String: Any], let access = tok["access_token"] as? String else {
            return Account(name: name, current: false, plan: nil, note: nil,
                           error: L("尚未登入（codex-as \(name) login）", "Not signed in (run codex-as \(name) login)"), windows: [])
        }
        let r = curl("https://chatgpt.com/backend-api/wham/usage",
                     headers: ["Authorization": "Bearer \(access)", "ChatGPT-Account-Id": tok["account_id"] as? String ?? "",
                               "User-Agent": "codex-cli"], timeout: 20)
        guard r.code == 200, let body = json(r.body) else {
            return Account(name: name, current: false, plan: nil, note: nil,
                           error: "HTTP \(r.code)" + (r.code == 401 ? L("（token 過期，開一次 codex 會自動更新）",
                                                                     " (token expired; start codex once to refresh it)") : ""),
                           windows: [])
        }
        let rl = body["rate_limit"] as? [String: Any] ?? [:]
        var wins: [String: Win] = [:]
        var logged: [String: (Double, Int?)] = [:]
        // 依窗口長度分類（prolite 的 primary 就是 7 天）
        for key in ["primary_window", "secondary_window"] {
            guard let x = rl[key] as? [String: Any], let used = num(x["used_percent"]) else { continue }
            let label = (num(x["limit_window_seconds"]) ?? 0) <= 6 * 3600 ? "5h" : "7d"
            wins[label] = Win(group: nil, label: label, left: max(0, 100 - used), resetsAt: date(x["reset_at"]))
            logged[label] = (used, num(x["reset_at"]).map { Int($0) })
        }
        UsageLog.record("codex", name, h5: logged["5h"], d7: logged["7d"])
        let limited = (rl["limit_reached"] as? Bool ?? false) || (rl["allowed"] as? Bool) == false
        return Account(name: name, current: false, plan: body["plan_type"] as? String, note: nil,
                       error: limited ? L("已達用量上限", "usage limit reached") : nil,
                       windows: ["5h", "7d"].compactMap { wins[$0] })
    }

    static func fetch(_ cfg: ToolConfig) -> (available: Bool, accounts: [Account]) {
        let fm = FileManager.default
        let extra = ((try? fm.contentsOfDirectory(atPath: accountsDir)) ?? [])
            .filter { !$0.hasPrefix(".") && $0 != cfg.defaultName }
            .filter { var dir: ObjCBool = false; return fm.fileExists(atPath: "\(accountsDir)/\($0)", isDirectory: &dir) && dir.boolValue }
            .sorted()
        let hasNative = fm.fileExists(atPath: "\(home)/.codex/auth.json")
        guard hasNative || !extra.isEmpty else { return (false, []) }
        let current = currentName("\(accountsDir)/.current", fallback: cfg.defaultName)
        let names = cfg.ordered((hasNative ? [cfg.defaultName] : []) + extra)
        let accounts = concurrentMap(names) { n -> Account? in     // 帳號之間同時查
            guard let a = query(n == cfg.defaultName ? "\(home)/.codex" : "\(accountsDir)/\(n)", n) else { return nil }
            return Account(name: a.name, current: n == current, plan: a.plan, note: a.note, error: a.error, windows: a.windows)
        }
        return (true, accounts.compactMap { $0 })
    }
}

// MARK: - Antigravity CLI（agy）

enum AgyFetch {
    static let slots = ["antigravity-unified", "antigravity"]   // 新版 / 舊版登入位置（service: gemini）
    static let prefix = "agy-token-"
    static let cacheDir = "\(home)/.gemini/agy-accounts"        // 與 agy-account 共用
    static let families = ["Gemini Models": "gemini", "Claude and GPT models": "claude"]

    static var binary: String? {
        ["\(home)/.local/bin/agy", "/opt/homebrew/bin/agy", "/usr/local/bin/agy"].first { FileManager.default.isExecutableFile(atPath: $0) }
    }

    static func email(_ value: String) -> String? {
        guard let i = value.firstIndex(of: ":") else { return nil }
        var b64 = String(value[value.index(after: i)...])
        b64 += String(repeating: "=", count: (4 - b64.count % 4) % 4)
        guard let d = Data(base64Encoded: b64), let j = json(d) else { return nil }
        return j["id_token_email"] as? String
    }

    /// `agy usage` 的 tab 分隔輸出 → {gemini: {5h: {left, resetsAt}, 7d: …}, claude: …}
    static func parseUsage(_ text: String) -> [String: [String: [String: Any]]] {
        var out: [String: [String: [String: Any]]] = [:]
        for line in text.split(separator: "\n") {
            let parts = line.components(separatedBy: "\t")
            guard parts.count >= 3, parts[2].contains("%") else { continue }
            let famName = parts[0].trimmingCharacters(in: .whitespaces)
            let fam = families[famName] ?? famName
            let win = parts[1].contains("Weekly") ? "7d" : parts[1].contains("Five Hour") ? "5h" : parts[1]
            guard let left = Double(parts[2].trimmingCharacters(in: .whitespaces).replacingOccurrences(of: "%", with: "")) else { continue }
            // 兩個欄位一定都寫（沒有重置時間 = null）：這份記錄 agy-account 也會讀
            var w: [String: Any] = ["left": left, "resetsAt": NSNull()]
            if parts.count > 3, let e = epoch(parts[3].trimmingCharacters(in: .whitespaces)) { w["resetsAt"] = Int(e) }
            out[fam, default: [:]][win] = w
        }
        return out
    }

    static func fetch(_ cfg: ToolConfig) -> (available: Bool, accounts: [Account]) {
        guard let agy = binary else { return (false, []) }
        let saved = cfg.ordered(Keychain.services(prefix: prefix))
        let slotEmail = slots.lazy.compactMap { Keychain.read("gemini", account: $0) }.first.flatMap(email)
        guard !saved.isEmpty || slotEmail != nil else { return (false, []) }
        let emails = Dictionary(uniqueKeysWithValues: saved.map { ($0, Keychain.read(prefix + $0).flatMap(email)) })
        var current = saved.first { emails[$0] != nil && emails[$0]! == slotEmail }
        var names = saved
        if current == nil, let e = slotEmail { current = e; names.insert(e, at: 0) }   // 登入了但還沒存成帳號
        let now = Date().timeIntervalSince1970

        return (true, names.map { n -> Account in
            var usage: [String: Any] = [:]
            var note: String?
            if n == current {
                let r = run(agy, ["usage"], timeout: 60)
                let u = parseUsage(String(decoding: r.out, as: UTF8.self))
                if !u.isEmpty {
                    usage = u
                    for (fam, ws) in u {
                        func w(_ k: String) -> (Double, Int?)? {
                            guard let x = ws[k], let left = num(x["left"]) else { return nil }
                            return (100 - left, num(x["resetsAt"]).map { Int($0) })
                        }
                        UsageLog.record("agy", n, family: fam, h5: w("5h"), d7: w("7d"))
                    }
                    if saved.contains(n) {   // 與 agy-account record 相同格式
                        try? FileManager.default.createDirectory(atPath: cacheDir, withIntermediateDirectories: true)
                        let rec: [String: Any] = ["name": n, "email": orNull(slotEmail), "at": Int(now), "usage": u]
                        if let d = try? JSONSerialization.data(withJSONObject: rec) {
                            try? d.write(to: URL(fileURLWithPath: "\(cacheDir)/\(n).json"), options: .atomic)
                        }
                    }
                }
            }
            if usage.isEmpty, let d = FileManager.default.contents(atPath: "\(cacheDir)/\(n).json"), let rec = json(d) {
                usage = rec["usage"] as? [String: Any] ?? [:]
                if let at = num(rec["at"]) {
                    let age = rel(Date(timeIntervalSince1970: at))
                    note = L("\(age)前的記錄", "recorded \(age) ago")
                }
            }
            func win(_ fam: String, _ group: String, _ label: String) -> Win {
                let w = (usage[fam] as? [String: Any])?[label] as? [String: Any] ?? [:]
                var left = num(w["left"]), reset = num(w["resetsAt"])
                if let r = reset, r <= now { left = 100; reset = nil }   // 已過重置時間 = 全滿
                return Win(group: group, label: label, left: left, resetsAt: reset.map { Date(timeIntervalSince1970: $0) })
            }
            return Account(name: n, current: n == current, plan: saved.contains(n) ? nil : L("未存", "unsaved"),
                           note: note,
                           error: usage.isEmpty ? L("尚無記錄（用這個帳號開一次 agy）", "no record yet (start agy once with this account)") : nil,
                           windows: [win("gemini", "Gemini", "5h"), win("gemini", "Gemini", "7d"),
                                     win("claude", "Claude·GPT", "5h"), win("claude", "Claude·GPT", "7d")])
        })
    }
}
