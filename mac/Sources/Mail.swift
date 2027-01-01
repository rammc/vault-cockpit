import AppKit

/// The program that opens a mail draft. Without a choice, or if it is gone, the one set in macOS.
@MainActor
enum Mail {
    private static let key = "mailApp"
    private static let any = URL(string: "mailto:")!

    static var usual: URL? { NSWorkspace.shared.urlForApplication(toOpen: any) }
    static var chosen: URL? {
        UserDefaults.standard.string(forKey: key).flatMap { NSWorkspace.shared.urlForApplication(withBundleIdentifier: $0) }
    }
    static var name: String { (chosen ?? usual).map(title) ?? "" }

    static func open(_ text: String) async throws {
        guard let url = URL(string: text), url.scheme == "mailto" else { throw CocoaError(.fileReadUnsupportedScheme) }
        guard let app = chosen ?? usual else {
            throw VoiceError(tr("No mail program found.", "Kein Mailprogramm gefunden."))
        }
        if id(app) == "com.microsoft.Outlook" { try await wake(app) }
        _ = try await NSWorkspace.shared.open([url], withApplicationAt: app, configuration: NSWorkspace.OpenConfiguration())
    }

    /// Outlook freezes if a draft is what starts it. So start it on its own, and wait for its window to settle.
    private static func wake(_ app: URL) async throws {
        let running = NSRunningApplication.runningApplications(withBundleIdentifier: id(app) ?? "").first { !$0.isTerminated }
        let mail: NSRunningApplication
        if let running { mail = running } else {
            mail = try await NSWorkspace.shared.openApplication(at: app, configuration: NSWorkspace.OpenConfiguration())
        }
        let ready = { mail.isFinishedLaunching && -(mail.launchDate ?? .distantPast).timeIntervalSinceNow > 8 }
        for _ in 0..<60 where !(ready() && hasWindow(mail)) {
            if mail.isTerminated { throw VoiceError(tr("Outlook was closed.", "Outlook wurde beendet.")) }
            if running != nil, ready() { return }  // open for a while, only without a window
            try await Task.sleep(for: .milliseconds(500))
        }
    }

    private static func hasWindow(_ app: NSRunningApplication) -> Bool {
        let all = CGWindowListCopyWindowInfo([.optionOnScreenOnly, .excludeDesktopElements], kCGNullWindowID) as? [[String: Any]] ?? []
        return all.contains { $0[kCGWindowOwnerPID as String] as? pid_t == app.processIdentifier && $0[kCGWindowLayer as String] as? Int == 0 }
    }

    static func menu() -> NSMenu {
        let menu = NSMenu(), chosen = chosen.flatMap(id)
        menu.addItem(.sectionHeader(title: tr("Open drafts in", "Entwürfe öffnen in")))
        let standard = tr("As in macOS", "Wie in macOS") + (usual.map { " (\(title($0)))" } ?? "")
        var seen = Set<String>()
        let apps = NSWorkspace.shared.urlsForApplications(toOpen: any)
            .compactMap { app in id(app).map { (title(app), $0) } }
            .filter { seen.insert($0.1).inserted }
            .sorted { $0.0.localizedStandardCompare($1.0) == .orderedAscending }
        for (title, id) in [(standard, nil)] + apps.map({ ($0.0, Optional($0.1)) }) {
            let item = NSMenuItem(title: title, action: #selector(Picker.pick(_:)), keyEquivalent: "")
            item.target = Picker.shared
            item.representedObject = id
            item.state = id == chosen ? .on : .off
            menu.addItem(item)
        }
        return menu
    }

    private static func id(_ app: URL) -> String? { Bundle(url: app)?.bundleIdentifier }
    private static func title(_ app: URL) -> String { FileManager.default.displayName(atPath: app.path(percentEncoded: false)).replacing(/\.app$/, with: "") }

    private final class Picker: NSObject {
        static let shared = Picker()
        @MainActor @objc func pick(_ item: NSMenuItem) { UserDefaults.standard.set(item.representedObject as? String, forKey: key) }
    }
}
