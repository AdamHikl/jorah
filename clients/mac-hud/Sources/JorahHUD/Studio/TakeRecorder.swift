import AVFoundation
import CoreMedia
import HUDCore

/// Records one take from the mic Adam picked to a 48 kHz, 24-bit mono WAV on this Mac (issue #35).
/// Nothing here sends sound anywhere: the file stays in the takes folder until Adam copies it.
final class TakeRecorder: NSObject, AVCaptureAudioDataOutputSampleBufferDelegate, @unchecked Sendable {
    static let sampleRate = 48_000

    /// Connected audio inputs, by their unique ID and name.
    static func availableMics() -> [MicChoice] {
        AVCaptureDevice.DiscoverySession(deviceTypes: [.microphone, .external], mediaType: .audio,
                                         position: .unspecified)
            .devices.map { MicChoice(id: $0.uniqueID, name: $0.localizedName) }
    }

    enum StartError: LocalizedError {
        case missing(String), notChosen, denied, cannotOpen(String)
        var errorDescription: String? {
            switch self {
            case .missing(let name): return "\(name) is not connected. Connect it, or pick another mic. The take did not start."
            case .notChosen: return "Pick the mic for this project first."
            case .denied: return "The HUD has no microphone permission. Allow it in System Settings > Privacy & Security > Microphone."
            case .cannotOpen(let why): return "The mic did not open: \(why)"
            }
        }
    }

    /// Called on the main queue: the WAV's first sample, as host time in seconds and wall clock.
    var onStarted: ((_ hostSeconds: Double, _ wallClock: Date) -> Void)?
    /// Called on the main queue about 10 times a second.
    var onLevel: ((LevelMeter, Double) -> Void)?
    /// Called on the main queue when writing fails mid-take.
    var onFailure: ((String) -> Void)?

    private let queue = DispatchQueue(label: "jorah.hud.take-recorder")
    private var session: AVCaptureSession?
    private var syncClock: CMClock?
    private var writer: WAVWriter?
    private var meter = LevelMeter()
    private var started = false
    private var lastLevelAt = 0.0

    /// Asks for the existing microphone permission if macOS has not asked yet. True when allowed.
    static func ensurePermission() async -> Bool {
        switch AVCaptureDevice.authorizationStatus(for: .audio) {
        case .authorized: return true
        case .notDetermined: return await AVCaptureDevice.requestAccess(for: .audio)
        default: return false
        }
    }

    /// Opens the mic and starts writing to `url`. The device must match `choice` by ID.
    func start(choice: MicChoice?, url: URL) throws {
        switch AVCaptureDevice.authorizationStatus(for: .audio) {
        case .authorized: break
        default: throw StartError.denied
        }
        let resolved = MicChoice.resolve(saved: choice, available: Self.availableMics())
        let picked: MicChoice
        switch resolved {
        case .found(let found): picked = found
        case .missing(let name): throw StartError.missing(name)
        case .notChosen: throw StartError.notChosen
        }
        guard let device = AVCaptureDevice(uniqueID: picked.id) else { throw StartError.missing(picked.name) }

        let session = AVCaptureSession()
        let input: AVCaptureDeviceInput
        do { input = try AVCaptureDeviceInput(device: device) } catch {
            throw StartError.cannotOpen(error.localizedDescription)
        }
        guard session.canAddInput(input) else { throw StartError.cannotOpen("the input was refused") }
        session.addInput(input)
        let output = AVCaptureAudioDataOutput()
        output.audioSettings = [
            AVFormatIDKey: kAudioFormatLinearPCM,
            AVSampleRateKey: Self.sampleRate,
            AVNumberOfChannelsKey: 1,
            AVLinearPCMBitDepthKey: 32,
            AVLinearPCMIsFloatKey: true,
            AVLinearPCMIsNonInterleaved: false,
            AVLinearPCMIsBigEndianKey: false,
        ]
        output.setSampleBufferDelegate(self, queue: queue)
        guard session.canAddOutput(output) else { throw StartError.cannotOpen("the output was refused") }
        session.addOutput(output)

        let writer = try WAVWriter(url: url, sampleRate: Self.sampleRate, channels: 1)
        queue.sync {
            self.writer = writer
            self.meter = LevelMeter()
            self.started = false
            self.syncClock = session.synchronizationClock
        }
        self.session = session
        session.startRunning()
        guard session.isRunning else {
            queue.sync { try? self.writer?.close(); self.writer = nil }
            throw StartError.cannotOpen("the capture session did not run")
        }
    }

    /// Stops the mic and closes the WAV. Returns its length in seconds.
    @discardableResult
    func stop() -> Double {
        session?.stopRunning()
        session = nil
        return queue.sync {
            let seconds = writer?.seconds ?? 0
            try? writer?.close()
            writer = nil
            return seconds
        }
    }

    func resetClip() { queue.async { self.meter.resetClip() } }

    func captureOutput(_ output: AVCaptureOutput, didOutput sampleBuffer: CMSampleBuffer,
                       from connection: AVCaptureConnection) {
        guard let writer else { return }
        var blockBuffer: CMBlockBuffer?
        var list = AudioBufferList()
        let status = CMSampleBufferGetAudioBufferListWithRetainedBlockBuffer(
            sampleBuffer, bufferListSizeNeededOut: nil, bufferListOut: &list,
            bufferListSize: MemoryLayout<AudioBufferList>.size, blockBufferAllocator: nil,
            blockBufferMemoryAllocator: nil, flags: 0, blockBufferOut: &blockBuffer)
        guard status == noErr, let data = list.mBuffers.mData else { return }
        let count = Int(list.mBuffers.mDataByteSize) / MemoryLayout<Float>.size
        let samples = UnsafeBufferPointer(start: data.assumingMemoryBound(to: Float.self), count: count)

        if !started {
            started = true
            // The first sample's moment on the host clock, so line times share the WAV's clock.
            let pts = CMSampleBufferGetPresentationTimeStamp(sampleBuffer)
            let host = CMClockGetHostTimeClock()
            let onHost = (pts.isValid && syncClock != nil) ? CMSyncConvertTime(pts, from: syncClock!, to: host) : CMClockGetTime(host)
            let first = CMTimeGetSeconds(onHost)
            let now = CMTimeGetSeconds(CMClockGetTime(host))
            let wall = Date(timeIntervalSinceNow: -(now - first))
            DispatchQueue.main.async { self.onStarted?(first, wall) }
        }
        do { try writer.append(samples) } catch {
            let message = error.localizedDescription
            DispatchQueue.main.async { self.onFailure?("Writing the WAV failed: \(message)") }
            self.writer = nil
            return
        }
        meter.measure(samples)
        let now = CMTimeGetSeconds(CMClockGetTime(CMClockGetHostTimeClock()))
        if now - lastLevelAt >= 0.1 {
            lastLevelAt = now
            let meter = self.meter, seconds = writer.seconds
            DispatchQueue.main.async { self.onLevel?(meter, seconds) }
        }
    }

    /// Now on the host clock, in seconds, the same clock as `onStarted`.
    static func hostNow() -> Double { CMTimeGetSeconds(CMClockGetTime(CMClockGetHostTimeClock())) }
}
