import SwiftUI
import WebKit

/// Shows the cockpit. Links that leave it, such as obsidian://, open in their own app.
struct WebView: NSViewRepresentable {
    let url: URL
    let page: PageModel

    func makeCoordinator() -> Coordinator { Coordinator(page: page) }

    func makeNSView(context: Context) -> WKWebView {
        let view = WKWebView()
        view.navigationDelegate = context.coordinator
        view.uiDelegate = context.coordinator
        view.allowsMagnification = true
        view.underPageBackgroundColor = .windowBackgroundColor
        context.coordinator.watch(view)
        page.view = view
        view.load(URLRequest(url: url))
        return view
    }

    func updateNSView(_ view: WKWebView, context: Context) {
        if view.url?.port != url.port { view.load(URLRequest(url: url)) }
    }

    @MainActor
    final class Coordinator: NSObject, WKNavigationDelegate, WKUIDelegate {
        private let page: PageModel
        private var title: NSKeyValueObservation?

        init(page: PageModel) { self.page = page }

        func watch(_ view: WKWebView) {
            title = view.observe(\.title) { [page] view, _ in
                MainActor.assumeIsolated { page.title = view.title ?? "" }
            }
        }

        func webView(_ view: WKWebView, decidePolicyFor action: WKNavigationAction) async -> WKNavigationActionPolicy {
            guard let target = action.request.url else { return .cancel }
            if target.host() == "127.0.0.1" || target.scheme == "about" { return .allow }
            if action.navigationType == .linkActivated, ["obsidian", "https", "http"].contains(target.scheme) {
                NSWorkspace.shared.open(target)
            }
            return .cancel
        }

        func webViewWebContentProcessDidTerminate(_ view: WKWebView) { view.reload() }
    }
}

@MainActor @Observable
final class PageModel {
    var title = ""
    @ObservationIgnored weak var view: WKWebView?

    /// How many entries need the person; the page puts it in front of its title.
    var count: Int { title.firstMatch(of: /^\((\d+)\)/).flatMap { Int($0.1) } ?? 0 }

    func go(_ hash: String) { view?.evaluateJavaScript("location.hash = '\(hash)'") }
    func refresh() { view?.evaluateJavaScript("document.querySelector('#reload').click()") }
}
