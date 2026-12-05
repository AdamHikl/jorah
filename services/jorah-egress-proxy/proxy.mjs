#!/usr/bin/env node
// The coding jobs' way out (ADR 0018, issue #40). Claude Code's sandbox gives a job's commands no
// network of their own; sandbox.network.httpProxyPort points them at this proxy instead. It lets
// them reach any PUBLIC host on ports 80 and 443 and nothing else: not loopback, not the LAN, not
// the tailnet, not Windows. Live, it runs as its own user, jorah-egress (uid 1105), whose firewall
// rule rejects the same addresses again, so a bug here still can't reach them.
// Node's standard library only, no packages.
//
//   node proxy.mjs --listen 127.0.0.1:43232
//
// HTTP CONNECT tunnels (HTTPS, WebSocket over TLS) and plain-http requests in absolute form. The
// name is resolved once; if any address is private the request is refused; otherwise the proxy
// dials the vetted address itself, so a second lookup can't move it (DNS rebinding). The log holds
// the host, the port and the verdict: never a path, a query, a header or a body.

import http from "node:http";
import net from "node:net";
import dns from "node:dns/promises";
import { fileURLToPath } from "node:url";

export const LIMITS = Object.freeze({
  maxConnections: 64, // at once, all jobs together
  idleMs: 120_000, // a tunnel or request with no traffic for this long is closed
  lifetimeMs: 60 * 60_000, // no tunnel lives longer than an hour
  maxBytes: 2 * 1024 ** 3, // per connection, both directions together
  lookupMs: 10_000,
  connectMs: 15_000,
  headerBytes: 16 * 1024,
});
export const PORTS = new Set([80, 443]);

// ---------------------------------------------------------------- addresses

/** IPv4 dotted quad to its four bytes, or null. Canonical form only: no leading zeros, no short forms. */
function v4Bytes(s) {
  const parts = String(s).split(".");
  if (parts.length !== 4) return null;
  const out = [];
  for (const p of parts) {
    if (!/^(0|[1-9]\d{0,2})$/.test(p) || Number(p) > 255) return null;
    out.push(Number(p));
  }
  return out;
}

/** IPv6 text to 16 bytes, or null. Accepts "::" compression and an IPv4 tail; refuses zone ids. */
export function v6Bytes(s) {
  let h = String(s).toLowerCase();
  if (h.length > 45 || !/^[0-9a-f:.]+$/.test(h)) return null; // also refuses zone ids ("%eth0")
  if (h.includes(".")) {
    // An IPv4 tail becomes two hex groups: "::ffff:1.2.3.4" -> "::ffff:102:304".
    const at = h.lastIndexOf(":");
    const b = v4Bytes(h.slice(at + 1));
    if (at < 0 || !b) return null;
    h = `${h.slice(0, at + 1)}${((b[0] << 8) | b[1]).toString(16)}:${((b[2] << 8) | b[3]).toString(16)}`;
  }
  const halves = h.split("::");
  if (halves.length > 2) return null;
  const grp = (t) => (t === "" ? [] : t.split(":"));
  const head = grp(halves[0]);
  const rest = halves.length === 2 ? grp(halves[1]) : [];
  for (const g of [...head, ...rest]) if (!/^[0-9a-f]{1,4}$/.test(g)) return null;
  const n = head.length + rest.length;
  if (halves.length === 1 ? n !== 8 : n > 7) return null;
  const words = [...head, ...Array(8 - n).fill("0"), ...rest].map((g) => parseInt(g, 16));
  return words.flatMap((w) => [w >> 8, w & 255]);
}

function v4Private([a, b, c]) {
  return a === 0 || a === 10 || a === 127 || (a === 100 && b >= 64 && b <= 127) || (a === 169 && b === 254) ||
    (a === 172 && b >= 16 && b <= 31) || (a === 192 && b === 168) || (a === 192 && b === 0 && (c === 0 || c === 2)) ||
    (a === 198 && (b === 18 || b === 19)) || (a === 198 && b === 51 && c === 100) || (a === 203 && b === 0 && c === 113) ||
    a >= 224;
}

