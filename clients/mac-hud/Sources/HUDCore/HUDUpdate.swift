import Foundation

/// Layer 3 of ADR 0019: a HUD build staged by the runner (`jorah-build`) in
/// `/Users/Shared/jorah-handoff/hud/<run-id>/`. This file holds only the pure part: reading and
/// checking the manifest, choosing a candidate, turning the installed HUD's own checks into the
/// card, and when rollback is offered. The card's words come from these checks and from fields
/// that are checked against the bundle itself, never from free text the PC sent, except the
/// commit subject, which is drawn as literal text.
public struct UpdateManifest: Equatable, Sendable {
    public let runId: String
    public let commit: String
    public let subject: String
    public let baseCommit: String
    public let onMain: Bool
    public let executableSha256: String
    public let filesChanged: [String]
    public let protectedTouched: [String]
    public let protectedFlagged: [String]
    public let signedOff: Bool
    public let stagedAt: Date

    public init(runId: String, commit: String, subject: String, baseCommit: String, onMain: Bool,
                executableSha256: String, filesChanged: [String], protectedTouched: [String],
                protectedFlagged: [String], signedOff: Bool, stagedAt: Date) {
        self.runId = runId
        self.commit = commit
        self.subject = subject
        self.baseCommit = baseCommit
        self.onMain = onMain
        self.executableSha256 = executableSha256
        self.filesChanged = filesChanged
        self.protectedTouched = protectedTouched
        self.protectedFlagged = protectedFlagged
        self.signedOff = signedOff
        self.stagedAt = stagedAt
    }

    /// Protected paths touched or capability flags raised. Either needs Adam's sign-off.
    public var touchesProtected: Bool { !protectedTouched.isEmpty || !protectedFlagged.isEmpty }
}

public enum UpdateManifestError: Error, Equatable, CustomStringConvertible {
    case tooLarge
    case notJSON
    case schema
    case field(String)
    case notOnMain
    case protectedNotSignedOff

    public var description: String {
        switch self {
        case .tooLarge: return "the manifest is too large"
        case .notJSON: return "the manifest is not a JSON object"
        case .schema: return "the manifest's schema is not 1"
        case .field(let name): return "the manifest's \(name) is missing or invalid"
        case .notOnMain: return "the commit is not on main"
        case .protectedNotSignedOff: return "it touches protected files without Adam's sign-off"
        }
    }
}

/// What the installed HUD found when it checked its private copy of the staged bundle.
public struct UpdateChecks: Equatable, Sendable {
    public var bundleIdentifier: String?
    /// `SecStaticCodeCheckValidity` passed (strict, with the team requirement when one is set).
    public var signatureValid: Bool
    /// The signer's team ID read from the signature.
    public var signerTeamID: String?
    /// The local setting `hud.update.stagerTeamID`. Unset means the stager is not trusted yet.
    public var trustedTeamID: String?
    public var executableSha256: String?
    /// `JorahCommit` in the copy's Info.plist.
    public var bundleCommit: String?
    /// The commit the installed HUD was built from, or nil if it carries none.
    public var installedCommit: String?
    /// The copy holds a symbolic link or a file that is not a regular file or folder.
    public var hasOddFiles: Bool

    public init(bundleIdentifier: String? = nil, signatureValid: Bool = false, signerTeamID: String? = nil,
                trustedTeamID: String? = nil, executableSha256: String? = nil, bundleCommit: String? = nil,
                installedCommit: String? = nil, hasOddFiles: Bool = false) {
        self.bundleIdentifier = bundleIdentifier
        self.signatureValid = signatureValid
        self.signerTeamID = signerTeamID
        self.trustedTeamID = trustedTeamID
        self.executableSha256 = executableSha256
        self.bundleCommit = bundleCommit
        self.installedCommit = installedCommit
        self.hasOddFiles = hasOddFiles
    }
}

/// The "Update ready" card, built only from the manifest's checked fields and `UpdateChecks`.
public struct UpdateCard: Equatable, Sendable {
    public let runId: String
    public let commit: String
    public let shortCommit: String
    public let subject: String
    public let filesChangedCount: Int
    public let filesChanged: [String]
    public let protectedLine: String
    /// True only when every check passed and the stager is trusted.
    public let installable: Bool
    /// Why the install button is off, one line each. Empty when installable.
    public let blockers: [String]

    public init(runId: String, commit: String, shortCommit: String, subject: String, filesChangedCount: Int,
                filesChanged: [String], protectedLine: String, installable: Bool, blockers: [String]) {
        self.runId = runId
        self.commit = commit
        self.shortCommit = shortCommit
        self.subject = subject
        self.filesChangedCount = filesChangedCount
        self.filesChanged = filesChanged
        self.protectedLine = protectedLine
        self.installable = installable
        self.blockers = blockers
    }
}

/// The rollback row in a HUD that an update installed.
public struct RollbackOffer: Equatable, Sendable {
    public let previousShortCommit: String?
}

