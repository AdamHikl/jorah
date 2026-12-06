import AppKit
import CryptoKit
import Foundation
import HUDCore
import Observation
import Security

/// The installed HUD's side of ADR 0019 layer 3 (D5, D3 option B). Every 60 s it looks in
/// `/Users/Shared/jorah-handoff/hud/` for a build the runner staged. For the newest one that is
/// not the installed commit it first copies the staged app into this user's private temp folder,
/// so `jorah-build` can't swap it after the checks, then checks the copy: bundle ID, a valid
/// signature from the trusted stager's team, the executable's sha256 against the manifest and
/// `JorahCommit` against the manifest's commit. Only then does a card show. Adam's tap re-signs
/// the checked copy with his own Apple Development identity (so macOS keeps the HUD's grants)
/// and hands it to the bundled `hud-swap.sh`, which swaps it in after this HUD quits.
extension HUDModel {
    var update: HUDUpdater { HUDUpdater.shared }
}

@MainActor
@Observable
final class HUDUpdater {
    static let shared = HUDUpdater()

    private(set) var card: UpdateCard?
    private(set) var cardShownAt: Date?
    private(set) var rollback: RollbackOffer?
    private(set) var rollbackShownAt: Date?
    /// One line about the last scan or tap: what was ignored or what failed.
    private(set) var note: String?
    private(set) var busy = false
    private(set) var isDemoCard = false

    @ObservationIgnored private var verifiedCopy: URL?
    @ObservationIgnored private var timer: Timer?
    @ObservationIgnored private var scanning = false
    @ObservationIgnored private var laterRunIds: Set<String> = []

    static let lastUpdateCommitKey = "hud.update.lastCommit"
    static let declinedKey = "hud.update.declined"

    /// `JorahCommit` of the running bundle, when it is a clean stamped build.
    let runningCommit: String? = {
        guard let value = Bundle.main.object(forInfoDictionaryKey: "JorahCommit") as? String,
              HUDUpdate.isCommit(value) else { return nil }
        return value
    }()

    static var installURL: URL {
        FileManager.default.homeDirectoryForCurrentUser
            .appendingPathComponent("Applications", isDirectory: true)
            .appendingPathComponent(HUDUpdate.appName, isDirectory: true)
    }

    static var previousURL: URL {
        installURL.deletingLastPathComponent().appendingPathComponent(HUDUpdate.previousAppName, isDirectory: true)
    }

    var runningFromInstallPath: Bool {
        Bundle.main.bundleURL.standardizedFileURL.resolvingSymlinksInPath().path
            == Self.installURL.standardizedFileURL.resolvingSymlinksInPath().path
    }

    // MARK: Start and scan

    /// Called once at launch in a real (not demo) session.
    func start() {
        guard timer == nil else { return }
        writeInstalledMarker()
        refreshRollback()
        UpdateVerifier.clearWorkRoot()
        scan()
        timer = Timer.scheduledTimer(withTimeInterval: HUDUpdate.pollSeconds, repeats: true) { _ in
            MainActor.assumeIsolated { HUDUpdater.shared.scan() }
        }
    }

    /// For the snapshot export and the demo: a card with made-up data and the button off.
    func showDemoCard() {
        isDemoCard = true
        card = UpdateCard(runId: "demo", commit: String(repeating: "0", count: 40), shortCommit: "0a1b2c3d",
                          subject: "HUD: demo update card", filesChangedCount: 2,
                          filesChanged: ["clients/mac-hud/Sources/JorahHUD/Views/HUDView.swift",
                                         "clients/mac-hud/Sources/JorahHUD/Views/Theme.swift"],
                          protectedLine: "Touches protected files: no", installable: false,
                          blockers: ["Demo data: install is off"])
        cardShownAt = Date()
    }

    func scan() {
        guard !scanning, !busy, !isDemoCard else { return }
        scanning = true
        let installed = runningCommit
        let declined = Set(UserDefaults.standard.stringArray(forKey: Self.declinedKey) ?? [])
        let later = laterRunIds
        let trusted = UserDefaults.standard.string(forKey: HUDUpdate.stagerTeamKey)
        let current = card
        DispatchQueue.global(qos: .utility).async {
            let result = UpdateVerifier.scan(installedCommit: installed, declined: declined,
                                             skipRunIds: later, trustedTeamID: trusted,
                                             current: current.map { ($0.runId, $0.installable) })
            DispatchQueue.main.async {
                MainActor.assumeIsolated { HUDUpdater.shared.apply(result) }
            }
        }
    }