/**
 * True for every address a job may not reach: anything that isn't plainly a public unicast address.
 * IPv6 is public only inside 2000::/3 and outside the documentation, Teredo, 6to4 and NAT64 ranges
 * (those carry an IPv4 address inside, and NAT64 is refused whole). IPv4-mapped and -compatible
 * IPv6 are judged by the IPv4 address they carry. Anything unparseable counts as private.
 */
export function privateAddress(ip) {
  const v4 = v4Bytes(ip);
  if (v4) return v4Private(v4);
  const b = v6Bytes(ip);
  if (!b) return true;
  const zeros = (from, to) => b.slice(from, to).every((x) => x === 0);
  if (zeros(0, 10) && b[10] === 0xff && b[11] === 0xff) return v4Private(b.slice(12)); // ::ffff:a.b.c.d
  if (zeros(0, 12)) return true; // ::, ::1, ::a.b.c.d (deprecated compatible form)
  if ((b[0] & 0xe0) !== 0x20) return true; // not 2000::/3: ULA, link-local, multicast, 64:ff9b::/96, 100::/64...
  if (b[0] === 0x20 && b[1] === 0x01 && b[2] === 0x0d && b[3] === 0xb8) return true; // 2001:db8::/32 documentation
  if (b[0] === 0x20 && b[1] === 0x01 && b[2] === 0x00 && b[3] === 0x00) return true; // 2001::/32 Teredo
  if (b[0] === 0x20 && b[1] === 0x01 && b[2] === 0x00 && b[3] < 0x02) return true; // 2001::/23 IETF special purpose
  if (b[0] === 0x20 && b[1] === 0x02) return true; // 2002::/16 6to4
  return false;
}

// ---------------------------------------------------------------- targets

const LABEL = /^(?!-)[a-z0-9-]{1,63}(?<!-)$/;
const LOCAL_NAMES = /(^|\.)(localhost|local|internal|intranet|lan|home|corp|private|home\.arpa|in-addr\.arpa|ip6\.arpa|ts\.net|onion)$/;

/**
 * Judge a host name or address. Returns { host } (lowercase, no trailing dot; an IPv6 address
 * without brackets) or { refuse: reason }.
 */
export function checkHost(raw) {
  let h = String(raw ?? "").toLowerCase();
  if (h.startsWith("[") && h.endsWith("]")) {
    const ip = h.slice(1, -1);
    if (!v6Bytes(ip)) return { refuse: "not an address" };
    return privateAddress(ip) ? { refuse: "private address" } : { host: ip, literal: true };
  }
  if (h.endsWith(".")) h = h.slice(0, -1);
  if (h.length === 0 || h.length > 253) return { refuse: "not a host name" };
  const labels = h.split(".");
  // Every all-numeric (or hex-looking) host is an address in some form: decimal 2130706433,
  // octal 0177.0.0.1, hex 0x7f.1, short 127.1. Only the canonical dotted quad is taken, and judged.
  if (labels.every((l) => /^(0x[0-9a-f]*|\d+)$/.test(l))) {
    if (!v4Bytes(h)) return { refuse: "address in a non-standard form" };
    return privateAddress(h) ? { refuse: "private address" } : { host: h, literal: true };
  }
  if (!labels.every((l) => LABEL.test(l))) return { refuse: "not a host name" };
  if (labels.length < 2 || LOCAL_NAMES.test(h)) return { refuse: "local name" };
  return { host: h };
}

/** "host:port" or "[v6]:port" from a CONNECT line. */
export function connectTarget(raw) {
  const m = /^(\[[^\]\s]{1,64}\]|[^:\s/[\]@]{1,254}):(\d{1,5})$/.exec(String(raw ?? ""));
  if (!m) return { refuse: "not a host and port" };
  const port = Number(m[2]);
  const h = checkHost(m[1]);
  if (h.refuse) return { ...h, shown: m[1] };
  if (!PORTS.has(port)) return { refuse: `port ${port}`, shown: h.host };
  return { ...h, port };
}

