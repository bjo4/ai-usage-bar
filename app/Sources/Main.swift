// AI Usage — macOS 選單列 App：顯示 Claude Code / Codex / Antigravity CLI 各帳號的用量。
// 測試：AIUsage --dump 印出資料；AIUsage --render <資料夾> 把面板（額度、token 用量兩頁）與選單列圖示存成 PNG；
//       AIUsage --selftest <tests/score_vectors.json> 用和指令同一組案例驗證評分。
import SwiftUI
import AppKit

/// 抓一次全部工具（測試用，同步）
func fetchAllSync() -> [Tool: (available: Bool, accounts: [Account])] {
    let sem = DispatchSemaphore(value: 0)
    nonisolated(unsafe) var results: [Tool: (available: Bool, accounts: [Account])] = [:]
    Task.detached {
        for t in Tool.allCases { results[t] = await fetchTool(t) }
        sem.signal()
    }
    sem.wait()
    return results
}

func dump() {
    let results = fetchAllSync()
    for t in Tool.allCases {
        guard let r = results[t] else { continue }
        print("== \(t.rawValue)\(r.available ? "" : L("（未偵測到）", " (not detected)"))")
        for a in r.accounts {
            let w = a.windows.map { $0.noLimit ? "\($0.group ?? "")\($0.label)=none" :
                "\($0.group ?? "")\($0.label)=\($0.left.map { String(Int($0)) } ?? "-")%/\($0.resetsAt.map { rel($0) } ?? "-")" }
            print("  \(a.current ? "▶" : " ") \(a.name) \(a.plan ?? "") \(a.note ?? "") \(a.error ?? "") \(w.joined(separator: " "))"
                  + (a.hint.map { " [\($0)]" } ?? ""))
        }
    }
    let cur = UpdateCheck.current ?? "?", latest = UpdateCheck.latest(force: false) ?? "?"
    print(L("== 版本 目前 \(cur)，最新 \(latest)，", "== version: current \(cur), latest \(latest), ")
          + (UpdateCheck.available().map { L("有新版 \($0)", "\($0) is available") } ?? L("沒有新版", "no newer version"))
          + (UpdateCheck.enabled ? "" : L("（自動檢查已關閉）", " (automatic check is off)")))
    dumpTokens(TokenLog.load())
}

/// Token 用量：三個期間的合計，以及每個期間的 工具 / 帳號 / 模型
func dumpTokens(_ state: TokenState) {
    func line(_ what: String, _ s: TokenSum) {
        print("   \(what) \(s.cost.map { String(format: "$%.2f", $0) } ?? "-") requests=\(s.requests) "
              + "in=\(s.input + s.cacheWrite) cached=\(s.cacheRead) out=\(s.output)\(s.unpriced ? " unpriced" : "")")
    }
    switch state {
    case .off: print("== Tokens: off")
    case .loading: print("== Tokens: loading")
    case .missing: print("== Tokens: " + L("沒有安裝 ai-usage 指令", "the ai-usage command is not installed"))
    case .failed(let why): print("== Tokens: failed (\(why))")
    case .ok(let d):
        print("== Tokens \(d.to) prices=\(d.pricesAsOf)")
        for span in TokenSpan.allCases { line(span.key, d.total(span)) }
        for span in TokenSpan.allCases {
            for g in d.groups(span) {
                line("\(span.key) \(g.tool.rawValue)", g.sum)
                for a in g.accounts {
                    line("\(span.key) \(g.tool.rawValue) / \(a.name)", a.sum)
                    for m in a.models { line("\(span.key) \(g.tool.rawValue) / \(a.name) / \(m.name)", m.sum) }
                }
            }
        }
    }
}

func savePNG(_ img: NSImage, _ path: String, bg: NSColor? = nil, scale: CGFloat = 2) {
    let size = img.size
    let rep = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: Int(size.width * scale), pixelsHigh: Int(size.height * scale),
                               bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true, isPlanar: false,
                               colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)!
    rep.size = size
    NSGraphicsContext.saveGraphicsState()
    NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: rep)
    if let bg { bg.setFill(); NSRect(origin: .zero, size: size).fill() }
    img.draw(in: NSRect(origin: .zero, size: size))
    NSGraphicsContext.restoreGraphicsState()
    try? rep.representation(using: .png, properties: [:])?.write(to: URL(fileURLWithPath: path))
}

/// 輸出 panel-light.png、panel-dark.png、tokens-light.png、tokens-dark.png（token 用量那一頁，第一個帳號展開）、
/// bar-rings.png、bar-icon.png（按鈕在離屏繪製時會顯示成黃色方塊）
@MainActor func render(_ dir: String) {
    let store = Store(autostart: false)
    for (t, r) in fetchAllSync() { store.apply(t, r) }
    if UpdateCheck.enabled, let v = UpdateCheck.available() { store.update = .available(v) }
    store.tokens = TokenLog.load()
    store.tokensUpdated = Date()               // 剛讀的：畫的時候不要再讀一次（轉圈圈畫不出來）
    var open: Set<String> = []
    if case .ok(let d) = store.tokens, let g = d.groups(.week).first, let a = g.accounts.first { open = [g.id + "/" + a.id] }
    for (name, scheme, bg) in [("light", ColorScheme.light, Color(white: 0.95)), ("dark", ColorScheme.dark, Color(white: 0.17))] {
        let r = ImageRenderer(content: Panel(store: store).background(bg).environment(\.colorScheme, scheme))
        r.scale = 2
        if let img = r.nsImage { savePNG(img, "\(dir)/panel-\(name).png") }
        let t = ImageRenderer(content: Panel(store: store, page: .tokens, open: open).background(bg).environment(\.colorScheme, scheme))
        t.scale = 2
        if let img = t.nsImage { savePNG(img, "\(dir)/tokens-\(name).png") }
    }
    for m in BarMode.allCases {
        savePNG(makeBarImage(store.barItems, mode: m), "\(dir)/bar-\(m == .rings ? "rings" : "icon").png", bg: .white, scale: 4)
    }
}

@main
struct Main {
    static func main() {
        let args = CommandLine.arguments
        if args.contains("--dump") { return dump() }
        if let i = args.firstIndex(of: "--selftest") {
            exit(i + 1 < args.count ? selftest(args[i + 1]) : 2)
        }
        if let i = args.firstIndex(of: "--render"), i + 1 < args.count {
            return MainActor.assumeIsolated { render(args[i + 1]) }
        }
        AIUsageApp.main()
    }
}

struct AIUsageApp: App {
    @State private var store = Store()
    @AppStorage("barMode") var barMode: BarMode = .rings
    var body: some Scene {
        MenuBarExtra {
            Panel(store: store)
        } label: {
            Image(nsImage: makeBarImage(store.barItems, mode: barMode))
        }
        .menuBarExtraStyle(.window)
    }
}