    private func apply(_ result: UpdateVerifier.ScanResult) {
        scanning = false
        switch result {
        case .unchanged:
            break
        case .none(let ignored):
            card = nil
            cardShownAt = nil
            verifiedCopy = nil
            note = ignored
        case .checked(let manifest, let checks, let copy):
            let newCard = HUDUpdate.card(manifest: manifest, checks: checks)
            if card?.runId != newCard.runId || card?.installable != newCard.installable { cardShownAt = Date() }
            card = newCard
            verifiedCopy = newCard.installable ? copy : nil
            note = nil
        case .failed(let message):
            card = nil
            cardShownAt = nil
            verifiedCopy = nil
            note = message
        }
    }

    // MARK: Taps

    func later() {
        guard let card, !busy else { return }
        laterRunIds.insert(card.runId)
        self.card = nil
        cardShownAt = nil
        verifiedCopy = nil
    }

    /// Adam's tap on "Install update". Re-checks the private copy, re-signs it as Adam, starts
    /// the swap script and quits.
    func install(now: Date = Date()) {
        guard !busy, !scanning, !isDemoCard, let card, let copy = verifiedCopy,
              HUDUpdate.mayClick(installable: card.installable, firstShownAt: cardShownAt, now: now)
        else { return }
        busy = true
        note = "Installing \(card.shortCommit): re-checking and signing…"
        let trusted = UserDefaults.standard.string(forKey: HUDUpdate.stagerTeamKey)
        let installed = runningCommit
        let commit = card.commit
        DispatchQueue.global(qos: .userInitiated).async {
            let outcome = UpdateVerifier.prepareInstall(copy: copy, expectedCard: card, trustedTeamID: trusted,
                                                        installedCommit: installed)
            DispatchQueue.main.async {
                MainActor.assumeIsolated {
                    let updater = HUDUpdater.shared
                    switch outcome {
                    case .failure(let message):
                        updater.busy = false
                        updater.note = "Update not installed: \(message)"
                    case .success:
                        UserDefaults.standard.set(commit, forKey: Self.lastUpdateCommitKey)
                        updater.runSwap(arguments: [copy.path], what: "update")
                    }
                }
            }
        }
    }

    /// "Roll back" in a HUD that an update installed: swaps the kept previous copy back in.
    func rollBack(now: Date = Date()) {
        guard !busy, !scanning, rollback != nil,
              HUDUpdate.mayClick(installable: true, firstShownAt: rollbackShownAt, now: now)
        else { return }
        let previous = Self.previousURL
        guard UpdateVerifier.bundleIdentifier(of: previous) == HUDUpdate.bundleIdentifier,
              UpdateVerifier.signatureValid(previous, requirement: nil)
        else {
            note = "Roll back refused: the previous HUD is not a validly signed \(HUDUpdate.bundleIdentifier)"
            return
        }
        busy = true
        if let running = runningCommit {
            let list = UserDefaults.standard.stringArray(forKey: Self.declinedKey) ?? []
            UserDefaults.standard.set(HUDUpdate.addDeclined(running, to: list), forKey: Self.declinedKey)
        }
        UserDefaults.standard.removeObject(forKey: Self.lastUpdateCommitKey)
        runSwap(arguments: ["--rollback"], what: "rollback")
    }

