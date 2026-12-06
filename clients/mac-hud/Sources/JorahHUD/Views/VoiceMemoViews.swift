import AVFoundation
import HUDCore
import SwiftUI
import UniformTypeIdentifiers

/// Voice memos waiting in the composer (dropped, picked or pasted like pictures). Kept here, not in
/// `HUDModel`, so the attach side needs no change to the model; one store for the app, so the memo
/// stays put while the window's views come and go.
///
/// Sending: `HUDModel.send()` sends only text and pictures, so a memo stays in the composer after
/// Send until a reviewed hook in `HUDModel.swift` (protected) calls `takeForSend`,
/// `wireAttachments` and `giveBack` (job report, 2026-12-06).
@MainActor
@Observable
final class VoiceMemoComposer {
    static let shared = VoiceMemoComposer()

    private(set) var tray = VoiceMemoTray()

    /// The file types the paperclip's open panel offers besides pictures.
    static let pickerTypes: [UTType] = VoiceMemoKind.allCases.compactMap { UTType(filenameExtension: $0.rawValue) }

    /// Audio files from a drop, a pick or a Finder copy, read in the background.
    func attach(urls: [URL]) {
        guard !urls.isEmpty else { return }
        let candidates = urls.map { url in
            VoiceMemoCandidate(name: url.lastPathComponent, kind: VoiceMemoKind(fileName: url.lastPathComponent),
                               sizeBytes: try? url.resourceValues(forKeys: [.fileSizeKey]).fileSize, source: url)
        }
        let taken = tray.begin(candidates)
        guard !taken.isEmpty else { return }
        Task {
            // One at a time: each memo is up to 18 MB in memory.
            for item in taken {
                let result = await Task.detached(priority: .userInitiated) { VoiceMemoComposer.read(item.source, name: item.name, kind: item.kind) }.value
                tray.finish(result)
            }
        }
    }

    /// Dragged audio that comes as data rather than a file URL. The provider's copy lasts only for
    /// its callback, so the bytes are read there.
    func attach(providers: [NSItemProvider]) {
        let items: [DraggedAudio] = providers.compactMap { provider -> DraggedAudio? in
            let types = provider.registeredTypeIdentifiers.compactMap { UTType($0) }
            guard let type = types.first(where: { $0.conforms(to: .audio) }) else { return nil }
            return DraggedAudio(provider: provider, type: type)
        }
        guard !items.isEmpty else { return }
        let candidates = items.map { item -> VoiceMemoCandidate<DraggedAudio> in
            let kind = VoiceMemoKind(type: item.type)
            let ext = kind?.rawValue ?? item.type.preferredFilenameExtension ?? "audio"
            let suggested = item.provider.suggestedName ?? "voice-memo"
            let name = VoiceMemoRules.isAudioFile(suggested) ? suggested : suggested + "." + ext
            return VoiceMemoCandidate(name: name, kind: kind, sizeBytes: nil, source: item)
        }
        let taken = tray.begin(candidates)
        guard !taken.isEmpty else { return }
        Task {
            for item in taken {
                let result: Result<VoiceMemo, VoiceMemoRefusal> = await withCheckedContinuation { done in
                    _ = item.source.provider.loadFileRepresentation(forTypeIdentifier: item.source.type.identifier) { url, _ in
                        guard let url else { return done.resume(returning: .failure(.unreadable(item.name))) }
                        done.resume(returning: VoiceMemoComposer.read(url, name: item.name, kind: item.kind))
                    }
                }
                tray.finish(result)
            }
        }
    }

    struct DraggedAudio {
        let provider: NSItemProvider
        let type: UTType
    }

    /// ⌘V with audio files copied in Finder. Returns whether it took any, so the text field pastes
    /// as usual otherwise.
    func attachFromPasteboard(_ pasteboard: NSPasteboard = .general) -> Bool {
        let urls = (pasteboard.readObjects(forClasses: [NSURL.self], options: [.urlReadingFileURLsOnly: true]) as? [URL]) ?? []
        let audio = VoiceMemoRules.split(urls).audio
        attach(urls: audio)
        return !audio.isEmpty
    }

    func remove(id: String) {
        tray.remove(id: id)
    }

    /// For the send hook: empties the tray and returns its memos.
    func takeForSend() -> [VoiceMemo] {
        tray.take()
    }

    /// For the send hook: memos back in the composer after a failed send.
    func giveBack(_ memos: [VoiceMemo]) {
        tray.giveBack(memos)
    }

