// 狀態：定時抓三個工具的用量，以及 token 用量（Tokens.swift）
import SwiftUI

/// rawValue 存在使用者的偏好設定裡（@AppStorage("barMode")），不要改；顯示用 title。
enum BarMode: String, CaseIterable {
    case rings = "圓環", icon = "只有圖示"
    var title: String { self == .rings ? L("圓環", "Rings") : L("只有圖示", "Icon only") }
}

/// 在背景執行緒抓一個工具的用量
func fetchTool(_ t: Tool, manual: Bool = false) async -> (available: Bool, accounts: [Account]) {
    await withCheckedContinuation { cont in
        DispatchQueue.global(qos: .utility).async {
            let cfg = AppConfig.load().tool(t)
            switch t {
            case .claude: cont.resume(returning: ClaudeFetch.fetch(cfg, ttl: manual ? 120 : 600))
            case .codex: cont.resume(returning: CodexFetch.fetch(cfg))
            case .agy: cont.resume(returning: AgyFetch.fetch(cfg))
            }
        }
    }
}

@MainActor @Observable
final class Store {
    var states: [Tool: ToolState] = Dictionary(uniqueKeysWithValues: Tool.allCases.map { ($0, ToolState()) })
    var now = Date()
    var update: UpdateStatus = .idle
    var tokens: TokenState = .off
    var tokensLoading = false
    var tokensUpdated: Date?
    private var timers: [Timer] = []

    init(autostart: Bool = true) {
        guard autostart else { return }
        // Token 用量：啟動時讀一次，之後每 10 分鐘（指令只讀對話記錄新增的部分，很快）
        if TokenLog.enabled { tokens = .loading }
        Task { await refreshTokens() }
        timers.append(Timer.scheduledTimer(withTimeInterval: 600, repeats: true) { [weak self] _ in
            Task { @MainActor in await self?.refreshTokens() }
        })
        for t in Tool.allCases {
            Task { await refresh(t) }
            timers.append(Timer.scheduledTimer(withTimeInterval: t.interval, repeats: true) { [weak self] _ in
                Task { @MainActor in await self?.refresh(t) }
            })
        }
        timers.append(Timer.scheduledTimer(withTimeInterval: 30, repeats: true) { [weak self] _ in
            Task { @MainActor in self?.now = Date() }
        })
        // 新版檢查：啟動時一次，之後每 6 小時看一次（實際一天最多連網一次，其餘讀快取）
        Task { await checkUpdate() }
        timers.append(Timer.scheduledTimer(withTimeInterval: 6 * 3600, repeats: true) { [weak self] _ in
            Task { @MainActor in await self?.checkUpdate() }
        })
    }

    /// manual = 使用者按「檢查更新」：當場重查，結果（已是最新／查不到）顯示幾秒
    func checkUpdate(manual: Bool = false) async {
        if update == .checking { return }
        if !manual {
            guard UpdateCheck.enabled else { return }
            let v = await Self.background { UpdateCheck.available() }
            if let v { update = .available(v) } else if case .available = update { update = .idle }
            return
        }
        update = .checking
        let r = await Self.background { UpdateCheck.checkNow() }
        update = r
        if r == .upToDate || r == .failed {
            try? await Task.sleep(for: .seconds(6))
            if update == r { update = .idle }
        }
    }

    private static func background<T: Sendable>(_ work: @escaping @Sendable () -> T) async -> T {
        await withCheckedContinuation { cont in
            DispatchQueue.global(qos: .utility).async { cont.resume(returning: work()) }
        }
    }

    var visibleTools: [Tool] { Tool.allCases.filter { states[$0]?.available ?? true } }
    var anyLoading: Bool { states.values.contains { $0.loading } }

    func refreshAll() {
        for t in Tool.allCases { Task { await refresh(t, manual: true) } }
        Task { await refreshTokens() }
    }

    func refreshTokens() async {
        if tokensLoading { return }
        tokensLoading = true
        let r = await Self.background { TokenLog.load() }
        tokens = r
        tokensUpdated = Date()
        tokensLoading = false
    }

    /// 打開 token 用量那一頁時：數字超過一分鐘就重讀
    func refreshTokensIfOld() async {
        if let t = tokensUpdated, Date().timeIntervalSince(t) < 60 { return }
        await refreshTokens()
    }

    func refresh(_ t: Tool, manual: Bool = false) async {
        if states[t]?.loading == true { return }
        states[t]?.loading = true
        let r = await fetchTool(t, manual: manual)
        apply(t, r)
    }

    func apply(_ t: Tool, _ r: (available: Bool, accounts: [Account])) {
        var s = states[t] ?? ToolState()
        s.loading = false
        s.available = r.available
        // 單一帳號暫時查詢失敗（例如 HTTP 429）時保留上次的數字
        let prev = Dictionary(s.accounts.map { ($0.name, $0) }, uniquingKeysWith: { a, _ in a })
        s.accounts = r.accounts.map { a in
            guard let e = a.error, let old = prev[a.name], old.error == nil, !old.windows.isEmpty else { return a }
            return Account(name: a.name, current: a.current, plan: old.plan, note: L("暫時無法更新（\(e)）", "could not update (\(e))"), error: nil, windows: old.windows)
        }
        s.error = nil
        s.updated = Date()
        states[t] = s
        now = Date()
    }

    /// 選單列：每個工具目前帳號的剩餘額度
    var barItems: [BarItem] {
        visibleTools.map { t in
            let a = states[t]?.accounts.first { $0.current }
            return BarItem(logo: t.logo, h5: a?.h5?.left, d7: a?.d7?.left, effective: a?.effective)
        }
    }
}