    /// Copies `hud-swap.sh` out of this bundle (the bundle is about to move), starts it with this
    /// HUD's pid, and quits. The script waits for the pid to exit before it moves anything.
    private func runSwap(arguments: [String], what: String) {
        do {
            guard let bundled = Bundle.main.url(forResource: "hud-swap", withExtension: "sh") else {
                throw UpdateVerifier.Failure("hud-swap.sh is not in this build. Build with `just mac-hud`.")
            }
            let work = try UpdateVerifier.makeWorkDir()
            let script = work.appendingPathComponent("hud-swap.sh")
            try FileManager.default.copyItem(at: bundled, to: script)
            try FileManager.default.setAttributes([.posixPermissions: 0o700], ofItemAtPath: script.path)
            let logs = FileManager.default.homeDirectoryForCurrentUser
                .appendingPathComponent("Library/Logs/JorahHUD", isDirectory: true)
            try FileManager.default.createDirectory(at: logs, withIntermediateDirectories: true)
            let log = logs.appendingPathComponent("hud-swap.log")
            if !FileManager.default.fileExists(atPath: log.path) {
                FileManager.default.createFile(atPath: log.path, contents: nil)
            }
            let handle = try FileHandle(forWritingTo: log)
            handle.seekToEndOfFile()
            handle.write(Data("\n\(ISO8601DateFormatter().string(from: Date())) \(what)\n".utf8))

            let process = Process()
            process.executableURL = URL(fileURLWithPath: "/bin/bash")
            process.arguments = [script.path, "--pid", String(ProcessInfo.processInfo.processIdentifier)] + arguments
            process.standardOutput = handle
            process.standardError = handle
            process.standardInput = FileHandle.nullDevice
            try process.run()
            note = "Swapping: the HUD quits and reopens"
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.3) { NSApp.terminate(nil) }
        } catch {
            busy = false
            note = "\(what.capitalized) not started: \(error)"
        }
    }

    // MARK: Rollback and the installed marker

    func refreshRollback() {
        let previous = Self.previousURL
        let offer = HUDUpdate.rollbackOffer(
            previousExists: FileManager.default.fileExists(atPath: previous.appendingPathComponent("Contents/MacOS/JorahHUD").path),
            runningFromInstallPath: runningFromInstallPath,
            runningCommit: runningCommit,
            lastUpdateCommit: UserDefaults.standard.string(forKey: Self.lastUpdateCommitKey),
            previousCommit: UpdateVerifier.infoValue("JorahCommit", of: previous))
        if offer != rollback { rollbackShownAt = offer == nil ? nil : Date() }
        rollback = offer
    }

    /// Writes `/Users/Shared/jorah-hud-installed.json` (0644, atomic) when this is the installed
    /// HUD and a clean stamped build. Otherwise it writes nothing and removes a marker this user
    /// left earlier, so the runner fails closed instead of diffing against a stale commit.
    private func writeInstalledMarker() {
        guard runningFromInstallPath else { return }
        let target = URL(fileURLWithPath: HUDUpdate.installedMarkerPath)
        guard let data = HUDUpdate.installedMarker(bundleCommit: runningCommit) else {
            try? FileManager.default.removeItem(at: target)
            return
        }
        // A fresh name, created exclusively and never through a link, then renamed over the target.
        let temp = target.deletingLastPathComponent()
            .appendingPathComponent(".jorah-hud-installed.\(UUID().uuidString).tmp")
        let fd = open(temp.path, O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW, 0o644)
        guard fd >= 0 else {
            note = "Installed-commit marker not written: open failed, errno \(errno)"
            return
        }
        let written = data.withUnsafeBytes { write(fd, $0.baseAddress, $0.count) }
        let synced = fchmod(fd, 0o644) == 0 && fsync(fd) == 0
        close(fd)
        guard written == data.count, synced, rename(temp.path, target.path) == 0 else {
            unlink(temp.path)
            note = "Installed-commit marker not written to \(target.path)"
            return
        }
    }
}

/// The checks, off the main thread. Nothing here trusts the staged folder: it reads the manifest
/// once, copies the app into this user's private temp folder and checks only the copy.
enum UpdateVerifier {
    struct Failure: Error, CustomStringConvertible {
        let description: String
        init(_ description: String) { self.description = description }
    }

    enum ScanResult {
        case unchanged
        case none(ignored: String?)
        case checked(UpdateManifest, UpdateChecks, URL)
        case failed(String)
    }

    static var workRoot: URL {
        FileManager.default.temporaryDirectory.appendingPathComponent("jorah-hud-update", isDirectory: true)
    }

    static func clearWorkRoot() {
        try? FileManager.default.removeItem(at: workRoot)
    }

    static func makeWorkDir() throws -> URL {
        let manager = FileManager.default
        try manager.createDirectory(at: workRoot, withIntermediateDirectories: true,
                                    attributes: [.posixPermissions: 0o700])
        try manager.setAttributes([.posixPermissions: 0o700], ofItemAtPath: workRoot.path)
        let dir = workRoot.appendingPathComponent(UUID().uuidString, isDirectory: true)
        try manager.createDirectory(at: dir, withIntermediateDirectories: false,
                                    attributes: [.posixPermissions: 0o700])
        return dir
    }

