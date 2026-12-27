import Foundation
import Observation

/// The cockpit process of one vault. It ends with the app: the process watches its
/// standard input, which closes even when the app crashes.
@MainActor @Observable
final class CockpitServer {
    enum State: Equatable {
        case starting, running(URL), failed(String)
    }

    private(set) var state = State.starting
    private var process: Process?
    private var input: Pipe?

    /// The launcher inside the app. People also use it to connect Claude.
    static let launcher = Bundle.main.resourceURL!.appending(path: "bin/vault-cockpit")

    /// Where people find the launcher later. Opened from the disk image, the app is not at its final place yet.
    static var lastingLauncher: String {
        let here = launcher.path(percentEncoded: false)
        guard here.hasPrefix("/Volumes/") || here.contains("/AppTranslocation/") else { return here }
        return "/Applications/Vault Cockpit.app/Contents/Resources/bin/vault-cockpit"
    }

    func start(vault: String) {
        stop()
        state = .starting
        Task {
            let path = await SearchPath.shared.value
            launch(vault: vault, path: path)
        }
    }

    private func launch(vault: String, path: String) {
        guard process == nil else { return }
        let p = Process(), input = Pipe(), output = Pipe(), errors = Pipe()
        // the same port again keeps what the page remembers, such as theme and language
        let portKey = "port:" + vault
        p.executableURL = Self.launcher
        p.arguments = ["--vault", vault, "serve", "--app", "--port", String(UserDefaults.standard.integer(forKey: portKey))]
        p.currentDirectoryURL = FileManager.default.homeDirectoryForCurrentUser
        p.environment = ProcessInfo.processInfo.environment.merging(
            ["PATH": path, "VAULT_COCKPIT_COMMAND": Self.lastingLauncher, "PYTHONUTF8": "1"]) { $1 }
        p.standardInput = input
        p.standardOutput = output
        p.standardError = errors

        // Not `bytes.lines`: that reads all pipes of the app one after the other, so a second vault would wait forever.
        let log = PipeText(), hello = PipeText()
        errors.fileHandleForReading.readabilityHandler = { h in
            let d = h.availableData
            if d.isEmpty { h.readabilityHandler = nil } else { log.add(d) }
        }
        output.fileHandleForReading.readabilityHandler = { [weak self] h in
            let d = h.availableData
            if d.isEmpty { h.readabilityHandler = nil } else { hello.add(d) }
            guard let line = try? JSONDecoder().decode(Hello.self, from: Data(hello.text.utf8)) else { return }
            h.readabilityHandler = nil
            Task { @MainActor in
                guard let self, self.process === p else { return }
                UserDefaults.standard.set(line.port, forKey: portKey)
                self.state = .running(line.url)
            }
        }
        p.terminationHandler = { [weak self] ended in
            Task { @MainActor in
                guard let self, self.process === ended else { return }
                self.process = nil
                self.state = .failed(log.text)
            }
        }
        do { try p.run() } catch {
            state = .failed(error.localizedDescription)
            return
        }
        process = p
        self.input = input
    }

    func stop() {
        let p = process
        process = nil
        try? input?.fileHandleForWriting.close()
        input = nil
        if let p, p.isRunning {
            // a running answer is finished first; a hanging process is ended after a while
            DispatchQueue.global().asyncAfter(deadline: .now() + 5) { if p.isRunning { p.terminate() } }
        }
    }
}

/// What the process says when it is ready.
private struct Hello: Decodable, Sendable { let url: URL; let port: Int }

private final class PipeText: @unchecked Sendable {
    private let lock = NSLock()
    private var data = Data()

    func add(_ d: Data) {
        lock.withLock { data = (data + d).suffix(4000) }
    }

    var text: String {
        lock.withLock { String(decoding: data, as: UTF8.self).trimmingCharacters(in: .whitespacesAndNewlines) }
    }
}

/// Programs started from the Finder do not know where Homebrew or Claude Code are. The login shell does.
actor SearchPath {
    static let shared = SearchPath()
    private var task: Task<String, Never>?

    var value: String {
        get async {
            if task == nil { task = Task.detached { Self.find() } }
            return await task!.value
        }
    }

    private static func find() -> String {
        let home = NSHomeDirectory()
        let usual = ["\(home)/.local/bin", "/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", "/bin", "/usr/sbin", "/sbin"]
        let p = Process(), out = Pipe()
        p.executableURL = URL(filePath: ProcessInfo.processInfo.environment["SHELL"] ?? "/bin/zsh")
        p.arguments = ["-l", "-i", "-c", "printf '\\n@@%s@@\\n' \"$PATH\""]
        p.standardOutput = out
        p.standardError = FileHandle.nullDevice
        p.standardInput = FileHandle.nullDevice
        var found: [String] = []
        if (try? p.run()) != nil {
            let timeout = DispatchWorkItem { p.terminate() }
            DispatchQueue.global().asyncAfter(deadline: .now() + 4, execute: timeout)
            let text = String(decoding: out.fileHandleForReading.readDataToEndOfFile(), as: UTF8.self)
            timeout.cancel()
            if let m = text.firstMatch(of: /@@(.*)@@/) { found = m.1.split(separator: ":").map(String.init) }
        }
        return (found + usual.filter { !found.contains($0) }).joined(separator: ":")
    }
}
