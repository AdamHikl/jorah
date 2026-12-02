import CryptoKit
import Foundation
import HUDCore

/// Signs lines Adam types (rule R1, ADR 0015) with the owner key in the Keychain. The HUD looks
/// the key up and never creates one: Adam makes it with `scripts/make-owner-key.swift` in a
/// Terminal attached to no agent. With no key the HUD sends exactly as before.
///
/// Nothing here logs the key, the signature or the signed payload.
@MainActor
final class OwnerLineSigner {
    private let signing: Curve25519.Signing.PrivateKey
    private let defaults: UserDefaults

    private init(key: Curve25519.Signing.PrivateKey, defaults: UserDefaults) {
        self.signing = key
        self.defaults = defaults
    }

    /// The signer, or nil when the Keychain holds no usable owner key. Read once per launch: after
    /// Adam creates the key, the HUD signs from its next start. A first read may show the macOS
    /// "JorahHUD wants to use your confidential information" prompt (the item was made by the
    /// script, not by the HUD); "Always Allow" ends it.
    static func lookUp(defaults: UserDefaults = .standard) -> OwnerLineSigner? {
        guard let raw = Keychain.read(OwnerLine.keyAccount),
              let key = try? Curve25519.Signing.PrivateKey(rawRepresentation: raw) else { return nil }
        return OwnerLineSigner(key: key, defaults: defaults)
    }

    /// The side channel's parameters for one line, with a fresh counter that is stored first, so a
    /// crash never reuses one.
    func sign(text: String, id: String, now: Date = Date()) -> JSONValue? {
        let nowMs = Int64((now.timeIntervalSince1970 * 1000).rounded(.down))
        let last = (defaults.object(forKey: OwnerLine.counterDefaultsKey) as? NSNumber)?.int64Value ?? 0
        let counter = OwnerLine.nextCounter(last: last, nowMs: nowMs)
        defaults.set(NSNumber(value: counter), forKey: OwnerLine.counterDefaultsKey)
        guard let entry = OwnerLine.sign(text: text, id: id, counter: counter, time: nowMs, key: signing) else { return nil }
        return JSONValue(any: entry)
    }
}
