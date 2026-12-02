import Foundation
import HUDCore

/// Project rooms (issue #37). "arm: …" typed in the one composer goes to `agent:arm:main` by the
/// same `chat.send` as any line; the room pane shows that session's transcript next to the
/// conversation. The room's cards come through the approvals list like main's. The guard decides
/// what the room may do; the HUD only routes and shows.
extension HUDModel {
    /// Sends a room line, or says why not. The room pane opens so the reply is in view.
    func sendToRoom(_ target: RoomRules.SendTarget, images: [PendingImage]) {
        switch target {
        case .empty(let room):
            sendError = "Not sent: write something after \"\(room.id):\"."
        case .room(let room, let text):
            guard !isDemo, phase == .connected, canWrite else { return }
            draft = ""
            pendingImages = []
            attachNote = nil
            sendError = nil
            if room.key == currentSessionKey {
                // The room is the conversation on screen: send there, as any line.
                Task {
                    do {
                        _ = try await deliver(text: text, images: images, key: room.key, viaDrive: false)
                    } catch {
                        sendError = "Not sent: \(error.localizedDescription)"
                        if pendingImages.isEmpty { pendingImages = images }
                    }
                }
                return
            }
            openRoom(room)
            Task {
                do {
                    try await deliverToRoom(room, text: text, images: images)
                } catch {
                    sendError = "Not sent to the \(room.title): \(error.localizedDescription)"
                    if pendingImages.isEmpty { pendingImages = images }
                }
            }
        }
    }

    private func deliverToRoom(_ room: Room, text: String, images: [PendingImage]) async throws {
        let idempotencyKey = UUID().uuidString
        let thumbs = images.map { LineImage(id: $0.id, image: $0.thumbnail) }
        if roomPane == room {
            roomLines.append(ChatLine(id: "u-\(idempotencyKey)", role: .user, text: text, at: Date(), images: thumbs))
        }
        // The session id is sent only when it is this room's, read from its own history.
        let sessionId = roomPane == room ? roomSessionId : nil
        let params = Self.chatSendParams(key: room.key, message: text, idempotencyKey: idempotencyKey,
                                         images: images, sessionId: sessionId)
        await signOwnerLine(text: text, id: idempotencyKey)
        let ack = try await client.request("chat.send", .object(params))
        if let run = ack["runId"].string, roomPane == room { roomRuns.insert(run) }
    }

    // MARK: - The room pane

    func toggleRoom(_ room: Room) {
        if roomPane == room { closeRoom() } else { openRoom(room) }
    }

    /// Shows the room's transcript next to the conversation and follows its changes.
    func openRoom(_ room: Room) {
        guard !isDemo, phase == .connected, roomPane != room else { return }
        let previous = roomPane
        roomPane = room
        roomLines = []
        roomRuns = []
        roomHistoryAsOf = nil
        roomSessionId = nil
        roomError = nil
        roomRefresh?.cancel()
        Task {
            if let previous, previous.key != currentSessionKey {
                _ = try? await client.request("sessions.messages.unsubscribe", .object(["key": .string(previous.key)]))
            }
            do {
                _ = try await client.request("sessions.messages.subscribe", .object(["key": .string(room.key)]))
            } catch {
                if roomPane == room { roomError = "Live updates for the room are unknown: \(error.localizedDescription)" }
            }
            guard roomPane == room else { return }
            await loadRoomHistory()
        }
    }

    func closeRoom() {
        guard let room = roomPane else { return }
        roomPane = nil
        roomLines = []
        roomRuns = []
        roomHistoryAsOf = nil
        roomSessionId = nil
        roomError = nil
        roomRefresh?.cancel()
        guard !isDemo, phase == .connected, room.key != currentSessionKey else { return }
        Task { _ = try? await client.request("sessions.messages.unsubscribe", .object(["key": .string(room.key)])) }
    }

    func stopRoomRun() {
        guard canWrite, let room = roomPane else { return }
        Task { _ = try? await client.request("chat.abort", .object(["sessionKey": .string(room.key)])) }
    }

    func loadRoomHistory() async {
        guard let room = roomPane, !isDemo, phase == .connected else { return }
        do {
            let result = try await client.request("chat.history", .object([
                "sessionKey": .string(room.key), "limit": .number(40),
            ]))
            guard roomPane == room else { return }
            roomSessionId = result["sessionId"].string
            var loaded: [ChatLine] = []
            for (index, message) in (result["messages"].array ?? []).enumerated() {
                guard var line = Self.line(from: message, fallbackId: "rh\(index)") else { continue }
                // File cards open through the conversation on screen, so the pane shows text only.
                line.files = []
                loaded.append(line)
            }
            roomLines = loaded
            roomHistoryAsOf = Date()
            roomError = nil
            if let run = result["inFlightRun"]["runId"].string {
                roomRuns.insert(run)
                upsertRoomReply(runId: run, text: result["inFlightRun"]["text"].string ?? "", streaming: true)
            }
        } catch {
            guard roomPane == room else { return }
            roomError = "The room's history is unknown: \(error.localizedDescription)"
        }
    }

    /// Reloads the room's transcript half a second after its last change.
    func scheduleRoomRefresh() {
        guard roomPane != nil, !isDemo, phase == .connected else { return }
        roomRefresh?.cancel()
        roomRefresh = Task { [weak self] in
            try? await Task.sleep(for: .milliseconds(500))
            guard !Task.isCancelled, let self else { return }
            await self.loadRoomHistory()
        }
    }

    /// A live reply in the room: streamed into the pane, then the transcript is reloaded.
    func applyRoomChat(_ payload: JSONValue, runId: String, at now: Date) {
        switch payload["state"].string {
        case "delta":
            roomRuns.insert(runId)
            if !payload["message"].isNull, let snapshot = Self.text(of: payload["message"]) {
                upsertRoomReply(runId: runId, text: snapshot, streaming: true)
            } else if payload["replace"].bool == true {
                upsertRoomReply(runId: runId, text: payload["deltaText"].string ?? "", streaming: true)
            } else {
                let delta = payload["deltaText"].string ?? ""
                let current = roomLines.last(where: { $0.id == "a-\(runId)" })?.text ?? ""
                upsertRoomReply(runId: runId, text: current + delta, streaming: true)
            }
        case "final":
            roomRuns.remove(runId)
            if let text = Self.text(of: payload["message"]) {
                upsertRoomReply(runId: runId, text: text, streaming: false)
            } else if let index = roomLines.lastIndex(where: { $0.id == "a-\(runId)" }) {
                roomLines[index].streaming = false
            }
            scheduleRoomRefresh()
        case "aborted", "error":
            roomRuns.remove(runId)
            if let index = roomLines.lastIndex(where: { $0.id == "a-\(runId)" }) { roomLines[index].streaming = false }
            let text = payload["state"].string == "aborted"
                ? "Stopped."
                : "Run failed: \(payload["errorMessage"].string ?? "no reason given")"
            roomLines.append(ChatLine(id: UUID().uuidString, role: .notice, text: text, at: now))
        default:
            break
        }
    }

    private func upsertRoomReply(runId: String, text: String, streaming: Bool) {
        if let index = roomLines.lastIndex(where: { $0.id == "a-\(runId)" }) {
            roomLines[index].text = text
            roomLines[index].streaming = streaming
        } else {
            roomLines.append(ChatLine(id: "a-\(runId)", role: .assistant, text: text, at: Date(), streaming: streaming))
        }
    }
}
