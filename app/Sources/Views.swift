// 畫面：選單列圖示與面板
import SwiftUI
import AppKit
import ServiceManagement

// MARK: - 選單列圖示（template image，自動配合深淺色選單列）

/// 官方 logo（LobeHub icons，SVG 放在 App 的 Resources）
@MainActor var logoCache: [String: NSImage] = [:]
@MainActor func logo(_ name: String) -> NSImage? {
    if let i = logoCache[name] { return i }
    guard let url = Bundle.main.url(forResource: name, withExtension: "svg"),
          let img = NSImage(contentsOf: url) else { return nil }
    logoCache[name] = img
    return img
}

struct BarItem { let logo: String; let h5: Double?; let d7: Double?; let effective: Double? }

/// 每個工具一個圖示，外圈是剩餘額度（5h 與 7d 較少者）的進度環。
@MainActor func makeBarImage(_ items: [BarItem], mode: BarMode) -> NSImage {
    if mode == .icon || items.allSatisfy({ $0.effective == nil }) {
        let low = items.contains { ($0.effective ?? 100) < 10 }
        let img = NSImage(systemSymbolName: low ? "gauge.with.dots.needle.0percent" : "gauge.with.dots.needle.67percent",
                          accessibilityDescription: L("AI 用量", "AI usage"))!
        img.isTemplate = true
        return img
    }
    let d: CGFloat = 18, gap: CGFloat = 5, h: CGFloat = 20, line: CGFloat = 1.8
    let width = CGFloat(items.count) * d + CGFloat(items.count - 1) * gap
    let logos = items.map { logo($0.logo) }
    let img = NSImage(size: NSSize(width: width, height: h), flipped: false) { _ in
        for (i, it) in items.enumerated() {
            let x = CGFloat(i) * (d + gap)
            let rect = NSRect(x: x, y: (h - d) / 2, width: d, height: d)
            let c = NSPoint(x: rect.midX, y: rect.midY), r = (d - line) / 2
            let track = NSBezierPath(); track.appendArc(withCenter: c, radius: r, startAngle: 0, endAngle: 360)
            track.lineWidth = line
            NSColor.black.withAlphaComponent(0.25).setStroke(); track.stroke()
            if let v = it.effective, v > 0 {
                let arc = NSBezierPath()
                arc.appendArc(withCenter: c, radius: r, startAngle: 90, endAngle: 90 - 360 * CGFloat(min(100, v) / 100), clockwise: true)
                arc.lineWidth = line; arc.lineCapStyle = .round
                NSColor.black.setStroke(); arc.stroke()
            }
            if let lg = logos[i] {
                let s: CGFloat = 10.5
                lg.draw(in: NSRect(x: c.x - s / 2, y: c.y - s / 2, width: s, height: s))
            }
        }
        return true
    }
    img.isTemplate = true
    return img
}

// MARK: - Terminal

func openInTerminal(_ command: String) {
    guard command.allSatisfy({ $0.isLetter || $0.isNumber || "-_ ".contains($0) }) else { return }
    let script = """
    tell application "Terminal"
        activate
        do script "\(command)"
    end tell
    """
    var err: NSDictionary?
    NSAppleScript(source: script)?.executeAndReturnError(&err)
}

// MARK: - Views

func level(_ left: Double?) -> Color {
    guard let l = left else { return .secondary }
    return l >= 50 ? .green : l >= 20 ? .orange : .red
}

/// 時長：5h 窗口顯示「2時34分」，7d 顯示「2天5時」（英文介面：2h34m、2d5h）
func dur(_ t: TimeInterval) -> String {
    let s = Int(t)
    if s < 3600 { return "\(s / 60)\(unitMin)" }
    if s < 86400 {
        return s % 3600 / 60 == 0 ? "\(s / 3600)\(unitHour)" : "\(s / 3600)\(unitHour)\(s % 3600 / 60)\(unitMin)"
    }
    return s % 86400 / 3600 == 0 ? "\(s / 86400)\(unitDay)" : "\(s / 86400)\(unitDay)\(s % 86400 / 3600)\(unitHour)"
}

let paceBlue = Color(red: 0.27, green: 0.52, blue: 0.93)

