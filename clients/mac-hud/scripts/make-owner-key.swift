// Makes the HUD's owner-line key (rule R1, ADR 0015). Adam runs this, in a Terminal
// attached to no agent:
//
//     swift clients/mac-hud/scripts/make-owner-key.swift          # the everyday HUD
//     swift clients/mac-hud/scripts/make-owner-key.swift test     # JORAH_HUD_PROFILE=test copy
//
// It creates one Ed25519 key with CryptoKit and stores the private half in the login Keychain as
// a generic password: service `jorah-hud` (or `jorah-hud-<profile>`), account `owner-line-key`,
// readable only while the Mac is unlocked and never synced to another device. It refuses when
// the item already exists, so it never replaces a key the guard trusts.
//
// It prints only the public key (base64url of the raw 32 bytes). That goes into the guard's
// config on the PC. The private key is never printed, logged or written to any file.
//
// Agents: write and review this file, never run it.

import CryptoKit
import Foundation
import Security

let account = "owner-line-key"
let args = CommandLine.arguments.dropFirst()
guard args.count <= 1 else {
    FileHandle.standardError.write(Data("usage: swift make-owner-key.swift [profile]\n".utf8))
    exit(2)
}
var service = "jorah-hud"
if let profile = args.first {
    // The same rule as HUDProfile.name in the HUD.
    guard !profile.isEmpty, profile.count <= 20,
          profile.allSatisfy({ $0.isASCII && ($0.isLetter || $0.isNumber || $0 == "-") }) else {
        FileHandle.standardError.write(Data("profile: letters, digits and '-' only, at most 20\n".utf8))
        exit(2)
    }
    service = "jorah-hud-\(profile)"
}

let lookup: [String: Any] = [
    kSecClass as String: kSecClassGenericPassword,
    kSecAttrService as String: service,
    kSecAttrAccount as String: account,
]
if SecItemCopyMatching(lookup as CFDictionary, nil) == errSecSuccess {
    FileHandle.standardError.write(Data("""
        An owner key already exists (service \(service), account \(account)). Nothing changed.
        To replace it, delete that item in Keychain Access first, then run this again and put
        the new public key in the guard's config.

        """.utf8))
    exit(1)
}

let key = Curve25519.Signing.PrivateKey()
var add = lookup
add[kSecValueData as String] = key.rawRepresentation
add[kSecAttrAccessible as String] = kSecAttrAccessibleWhenUnlockedThisDeviceOnly
add[kSecAttrLabel as String] = "Jorah HUD owner-line key"
let status = SecItemAdd(add as CFDictionary, nil)
guard status == errSecSuccess else {
    FileHandle.standardError.write(Data("Keychain refused the key (OSStatus \(status)). Nothing stored.\n".utf8))
    exit(1)
}

let publicKey = key.publicKey.rawRepresentation.base64EncodedString()
    .replacingOccurrences(of: "+", with: "-")
    .replacingOccurrences(of: "/", with: "_")
    .replacingOccurrences(of: "=", with: "")
print("""
    Stored the owner key in the Keychain (service \(service), account \(account)).
    Public key for the guard's config (not a secret):

    \(publicKey)
    """)