public enum HUDUpdate {
    public static let bundleIdentifier = "dev.jorah.hud"
    public static let handoffRoot = "/Users/Shared/jorah-handoff/hud"
    public static let installedMarkerPath = "/Users/Shared/jorah-hud-installed.json"
    public static let appName = "Jorah HUD.app"
    public static let previousAppName = "Jorah HUD (previous).app"
    /// UserDefaults key: the team ID the runner's Apple Development certificate belongs to.
    public static let stagerTeamKey = "hud.update.stagerTeamID"
    /// The card's buttons stay off this long after it appears (ADR 0007's click rule).
    public static let holdSeconds: TimeInterval = 1.5
    public static let pollSeconds: TimeInterval = 60
    public static let maxManifestBytes = 256 * 1024
    public static let maxListedFiles = 200

    // MARK: Field checks

    public static func isCommit(_ value: String) -> Bool {
        value.utf8.count == 40 && value.utf8.allSatisfy { isLowerHex($0) }
    }

    public static func isSha256(_ value: String) -> Bool {
        value.utf8.count == 64 && value.utf8.allSatisfy { isLowerHex($0) }
    }

    /// A run id is used as one path component: letters, digits, dot, dash and underscore,
    /// not starting with a dot, at most 128 characters.
    public static func isRunId(_ value: String) -> Bool {
        guard !value.isEmpty, value.utf8.count <= 128, value.first != "." else { return false }
        return value.unicodeScalars.allSatisfy {
            ($0.isASCII && CharacterSet.alphanumerics.contains($0)) || $0 == "-" || $0 == "_" || $0 == "."
        }
    }

    /// An Apple team ID: ten upper-case letters or digits. It goes into a code requirement, so
    /// nothing else may pass.
    public static func isTeamID(_ value: String) -> Bool {
        value.utf8.count == 10 && value.utf8.allSatisfy { ($0 >= 0x30 && $0 <= 0x39) || ($0 >= 0x41 && $0 <= 0x5A) }
    }

    private static func isLowerHex(_ byte: UInt8) -> Bool {
        (byte >= 0x30 && byte <= 0x39) || (byte >= 0x61 && byte <= 0x66)
    }

    // MARK: Manifest

    /// Parses and validates `manifest.json`. Throws `UpdateManifestError` on the first problem.
    public static func parseManifest(_ data: Data) throws -> UpdateManifest {
        guard data.count <= maxManifestBytes else { throw UpdateManifestError.tooLarge }
        guard let object = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else {
            throw UpdateManifestError.notJSON
        }
        guard let schema = object["schema"] as? NSNumber, !isBool(schema), schema.intValue == 1,
              schema.doubleValue == 1 else { throw UpdateManifestError.schema }

        func string(_ key: String) throws -> String {
            guard let value = object[key] as? String else { throw UpdateManifestError.field(key) }
            return value
        }
        func bool(_ key: String, in dict: [String: Any]) throws -> Bool {
            guard let number = dict[key] as? NSNumber, isBool(number) else { throw UpdateManifestError.field(key) }
            return number.boolValue
        }
        func strings(_ key: String, in dict: [String: Any], name: String) throws -> [String] {
            guard let array = dict[key] as? [Any] else { throw UpdateManifestError.field(name) }
            var out: [String] = []
            for item in array {
                guard let text = item as? String, !text.isEmpty, text.utf8.count <= 512,
                      !text.unicodeScalars.contains(where: { CharacterSet.controlCharacters.contains($0) })
                else { throw UpdateManifestError.field(name) }
                out.append(text)
            }
            return out
        }

        let runId = try string("runId")
        guard isRunId(runId) else { throw UpdateManifestError.field("runId") }
        let commit = try string("commit")
        guard isCommit(commit) else { throw UpdateManifestError.field("commit") }
        let baseCommit = try string("baseCommit")
        guard isCommit(baseCommit) else { throw UpdateManifestError.field("baseCommit") }
        let subject = try string("subject")
        guard !subject.isEmpty, subject.count <= 200,
              !subject.unicodeScalars.contains(where: { CharacterSet.controlCharacters.contains($0) })
        else { throw UpdateManifestError.field("subject") }
        let sha = try string("executableSha256")
        guard isSha256(sha) else { throw UpdateManifestError.field("executableSha256") }
        let onMain = try bool("onMain", in: object)
        let files = try strings("filesChanged", in: object, name: "filesChanged")
        guard let protected = object["protected"] as? [String: Any] else { throw UpdateManifestError.field("protected") }
        let touched = try strings("touched", in: protected, name: "protected.touched")
        let flagged = try strings("flagged", in: protected, name: "protected.flagged")
        let signedOff = try bool("signedOff", in: protected)
        let stagedText = try string("stagedAt")
        guard let stagedAt = parseDate(stagedText) else { throw UpdateManifestError.field("stagedAt") }

        guard onMain else { throw UpdateManifestError.notOnMain }
        let manifest = UpdateManifest(runId: runId, commit: commit, subject: subject, baseCommit: baseCommit,
                                      onMain: onMain, executableSha256: sha, filesChanged: files,
                                      protectedTouched: touched, protectedFlagged: flagged,
                                      signedOff: signedOff, stagedAt: stagedAt)
        if manifest.touchesProtected && !signedOff { throw UpdateManifestError.protectedNotSignedOff }
        return manifest
    }

