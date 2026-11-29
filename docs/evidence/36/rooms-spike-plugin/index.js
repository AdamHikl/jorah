// Rooms spike (issue #36), jorah-dev only. Never load it on the live profile.
// A before_dispatch router in front of agent:main:main: a turn that starts "arm: ..." is claimed,
// Adam's words go verbatim to the arm room (agent:arm:main) through api.runtime.subagent.run, main answers
// with a short acknowledgement, and the room's result comes back through completionDelivery. See README.md
// for the two synchronous attempts that the Gateway cancelled.
// It logs shapes, lengths and timings only, never message text.
const ROOMS = { arm: "agent:arm:main" };
const PREFIX = /^\s*([a-z][a-z0-9-]*)\s*:\s*\S/i;

export default {
  id: "jorah-rooms-spike",
  name: "rooms spike",
  description: "jorah-dev only: routes 'arm: ...' to agent:arm:main",
  configSchema: { type: "object", additionalProperties: false },
  register(api) {
    const log = (what, o) => api.logger.info(`rooms-spike ${what} ${JSON.stringify(o)}`);
    api.on("before_dispatch", async (event, ctx) => {
      const text = String(event?.body ?? event?.content ?? "");
      const m = PREFIX.exec(text);
      const room = m ? ROOMS[m[1].toLowerCase()] : undefined;
      log("before_dispatch", {
        eventKeys: Object.keys(event ?? {}), ctxKeys: Object.keys(ctx ?? {}),
        sessionKey: ctx?.sessionKey ?? event?.sessionKey, channel: event?.channel ?? ctx?.channelId,
        hasSender: ctx?.senderId !== undefined, claimed: room ?? null, len: text.length,
      });
      if (!room) return undefined;
      const t0 = Date.now();
      try {
        // Attempt 1 (waitForRun) and attempt 2 (polling getSessionMessages) both failed here: in a
        // before_dispatch for a chat.send turn the Gateway cancels passive reads and waits
        // ("agent.wait observation cancelled", 'sessions.get completed without a response').
        // Attempt 3: start the room run with OpenClaw's own completion route back to the requester,
        // and answer at once with a short acknowledgement.
        const started = await api.runtime.subagent.run({ sessionKey: room, message: text, deliver: false, completionDelivery: "current-requester" });
        log("run accepted", { requested: room, accepted: started?.sessionKey ?? null, runtime: started?.runtime ?? null, ms: Date.now() - t0, completionDelivery: true });
        return { handled: true, text: `Passed to the ${m[1]} room.` };
      } catch (e) {
        const msg = String(e?.message ?? e).slice(0, 240);
        log("run failed", { ms: Date.now() - t0, error: msg });
        return { handled: true, text: `(${m[1]} room failed: ${msg})` };
      }
    });
  },
};
