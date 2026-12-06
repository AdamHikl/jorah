import AppKit
import Foundation
import HUDCore

/// Gateway pairing, device scopes (`device.scopes.*`), the access requests Adam approves on the
/// PC, and owner-line signing (ADR 0015). The stored state stays in HUDModel.swift; the logic
/// is here.
extension HUDModel {
    var canWrite: Bool { grantedScopes.contains("operator.write") || grantedScopes.contains("operator.admin") }

    func startIfPaired() {
        guard !isDemo else { return }
        // Paused from here: do not hammer a Gateway that was stopped on purpose.
        guard pausedAt == nil else { return }
        guard GatewayClient.hasStoredDeviceToken, let url = URL(string: gatewayURLText) else {
            showPairing = true
            return
        }
        client.start(url: url, sharedToken: nil, scopes: GatewayClient.storedScopes)
    }

    /// First pairing, or a scope change. `sharedToken` is typed by Adam and is not stored.
    func pair(sharedToken: String, allowTyping: Bool, allowCards: Bool) {
        guard let url = URL(string: gatewayURLText), url.scheme == "wss" || url.scheme == "ws" else {
            phase = .failed("The Gateway address must start with wss://")
            return
        }
        var scopes = ["operator.read"]
        if allowTyping { scopes.append("operator.write") }
        if allowCards { scopes.append("operator.approvals") }
        GatewayClient.forgetPairing()
        client.start(url: url, sharedToken: sharedToken, scopes: scopes)
    }

    /// Asks the Gateway, over the live link, to add `operator.approvals` to this paired HUD
    /// (`device.scopes.requestUpgrade`). Nothing widens until Adam runs
    /// `openclaw --profile jorah devices approve <id>` on the PC; then `device.scopes.waitUpgrade`
    /// hands this connection a new device token, which the HUD keeps and reconnects with.
    func requestCardAccess() {
        guard !canAnswerApprovals else { return }
        requestScopes(["operator.approvals"])
    }

    /// The same request for `operator.admin` (Adam, 2026-11-22): resetting the main conversation
    /// with /new from the HUD needs it, as the iPhone and the Control UI already have. Approved on
    /// the PC by Adam, like card access.
    var isAdmin: Bool { grantedScopes.contains("operator.admin") }
    func requestAdminAccess() {
        guard !isAdmin else { return }
        requestScopes(["operator.admin"])
    }

    /// The scopes the pending request asks for, shown with the approve command.

    private func requestScopes(_ added: [String]) {
        guard !isDemo, phase == .connected, cardAccessWait == nil else { return }
        var scopes = grantedScopes
        for scope in added where !scopes.contains(scope) { scopes.append(scope) }
        requestedScopes = scopes.sorted()
        cardAccessError = nil
        cardAccessWait = Task { [weak self] in
            guard let self else { return }
            defer { self.cardAccessWait = nil }
            do {
                let filed = try await self.client.request("device.scopes.requestUpgrade", .object([
                    "scopes": .array(scopes.map { .string($0) }),
                ]))
                guard let requestId = filed["requestId"].string else {
                    self.cardAccessError = "The Gateway did not return a request id."
                    return
                }
                self.cardAccessRequestId = PlainText.clean(requestId, limit: 80)
                // Wait as long as Adam needs; a timeout of this call only means "ask again".
                while !Task.isCancelled {
                    let result: JSONValue
                    do {
                        result = try await self.client.request("device.scopes.waitUpgrade", .object([
                            "requestId": .string(requestId),
                        ]), timeout: .seconds(300))
                    } catch let error as GatewayClient.RequestError where error.code == "TIMEOUT" {
                        continue
                    }
                    let status = result["status"].string ?? "unknown"
                    let granted = (result["scopes"].array ?? []).compactMap(\.string)
                    if status == "approved", let token = result["deviceToken"].string,
                       added.allSatisfy({ granted.contains($0) }) {
                        self.cardAccessRequestId = nil
                        if !self.client.adoptUpgradedToken(token, scopes: granted) {
                            self.cardAccessError = "Approved, but the new device token could not be kept in the Keychain."
                        }
                    } else {
                        self.cardAccessRequestId = nil
                        self.cardAccessError = "\(added.joined(separator: ", ")) was not granted (\(PlainText.clean(status, limit: 40)))."
                    }
                    return
                }
            } catch {
                self.cardAccessRequestId = nil
                self.cardAccessError = "The access request failed: \(error.localizedDescription)"
            }
        }
    }

    func forgetPairing() {
        stopDrive(reason: "the pairing was forgotten")
        client.stop()
        GatewayClient.forgetPairing()
        resetLiveState()
        showPairing = true
    }

    /// Handles the Gateway's pairing event. Returns false for any other event.
    func applyPairingEvent(_ name: String, payload: JSONValue) -> Bool {
        guard name == "device.pair.resolved" else { return false }
        client.pairingResolved(decision: payload["decision"].string ?? "unknown")
        return true
    }

    /// Only Adam's own typing is signed: never a drive line, never a line whose wire text differs.
    func signOwnerLineIfTyped(text: String, id: String, wire: String?, viaDrive: Bool) async {
        if !viaDrive, wire == nil { await signOwnerLine(text: text, id: id) }
    }

    /// Rule R1 (ADR 0015): gives the guard this line's signature on its own Gateway method, before
    /// `chat.send`, keyed by the idempotency key (the run id). The signature never goes into the
    /// message. Any failure only means the line goes out unsigned; it never stops the send.
    func signOwnerLine(text: String, id: String) async {
        guard !text.isEmpty, !isDemo else { return }
        if !ownerSignerLookedUp {
            ownerSignerLookedUp = true
            ownerSigner = OwnerLineSigner.lookUp(defaults: HUDProfile.defaults)
        }
        guard let signer = ownerSigner, let entry = signer.sign(text: text, id: id) else { return }
        do {
            _ = try await client.request(OwnerLine.method, entry, timeout: .seconds(3))
            ownerLineLastNotice = nil
        } catch {
            let failure = error as? GatewayClient.RequestError
            let notice = OwnerLine.notice(forErrorCode: failure?.code, message: failure?.message ?? error.localizedDescription)
            guard notice != ownerLineLastNotice else { return }
            ownerLineLastNotice = notice
            lines.append(ChatLine(id: UUID().uuidString, role: .notice, text: notice, at: Date()))
        }
    }
}
