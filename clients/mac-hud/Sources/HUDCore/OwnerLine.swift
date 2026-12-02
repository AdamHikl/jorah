import CryptoKit
import Foundation

/// The signed owner line (rule R1 of `docs/plan/13-autonomy.md` §10.2, ADR 0015): what the HUD
/// signs for each line Adam types, and what it sends to the guard beside the line. The guard's
/// `plugins/jorah-guard/lib/owner.js` checks the same bytes, so the two must stay identical:
///
///     jorah-owner-line/v1
///     <id>        the chat.send idempotency key
///     <counter>   a whole number that only goes up
///     <time>      Unix time in milliseconds
///     <sha256>    lowercase hex SHA-256 of the text, NFC-normalized, nothing trimmed
///
/// The signature never goes into the message: the model must not see it (ADR 0015).
public enum OwnerLine {
    public static let version = "jorah-owner-line/v1"
    /// The guard's Gateway method that takes the signature (ADR 0015, "Transport").
    public static let method = "jorah-guard.owner.line"
    /// Keychain account of the private key, under the HUD's own Keychain service. Adam creates it
    /// with `clients/mac-hud/scripts/make-owner-key.swift`; the HUD only reads it.
    public static let keyAccount = "owner-line-key"
    /// UserDefaults key of the last counter used.
    public static let counterDefaultsKey = "ownerLineCounter"

    /// Lowercase hex SHA-256 of the NFC-normalized text (chat.send normalizes to NFC too).
    public static func digest(_ text: String) -> String {
        let nfc = text.precomposedStringWithCanonicalMapping
        return SHA256.hash(data: Data(nfc.utf8)).map { String(format: "%02x", $0) }.joined()
    }

    /// The exact string that is signed.
    public static func payload(id: String, counter: Int64, time: Int64, digest: String) -> String {
        [version, id, String(counter), String(time), digest].joined(separator: "\n")
    }

    /// The next counter: above the last one, and at least the time in ms, so a reset store
    /// (a new Mac account, cleared defaults) still goes up.
    public static func nextCounter(last: Int64, nowMs: Int64) -> Int64 {
        max(last + 1, nowMs)
    }

    /// The side channel's parameters. `signature` is base64url without padding.
    public static func entry(id: String, counter: Int64, time: Int64, digest: String, signature: String) -> [String: Any] {
        ["v": 1, "id": id, "counter": counter, "time": time, "digest": digest, "signature": signature]
    }

    /// Signs one line with an Ed25519 key. Returns the side channel's parameters.
    public static func sign(text: String, id: String, counter: Int64, time: Int64,
                            key: Curve25519.Signing.PrivateKey) -> [String: Any]? {
        let digest = digest(text)
        let message = Data(payload(id: id, counter: counter, time: time, digest: digest).utf8)
        guard let signature = try? key.signature(for: message) else { return nil }
        return entry(id: id, counter: counter, time: time, digest: digest, signature: base64Url(signature))
    }

    public static func base64Url(_ data: Data) -> String {
        data.base64EncodedString()
            .replacingOccurrences(of: "+", with: "-")
            .replacingOccurrences(of: "/", with: "_")
            .replacingOccurrences(of: "=", with: "")
    }

    /// What Adam sees when the guard didn't take a signature. The line is still sent, and counts as
    /// outside text, as it did before signing existed.
    public static func notice(forErrorCode code: String?, message: String?) -> String {
        let why: String
        switch code {
        case "TIMEOUT": why = "the guard didn't answer in time"
        case "NOT_CONNECTED": why = "the HUD isn't connected"
        default:
            let text = (message ?? "").lowercased()
            if text.contains("unknown method") || text.contains("method not found") {
                why = "the guard on the PC doesn't take signed lines yet"
            } else {
                why = "the guard refused the signature (\(String((message ?? code ?? "unknown").prefix(120))))"
            }
        }
        return "Sent unsigned: \(why). Jorah treats this line like outside text, so its actions get cards."
    }
}