    static func scan(installedCommit: String?, declined: Set<String>, skipRunIds: Set<String>,
                     trustedTeamID: String?, current: (runId: String, installable: Bool)?) -> ScanResult {
        let manager = FileManager.default
        let root = URL(fileURLWithPath: HUDUpdate.handoffRoot, isDirectory: true)
        guard let names = try? manager.contentsOfDirectory(atPath: root.path) else { return .none(ignored: nil) }

        var manifests: [UpdateManifest] = []
        var newestIgnored: (Date, String)?
        for name in names where HUDUpdate.isRunId(name) && !skipRunIds.contains(name) {
            let dir = root.appendingPathComponent(name, isDirectory: true)
            let manifestURL = dir.appendingPathComponent("manifest.json")
            guard let attributes = try? manager.attributesOfItem(atPath: manifestURL.path),
                  attributes[.type] as? FileAttributeType == .typeRegular else { continue }
            let modified = attributes[.modificationDate] as? Date ?? .distantPast
            do {
                guard let size = attributes[.size] as? Int, size <= HUDUpdate.maxManifestBytes else {
                    throw UpdateManifestError.tooLarge
                }
                let manifest = try HUDUpdate.parseManifest(try Data(contentsOf: manifestURL))
                guard manifest.runId == name else { throw UpdateManifestError.field("runId") }
                manifests.append(manifest)
            } catch {
                if newestIgnored == nil || modified > newestIgnored!.0 {
                    newestIgnored = (modified, "Staged build \(name) ignored: \(error)")
                }
            }
        }

        guard let candidate = HUDUpdate.selectCandidate(manifests, installedCommit: installedCommit, declined: declined)
        else { return .none(ignored: newestIgnored?.1) }
        if let current, current.runId == candidate.runId, current.installable { return .unchanged }

        do {
            clearWorkRoot()
            let work = try makeWorkDir()
            let staged = root.appendingPathComponent(candidate.runId, isDirectory: true)
                .appendingPathComponent("JorahHUD.app", isDirectory: true)
            let stagedType = try manager.attributesOfItem(atPath: staged.path)[.type] as? FileAttributeType
            guard stagedType == .typeDirectory else { throw Failure("the staged JorahHUD.app is not a folder") }
            let copy = work.appendingPathComponent("JorahHUD.app", isDirectory: true)
            try manager.copyItem(at: staged, to: copy)
            let checks = check(copy: copy, trustedTeamID: trustedTeamID, installedCommit: installedCommit)
            return .checked(candidate, checks, copy)
        } catch {
            return .failed("Staged build \(candidate.runId) could not be copied for checking: \(error)")
        }
    }

    /// Every check on the private copy. Anything that can't be read stays nil or false.
    static func check(copy: URL, trustedTeamID: String?, installedCommit: String?) -> UpdateChecks {
        var checks = UpdateChecks()
        checks.installedCommit = installedCommit
        checks.trustedTeamID = trustedTeamID
        checks.hasOddFiles = hasOddFiles(copy)
        checks.bundleIdentifier = bundleIdentifier(of: copy)
        checks.bundleCommit = infoValue("JorahCommit", of: copy)
        checks.executableSha256 = sha256(of: copy.appendingPathComponent("Contents/MacOS/JorahHUD"))
        if let team = trustedTeamID, HUDUpdate.isTeamID(team) {
            let requirement = #"identifier "\#(HUDUpdate.bundleIdentifier)" and anchor apple generic and certificate leaf[subject.OU] = "\#(team)""#
            checks.signatureValid = signatureValid(copy, requirement: requirement)
        } else {
            checks.signatureValid = signatureValid(copy, requirement: nil)
        }
        checks.signerTeamID = teamID(of: copy)
        return checks
    }

    /// Before re-signing: the copy must still pass every check and match the card Adam saw.
    /// Then `codesign` with Adam's identity, and a strict check of the result.
    static func prepareInstall(copy: URL, expectedCard: UpdateCard, trustedTeamID: String?,
                               installedCommit: String?) -> Result<Void, Failure> {
        let checks = check(copy: copy, trustedTeamID: trustedTeamID, installedCommit: installedCommit)
        guard checks.bundleCommit == expectedCard.commit, checks.executableSha256 != nil,
              checks.signatureValid, !checks.hasOddFiles,
              checks.signerTeamID == trustedTeamID, checks.bundleIdentifier == HUDUpdate.bundleIdentifier
        else { return .failure(Failure("the checked copy changed; nothing was installed")) }

        guard let identity = signingIdentity() else {
            return .failure(Failure("no Apple Development identity in your keychain (or JORAH_SIGN_ID)"))
        }
        let (status, output) = runTool("/usr/bin/codesign", ["--force", "--sign", identity, copy.path])
        guard status == 0 else {
            return .failure(Failure("codesign failed (\(status)): \(output.suffix(300))"))
        }
        let requirement = #"identifier "\#(HUDUpdate.bundleIdentifier)" and anchor apple generic"#
        guard signatureValid(copy, requirement: requirement), infoValue("JorahCommit", of: copy) == expectedCard.commit
        else { return .failure(Failure("the re-signed copy did not pass the signature check")) }
        return .success(())
    }