/// 已用比時間進度快多少決定顏色：沒超前 = 藍、超前 = 橘、快用完 = 紅
func paceColor(used: Double, elapsed: Double?) -> Color {
    if used >= 90 { return .red }
    guard let e = elapsed else { return paceBlue }
    return used / 100 > e + 0.1 ? .orange : paceBlue
}

/// 長條 = 已用 %，白線 = 窗口時間進度
struct Meter: View {
    let used: Double?
    let elapsed: Double?
    var body: some View {
        GeometryReader { g in
            let w = g.size.width
            ZStack(alignment: .leading) {
                Capsule().fill(Color.primary.opacity(0.1)).frame(height: 6)
                if let u = used, u > 0 {
                    Capsule().fill(paceColor(used: u, elapsed: elapsed))
                        .frame(width: max(6, w * CGFloat(min(100, u) / 100)), height: 6)
                }
                if let e = elapsed {
                    RoundedRectangle(cornerRadius: 1).fill(Color.primary.opacity(0.9))
                        .frame(width: 2, height: 12)
                        .offset(x: min(w - 2, max(0, w * CGFloat(e) - 1)))
                }
            }
            .frame(width: w, height: 12)
        }.frame(height: 12)
    }
}

struct WinCell: View {
    let w: Win
    let now: Date
    var body: some View {
        let used = w.left.map { max(0, 100 - $0) }
        let e = w.elapsed(now)
        VStack(alignment: .leading, spacing: 2) {
            HStack(alignment: .firstTextBaseline, spacing: 4) {
                Text(w.label).font(.system(size: 10, weight: .medium)).foregroundStyle(.secondary)
                Text(used.map { "\(Int($0.rounded()))%" } ?? "—")
                    .font(.system(size: 13, weight: .semibold, design: .rounded).monospacedDigit())
                    .foregroundStyle(used.map { $0 >= 80 ? level(100 - $0) : Color.primary } ?? .secondary)
                Spacer(minLength: 2)
                if let r = w.resetsAt, r > now {
                    Text("↻ " + rel(r, from: now)).font(.system(size: 9.5).monospacedDigit())
                        .foregroundStyle(.tertiary).lineLimit(1)
                }
            }
            if w.noLimit {
                Text(L("沒有 5 小時額度", "no 5-hour limit")).font(.system(size: 9.5)).foregroundStyle(.tertiary)
                    .frame(height: 12)
            } else {
                Meter(used: used, elapsed: e)
            }
            if let r = w.resetsAt, e != nil {
                Text(L("現在 \(dur(w.span - r.timeIntervalSince(now)))／\(dur(w.span))",
                       "now \(dur(w.span - r.timeIntervalSince(now))) / \(dur(w.span))"))
                    .font(.system(size: 9.5).monospacedDigit()).foregroundStyle(.tertiary)
                    .frame(maxWidth: .infinity, alignment: .center)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .help(w.resetsAt.map { L("重置於 ", "Resets ") + $0.formatted(date: .abbreviated, time: .shortened) } ?? "")
    }
}

struct Badge: View {
    let text: String
    let color: Color
    var filled = false
    var body: some View {
        Text(text).font(.system(size: 9.5, weight: .semibold))
            .padding(.horizontal, 5).padding(.vertical, 1.5)
            .foregroundStyle(filled ? .white : color)
            .background(Capsule().fill(filled ? color : color.opacity(0.14)))
    }
}

struct AccountCard: View {
    let a: Account
    let tool: Tool
    let best: Bool
    let now: Date
    @State private var hover = false
    var body: some View {
        VStack(alignment: .leading, spacing: 7) {
            HStack(spacing: 5) {
                Circle().fill(a.current ? tool.tint : Color.primary.opacity(0.2)).frame(width: 6, height: 6)
                Text(a.name).font(.system(size: 12.5, weight: .semibold))
                if let p = a.plan { Badge(text: p, color: .secondary) }
                if a.current { Badge(text: L("使用中", "in use"), color: tool.tint, filled: true) }
                if best { Badge(text: L("建議", "suggested"), color: .green) }
                if let n = a.note { Text(n).font(.system(size: 9.5)).foregroundStyle(.tertiary) }
                Spacer(minLength: 0)
                Button { openInTerminal("\(tool.prefix)-as \(a.name)") } label: {
                    Image(systemName: "terminal").font(.system(size: 11))
                }
                .buttonStyle(.borderless).opacity(hover ? 1 : 0)
                .help(L("在終端機執行 \(tool.prefix)-as \(a.name)", "Run \(tool.prefix)-as \(a.name) in Terminal"))
            }
            if let e = a.error {
                Label(e, systemImage: "exclamationmark.triangle.fill")
                    .font(.system(size: 11)).foregroundStyle(.red).lineLimit(2)
            } else {
                VStack(alignment: .leading, spacing: 6) {
                    ForEach(Array(a.groups.enumerated()), id: \.offset) { _, g in
                        HStack(alignment: .center, spacing: 12) {
                            if let name = g.0 {
                                Text(name).font(.system(size: 9.5, weight: .semibold)).foregroundStyle(.secondary)
                                    .frame(width: 58, alignment: .leading)
                            }
                            ForEach(g.1) { WinCell(w: $0, now: now) }
                            if g.1.count == 1 { Color.clear.frame(maxWidth: .infinity, maxHeight: 1) }
                        }
                    }
                }
                if let h = a.hint {                        // 數字是舊的：為什麼查不到新的
                    Label(h, systemImage: "exclamationmark.circle")
                        .font(.system(size: 10)).foregroundStyle(.orange).lineLimit(2)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
        }
        .padding(.horizontal, 10).padding(.vertical, 8)
        .background(
            RoundedRectangle(cornerRadius: 9, style: .continuous)
                .fill(Color.primary.opacity(hover ? 0.07 : 0.04))
        )
        .overlay(
            RoundedRectangle(cornerRadius: 9, style: .continuous)
                .strokeBorder(a.current ? tool.tint.opacity(0.55) : Color.primary.opacity(0.06), lineWidth: 1)
        )
        .onHover { hover = $0 }
    }
}

struct ToolSection: View {
    let tool: Tool
    let st: ToolState
    let now: Date
    let refresh: () -> Void
    var body: some View {
        VStack(alignment: .leading, spacing: 5) {
            HStack(spacing: 6) {
                Group {
                    if let img = logo(tool.logo + "-color") {
                        Image(nsImage: img).resizable().interpolation(.high).frame(width: 16, height: 16)
                    } else {
                        Image(systemName: tool.symbol).font(.system(size: 11, weight: .bold)).foregroundStyle(tool.tint)
                    }
                }
                .frame(width: 18, height: 18)
                Text(tool.rawValue).font(.system(size: 13, weight: .bold))
                if st.loading { ProgressView().controlSize(.mini) }
                else if let u = st.updated {
                    Text(ago(u, from: now)).font(.system(size: 10)).foregroundStyle(.tertiary)
                }
                Spacer()
                Button { openInTerminal("\(tool.prefix)-auto") } label: {
                    Label("auto", systemImage: "wand.and.stars").font(.system(size: 10.5, weight: .medium))
                }
                .buttonStyle(.borderless)
                .help(L("在終端機執行 \(tool.prefix)-auto（自動選帳號）",
                        "Run \(tool.prefix)-auto in Terminal (picks the account for you)"))
                Button(action: refresh) { Image(systemName: "arrow.clockwise").font(.system(size: 10.5, weight: .medium)) }
                    .buttonStyle(.borderless).disabled(st.loading).help(L("重新整理", "Refresh"))
            }
            if let e = st.error {
                Label(e, systemImage: "exclamationmark.triangle.fill").font(.system(size: 11)).foregroundStyle(.red).lineLimit(3)
            }
            if st.accounts.isEmpty && st.error == nil {
                HStack { ProgressView().controlSize(.small); Text(L("讀取中…", "Loading…")).font(.caption).foregroundStyle(.secondary) }
                    .frame(maxWidth: .infinity, minHeight: 40)
            }
            let best = st.accounts.count > 1 ? st.best(tool, weights: AppConfig.load().tool(tool).weights) : nil
            ForEach(st.accounts) { AccountCard(a: $0, tool: tool, best: $0.name == best && !$0.current, now: now) }
        }
    }
}

/// 標題下方的一列：有新版時顯示（可點開下載頁）；手動檢查時顯示進度與結果
struct UpdateBanner: View {
    let status: UpdateStatus
    var body: some View {
        switch status {
        case .idle:
            EmptyView()
        case .available(let v):
            HStack(spacing: 6) {
                Image(systemName: "arrow.down.circle.fill").font(.system(size: 12)).foregroundStyle(.blue)
                Text(L("有新版 \(v)", "Version \(v) is available")).font(.system(size: 11.5, weight: .semibold))
                if let cur = UpdateCheck.current {
                    Text(L("目前 \(cur)", "you have \(cur)")).font(.system(size: 10.5)).foregroundStyle(.secondary)
                }
                Spacer()
                Button(L("下載", "Download")) {
                    if let u = URL(string: "\(UpdateCheck.releases)/latest") { NSWorkspace.shared.open(u) }
                }
                .buttonStyle(.borderless).font(.system(size: 11, weight: .medium))
            }
            .padding(.horizontal, 10).padding(.vertical, 6)
            .background(RoundedRectangle(cornerRadius: 8, style: .continuous).fill(Color.blue.opacity(0.10)))
            .help(L("Homebrew：brew upgrade --cask ai-usage；一行安裝：重新執行安裝指令；或下載 zip 覆蓋",
                    "Homebrew: brew upgrade --cask ai-usage; one-line installer: run the install command again; "
                    + "or download the zip and replace the app"))
        case .checking:
            note(L("正在檢查更新…", "Checking for updates…"), icon: nil)
        case .upToDate:
            note(L("已是最新版", "You are up to date") + (UpdateCheck.current.map { L("（\($0)）", " (\($0))") } ?? ""),
                 icon: "checkmark.circle")
        case .failed:
            note(L("查不到最新版本（連不上 GitHub）", "Could not find the latest version (GitHub is unreachable)"),
                 icon: "exclamationmark.triangle")
        }
    }

    private func note(_ text: String, icon: String?) -> some View {
        HStack(spacing: 5) {
            if let icon { Image(systemName: icon).font(.system(size: 10.5)) } else { ProgressView().controlSize(.mini) }
            Text(text).font(.system(size: 11))
        }
        .foregroundStyle(.secondary)
    }
}

// MARK: - Token 用量

/// 可以點的一塊（不用 Button：--render 離屏繪製時按鈕畫不出來）
extension View {
    func tappable(_ action: @escaping () -> Void) -> some View {
        contentShape(Rectangle()).onTapGesture(perform: action).accessibilityAddTraits(.isButton)
    }
}

/// 面板最下面的一列：今天與最近 7 天的等同 API 價格，點了換到 token 用量那一頁
struct TokenSummary: View {
    let state: TokenState
    let open: () -> Void
    @State private var hover = false

    var body: some View {
        switch state {
        case .off:
            EmptyView()
        case .loading:
            HStack(spacing: 5) {
                ProgressView().controlSize(.mini)
                Text(L("正在讀取 token 用量…", "Reading token usage…")).font(.system(size: 11))
            }
            .foregroundStyle(.secondary)
        case .missing:
            Label(L("安裝 ai-usage 指令後，這裡會顯示 token 用量", "Install the ai-usage command to see token usage here"),
                  systemImage: "number")
                .font(.system(size: 11)).foregroundStyle(.secondary)
                .help(L("Homebrew：brew install bjo4/tap/ai-usage-bar；或 uv tool install ai-usage-bar",
                        "Homebrew: brew install bjo4/tap/ai-usage-bar; or uv tool install ai-usage-bar"))
        case .failed(let why):
            Label(L("讀不到 token 用量：\(why)", "Token usage could not be read: \(why)"), systemImage: "exclamationmark.triangle")
                .font(.system(size: 11)).foregroundStyle(.orange).lineLimit(2)
                .fixedSize(horizontal: false, vertical: true)
        case .ok(let d):
            HStack(spacing: 6) {
                Image(systemName: "number").font(.system(size: 11, weight: .bold)).foregroundStyle(.secondary)
                    .frame(width: 18, height: 18)
                Text(L("Token 用量", "Tokens")).font(.system(size: 13, weight: .bold))
                Spacer(minLength: 4)
                figure(L("今天", "today"), d.total(.today))
                figure(L("7 天", "7 days"), d.total(.week)).padding(.leading, 6)
                Image(systemName: "chevron.right").font(.system(size: 10, weight: .semibold)).foregroundStyle(.tertiary)
                    .padding(.leading, 2)
            }
            .padding(.horizontal, 10).padding(.vertical, 8)
            .background(RoundedRectangle(cornerRadius: 9, style: .continuous).fill(Color.primary.opacity(hover ? 0.08 : 0.04)))
            .onHover { hover = $0 }
            .tappable(open)
            .help(L("這些用量照公開 API 定價要多少錢（估算）。點一下看每個工具、帳號、模型",
                    "What this usage would cost at the public API prices (an estimate). Click for each tool, account and model"))
        }
    }

    private func figure(_ label: String, _ s: TokenSum) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: 3) {
            Text(label).font(.system(size: 10, weight: .medium)).foregroundStyle(.secondary)
            Text(money(s.requests == 0 ? 0 : s.cost))
                .font(.system(size: 13, weight: .semibold, design: .rounded).monospacedDigit())
        }
    }
}

/// token 用量表格的一行：左邊是名稱，右邊四欄（輸入、快取讀取、輸出、API 價格）
struct TokenLine<Name: View>: View {
    let cells: [String]
    var weight: Font.Weight = .regular
    var dim = false
    @ViewBuilder let name: () -> Name
    static var widths: [CGFloat] { [50, 54, 50, 64] }

    init(_ s: TokenSum, weight: Font.Weight = .regular, dim: Bool = false, @ViewBuilder name: @escaping () -> Name) {
        self.init(cells: [tokenCount(s.input + s.cacheWrite), tokenCount(s.cacheRead), tokenCount(s.output), money(s.cost)],
                  weight: weight, dim: dim, name: name)
    }

    init(cells: [String], weight: Font.Weight = .regular, dim: Bool = false, @ViewBuilder name: @escaping () -> Name) {
        self.cells = cells; self.weight = weight; self.dim = dim; self.name = name
    }

    var body: some View {
        HStack(spacing: 0) {
            name().frame(maxWidth: .infinity, alignment: .leading)
            ForEach(Array(cells.enumerated()), id: \.offset) { i, c in
                Text(c).font(.system(size: 10.5, weight: i == 3 ? (weight == .regular ? .medium : weight) : weight).monospacedDigit())
                    .foregroundStyle(dim || (i < 3 && weight == .regular) ? .secondary : .primary)
                    .lineLimit(1).frame(width: Self.widths[i], alignment: .trailing)
            }
        }
    }
}

/// 一行的確切數字（滑鼠停在上面時顯示）
func tokenDetail(_ s: TokenSum) -> String {
    func n(_ v: Int) -> String { v.formatted(.number.locale(Locale(identifier: "en_US"))) }
    return L("請求 \(n(s.requests))・輸入 \(n(s.input))・快取寫入 \(n(s.cacheWrite))・快取讀取 \(n(s.cacheRead))・輸出 \(n(s.output))",
             "requests \(n(s.requests)) · input \(n(s.input)) · cache write \(n(s.cacheWrite)) · cache read \(n(s.cacheRead)) · output \(n(s.output))")
}

/// Token 用量那一頁：期間（今天 / 7 天 / 30 天）→ 合計 → 工具 → 帳號（點開看模型）
struct TokenPage: View {
    @Bindable var store: Store
    let back: () -> Void
    @State var span: TokenSpan = .week
    @State var open: Set<String> = []          // 點開看模型的帳號："工具/帳號"

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            ZStack {
                Text(L("Token 用量", "Token usage")).font(.system(size: 15, weight: .bold))
                HStack(spacing: 3) {
                    HStack(spacing: 3) {
                        Image(systemName: "chevron.left").font(.system(size: 11, weight: .semibold))
                        Text(L("額度", "Limits")).font(.system(size: 12))
                    }
                    .foregroundStyle(.secondary).tappable(back).help(L("回到額度", "Back to the limits"))
                    Spacer()
                    if store.tokensLoading { ProgressView().controlSize(.mini) }
                    else {
                        Image(systemName: "arrow.clockwise").font(.system(size: 11, weight: .medium)).foregroundStyle(.secondary)
                            .tappable { Task { await store.refreshTokens() } }.help(L("重新整理", "Refresh"))
                    }
                }
            }
            HStack(spacing: 2) {
                ForEach(TokenSpan.allCases) { s in
                    Text(s.title).font(.system(size: 11.5, weight: span == s ? .semibold : .regular))
                        .foregroundStyle(span == s ? .primary : .secondary)
                        .frame(maxWidth: .infinity).padding(.vertical, 4)
                        .background(RoundedRectangle(cornerRadius: 6, style: .continuous)
                            .fill(span == s ? Color.primary.opacity(0.13) : Color.clear))
                        .tappable { span = s }
                }
            }
            .padding(2)
            .background(RoundedRectangle(cornerRadius: 8, style: .continuous).fill(Color.primary.opacity(0.05)))
            switch store.tokens {
            case .ok(let d): content(d)
            case .loading:
                HStack { ProgressView().controlSize(.small); Text(L("讀取中…", "Loading…")).font(.caption).foregroundStyle(.secondary) }
                    .frame(maxWidth: .infinity, minHeight: 40)
            default: TokenSummary(state: store.tokens, open: {})
            }
        }
        .task { await store.refreshTokensIfOld() }
    }

