import SwiftUI

/// Two languages, as in the cockpit itself.
func tr(_ en: String, _ de: String) -> String {
    Locale.preferredLanguages.first?.hasPrefix("de") == true ? de : en
}

@main
struct VaultCockpitApp: App {
    @NSApplicationDelegateAdaptor(AppDelegate.self) private var delegate

    var body: some Scene {
        Window(tr("Welcome", "Willkommen"), id: "welcome") { WelcomeView() }
            .windowResizability(.contentSize)
            .windowStyle(.hiddenTitleBar)
            .handlesExternalEvents(matching: ["*"])
        WindowGroup(id: "vault", for: String.self) { $path in
            if let path { VaultView(path: path) }
        }
        .defaultSize(width: 1280, height: 860)
        .commands { VaultCommands() }
    }
}

@MainActor
final class AppDelegate: NSObject, NSApplicationDelegate {
    func applicationShouldTerminateAfterLastWindowClosed(_ app: NSApplication) -> Bool { true }
}

/// The number on the Dock icon: what needs the person in all open vaults.
@MainActor
enum Badge {
    private static var counts: [String: Int] = [:]

    static func set(_ n: Int, for path: String) {
        counts[path] = n
        let all = counts.values.reduce(0, +)
        NSApp.dockTile.badgeLabel = all > 0 ? String(all) : nil
    }
}

/// Vaults opened before, newest first.
@MainActor @Observable
final class Recents {
    static let shared = Recents()
    private(set) var paths: [String] = UserDefaults.standard.stringArray(forKey: "vaults") ?? []

    /// Without folders that are gone. They stay in the list, as a drive may only be unplugged.
    var present: [String] { paths.filter { FileManager.default.fileExists(atPath: $0) } }

    func add(_ path: String) { save([path] + paths.filter { $0 != path }) }
    func remove(_ path: String) { save(paths.filter { $0 != path }) }

    private func save(_ new: [String]) {
        paths = Array(new.prefix(12))
        UserDefaults.standard.set(paths, forKey: "vaults")
    }
}

@MainActor
enum VaultPicker {
    static func choose() -> String? {
        let panel = NSOpenPanel()
        panel.canChooseDirectories = true
        panel.canChooseFiles = false
        panel.canCreateDirectories = true
        panel.message = tr("Choose the folder that holds your notes.", "Wähle den Ordner mit deinen Notizen.")
        panel.prompt = tr("Open", "Öffnen")
        guard panel.runModal() == .OK, let url = panel.url else { return nil }
        return url.standardizedFileURL.path(percentEncoded: false).trimmingSuffix("/")
    }

    /// A fresh copy of the fictional sample vault, kept only until the Mac cleans its temporary files.
    static func sample() async throws -> String {
        let folder = FileManager.default.temporaryDirectory.appending(path: "Vault Cockpit \(UUID().uuidString.prefix(8))")
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        let target = folder.appending(path: "demo-vault").path(percentEncoded: false)
        let p = Process()
        p.executableURL = CockpitServer.launcher
        p.arguments = ["demo", "--to", target]
        p.standardOutput = FileHandle.nullDevice
        try await withCheckedThrowingContinuation { (done: CheckedContinuation<Void, Error>) in
            p.terminationHandler = { $0.terminationStatus == 0 ? done.resume() : done.resume(throwing: CocoaError(.fileWriteUnknown)) }
            do { try p.run() } catch { p.terminationHandler = nil; done.resume(throwing: error) }
        }
        return target
    }
}

extension String {
    func trimmingSuffix(_ s: String) -> String { count > 1 && hasSuffix(s) ? String(dropLast(s.count)) : self }
    var folderName: String { (self as NSString).lastPathComponent }
}

struct PageKey: FocusedValueKey { typealias Value = PageModel }
extension FocusedValues {
    var page: PageModel? {
        get { self[PageKey.self] }
        set { self[PageKey.self] = newValue }
    }
}

struct VaultCommands: Commands {
    @Environment(\.openWindow) private var openWindow
    @FocusedValue(\.page) private var page
    private let recents = Recents.shared

    var body: some Commands {
        CommandGroup(replacing: .newItem) {
            Button(tr("New Entry", "Neuer Eintrag")) { page?.go("#/new") }
                .keyboardShortcut("n").disabled(page == nil)
            Button(tr("Open Vault…", "Vault öffnen…")) {
                if let path = VaultPicker.choose() { openWindow(id: "vault", value: path) }
            }
            .keyboardShortcut("o")
            Menu(tr("Open Recent", "Zuletzt benutzt")) {
                ForEach(recents.present, id: \.self) { path in
                    Button(path.folderName) { openWindow(id: "vault", value: path) }
                }
            }
            .disabled(recents.present.isEmpty)
        }
        CommandGroup(before: .toolbar) {
            Button(tr("Refresh", "Aktualisieren")) { page?.refresh() }
                .keyboardShortcut("r").disabled(page == nil)
            Divider()
        }
        CommandGroup(replacing: .help) {
            Button(tr("How It Works", "So funktioniert’s")) { page?.go("#/help") }.disabled(page == nil)
            Link(tr("Vault Cockpit on GitHub", "Vault Cockpit auf GitHub"), destination: URL(string: "https://github.com/rammc/vault-cockpit")!)
        }
    }
}
