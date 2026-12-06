import AppKit
import Foundation
import HUDCore

/// Approval cards (ADR 0007) and voice cards: listing, the hold before a button works
/// (`ApprovalRules.holdSeconds`), answers from a click or drive mode's deny, and the Gateway's
/// approval events. The stored state stays in HUDModel.swift (extensions can't hold it); every
/// line of logic that reads or changes it lives here. ADR 0019 keeps this file protected.
extension HUDModel {
    var canAnswerApprovals: Bool {
        grantedScopes.contains("operator.approvals") || grantedScopes.contains("operator.admin")
    }
    var visibleVoiceCards: [VoiceCard] {
        VoiceCardDedupe.uniqueVoiceCards(voiceCards: voiceCards, gatewayApprovals: approvals)
    }

    /// Wires the voice engine's card callbacks. Called once from `init`.
    func installVoiceCardHandlers() {
        voice.onCard = { [weak self] card in self?.receiveVoiceCard(card) }
        voice.onCardClosed = { [weak self] id, outcome in self?.closeVoiceCard(id: id, outcome: outcome) }
    }

    /// The voice session closed: no voice card can be waiting on an answer sent from here.
    func voiceLinkClosedForCards() {
        voiceCardBusy.removeAll()
    }

    /// Handles the Gateway's approval events. Returns false for any other event.
    func applyApprovalEvent(_ name: String, payload: JSONValue) -> Bool {
        switch name {
        case "plugin.approval.requested":
            scheduleApprovalsRefresh()
        case "plugin.approval.resolved":
            // Answered here, in Telegram, or timed out: the first answer wins and the card goes.
            if let id = ApprovalParsing.resolvedId(fromEvent: payload.any) {
                approvals.removeAll { $0.id == id }
                voiceCards.removeAll { $0.id == id }
                voiceCardFirstShown.removeValue(forKey: id)
                voiceCardBusy.remove(id)
                voiceCardErrors.removeValue(forKey: id)
            }
            scheduleApprovalsRefresh()
        default:
            return false
        }
        return true
    }

    // MARK: - Approval cards

    func clearApprovals() {
        // A link change ends a pending card-access wait; its request stays on the PC until it expires.
        cardAccessWait?.cancel(); cardAccessWait = nil; cardAccessRequestId = nil
        approvalsPoll?.cancel(); approvalsPoll = nil
        approvalsRefresh?.cancel(); approvalsRefresh = nil
        approvals = []; approvalsAsOf = nil; approvalsError = nil
        approvalFirstShown = [:]; approvalBusy = []; approvalCardErrors = [:]
    }

    /// Lists pending plugin approvals this HUD may answer. The list is the truth; events only
    /// make it arrive sooner. A failed list shows as unknown, never as "none".
    func refreshApprovals() async {
        guard !isDemo, phase == .connected else { return }
        guard canAnswerApprovals else {
            approvals = []; approvalsAsOf = nil; approvalsError = nil
            return
        }
        do {
            let result = try await client.request("plugin.approval.list", .object([:]))
            guard let cards = ApprovalParsing.cards(fromList: result.any) else {
                throw GatewayClient.RequestError(code: "SHAPE", message: "the Gateway's answer was not a list", details: .null)
            }
            let now = Date()
            let fresh = cards.filter { !$0.isExpired(at: now) }
            let arrived = fresh.filter { approvalFirstShown[$0.id] == nil }
            for card in fresh where approvalFirstShown[card.id] == nil { approvalFirstShown[card.id] = now }
            let live = Set(fresh.map(\.id))
            approvalFirstShown = approvalFirstShown.filter { live.contains($0.key) }
            approvalCardErrors = approvalCardErrors.filter { live.contains($0.key) }
            approvals = fresh.sorted { ($0.createdAt ?? .distantPast) < ($1.createdAt ?? .distantPast) }
            approvalsAsOf = now
            approvalsError = nil
            if !isVoiceLinkOpen { pruneExpiredVoiceCards(at: now) }
            if !arrived.isEmpty { NSApp.requestUserAttention(.criticalRequest) }
        } catch {
            approvals = []
            approvalsAsOf = nil
            approvalsError = "Cards unknown: \(error.localizedDescription)"
        }
    }

    private func scheduleApprovalsRefresh() {
        approvalsRefresh?.cancel()
        approvalsRefresh = Task { [weak self] in
            try? await Task.sleep(for: .milliseconds(250))
            guard !Task.isCancelled else { return }
            await self?.refreshApprovals()
        }
    }

    /// Catches cards whose events were missed, and drops expired ones, while linked.
    func startApprovalsPoll() {
        approvalsPoll?.cancel()
        approvalsPoll = Task { [weak self] in
            while !Task.isCancelled {
                try? await Task.sleep(for: .seconds(15))
                guard !Task.isCancelled, let self, self.phase == .connected else { return }
                await self.refreshApprovals()
            }
        }
    }

    /// Sends Adam's answer to one card. The only caller is the card's button action in
    /// `ApprovalsPanel`: voice, chat text and anything Jorah writes have no path here.
    func answerApprovalFromClick(id: String, decision: String) {
        guard !isDemo, phase == .connected, canAnswerApprovals, !approvalBusy.contains(id),
              let card = approvals.first(where: { $0.id == id }),
              let shown = approvalFirstShown[id],
              ApprovalRules.mayAnswer(card: card, decision: decision, firstShownAt: shown, now: Date())
        else { return }
        Task { _ = await resolveApproval(card, decision: decision, via: "") }
    }