    private static func isBool(_ number: NSNumber) -> Bool {
        CFGetTypeID(number) == CFBooleanGetTypeID()
    }

    static func parseDate(_ text: String) -> Date? {
        let plain = ISO8601DateFormatter()
        if let date = plain.date(from: text) { return date }
        let fractional = ISO8601DateFormatter()
        fractional.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        return fractional.date(from: text)
    }

    // MARK: Choosing a candidate

    /// The newest staged manifest worth checking: not the installed commit, not one Adam rolled
    /// back from, newest `stagedAt` first. The runner stages only commits on `main` built against
    /// the installed commit, so "newer" is the newest staging of a different commit.
    public static func selectCandidate(_ manifests: [UpdateManifest], installedCommit: String?,
                                       declined: Set<String>) -> UpdateManifest? {
        manifests
            .filter { $0.commit != installedCommit && !declined.contains($0.commit) }
            .max { ($0.stagedAt, $0.runId) < ($1.stagedAt, $1.runId) }
    }

    // MARK: The card

    public static func shortCommit(_ commit: String) -> String { String(commit.prefix(8)) }

    public static func protectedLine(_ manifest: UpdateManifest) -> String {
        manifest.touchesProtected ? "Touches protected files: yes, signed off by Adam" : "Touches protected files: no"
    }

    /// Every reason the install button stays off. Fails closed: anything missing is a blocker.
    public static func blockers(manifest: UpdateManifest, checks: UpdateChecks) -> [String] {
        var out: [String] = []
        guard let trusted = checks.trustedTeamID, isTeamID(trusted) else {
            return ["Stager not trusted yet: set \(stagerTeamKey) on this Mac"]
        }
        if checks.hasOddFiles { out.append("The bundle holds a link or special file") }
        if checks.bundleIdentifier != bundleIdentifier { out.append("Bundle ID is not \(bundleIdentifier)") }
        if !checks.signatureValid { out.append("Signature check failed") }
        if checks.signerTeamID != trusted { out.append("Signed by a team other than the trusted stager") }
        if checks.executableSha256 != manifest.executableSha256 { out.append("Executable's sha256 differs from the manifest") }
        if checks.bundleCommit != manifest.commit { out.append("JorahCommit in the bundle differs from the manifest") }
        if let installed = checks.installedCommit, manifest.baseCommit != installed {
            out.append("Built against \(shortCommit(manifest.baseCommit)), but this HUD is \(shortCommit(installed))")
        }
        if !manifest.onMain { out.append("The commit is not on main") }
        if manifest.touchesProtected && !manifest.signedOff { out.append("Protected files without sign-off") }
        return out
    }

    public static func card(manifest: UpdateManifest, checks: UpdateChecks) -> UpdateCard {
        let blockers = blockers(manifest: manifest, checks: checks)
        return UpdateCard(runId: manifest.runId,
                          commit: manifest.commit,
                          shortCommit: shortCommit(manifest.commit),
                          subject: manifest.subject,
                          filesChangedCount: manifest.filesChanged.count,
                          filesChanged: Array(manifest.filesChanged.prefix(maxListedFiles)),
                          protectedLine: protectedLine(manifest),
                          installable: blockers.isEmpty,
                          blockers: blockers)
    }

    /// The click rule: the button works only for an installable card shown at least
    /// `holdSeconds` ago.
    public static func mayClick(installable: Bool, firstShownAt: Date?, now: Date) -> Bool {
        guard installable, let shown = firstShownAt else { return false }
        return now.timeIntervalSince(shown) >= holdSeconds
    }

    // MARK: Rollback

    /// Rollback is offered only in a HUD that an update installed (its commit is the one recorded
    /// at the tap), running from the install path, with a kept previous copy.
    public static func rollbackOffer(previousExists: Bool, runningFromInstallPath: Bool,
                                     runningCommit: String?, lastUpdateCommit: String?,
                                     previousCommit: String?) -> RollbackOffer? {
        guard previousExists, runningFromInstallPath,
              let running = runningCommit, isCommit(running), running == lastUpdateCommit
        else { return nil }
        return RollbackOffer(previousShortCommit: previousCommit.flatMap { isCommit($0) ? shortCommit($0) : nil })
    }

    // MARK: The installed marker

    /// `{"schema":1,"commit":"<sha>"}` for a clean stamped build, or nil (write nothing).
    public static func installedMarker(bundleCommit: String?) -> Data? {
        guard let commit = bundleCommit, isCommit(commit) else { return nil }
        return Data(#"{"schema":1,"commit":"\#(commit)"}"#.utf8) + Data("\n".utf8)
    }

    /// Up to 20 declined commits, newest last.
    public static func addDeclined(_ commit: String, to list: [String]) -> [String] {
        guard isCommit(commit) else { return list }
        return Array((list.filter { $0 != commit } + [commit]).suffix(20))
    }
}
