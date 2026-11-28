// Runs the pinned jorah-youtube CLI (services/jorah-youtube, installed in a venv under
// /opt/jorah-tools/youtube). No shell: one fixed binary, the token path from the plugin's config,
// then a fixed subcommand and only values this plugin has already checked. The CLI reads the token
// file itself, per call; this process never opens it, so no token passes through the Gateway.
// The environment is minimal (no Gateway variables). stderr is dropped, never logged.

import { execFile } from "node:child_process";

const MAX_BUFFER = 1024 * 1024;
const STATUSES = new Set(["ok", "signed_out", "not_set_up", "quota", "unavailable", "refused", "not_found"]);

/**
 * @param {{cliPath: string, tokenFile: string, timeoutMs?: number}} cfg
 * @param {string[]} argv  subcommand and checked flags
 * @param {string} [stdin] JSON for `pack`
 * @returns {Promise<object>} the CLI's JSON object, or a classified failure; always has status
 */
export function runCli(cfg, argv, stdin) {
  const env = { HOME: cfg.home ?? "/home/jorah", PATH: "/usr/bin:/bin", LANG: "C.UTF-8" };
  return new Promise((resolve) => {
    const child = execFile(cfg.cliPath, ["--token", cfg.tokenFile, ...argv], { env, timeout: cfg.timeoutMs ?? 30000, maxBuffer: MAX_BUFFER, windowsHide: true }, (error, stdout) => {
      if (error?.code === "ENOENT") return resolve({ status: "not_set_up", reason: "the YouTube CLI isn't installed on the PC" });
      if (error?.killed || error?.signal === "SIGTERM") return resolve({ status: "unavailable", reason: "YouTube didn't answer in time" });
      let body;
      try {
        body = JSON.parse(String(stdout).trim().split("\n").pop());
      } catch {
        return resolve({ status: "unavailable", reason: "the YouTube CLI's answer wasn't JSON" });
      }
      if (!body || typeof body !== "object" || body.v !== 1 || !STATUSES.has(body.status)) {
        return resolve({ status: "unavailable", reason: "the YouTube CLI's answer had an unexpected shape" });
      }
      resolve(body);
    });
    if (stdin !== undefined) child.stdin?.end(stdin);
    else child.stdin?.end();
  });
}
