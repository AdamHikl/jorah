// Where a repo file is, for a plugin that reads one by default (config/…, packages/contracts/…).
//
// OpenClaw 2026.11.6 loads a plugin from a copy under ~/.openclaw-<profile>/tmp/plugin-captures/,
// not from /opt/jorah/plugins/<name>, so a path relative to the plugin's own file leaves the repo
// there (ADR 0019 S2, 2026-12-06: ENOENT …/plugin-captures/…/config/hud-settings.json). Prefer the
// repo next to the plugin (tests, a checkout), else the reviewed tree /opt/jorah. The plugin's
// config can still name a path outright, and the install patches do.

import { existsSync } from "node:fs";
import { join } from "node:path";

export const REVIEWED_TREE = "/opt/jorah";

/** pluginDir is the folder holding the plugin's index.js; parts are relative to the repo root. */
export function repoPath(pluginDir, ...parts) {
  const local = join(pluginDir, "..", "..", ...parts);
  return existsSync(local) ? local : join(REVIEWED_TREE, ...parts);
}