    /// Same choice as the `mac-hud` recipe: `JORAH_SIGN_ID`, else the first "Apple Development"
    /// identity `security find-identity -v -p codesigning` lists. No ad hoc fallback here: an ad hoc
    /// HUD would lose its Microphone and Speech Recognition grants.
    static func signingIdentity() -> String? {
        if let id = ProcessInfo.processInfo.environment["JORAH_SIGN_ID"], !id.isEmpty { return id }
        let (status, output) = runTool("/usr/bin/security", ["find-identity", "-v", "-p", "codesigning"])
        guard status == 0 else { return nil }
        for line in output.split(separator: "\n") where line.contains("\"Apple Development") {
            let fields = line.split(separator: " ", omittingEmptySubsequences: true)
            if fields.count >= 2 { return String(fields[1]) }
        }
        return nil
    }

    static func runTool(_ path: String, _ arguments: [String]) -> (Int32, String) {
        let process = Process()
        process.executableURL = URL(fileURLWithPath: path)
        process.arguments = arguments
        let pipe = Pipe()
        process.standardOutput = pipe
        process.standardError = pipe
        process.standardInput = FileHandle.nullDevice
        do { try process.run() } catch { return (-1, "\(error)") }
        let data = pipe.fileHandleForReading.readDataToEndOfFile()
        process.waitUntilExit()
        return (process.terminationStatus, String(decoding: data, as: UTF8.self))
    }

    static func infoValue(_ key: String, of app: URL) -> String? {
        let plist = app.appendingPathComponent("Contents/Info.plist")
        guard let data = try? Data(contentsOf: plist),
              let object = try? PropertyListSerialization.propertyList(from: data, format: nil) as? [String: Any]
        else { return nil }
        return object[key] as? String
    }

    static func bundleIdentifier(of app: URL) -> String? {
        infoValue("CFBundleIdentifier", of: app)
    }

    /// True if the bundle holds a symbolic link or anything that is neither a file nor a folder.
    static func hasOddFiles(_ app: URL) -> Bool {
        let keys: [URLResourceKey] = [.isSymbolicLinkKey, .isRegularFileKey, .isDirectoryKey]
        guard let values = try? app.resourceValues(forKeys: Set(keys)),
              values.isDirectory == true, values.isSymbolicLink != true,
              let walker = FileManager.default.enumerator(at: app, includingPropertiesForKeys: keys)
        else { return true }
        for case let url as URL in walker {
            guard let item = try? url.resourceValues(forKeys: Set(keys)) else { return true }
            if item.isSymbolicLink == true { return true }
            if item.isRegularFile != true && item.isDirectory != true { return true }
        }
        return false
    }

    static func sha256(of file: URL) -> String? {
        guard let handle = try? FileHandle(forReadingFrom: file) else { return nil }
        defer { try? handle.close() }
        var hasher = SHA256()
        while true {
            guard let chunk = try? handle.read(upToCount: 1 << 20) else { return nil }
            if chunk.isEmpty { break }
            hasher.update(data: chunk)
        }
        return hasher.finalize().map { String(format: "%02x", $0) }.joined()
    }

    static func signatureValid(_ app: URL, requirement: String?) -> Bool {
        var code: SecStaticCode?
        guard SecStaticCodeCreateWithPath(app as CFURL, [], &code) == errSecSuccess, let code else { return false }
        var req: SecRequirement?
        if let requirement {
            guard SecRequirementCreateWithString(requirement as CFString, [], &req) == errSecSuccess else { return false }
        }
        let flags = SecCSFlags(rawValue: kSecCSStrictValidate | kSecCSCheckAllArchitectures | kSecCSCheckNestedCode)
        return SecStaticCodeCheckValidity(code, flags, req) == errSecSuccess
    }

    static func teamID(of app: URL) -> String? {
        var code: SecStaticCode?
        guard SecStaticCodeCreateWithPath(app as CFURL, [], &code) == errSecSuccess, let code else { return nil }
        var info: CFDictionary?
        guard SecCodeCopySigningInformation(code, SecCSFlags(rawValue: kSecCSSigningInformation), &info) == errSecSuccess,
              let dict = info as? [String: Any] else { return nil }
        return dict[kSecCodeInfoTeamIdentifier as String] as? String
    }
}
