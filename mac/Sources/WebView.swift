import SwiftUI
import WebKit

/// Shows the cockpit. Links that leave it, such as obsidian://, open in their own app.
struct WebView: NSViewRepresentable {
    let url: URL
    let page: PageModel

    func makeCoordinator() -> Coordinator { Coordinator(page: page) }

    func makeNSView(context: Context) -> WKWebView {
        let setup = WKWebViewConfiguration()
        setup.userContentController.addScriptMessageHandler(page.voice, contentWorld: .page, name: "mac")
        let view = WKWebView(frame: .zero, configuration: setup)
        page.voice.view = view
        view.navigationDelegate = context.coordinator
        view.uiDelegate = context.coordinator
        view.allowsMagnification = true
        view.underPageBackgroundColor = .windowBackgroundColor
        context.coordinator.watch(view)
        page.view = view
        view.load(URLRequest(url: url))
        return view
    }

    static func dismantleNSView(_ view: WKWebView, coordinator: Coordinator) {
        coordinator.page.voice.cancel()
        view.configuration.userContentController.removeAllScriptMessageHandlers()
    }

    func updateNSView(_ view: WKWebView, context: Context) {
        if view.url?.port != url.port { view.load(URLRequest(url: url)) }
    }

    @MainActor
    final class Coordinator: NSObject, WKNavigationDelegate, WKUIDelegate {
        let page: PageModel
        private var title: NSKeyValueObservation?
        private var tint: NSKeyValueObservation?

        init(page: PageModel) { self.page = page }

        func watch(_ view: WKWebView) {
            title = view.observe(\.title) { [page] view, _ in
                MainActor.assumeIsolated { page.title = view.title ?? "" }
            }
            // The title bar takes the colour of the page, whose theme can differ from the system's.
            tint = view.observe(\.themeColor) { view, _ in
                MainActor.assumeIsolated {
                    guard let window = view.window, let color = view.themeColor?.usingColorSpace(.sRGB) else { return }
                    window.titlebarAppearsTransparent = true
                    window.backgroundColor = color
                    window.appearance = NSAppearance(named: color.brightnessComponent < 0.5 ? .darkAqua : .aqua)
                }
            }
        }

        func webView(_ view: WKWebView, decidePolicyFor action: WKNavigationAction) async -> WKNavigationActionPolicy {
            guard let target = action.request.url else { return .cancel }
            if target.host() == "127.0.0.1" || target.scheme == "about" { return .allow }
            // The page itself opens a mail draft after it has saved the item, and a note when Enter is pressed in the search.
            if ["mailto", "obsidian"].contains(target.scheme) || action.navigationType == .linkActivated && ["https", "http"].contains(target.scheme) {
                NSWorkspace.shared.open(target)
            }
            return .cancel
        }

        func webView(_ view: WKWebView, didStartProvisionalNavigation navigation: WKNavigation!) { page.voice.cancel() }

        func webViewWebContentProcessDidTerminate(_ view: WKWebView) { view.reload() }
    }
}

@MainActor @Observable
final class PageModel {
    var title = ""
    @ObservationIgnored weak var view: WKWebView?
    @ObservationIgnored let voice = Voice()

    /// How many entries need the person; the page puts it in front of its title.
    var count: Int { title.firstMatch(of: /^\((\d+)\)/).flatMap { Int($0.1) } ?? 0 }

    func go(_ hash: String) { view?.evaluateJavaScript("location.hash = '\(hash)'") }
    func refresh() { view?.evaluateJavaScript("document.querySelector('#reload').click()") }
}