    /// The memos as `chat.send` attachments, in the pictures' shape. The OpenClaw docs say an
    /// `audio/*` MIME type marks an upload as audio but don't list an attachment's fields, so
    /// `type: "audio"` is unverified: check it against a dev Gateway before the hook goes live.
    static func wireAttachments(_ memos: [VoiceMemo]) -> [JSONValue] {
        memos.map { memo in
            .object([
                "type": .string("audio"),
                "mimeType": .string(memo.mimeType),
                "fileName": .string(memo.fileName),
                "origin": .string("file"),
                "content": .string(memo.data.base64EncodedString()),
                "sizeBytes": .number(Double(memo.sizeBytes)),
            ])
        }
    }

    /// A memo for the `hud-preview` snapshot, which has no connection to attach through.
    func showDemoMemo() {
        guard tray.memos.isEmpty else { return }
        let name = "Garage shelf idea.m4a"
        _ = tray.begin([VoiceMemoCandidate(name: name, kind: .m4a, sizeBytes: 1_468_006, source: ())])
        tray.finish(.success(VoiceMemo(fileName: name, kind: .m4a, data: Data(count: 1_468_006), durationSeconds: 192)))
    }

    /// The bytes and length of one file, off the main thread.
    nonisolated static func read(_ url: URL, name: String, kind: VoiceMemoKind?) -> Result<VoiceMemo, VoiceMemoRefusal> {
        guard let kind else { return .failure(.unsupported(name)) }
        // An unknown size is read anyway; `VoiceMemoTray.finish` checks the bytes.
        let size = try? url.resourceValues(forKeys: [.fileSizeKey]).fileSize
        if let refusal = VoiceMemoRules.check(name: name, kind: kind, sizeBytes: size) { return .failure(refusal) }
        guard let data = try? Data(contentsOf: url) else { return .failure(.unreadable(name)) }
        return .success(VoiceMemo(fileName: name, kind: kind, data: data, durationSeconds: duration(of: url)))
    }

    /// Seconds, or nil when Core Audio can't open the file (an Ogg Opus file, for one).
    nonisolated static func duration(of url: URL) -> Double? {
        guard let file = try? AVAudioFile(forReading: url), file.fileFormat.sampleRate > 0, file.length > 0 else { return nil }
        return Double(file.length) / file.fileFormat.sampleRate
    }
}

/// One attached voice memo: a waveform badge, its file name, length and size, and a remove button.
struct VoiceMemoChip: View {
    let memo: VoiceMemo
    let onRemove: () -> Void

    var body: some View {
        HStack(spacing: 6) {
            Image(systemName: "waveform")
                .font(.system(size: 15, weight: .semibold))
                .foregroundStyle(Theme.accent)
                .frame(width: 36, height: 36)
                .background(Theme.accent.opacity(0.12), in: RoundedRectangle(cornerRadius: 5, style: .continuous))
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 1) {
                Text(memo.fileName).font(Theme.mono(9)).lineLimit(1).truncationMode(.middle)
                    .frame(maxWidth: 160, alignment: .leading)
                Text(VoiceMemoRules.detail(memo)).font(Theme.mono(9)).foregroundStyle(Theme.dim)
            }
            Button(action: onRemove) {
                Image(systemName: "xmark").font(.system(size: 9, weight: .bold))
            }
            .buttonStyle(.plain)
            .foregroundStyle(Theme.dim)
            .help("Remove this voice memo")
            .accessibilityLabel("Remove \(memo.fileName)")
        }
        .padding(4)
        .background(Theme.raised, in: RoundedRectangle(cornerRadius: 8, style: .continuous))
        .accessibilityElement(children: .contain)
        .accessibilityLabel("Voice memo \(memo.fileName), \(VoiceMemoRules.detail(memo))")
    }
}

/// The voice memos under the conversation, above the pictures. No scroll view: there is at most
/// one memo, and the preview's `ImageRenderer` draws scroll views as empty space.
struct PendingVoiceMemosRow: View {
    let composer: VoiceMemoComposer

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            HStack(spacing: 8) {
                ForEach(composer.tray.memos) { memo in
                    VoiceMemoChip(memo: memo) { composer.remove(id: memo.id) }
                }
                if composer.tray.reading > 0 {
                    ProgressView().controlSize(.small)
                    Text("Reading…").font(Theme.mono(9)).foregroundStyle(Theme.dim)
                }
            }
            if !composer.tray.memos.isEmpty {
                Text("Not sent with Send yet: the HUD can't send audio until a reviewed change lands")
                    .font(Theme.mono(9)).foregroundStyle(Theme.dim)
            }
            if let note = composer.tray.note {
                Text(note).font(Theme.mono(10)).foregroundStyle(Theme.amber)
            }
        }
    }
}