    @ViewBuilder private func content(_ d: TokenData) -> some View {
        let total = d.total(span), groups = d.groups(span)
        VStack(alignment: .leading, spacing: 6) {
            HStack(alignment: .firstTextBaseline, spacing: 6) {
                Text(money(total.requests == 0 ? 0 : total.cost))
                    .font(.system(size: 24, weight: .bold, design: .rounded).monospacedDigit())
                Text(L("照 API 定價", "at API prices")).font(.system(size: 10.5)).foregroundStyle(.secondary)
                Spacer()
                Text(L("\(total.requests.formatted()) 次請求", "\(total.requests.formatted()) requests"))
                    .font(.system(size: 10.5).monospacedDigit()).foregroundStyle(.secondary)
            }
            HStack(spacing: 14) {
                stat(L("輸入", "input"), total.input + total.cacheWrite)
                stat(L("快取讀取", "cache read"), total.cacheRead)
                stat(L("輸出", "output"), total.output)
                Spacer(minLength: 0)
            }
        }
        .padding(.horizontal, 10).padding(.vertical, 8)
        .background(RoundedRectangle(cornerRadius: 9, style: .continuous).fill(Color.primary.opacity(0.04)))
        .help(tokenDetail(total))
        if groups.isEmpty {
            Text(L("這段期間沒有記錄。", "No usage recorded in this period."))
                .font(.caption).foregroundStyle(.secondary).frame(maxWidth: .infinity, minHeight: 30)
        } else {
            TokenLine(cells: [L("輸入", "input"), L("快取", "cached"), L("輸出", "output"), L("API 價格", "API price")], dim: true) {
                Text("")                               // 佔住名稱那一欄，四個標題才會對齊下面的數字
            }
            ForEach(groups) { g in
                VStack(alignment: .leading, spacing: 4) {
                    TokenLine(g.sum, weight: .bold) {
                        HStack(spacing: 5) {
                            Group {
                                if let img = logo(g.tool.logo + "-color") {
                                    Image(nsImage: img).resizable().interpolation(.high).frame(width: 14, height: 14)
                                } else {
                                    Image(systemName: g.tool.symbol).font(.system(size: 10, weight: .bold)).foregroundStyle(g.tool.tint)
                                }
                            }
                            .frame(width: 16, height: 16)
                            Text(g.tool.rawValue).font(.system(size: 12.5, weight: .bold)).lineLimit(1)
                            if g.tool == .agy { Badge(text: L("試驗", "beta"), color: .secondary) }
                        }
                    }
                    .help(tokenDetail(g.sum))
                    ForEach(g.accounts) { a in
                        let key = g.id + "/" + a.id
                        TokenLine(a.sum) {
                            HStack(spacing: 4) {
                                Image(systemName: open.contains(key) ? "chevron.down" : "chevron.right")
                                    .font(.system(size: 8, weight: .bold)).foregroundStyle(.tertiary).frame(width: 16)
                                Text(a.name).font(.system(size: 11.5, weight: .medium)).lineLimit(1).truncationMode(.middle)
                            }
                        }
                        .tappable { if open.contains(key) { open.remove(key) } else { open.insert(key) } }
                        .help(tokenDetail(a.sum))
                        if open.contains(key) {
                            ForEach(a.models) { m in
                                TokenLine(m.sum, dim: true) {
                                    Text(m.name).font(.system(size: 10.5)).foregroundStyle(.secondary)
                                        .lineLimit(1).truncationMode(.middle).padding(.leading, 20)
                                }
                                .help(m.name + "\n" + tokenDetail(m.sum))
                            }
                        }
                    }
                }
                .padding(.top, 2)
            }
        }
        VStack(alignment: .leading, spacing: 2) {
            Text(L("金額是照 \(d.pricesAsOf) 的公開 API 定價估算的（美元）；訂閱方案不是這樣收費。",
                   "Amounts are estimates from the public API price lists as of \(d.pricesAsOf) (USD); "
                   + "a subscription is not billed this way."))
            if total.unpriced {
                Text(L("有些模型沒有價格（—），沒算進金額。", "Some models have no price (—) and are left out of the amount."))
            }
            if groups.contains(where: { $0.tool == .agy }) {
                Text(L("Antigravity 為試驗性：讀它未公開格式的本機記錄，較早的用量認不出帳號。",
                       "Antigravity is experimental: read from its undocumented local files; older usage cannot be put "
                       + "under an account."))
            }
            Text(L("更多（每日、匯出）：在終端機執行 ai-usage tokens", "More (per day, export): run ai-usage tokens in Terminal"))
        }
        .font(.system(size: 9.5)).foregroundStyle(.tertiary).fixedSize(horizontal: false, vertical: true)
    }

