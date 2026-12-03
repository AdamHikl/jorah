// The director's text rules (ADR 0016, contract 2.0), the JS copy. pack.py holds the Python copy
// (services/jorah-youtube/jorah_youtube/text_rules.py); tests/fixtures/director/text-rules.json
// pins both. A reason names the field and fixed words only, never the text.

export class TextRuleError extends Error {
  constructor(verdict, reason) { super(reason); this.verdict = verdict; }
}

// Control, format, surrogate, private-use and unassigned characters, plus variation selectors.
const CHARS = /[\p{Cc}\p{Cf}\p{Cs}\p{Co}\p{Cn}\u{FE00}-\u{FE0F}\u{E0100}-\u{E01EF}]/u;
const TEXT_FORBIDDEN = /[<>`|]/;
const DESC_FORBIDDEN = /[<>]/;
// \b as Python's str patterns see it (a word character is a letter, a number or _), for TEXT_LEAKS
// only. The narrow LINK keeps JS's own ASCII \b, as written in the contract; pack.py gets the same
// with re.ASCII. LINK_WIDE (pack text) bounds a label with lookarounds on letters, numbers, marks,
// _ and -, so a Cyrillic, CJK or Devanagari domain is a link too; text_rules.py runs the same form.
const W = "[\\p{L}\\p{N}_]";
const B = `(?:(?<=${W})(?!${W})|(?<!${W})(?=${W}))`;
const TLDS = "com|net|org|io|dev|app|ai|co|cz|sk|me|tv|gg|ly|sh|so|xyz|ts\\.net";
const LINK = new RegExp(`https?://|www\\.|\\b[a-z0-9-]+\\.(?:${TLDS})\\b`, "iu");
const LINK_CODE = /https?:\/\/|www\./i;
const LINK_WIDE = /https?:\/\/|www\.|(?<![\p{L}\p{N}\p{M}_-])[\p{L}\p{N}\p{M}_-]+\.(?:\p{L}\p{M}*){2,}(?![\p{L}\p{N}\p{M}_])/iu;
const HANDLE = /(^|[^A-Za-z0-9_])@[A-Za-z0-9_.]{2,}/;
const HANDLE_WIDE = /@[\p{L}\p{N}_.-]{2,}/u;
// pack.py's TEXT_LEAKS, with \d and \b as Python's str patterns read them.
const TEXT_LEAKS = [
  ["an email address", /[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}/],
  ["an IP address", new RegExp(`${B}(?:\\p{Nd}{1,3}\\.){3}\\p{Nd}{1,3}${B}`, "u")],
  ["a tailnet name", new RegExp(`${B}[\\p{L}\\p{N}_-]+\\.ts\\.net${B}`, "iu")],
  ["a key-like string", new RegExp(`${B}(?:sk|ghp|gho|xox[abp]|AIza)[-_A-Za-z0-9]{16,}`, "u")],
];
// Line breaks Python's splitlines knows besides \n. A \r is allowed only where stripping it leaves
// the same lines: right before \n or at the very end.
const OTHER_BREAKS = /[\v\f\x1c-\x1e\x85\u2028\u2029]|\r(?!\n|$)/;
// Python's str.isspace set, for "is this script line blank" exactly as roughcut's strip() sees it.
const PY_SPACE = /^[\t\n\v\f\r\x1c-\x1f \x85\xa0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000]*$/;
const NUMBER = /\p{Nd}[\p{Nd},.]*%?/gu;
export const MAX_NUMBER_TOKEN = 16;

const length = (s) => [...s].length;

/** One text field → its stored form (whitespace collapsed, ends trimmed). family: step_text,
 * code_line, pack_text or pack_description. Throws TextRuleError. */
export function checkText(value, field, max, family = "step_text") {
  if (typeof value !== "string") throw new TextRuleError("type", `${field} must be text`);
  if (family === "pack_description") {
    if (CHARS.test(value.replace(/\n/g, "")) || DESC_FORBIDDEN.test(value))
      throw new TextRuleError("chars", `${field} holds a character that isn't allowed`);
    if (!value.trim()) throw new TextRuleError("empty", `${field} is empty`);
    if (length(value) > max) throw new TextRuleError("too_long", `${field} is too long (max ${max})`);
    wideRules(value, field);
    return value;
  }
  if (CHARS.test(value) || TEXT_FORBIDDEN.test(value))
    throw new TextRuleError("chars", `${field} holds a character that isn't allowed`);
  const t = value.replace(/\s+/g, " ").trim();
  if (!t) throw new TextRuleError("empty", `${field} is empty`);
  if (length(t) > max) throw new TextRuleError("too_long", `${field} is too long (max ${max})`);
  if (family === "pack_text") { wideRules(t, field); return t; }
  const n = t.normalize("NFKC");
  if ((family === "code_line" ? LINK_CODE : LINK).test(n)) throw new TextRuleError("link", `${field} holds a link`);
  if (HANDLE.test(n)) throw new TextRuleError("handle", `${field} holds a handle`);
  return t;
}

function wideRules(t, field) {
  const n = t.normalize("NFKC");
  if (LINK_WIDE.test(n)) throw new TextRuleError("link", `${field} holds a link`);
  if (HANDLE_WIDE.test(n)) throw new TextRuleError("handle", `${field} holds a handle`);
  // On the raw text and its NFKC form, as pack.py does (a fullwidth full stop is "." in NFKC).
  for (const [what, re] of TEXT_LEAKS) if (re.test(t) || re.test(n)) throw new TextRuleError("leak", `${field} holds ${what}`);
}

/** The script's text → its non-blank lines, numbered as roughcut numbers them. */
export function scriptLines(text) {
  if (OTHER_BREAKS.test(text)) throw new TextRuleError("script_breaks", "the script has line breaks other than \\n");
  return text.split("\n").map((l) => l.replace(/\r$/, "")).filter((l) => !PY_SPACE.test(l));
}

/** Number tokens of the NFKC form: digits with , . inside, an optional %, trailing . and , stripped. */
export function numberTokens(text) {
  return [...String(text).normalize("NFKC").matchAll(NUMBER)].map((m) => m[0].replace(/[.,]+$/, "")).filter(Boolean);
}

/** plan.md → the token set of its "## 2. Proof" section, or null when there is no such section. */
export function proofTokens(plan) {
  const lines = plan.split("\n").map((l) => l.replace(/\r$/, ""));
  const at = lines.findIndex((l) => l.trimEnd() === "## 2. Proof");
  if (at < 0) return null;
  let end = lines.findIndex((l, i) => i > at && l.startsWith("## "));
  if (end < 0) end = lines.length;
  return new Set(numberTokens(lines.slice(at + 1, end).join("\n")));
}

/** Every number token of text is in the Proof (and short enough to compare). */
export function numbersInProof(text, proof) {
  return numberTokens(text).every((tok) => tok.length <= MAX_NUMBER_TOKEN && proof.has(tok));
}
