// Drives the real jorah-guard plugin (L1) for the learning-loop integration test, with no Gateway:
// a stand-in `api` collects the hooks and commands, then the steps in the spec file run in order.
//
// usage: node l1_driver.mjs SPEC.json
//   SPEC = {"config": {...plugin config...},
//           "steps": [{"turn": {"prompt": "...", "ctx": {...}}},          // before_agent_run
//                     {"tool": {"toolName": "...", "params": {...}}},       // before/after_tool_call in the last turn's run
//                     {"reset": {"ctx": {...}, "messages": [...]}},        // before_reset (/new, sessions.reset)
//                     {"command": {"name": "jorah-learned", "args": "", "ctx": {...}}}]}
// Prints {"commands": [text, ...], "tools": [verdict, ...]} as JSON.
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const { default: plugin } = await import(join(here, "..", "..", "..", "plugins", "jorah-guard", "index.js"));

const spec = JSON.parse(readFileSync(process.argv[2], "utf8"));
const hooks = {};
const cmds = {};
plugin.register({
  pluginConfig: spec.config,
  logger: { info: () => {}, warn: () => {} },
  on: (name, fn) => { hooks[name] = fn; },
  registerCommand: (c) => { cmds[c.name] = c; },
});

const out = { commands: [], tools: [] };
let last = null;
let n = 0;
for (const step of spec.steps) {
  if (step.turn) {
    const base = step.turn.ctx;
    last = { ...base, runId: base.runId ?? `run-${++n}`, trigger: base.trigger ?? "user" };
    await hooks.before_agent_run({ prompt: step.turn.prompt }, last);
  } else if (step.tool) {
    const id = `call-${++n}`;
    const { toolName, params } = step.tool;
    const r = await hooks.before_tool_call({ toolName, params, toolCallId: id }, { ...last, toolCallId: id });
    out.tools.push(r?.block ? "block" : "allow");
    if (!r?.block && hooks.after_tool_call) {
      await hooks.after_tool_call({ toolName, params, toolCallId: id, result: { ok: true } }, { ...last, toolCallId: id });
    }
  } else if (step.reset) {
    await hooks.before_reset({ messages: step.reset.messages ?? [], reason: "new" }, step.reset.ctx);
  } else if (step.command) {
    const c = cmds[step.command.name];
    const r = await c.handler({ ...step.command.ctx, args: step.command.args ?? "" });
    out.commands.push(r?.text ?? null);
  }
}
process.stdout.write(JSON.stringify(out));