    private func stat(_ label: String, _ v: Int) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: 3) {
            Text(label).font(.system(size: 10)).foregroundStyle(.secondary)
            Text(tokenCount(v)).font(.system(size: 11.5, weight: .semibold, design: .rounded).monospacedDigit())
        }
    }
}

struct Panel: View {
    enum Page { case usage, tokens }
    @Bindable var store: Store
    @AppStorage("barMode") var barMode: BarMode = .rings
    @State var page: Page = .usage             // 額度，或 token 用量那一頁
    var open: Set<String> = []                 // token 用量那一頁一開始展開的帳號（--render 用）
    var body: some View {
        if page == .tokens {
            TokenPage(store: store, back: { page = .usage }, open: open)
                .padding(14)
                .frame(width: 380)
        } else {
            usage
        }
    }

    private var usage: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack {
                Text(L("AI 用量", "AI Usage")).font(.system(size: 15, weight: .bold))
                Spacer()
                Button { store.refreshAll() } label: { Image(systemName: "arrow.clockwise") }
                    .buttonStyle(.borderless).help(L("全部更新", "Refresh all")).disabled(store.anyLoading)
                Menu {
                    Picker(L("選單列顯示", "Menu bar shows"), selection: $barMode) {
                        ForEach(BarMode.allCases, id: \.self) { Text($0.title).tag($0) }
                    }
                    Toggle(L("登入時啟動", "Open at login"), isOn: Binding(
                        get: { SMAppService.mainApp.status == .enabled },
                        set: { on in try? on ? SMAppService.mainApp.register() : SMAppService.mainApp.unregister() }))
                    Button(L("編輯設定檔…", "Edit config file…")) { openConfig() }
                    Button(L("檢查更新", "Check for updates")
                           + (UpdateCheck.current.map { L("（目前 \($0)）", " (current \($0))") } ?? "")) {
                        Task { await store.checkUpdate(manual: true) }
                    }
                    Divider()
                    Button(L("結束 AI Usage", "Quit AI Usage")) { NSApp.terminate(nil) }
                } label: { Image(systemName: "gearshape") }
                    .menuStyle(.borderlessButton).menuIndicator(.hidden).fixedSize()
            }
            UpdateBanner(status: store.update)
            ForEach(store.visibleTools, id: \.self) { t in
                ToolSection(tool: t, st: store.states[t] ?? ToolState(), now: store.now) {
                    Task { await store.refresh(t, manual: true) }
                }
            }
            if store.visibleTools.isEmpty {
                Text(L("找不到 Claude Code、Codex 或 Antigravity CLI 的登入。",
                       "No Claude Code, Codex or Antigravity CLI login was found."))
                    .font(.caption).foregroundStyle(.secondary)
            }
            TokenSummary(state: store.tokens) { page = .tokens }
            Text(L("長條為已用 %、白線為時間進度（藍＝沒超前、橘＝用得比時間快）・選單列圓環為剩餘・「建議」與 *-auto 評分相同",
                   "Bars show % used; the white line is time elapsed (blue = on pace, orange = ahead of time) · "
                   + "menu bar rings show what is left · “suggested” is the account *-auto would pick"))
                .font(.system(size: 9.5)).foregroundStyle(.tertiary)
        }
        .padding(14)
        .frame(width: 380)
    }
}

