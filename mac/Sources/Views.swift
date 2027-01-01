import SwiftUI

struct WelcomeView: View {
    @Environment(\.openWindow) private var openWindow
    @Environment(\.dismissWindow) private var dismissWindow
    @State private var problem: String?
    private let recents = Recents.shared

    var body: some View {
        VStack(spacing: 24) {
            VStack(spacing: 8) {
                Image(nsImage: NSApp.applicationIconImage).resizable().frame(width: 88, height: 88).accessibilityHidden(true)
                Text("Vault Cockpit").font(.title.bold())
                Text(tr("Claude maintains your wiki. You answer and decide.", "Claude pflegt das Wiki. Du antwortest und entscheidest."))
                    .foregroundStyle(.secondary)
            }
            VStack(spacing: 10) {
                Button { if let path = VaultPicker.choose() { open(path) } } label: {
                    Text(tr("Open a Folder with Notes…", "Ordner mit Notizen öffnen…")).frame(maxWidth: 260)
                }
                .buttonStyle(.borderedProminent).keyboardShortcut(.defaultAction)
                Button { sample() } label: {
                    Text(tr("Try the Sample Vault", "Beispiel-Vault ausprobieren")).frame(maxWidth: 260)
                }
            }
            .controlSize(.large)
            Text(tr("Your notes are only read until you confirm the settings.", "Deine Notizen werden nur gelesen, bis du die Einstellungen bestätigst."))
                .font(.callout).foregroundStyle(.secondary)
            if let problem { Text(problem).foregroundStyle(.red).textSelection(.enabled) }
            if !recents.present.isEmpty {
                VStack(alignment: .leading, spacing: 4) {
                    Text(tr("Recent", "Zuletzt benutzt")).font(.headline)
                    ForEach(recents.present.prefix(5), id: \.self) { path in
                        Button { open(path) } label: {
                            HStack {
                                Image(systemName: "folder").accessibilityHidden(true)
                                Text(path.folderName)
                                Spacer()
                                Text((path as NSString).abbreviatingWithTildeInPath).font(.callout).foregroundStyle(.secondary)
                                    .lineLimit(1).truncationMode(.middle)
                            }
                            .padding(.vertical, 5).contentShape(.rect)
                        }
                        .buttonStyle(.plain)
                        .contextMenu { Button(tr("Remove from List", "Aus der Liste entfernen")) { recents.remove(path) } }
                    }
                }
            }
        }
        .padding(36)
        .frame(width: 480)
        .onOpenURL { if $0.hasDirectoryPath { open($0.path(percentEncoded: false).trimmingSuffix("/")) } }
    }

    private func open(_ path: String) {
        openWindow(id: "vault", value: path)
        Task {  // the new window has to exist first
            try? await Task.sleep(for: .milliseconds(200))
            dismissWindow(id: "welcome")
        }
    }

    private func sample() {
        Task {
            do { open(try await VaultPicker.sample()) } catch { problem = error.localizedDescription }
        }
    }
}

struct VaultView: View {
    let path: String
    @State private var server = CockpitServer()
    @State private var page = PageModel()
    @State private var slow = false
    @Environment(\.openWindow) private var openWindow
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        Group {
            switch server.state {
            case .starting: starting
            case .running(let url): WebView(url: url, page: page)
            case .failed(let text): failed(text)
            }
        }
        .frame(minWidth: 720, minHeight: 480)
        .navigationTitle(path.folderName)
        .focusedSceneValue(\.page, page)
        .toolbar {
            Menu {
                ForEach(Recents.shared.present, id: \.self) { other in
                    Button(other.folderName) { openWindow(id: "vault", value: other) }.disabled(other == path)
                }
                Divider()
                Button(tr("Open Vault…", "Vault öffnen…")) {
                    if let new = VaultPicker.choose() { openWindow(id: "vault", value: new) }
                }
                Button(tr("Show in Finder", "Im Finder zeigen")) { NSWorkspace.shared.open(URL(filePath: path)) }
            } label: {
                Image(systemName: "folder").accessibilityLabel("Vaults")
            }
            .help(tr("Switch vaults", "Vault wechseln"))
        }
        .task {
            server.start(vault: path)
            try? await Task.sleep(for: .seconds(4))
            slow = true
        }
        .onChange(of: server.state) { _, new in
            guard case .running = new, !path.hasPrefix(FileManager.default.temporaryDirectory.path(percentEncoded: false)) else { return }
            Recents.shared.add(path)
        }
        .onChange(of: page.count) { _, n in Badge.set(n, for: path) }
        .onDisappear {
            server.stop()
            Badge.set(0, for: path)
        }
    }

    private var starting: some View {
        VStack(spacing: 12) {
            ProgressView()
            Text(tr("Reading your notes…", "Deine Notizen werden gelesen…"))
            if slow {
                Text(tr("If they are in iCloud, the Mac has to download them first. That can take a while.",
                        "Liegen sie in iCloud, muss der Mac sie erst laden. Das kann eine Weile dauern."))
                    .foregroundStyle(.secondary)
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
    }

    private func failed(_ text: String) -> some View {
        ContentUnavailableView {
            Label(tr("This vault could not be opened", "Dieses Vault ließ sich nicht öffnen"), systemImage: "exclamationmark.triangle")
        } description: {
            Text(FileManager.default.fileExists(atPath: path) ? text
                 : tr("The folder is no longer there: \(path)", "Den Ordner gibt es nicht mehr: \(path)")).textSelection(.enabled)
        } actions: {
            Button(tr("Open Another Vault…", "Anderes Vault öffnen…")) {
                if let new = VaultPicker.choose() {
                    openWindow(id: "vault", value: new)
                    dismiss()
                }
            }
            Button(tr("Try Again", "Erneut versuchen")) { server.start(vault: path) }
        }
    }
}
