import CryptoKit
import Foundation
import XCTest
@testable import HUDCore

/// The signed owner line (ADR 0015). The vectors match `plugins/jorah-guard/test/owner.test.js`,
/// so the HUD and the guard sign and check the same bytes. Keys are throwaways made here.
final class OwnerLineTests: XCTestCase {
    func testPayloadMatchesTheGuard() {
        XCTAssertEqual(OwnerLine.payload(id: "abc", counter: 3, time: 1_700_000_000_000, digest: "d"),
                       "jorah-owner-line/v1\nabc\n3\n1700000000000\nd")
    }

    func testDigestMatchesTheGuard() {
        XCTAssertEqual(OwnerLine.digest("hello"), "2cf24dba5fb0a30e26e83b2ac5b9e29e1b161e5c1fa7425e73043362938b9824")
        // NFC: a precomposed and a decomposed "é" are the same line.
        XCTAssertEqual(OwnerLine.digest("caf\u{e9}"), OwnerLine.digest("cafe\u{301}"))
        // Nothing is trimmed.
        XCTAssertNotEqual(OwnerLine.digest("hello "), OwnerLine.digest("hello"))
    }

    func testCounterAlwaysGoesUp() {
        XCTAssertEqual(OwnerLine.nextCounter(last: 0, nowMs: 1_700_000_000_000), 1_700_000_000_000)
        XCTAssertEqual(OwnerLine.nextCounter(last: 1_800_000_000_000, nowMs: 1_700_000_000_000), 1_800_000_000_001)
    }

    func testSignatureVerifiesOverThePayload() throws {
        let key = Curve25519.Signing.PrivateKey()
        let entry = try XCTUnwrap(OwnerLine.sign(text: "push it", id: "run-1", counter: 9, time: 1_700_000_000_000, key: key))
        XCTAssertEqual(entry["v"] as? Int, 1)
        XCTAssertEqual(entry["id"] as? String, "run-1")
        XCTAssertEqual(entry["counter"] as? Int64, 9)
        XCTAssertEqual(entry["digest"] as? String, OwnerLine.digest("push it"))
        XCTAssertNil(entry["text"], "the text never travels on the side channel")
        let sig64 = try XCTUnwrap(entry["signature"] as? String)
        XCTAssertFalse(sig64.contains("=") || sig64.contains("+") || sig64.contains("/"))
        var b64 = sig64.replacingOccurrences(of: "-", with: "+").replacingOccurrences(of: "_", with: "/")
        while b64.count % 4 != 0 { b64 += "=" }
        let sig = try XCTUnwrap(Data(base64Encoded: b64))
        let payload = Data(OwnerLine.payload(id: "run-1", counter: 9, time: 1_700_000_000_000,
                                             digest: OwnerLine.digest("push it")).utf8)
        XCTAssertTrue(key.publicKey.isValidSignature(sig, for: payload))
        let edited = Data(OwnerLine.payload(id: "run-1", counter: 9, time: 1_700_000_000_000,
                                            digest: OwnerLine.digest("push it now")).utf8)
        XCTAssertFalse(key.publicKey.isValidSignature(sig, for: edited))
    }

    func testNoticeSaysWhy() {
        XCTAssertTrue(OwnerLine.notice(forErrorCode: "INVALID_REQUEST", message: "unknown method: jorah-guard.owner.line")
            .contains("doesn't take signed lines yet"))
        XCTAssertTrue(OwnerLine.notice(forErrorCode: "TIMEOUT", message: nil).contains("didn't answer in time"))
        XCTAssertTrue(OwnerLine.notice(forErrorCode: "X", message: "stale").contains("refused the signature (stale)"))
    }
}
