// OpenClaw plugin: the Mac HUD's live settings (docs/adr/0019-jorah-changes-the-hud.md, layer 1).
//
// One settings document on the PC (~/.jorah-hud/settings.json under the Gateway's user). Jorah
// changes it with the typed tool hud_settings_set: one optional field per key in
// config/hud-settings.json, no free text, and `reset` to undo. The HUD reads it with the Gateway
// method jorah-hud.settings.get (operator.read) on connect and every 60 s, clamps it and lets
// Adam's own local choice win. Settings only change looks and are undoable, so the tool is a
// localWrite in config/permission-matrix.json (docs/plan/13-autonomy.md R2 and R7).
//
// The Gateway method copies jorah-guard's owner-line pattern (ADR 0015). Its handler shape on
// OpenClaw 2026.11.6 is unproven: it answers through respond(ok, payload, error) when the Gateway
// passes one and returns the answer as well. Plain object entry, so it needs no build.

import { homedir } from "node:os";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { repoPath } from "./lib/repo-path.js";
import { applyChange, checkChange, loadList, readDoc, toolSchema, writeDoc } from "./lib/settings.js";

const here = dirname(fileURLToPath(import.meta.url));
export const DEFAULT_LIST = repoPath(here, "config", "hud-settings.json");
export const METHOD = "jorah-hud.settings.get";
export const TOOL = "hud_settings_set";

const text = (t, details = {}) => ({ content: [{ type: "text", text: t }], details });

export function settings(cfg = {}) {
  return {
    listFile: typeof cfg.listFile === "string" && cfg.listFile ? cfg.listFile : DEFAULT_LIST,
    stateFile: typeof cfg.stateFile === "string" && cfg.stateFile ? cfg.stateFile : join(homedir(), ".jorah-hud", "settings.json"),
  };
}

export function register(api, { now = () => new Date() } = {}) {
  const cfg = settings(api.pluginConfig ?? {});
  let list;
  try {
    list = loadList(cfg.listFile);
  } catch (e) {
    // Fail closed: no tool and no method. The HUD then shows "settings: defaults (PC unreadable)".
    api.logger?.warn?.(`jorah-hud: settings list refused, HUD settings are off: ${String(e?.message ?? e).slice(0, 200)}`);
    return;
  }

  if (typeof api.registerGatewayMethod === "function") {
    api.registerGatewayMethod(METHOD, (opts) => {
      let answer;
      try {
        answer = { ok: true, settings: readDoc(cfg.stateFile, list) };
      } catch {
        answer = { ok: false, error: "the HUD settings file on the PC is unreadable" };
      }
      if (typeof opts?.respond === "function") {
        if (answer.ok) opts.respond(true, answer.settings, undefined);
        else opts.respond(false, undefined, { code: "UNAVAILABLE", message: answer.error });
      }
      return answer.ok ? answer.settings : answer;
    }, { scope: "operator.read" });
  } else {
    api.logger?.warn?.("jorah-hud: this Gateway has no registerGatewayMethod, so the HUD can't read its settings");
  }

  const keys = list.map((s) => s.key).join(", ");
  api.registerTool({
    name: TOOL,
    label: "Change a HUD setting",
    description: "Change how Adam's Mac HUD looks: which panels show, the PC stats interval and the PC panel's warning thresholds. "
      + `Settings: ${keys}. Give only the ones to change; reset puts keys back to the HUD's default (that is the undo). `
      + "Adam's own choice on the Mac wins over yours. Approvals, the kill and brain switches, drive mode and addresses are never settings.",
    parameters: toolSchema(list),
    async execute(_id, params = {}) {
      const change = checkChange(list, params);
      if (!change.ok) return text(JSON.stringify({ status: "refused", reason: change.error }), { status: "refused" });
      let before;
      try {
        before = readDoc(cfg.stateFile, list);
      } catch {
        return text(JSON.stringify({ status: "failed", reason: "the HUD settings file on the PC is unreadable; nothing changed" }), { status: "failed" });
      }
      const after = applyChange(before, change, { now: now(), by: "jorah" });
      try {
        writeDoc(cfg.stateFile, after);
      } catch {
        return text(JSON.stringify({ status: "failed", reason: "couldn't write the HUD settings file; nothing changed" }), { status: "failed" });
      }
      const changed = [...Object.keys(change.set), ...change.reset];
      const was = Object.fromEntries(changed.map((k) => [k, k in before.values ? before.values[k] : "default"]));
      const now_ = Object.fromEntries(changed.map((k) => [k, k in after.values ? after.values[k] : "default"]));
      api.logger?.info?.(`jorah-hud: settings changed: ${changed.join(", ")}`);
      return text(JSON.stringify({ status: "saved", was, now: now_, note: "The HUD picks this up within a minute. Undo with reset or the old values." }),
        { status: "saved", count: changed.length });
    },
  });
}

export default {
  id: "jorah-hud",
  name: "Jorah HUD settings",
  description: "Live, undoable HUD settings (ADR 0019 layer 1): Jorah sets them with hud_settings_set, the Mac HUD reads them over the Gateway.",
  register,
};
