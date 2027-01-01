import AVFoundation
import Foundation
import Speech
import Testing
@testable import VaultCockpit

/// What the app does itself. The page and the server have their own tests in `tests/`.
@MainActor @Suite(.serialized)
struct AppTests {
    @Test(arguments: [("(16) Vault Cockpit", 16), ("Vault Cockpit", 0), ("", 0)])
    func countComesFromTheTitle(title: String, count: Int) {
        let page = PageModel()
        page.title = title
        #expect(page.count == count)
    }

    @Test func goneFoldersAreNotOffered() throws {
        let kept = UserDefaults.standard.stringArray(forKey: "vaults")
        defer { UserDefaults.standard.set(kept, forKey: "vaults") }
        let folder = FileManager.default.temporaryDirectory.appending(path: UUID().uuidString)
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        let path = folder.path(percentEncoded: false).trimmingSuffix("/"), recents = Recents()
        recents.add("/nowhere/at/all")
        recents.add(path)
        #expect(recents.present.contains(path))
        #expect(!recents.present.contains("/nowhere/at/all"))
        try FileManager.default.removeItem(at: folder)
        #expect(!recents.present.contains(path))
        #expect(recents.paths.contains(path))
    }

    @Test func onlyMailLinksOpenTheMailProgram() async {
        for text in ["https://example.com", "file:///etc/passwd", ""] {
            await #expect(throws: (any Error).self) { try await Mail.open(text) }
        }
    }

    @Test func aChoiceThatIsGoneFallsBack() {
        let kept = (UserDefaults.standard.string(forKey: "mailApp"), UserDefaults.standard.string(forKey: "microphone"))
        defer {
            UserDefaults.standard.set(kept.0, forKey: "mailApp")
            UserDefaults.standard.set(kept.1, forKey: "microphone")
        }
        UserDefaults.standard.set("com.example.gone", forKey: "mailApp")
        UserDefaults.standard.set("gone", forKey: "microphone")
        #expect(Mail.chosen == nil)
        #expect(Microphone.chosen == nil)
        // the header, then "As in macOS", ticked
        #expect(Mail.menu().items[1].state == .on)
        #expect(Microphone.menu().items[1].state == .on)
    }

    @Test func soundIsConvertedWithoutLoss() throws {
        guard #available(macOS 26, *) else { return }
        let from = try #require(AVAudioFormat(commonFormat: .pcmFormatFloat32, sampleRate: 48000, channels: 1, interleaved: false))
        let to = try #require(AVAudioFormat(commonFormat: .pcmFormatInt16, sampleRate: 16000, channels: 1, interleaved: true))
        let converter = try #require(AVAudioConverter(from: from, to: to))
        var frames = 0
        for _ in 0..<50 {
            let buffer = try #require(AVAudioPCMBuffer(pcmFormat: from, frameCapacity: 4800))
            buffer.frameLength = 4800
            frames += Int(Dictation.convert(buffer, with: converter, to: to)?.frameLength ?? 0)
        }
        #expect(abs(frames - 80000) < 800)  // five seconds
    }

    /// Speaks a sentence, then listens to it on the way the microphone uses. Needs the speech model of this Mac,
    /// so it only runs when asked for: DICTATION=1 swift test
    @Test(.enabled(if: ProcessInfo.processInfo.environment["DICTATION"] != nil), .timeLimit(.minutes(1)))
    func dictation() async throws {
        guard #available(macOS 26, *) else { return }
        let sound = FileManager.default.temporaryDirectory.appending(path: "\(UUID().uuidString).aiff")
        defer { try? FileManager.default.removeItem(at: sound) }
        let say = Process()
        say.executableURL = URL(filePath: "/usr/bin/say")
        say.arguments = ["-v", "Samantha", "-o", sound.path(percentEncoded: false), "The review is not finished before the twentieth of January."]
        try say.run()
        say.waitUntilExit()
        let file = try AVAudioFile(forReading: sound)
        var updates = 0
        let dictation = Dictation { _ in updates += 1 }
        let format = try await dictation.prepare(language: "en", source: file.processingFormat)
        let converter = try #require(AVAudioConverter(from: file.processingFormat, to: format))
        while file.framePosition < file.length {
            let buffer = try #require(AVAudioPCMBuffer(pcmFormat: file.processingFormat, frameCapacity: 4096))
            try file.read(into: buffer)
            if let ready = Dictation.convert(buffer, with: converter, to: format) { dictation.feed(ready) }
        }
        let text = try await dictation.stop()
        #expect(text.contains("not finished"))
        #expect(updates > 1)
    }
}