/** A plain-http request target in absolute form: http://host[:port]/path. Only http, port 80. */
export function httpTarget(raw) {
  let u;
  try { u = new URL(String(raw ?? "")); } catch { return { refuse: "not an absolute http URL" }; }
  if (u.protocol !== "http:" || !/^http:\/\//i.test(String(raw))) return { refuse: "not an absolute http URL", shown: u.hostname };
  if (u.username || u.password) return { refuse: "credentials in the URL", shown: u.hostname };
  const port = u.port ? Number(u.port) : 80;
  // URL() already turned decimal/octal/hex IPv4 into a dotted quad; judge what it made of it.
  const h = checkHost(u.hostname);
  if (h.refuse) return { ...h, shown: u.hostname };
  if (port !== 80) return { refuse: `port ${port}`, shown: h.host };
  return { ...h, port, path: `${u.pathname}${u.search}` };
}

const shown = (s) => String(s ?? "?").replace(/[^\x21-\x7e]/g, "?").slice(0, 80) || "?";

// ---------------------------------------------------------------- the proxy

const HOP = ["connection", "proxy-connection", "proxy-authorization", "proxy-authenticate", "keep-alive", "te", "trailer", "upgrade", "transfer-encoding"];

function withTimeout(p, ms) {
  let t;
  return Promise.race([p, new Promise((_, no) => { t = setTimeout(() => no(new Error("timeout")), ms); })]).finally(() => clearTimeout(t));
}

/** Count bytes over a socket pair and cut both when the cap or the lifetime is reached. */
function guard(a, b, limits, onCut) {
  let bytes = 0;
  const cut = (why) => { onCut?.(why); a.destroy(); b.destroy(); };
  const count = (d) => { bytes += d.length; if (bytes > limits.maxBytes) cut("size limit"); };
  a.on("data", count);
  b.on("data", count);
  const life = setTimeout(() => cut("time limit"), limits.lifetimeMs);
  life.unref?.();
  const stop = () => clearTimeout(life);
  a.on("close", stop);
  b.on("close", stop);
  a.setTimeout(limits.idleMs, () => cut("idle"));
  b.setTimeout(limits.idleMs, () => cut("idle"));
}

/**
 * @param {{ lookup?: (host: string) => Promise<Array<{address: string}>|string[]>,
 *           connect?: (o: {host: string, port: number}) => net.Socket,
 *           request?: typeof http.request,
 *           log?: (line: string) => void, limits?: typeof LIMITS }} opts
 */
export function createProxy({
  lookup = (h) => dns.lookup(h, { all: true, verbatim: true }),
  connect = (o) => net.connect(o),
  request = (o, cb) => http.request(o, cb),
  log = (l) => console.log(l),
  limits = LIMITS,
} = {}) {
  // One vetted address for a target, or a refusal reason.
  async function vet(t) {
    if (t.literal) return { ip: t.host };
    let addrs;
    try {
      addrs = await withTimeout(lookup(t.host), limits.lookupMs);
    } catch {
      return { refuse: "name not found" };
    }
    const list = (Array.isArray(addrs) ? addrs : [addrs]).map((a) => (typeof a === "string" ? a : a?.address)).filter(Boolean);
    if (list.length === 0) return { refuse: "name not found" };
    if (list.some(privateAddress)) return { refuse: "resolves to a private address" };
    return { ip: list[0] };
  }

  // Plain http in absolute form, sent to the vetted address with the original Host header.
  const server = http.createServer({ maxHeaderSize: limits.headerBytes, requestTimeout: 60_000, headersTimeout: 30_000 }, async (req, res) => {
    const deny = (why, who) => {
      log(`deny http ${shown(who)} ${why}`);
      if (!res.headersSent) res.writeHead(403, { "content-type": "text/plain", connection: "close" });
      res.end("Blocked by Jorah's egress proxy.\n");
    };
    const t = httpTarget(req.url);
    if (t.refuse) return deny(t.refuse, t.shown);
    const v = await vet(t);
    if (v.refuse) return deny(v.refuse, t.host);
    const headers = { ...req.headers };
    for (const k of HOP) delete headers[k];
    headers.host = t.host;
    headers.connection = "close";
    const out = request({
      host: v.ip, port: t.port, method: req.method, path: t.path, headers, agent: false, setHost: false,
      timeout: limits.connectMs, maxHeaderSize: limits.headerBytes,
      lookup: () => { throw new Error("no second lookup"); },
    }, (r) => {
      const back = { ...r.headers };
      for (const k of HOP) delete back[k];
      res.writeHead(r.statusCode ?? 502, back);
      let bytes = 0;
      r.on("data", (d) => { bytes += d.length; if (bytes > limits.maxBytes) { log(`cut http ${t.host} size limit`); r.destroy(); res.destroy(); } });
      r.pipe(res);
    });
    out.on("timeout", () => out.destroy(new Error("timeout")));
    out.on("error", () => { if (!res.headersSent) res.writeHead(502, { connection: "close" }).end(); else res.destroy(); });
    req.on("error", () => out.destroy());
    req.pipe(out);
    log(`allow http ${t.host}:${t.port}`);
  });

  server.maxConnections = limits.maxConnections;

  server.on("connect", async (req, client, head) => {
    client.on("error", () => client.destroy());
    const refuse = (why, who) => {
      log(`deny ${shown(who)} ${why}`);
      if (!client.destroyed) client.end("HTTP/1.1 403 Forbidden\r\nConnection: close\r\n\r\n");
    };
    const t = connectTarget(req.url);
    if (t.refuse) return refuse(t.refuse, t.shown ?? req.url);
    const v = await vet(t);
    if (v.refuse) return refuse(v.refuse, t.host);
    if (client.destroyed) return;
    const upstream = connect({ host: v.ip, port: t.port });
    const dial = setTimeout(() => upstream.destroy(), limits.connectMs);
    upstream.on("error", () => { if (!client.destroyed) client.end("HTTP/1.1 502 Bad Gateway\r\nConnection: close\r\n\r\n"); });
    upstream.on("connect", () => {
      clearTimeout(dial);
      client.write("HTTP/1.1 200 Connection Established\r\n\r\n");
      if (head?.length) upstream.write(head);
      guard(client, upstream, limits, (why) => log(`cut ${t.host}:${t.port} ${why}`));
      upstream.pipe(client);
      client.pipe(upstream);
      log(`allow ${t.host}:${t.port}`);
    });
    client.on("close", () => { clearTimeout(dial); upstream.destroy(); });
    upstream.on("close", () => client.destroy());
  });

  // A WebSocket upgrade in absolute form has no vetted path here: refused (wss goes through CONNECT).
  server.on("upgrade", (req, socket) => {
    const t = httpTarget(req.url);
    log(`deny http ${shown(t.host ?? t.shown)} upgrade`);
    socket.end("HTTP/1.1 403 Forbidden\r\nConnection: close\r\n\r\n");
  });
  server.on("clientError", (_e, socket) => socket.destroy());
  return server;
}

function args(argv) {
  const out = {};
  for (let i = 0; i < argv.length; i++) {
    if (argv[i] === "--listen") out.listen = argv[++i];
    else throw new Error(`unknown argument ${argv[i]}`);
  }
  return out;
}

if (process.argv[1] && fileURLToPath(import.meta.url) === process.argv[1]) {
  const a = args(process.argv.slice(2));
  const m = /^127\.0\.0\.1:(\d{2,5})$/.exec(String(a.listen ?? "127.0.0.1:43232"));
  if (!m) throw new Error("the proxy listens on 127.0.0.1:<port> only");
  const server = createProxy();
  server.listen(Number(m[1]), "127.0.0.1", () => console.log(`jorah-egress-proxy on 127.0.0.1:${m[1]}; public hosts, ports 80 and 443`));
  for (const sig of ["SIGTERM", "SIGINT"]) process.on(sig, () => { server.close(() => process.exit(0)); setTimeout(() => process.exit(0), 3000).unref(); });
}
