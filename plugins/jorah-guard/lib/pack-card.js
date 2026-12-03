// The youtube_pack card's read of the director's pack step (director contract 6):
// <ws>/youtube/<slug>/observed/steps/pack.json and nothing else. Every part is lstat'ed and a link
// is refused, the file is opened without following a link or waiting on a FIFO, and a file over
// the cap is refused, never cut short. index.js's fileReader isn't used: it follows links.

import { closeSync, constants, fstatSync, lstatSync, openSync, readSync } from "node:fs";
import { createHash } from "node:crypto";
import { posix } from "node:path";

export const SLUG = /^[a-z0-9][a-z0-9-]{0,47}$/;
export const PACK_STEP_MAX = 64 * 1024;
// Director contract 2.0 CHARS; "\n" is allowed only in the description.
export const CHARS = /[\p{Cc}\p{Cf}\p{Cs}\p{Co}\p{Cn}\u{FE00}-\u{FE0F}\u{E0100}-\u{E01EF}]/u;

const badText = (s, newline = false) => typeof s !== "string" || CHARS.test(newline ? s.replace(/\n/g, "") : s);

function readStep(path, parts) {
  let cur = parts.root;
  for (const part of parts.rest) {
    cur = posix.join(cur, part);
    const st = lstatSync(cur);
    if (st.isSymbolicLink()) return null;
  }
  if (!lstatSync(path).isFile()) return null;
  const fd = openSync(path, constants.O_RDONLY | constants.O_NOFOLLOW | constants.O_NONBLOCK);
  try {
    const st = fstatSync(fd);
    if (!st.isFile() || st.size > PACK_STEP_MAX) return null;
    const buf = Buffer.alloc(PACK_STEP_MAX + 1);
    let n = 0;
    for (let r; n < buf.length && (r = readSync(fd, buf, n, buf.length - n, null)) > 0;) n += r;
    return n > PACK_STEP_MAX ? null : buf.subarray(0, n);
  } finally {
    closeSync(fd);
  }
}

export function packCard(workspace, slug) {
  if (typeof workspace !== "string" || !workspace.startsWith("/") || typeof slug !== "string" || !SLUG.test(slug)) return null;
  const root = posix.normalize(workspace).replace(/\/+$/, "") || "/";
  const rest = ["youtube", slug, "observed", "steps", "pack.json"];
  let bytes;
  try { bytes = readStep(posix.join(root, ...rest), { root, rest }); } catch { return null; }
  if (!bytes) return null;
  let step;
  try { step = JSON.parse(new TextDecoder("utf-8", { fatal: true }).decode(bytes)); } catch { return null; }
  if (!step || typeof step !== "object" || Array.isArray(step)) return null;
  const { titles, description, tags } = step;
  // The Gateway shows U+2028 and U+2029 as line breaks: a title or tag holding one is unreadable.
  const oneLine = (t) => !badText(t) && !/[\u2028\u2029]/.test(t);
  if (!Array.isArray(titles) || !Array.isArray(tags) || !titles.every(oneLine) || !tags.every(oneLine)) return null;
  if (badText(description, true)) return null;
  // Every other string in the step too, keys included.
  const clean = (v) => (typeof v === "string" ? !badText(v)
    : Array.isArray(v) ? v.every(clean)
      : v && typeof v === "object" ? Object.entries(v).every(([k, x]) => !badText(k) && clean(x)) : true);
  if (!Object.entries(step).every(([k, v]) => !badText(k) && (k === "description" || clean(v)))) return null;
  return { sha256: createHash("sha256").update(bytes).digest("hex"), titles: [...titles], description, tags: [...tags] };
}
