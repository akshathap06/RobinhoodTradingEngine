import Cocoa
import WebKit

let APP_URL = URL(string: "http://localhost:8000")!
let SERVICE_LABEL = "com.robinhood.tradingengine"

final class WebController: NSViewController, WKNavigationDelegate {
    var webView: WKWebView!

    override func loadView() {
        let cfg = WKWebViewConfiguration()
        cfg.websiteDataStore = .default()
        webView = WKWebView(frame: NSRect(x: 0, y: 0, width: 1200, height: 820), configuration: cfg)
        webView.navigationDelegate = self
        webView.allowsBackForwardNavigationGestures = false
        self.view = webView
        loadApp()
    }

    func loadApp() {
        var req = URLRequest(url: APP_URL)
        req.cachePolicy = .reloadIgnoringLocalCacheData
        webView.load(req)
    }

    // If the backend isn't up yet, keep retrying until it answers.
    func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) {
        retry()
    }
    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
        retry()
    }
    private func retry() {
        DispatchQueue.main.asyncAfter(deadline: .now() + 2) { [weak self] in self?.loadApp() }
    }
}

final class AppDelegate: NSObject, NSApplicationDelegate {
    var window: NSWindow!
    var controller: WebController!

    func applicationDidFinishLaunching(_ notification: Notification) {
        ensureBackendRunning()
        controller = WebController()
        window = NSWindow(
            contentRect: NSRect(x: 0, y: 0, width: 1200, height: 820),
            styleMask: [.titled, .closable, .miniaturizable, .resizable],
            backing: .buffered, defer: false)
        window.title = "Robinhood Trading Engine"
        window.minSize = NSSize(width: 900, height: 640)
        window.contentViewController = controller
        window.center()
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { true }

    @objc func reloadPage(_ sender: Any?) { controller?.loadApp() }

    // Best-effort: make sure the always-on backend service is running.
    private func ensureBackendRunning() {
        let p = Process()
        p.launchPath = "/bin/launchctl"
        p.arguments = ["kickstart", "gui/\(getuid())/\(SERVICE_LABEL)"]
        p.standardOutput = nil
        p.standardError = nil
        try? p.run()
    }
}

let app = NSApplication.shared
let delegate = AppDelegate()
app.delegate = delegate
app.setActivationPolicy(.regular)

// --- Menu bar (Quit + Reload) --------------------------------------------- //
let mainMenu = NSMenu()

let appItem = NSMenuItem()
mainMenu.addItem(appItem)
let appMenu = NSMenu()
appMenu.addItem(withTitle: "Hide", action: #selector(NSApplication.hide(_:)), keyEquivalent: "h")
appMenu.addItem(NSMenuItem.separator())
appMenu.addItem(withTitle: "Quit", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
appItem.submenu = appMenu

let viewItem = NSMenuItem()
mainMenu.addItem(viewItem)
let viewMenu = NSMenu(title: "View")
let reloadItem = NSMenuItem(title: "Reload", action: #selector(AppDelegate.reloadPage(_:)), keyEquivalent: "r")
reloadItem.target = delegate
viewMenu.addItem(reloadItem)
viewItem.submenu = viewMenu

app.mainMenu = mainMenu
app.run()
