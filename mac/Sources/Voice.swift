import AVFoundation
import FoundationModels
import Speech
import WebKit

/// What the page can ask of the Mac: listen, and word a text without the network. Both need macOS 26.
@MainActor
final class Voice: NSObject, WKScriptMessageHandlerWithReply {
    weak var view: WKWebView?
    private var session: Any?

    func userContentController(_ controller: WKUserContentController, didReceive message: WKScriptMessage) async -> (Any?, String?) {
        guard message.frameInfo.isMainFrame, message.frameInfo.securityOrigin.host == "127.0.0.1",
              let body = message.body as? [String: String] else { return (nil, "not allowed") }
        guard #available(macOS 26, *) else { return (["dictate": false, "local": false], nil) }
        do {
            switch body["do"] {
            case "info":
                return (["dictate": SpeechTranscriber.isAvailable, "local": SystemLanguageModel.default.isAvailable], nil)
            case "start":
                cancel()
                let new = Dictation { [weak self] text in self?.show(text) }
                session = new
                do { try await new.start(language: body["lang"] ?? "en") } catch {
                    new.cancel()
                    if session as? Dictation === new { session = nil }
                    throw error
                }
                return (true, nil)
            case "stop":
                guard let now = session as? Dictation else { return ("", nil) }
                session = nil
                return (try await now.stop(), nil)
            case "cancel":
                cancel()
                return (true, nil)
            case "write":
                let model = LanguageModelSession(instructions: body["system"] ?? "")
                let answer = try await model.respond(to: body["text"] ?? "", options: GenerationOptions(sampling: .greedy))
                return (answer.content.trimmingCharacters(in: .whitespacesAndNewlines), nil)
            default:
                return (nil, "unknown request")
            }
        } catch {
            return (nil, error.localizedDescription)
        }
    }

    func cancel() {
        if #available(macOS 26, *) { (session as? Dictation)?.cancel() }
        session = nil
    }

    private func show(_ text: String) {
        view?.callAsyncJavaScript("heard(text)", arguments: ["text": text], in: nil, in: .page)
    }
}

struct VoiceError: LocalizedError {
    let errorDescription: String?
    init(_ text: String) { errorDescription = text }
}

/// One dictation, from the first word to the last. The sound stays on this Mac and is not stored.
@available(macOS 26, *)
@MainActor
final class Dictation {
    private let heard: (String) -> Void
    private let engine = AVAudioEngine()
    private var analyzer: SpeechAnalyzer?
    private var input: AsyncStream<AnalyzerInput>.Continuation?
    private var reading: Task<String, Error>?
    private var cancelled = false

    init(heard: @escaping (String) -> Void) { self.heard = heard }

    func start(language: String) async throws {
        guard await AVCaptureDevice.requestAccess(for: .audio) else {
            throw VoiceError(tr("The microphone is not allowed. You can change this in System Settings under Privacy & Security.",
                                "Das Mikrofon ist nicht erlaubt. Du kannst das in den Systemeinstellungen unter Datenschutz & Sicherheit ändern."))
        }
        let source = engine.inputNode.outputFormat(forBus: 0)
        guard source.sampleRate > 0, source.channelCount > 0 else { throw VoiceError(tr("No microphone found.", "Kein Mikrofon gefunden.")) }
        let format = try await prepare(language: language, source: source)
        guard !cancelled, let input else { throw CancellationError() }
        try Self.listen(to: engine.inputNode, from: source, as: format, into: input)
        engine.prepare()
        try engine.start()
    }

    /// Everything but the microphone, so that it can be tried with a recording.
    func prepare(language: String, source: AVAudioFormat) async throws -> AVAudioFormat {
        guard let locale = await SpeechTranscriber.supportedLocale(equivalentTo: Self.locale(for: language)) else {
            throw VoiceError(tr("This Mac does not understand this language yet.", "Dieser Mac versteht diese Sprache noch nicht."))
        }
        let transcriber = SpeechTranscriber(locale: locale, preset: .progressiveTranscription)
        // the first time, macOS loads its model for the language
        if let missing = try await AssetInventory.assetInstallationRequest(supporting: [transcriber]) { try await missing.downloadAndInstall() }
        guard let format = await SpeechAnalyzer.bestAvailableAudioFormat(compatibleWith: [transcriber], considering: source) else {
            throw VoiceError(tr("The microphone cannot be used.", "Das Mikrofon lässt sich nicht verwenden."))
        }
        let (stream, input) = AsyncStream<AnalyzerInput>.makeStream()
        self.input = input
        let analyzer = SpeechAnalyzer(modules: [transcriber])
        self.analyzer = analyzer
        reading = Task { [heard] in
            var sure = ""
            for try await part in transcriber.results {
                let text = String(part.text.characters)
                if part.isFinal { sure += text }
                heard(part.isFinal ? sure : sure + text)
            }
            return sure
        }
        try await analyzer.start(inputSequence: stream)
        return format
    }

    func feed(_ buffer: AVAudioPCMBuffer) { input?.yield(AnalyzerInput(buffer: buffer)) }

    func stop() async throws -> String {
        silence()
        try await analyzer?.finalizeAndFinishThroughEndOfInput()
        return try await reading?.value.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
    }

    func cancel() {
        cancelled = true
        silence()
        reading?.cancel()
        if let analyzer { Task { await analyzer.cancelAndFinishNow() } }
    }

    private func silence() {
        if engine.isRunning {
            engine.stop()
            engine.inputNode.removeTap(onBus: 0)
        }
        input?.finish()
    }

    /// The person's own region where the language matches, so that Swiss or Austrian German stays that.
    private static func locale(for language: String) -> Locale {
        Locale.preferredLanguages.map(Locale.init(identifier:)).first { $0.language.languageCode?.identifier == language }
            ?? Locale(identifier: language == "de" ? "de_DE" : "en_US")
    }

    /// Outside the main actor: the sound arrives on a thread of its own.
    nonisolated private static func listen(to node: AVAudioInputNode, from source: AVAudioFormat, as format: AVAudioFormat,
                                           into input: AsyncStream<AnalyzerInput>.Continuation) throws {
        guard let converter = AVAudioConverter(from: source, to: format) else {
            throw VoiceError(tr("The microphone cannot be used.", "Das Mikrofon lässt sich nicht verwenden."))
        }
        node.installTap(onBus: 0, bufferSize: 4096, format: source) { buffer, _ in
            if let ready = convert(buffer, with: converter, to: format) { input.yield(AnalyzerInput(buffer: ready)) }
        }
    }

    nonisolated static func convert(_ buffer: AVAudioPCMBuffer, with converter: AVAudioConverter, to format: AVAudioFormat) -> AVAudioPCMBuffer? {
        let size = AVAudioFrameCount((Double(buffer.frameLength) * format.sampleRate / buffer.format.sampleRate).rounded(.up)) + 64
        guard let out = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: size) else { return nil }
        var given = false, error: NSError?
        converter.convert(to: out, error: &error) { _, status in
            status.pointee = given ? .noDataNow : .haveData
            defer { given = true }
            return given ? nil : buffer
        }
        return error == nil && out.frameLength > 0 ? out : nil
    }
}