    /// Drive mode's only card answer (ADR 0012): "deny", written here as a literal, after the same
    /// checks and hold time as a click. There is no drive path to "allow-once".
    func denyApprovalFromDrive(id: String) async -> (ok: Bool, message: String) {
        guard !isDemo, phase == .connected else { return (false, "The HUD isn't linked.") }
        guard canAnswerApprovals else { return (false, "This HUD has no card access.") }
        guard !approvalBusy.contains(id) else { return (false, "That card is being answered already.") }
        guard let card = approvals.first(where: { $0.id == id }), let shown = approvalFirstShown[id] else {
            return (false, "No such card on the HUD now (answered, expired or never shown).")
        }
        let wait = ApprovalRules.holdSeconds - Date().timeIntervalSince(shown)
        if wait > 0 { try? await Task.sleep(for: .milliseconds(Int(wait * 1000) + 50)) }
        guard let fresh = approvals.first(where: { $0.id == id }), !approvalBusy.contains(id),
              DriveRules.mayDeny(card: fresh, firstShownAt: shown, now: Date())
        else { return (false, "That card can't be denied now (expired, answered, or it offers no Deny).") }
        return await resolveApproval(card, decision: "deny", via: " by Claude Code")
    }

    private func resolveApproval(_ card: ApprovalCard, decision: String, via: String) async -> (ok: Bool, message: String) {
        let id = card.id
        approvalBusy.insert(id)
        approvalCardErrors[id] = nil
        defer { approvalBusy.remove(id) }
        var outcome: (ok: Bool, message: String)
        do {
            let result = try await client.request("plugin.approval.resolve", .object([
                "id": .string(id), "decision": .string(decision),
            ]))
            let recorded = result["decision"].string
            if let recorded, recorded != decision {
                approvalNote = "Already answered elsewhere (\(recorded)): \(card.title)"
                outcome = (false, approvalNote ?? "")
            } else {
                approvalNote = "\(decision == "deny" ? "Denied" : "Allowed once")\(via): \(card.title)"
                outcome = (true, approvalNote ?? "")
            }
            approvals.removeAll { $0.id == id }
        } catch let error as GatewayClient.RequestError
            where error.message.contains("already resolved") || error.message.contains("unknown or expired") {
            // Someone else answered first (Telegram), or it timed out. The first answer stands.
            approvalNote = "Not sent: already answered elsewhere or expired: \(card.title)"
            approvals.removeAll { $0.id == id }
            outcome = (false, approvalNote ?? "")
        } catch {
            approvalCardErrors[id] = "Not answered: \(error.localizedDescription)"
            outcome = (false, approvalCardErrors[id] ?? "")
        }
        await refreshApprovals()
        return outcome
    }

    // MARK: - Voice cards

    func clearVoiceCards() {
        voiceCards = []
        voiceCardFirstShown = [:]
        voiceCardBusy = []
        voiceCardErrors = [:]
    }

    private func pruneExpiredVoiceCards(at now: Date) {
        let expiredIds = Set(voiceCards.filter { $0.isExpired(at: now) }.map(\.id))
        guard !expiredIds.isEmpty else { return }
        voiceCards.removeAll { expiredIds.contains($0.id) }
        for id in expiredIds {
            voiceCardFirstShown.removeValue(forKey: id)
            voiceCardBusy.remove(id)
            voiceCardErrors.removeValue(forKey: id)
        }
    }

    func receiveVoiceCard(_ card: VoiceCard) {
        let now = Date()
        if let index = voiceCards.firstIndex(where: { $0.id == card.id }) {
            voiceCards[index] = card
        } else {
            voiceCards.append(card)
        }
        if voiceCardFirstShown[card.id] == nil {
            voiceCardFirstShown[card.id] = now
            NSApp.requestUserAttention(.criticalRequest)
        }
        voiceCardErrors[card.id] = nil
    }

    func closeVoiceCard(id: String, outcome: String) {
        let removed = voiceCards.first { $0.id == id }
        voiceCards.removeAll { $0.id == id }
        voiceCardFirstShown.removeValue(forKey: id)
        voiceCardBusy.remove(id)
        voiceCardErrors.removeValue(forKey: id)
        if let removed {
            switch outcome {
            case "allowed": approvalNote = "Allowed once: \(removed.title)"
            case "denied": approvalNote = "Denied: \(removed.title)"
            case "expired": approvalNote = "Expired: \(removed.title)"
            case "elsewhere": approvalNote = "Already answered elsewhere: \(removed.title)"
            default: break
            }
        }
    }

    /// Sends Adam's answer to one voice card over the active voice socket, never `plugin.approval.resolve`.
    /// The only caller is the card's button action in `ApprovalsPanel`.
    func answerVoiceCardFromClick(id: String, decision: String) {
        guard !isDemo, isVoiceLinkOpen, !voiceCardBusy.contains(id),
              let card = voiceCards.first(where: { $0.id == id }),
              let shown = voiceCardFirstShown[id],
              ApprovalRules.mayAnswer(voiceCard: card, decision: decision, firstShownAt: shown, now: Date(), linkOpen: isVoiceLinkOpen)
        else { return }
        voiceCardErrors[id] = nil
        if voice.sendCardDecision(id: id, decision: decision) {
            voiceCardBusy.insert(id)
            approvalNote = "\(decision == "deny" ? "Denied" : "Allowed once"): \(card.title)"
        } else {
            voiceCardErrors[id] = "Not sent: voice link closed."
        }
    }
}
