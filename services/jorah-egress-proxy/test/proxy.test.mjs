// The egress proxy, with real sockets on loopback. Name lookups and the upstream connection are
// stand-ins, so nothing leaves this machine: "upstream" is a local echo or http server.

import { test, after } from "node:test";
import assert from "node:assert/strict";
import http from "node:http";
import net from "node:net";
import { checkHost, connectTarget, createProxy, httpTarget, LIMITS, privateAddress, v6Bytes } from "../proxy.mjs";

const PUBLIC = "93.184.216.34";
const servers = [];
after(() => { for (const s of servers) s.close(); });
function listen(server) {
  servers.push(server);
  return new Promise((ok) => server.listen(0, "127.0.0.1", () => ok(server.address().port)));
}

const echoPort = await listen(net.createServer((s) => s.pipe(s)));
const webPort = await listen(http.createServer((req, res) => {
  res.writeHead(200, { "content-type": "text/plain", "x-seen-host": req.headers.host ?? "", "x-seen-pa": req.headers["proxy-authorization"] ?? "" });
  res.end(`path=${req.url}`);
}));

async function proxy({ lookup = async () => [{ address: PUBLIC, family: 4 }], limits = LIMITS, upstream = echoPort } = {}) {
  const lines = [];
  const connected = [];
  const looked = [];
  const p = createProxy({
    log: (l) => lines.push(l), limits,
    lookup: async (h) => { looked.push(h); return lookup(h); },
    connect: (o) => { connected.push(o); return net.connect({ host: "127.0.0.1", port: upstream }); },
  });
  return { port: await listen(p), lines, connected, looked };
}

function connectThrough(port, target) {
  return new Promise((ok, fail) => {
    const s = net.connect(port, "127.0.0.1", () => s.write(`CONNECT ${target} HTTP/1.1\r\nHost: ${target}\r\n\r\n`));
    let buf = "";
    s.on("data", function first(d) {
      buf += d.toString();
      if (!buf.includes("\r\n\r\n")) return;
      s.off("data", first);
      ok({ status: buf.split("\r\n")[0], socket: s });
    });
    s.on("error", fail);
    s.on("end", () => ok({ status: buf.split("\r\n")[0] || "closed", socket: s }));
  });
}

test("public and private addresses, IPv4", () => {
  for (const ip of ["93.184.216.34", "1.1.1.1", "8.8.8.8", "172.32.0.1", "100.128.0.1", "198.20.0.1", "192.0.1.1"]) assert.equal(privateAddress(ip), false, ip);
  for (const ip of ["0.0.0.0", "10.1.2.3", "127.0.0.1", "127.255.255.254", "100.64.0.1", "100.100.100.100", "169.254.169.254",
    "172.16.0.1", "172.31.255.255", "192.168.1.1", "192.0.0.1", "192.0.2.1", "198.18.0.1", "198.51.100.7", "203.0.113.9",
    "224.0.0.1", "239.255.255.250", "240.0.0.1", "255.255.255.255", "10.255.255.254"]) assert.equal(privateAddress(ip), true, ip);
});

test("non-canonical IPv4 and junk count as private", () => {
  for (const ip of ["2130706433", "0177.0.0.1", "0x7f.0.0.1", "127.1", "127.0.1", "01.1.1.1", "1.1.1.256", "1.1.1", "", "localhost", "::g", "1.1.1.1.1"]) {
    assert.equal(privateAddress(ip), true, ip);
  }
});

test("IPv6 parsing", () => {
  assert.deepEqual(v6Bytes("::1"), [...Array(15).fill(0), 1]);
  assert.deepEqual(v6Bytes("::ffff:127.0.0.1"), [...Array(10).fill(0), 255, 255, 127, 0, 0, 1]);
  assert.deepEqual(v6Bytes("2606:2800:220:1:248:1893:25c8:1946").slice(0, 4), [0x26, 0x06, 0x28, 0x00]);
  for (const bad of ["1::2::3", "12345::", "1:2:3:4:5:6:7:8:9", "1:2:3:4:5:6:7", "fe80::1%eth0", "::ffff:1.2.3", "g::1", ":::"]) assert.equal(v6Bytes(bad), null, bad);
});

test("public and private addresses, IPv6, mapped and NAT64 included", () => {
  for (const ip of ["2606:2800:220:1:248:1893:25c8:1946", "2a00:1450:4001:80b::200e", "2001:4860:4860::8888", "::ffff:93.184.216.34", "::ffff:5db8:d822"]) {
    assert.equal(privateAddress(ip), false, ip);
  }
  for (const ip of ["::", "::1", "0:0:0:0:0:0:0:1", "::ffff:127.0.0.1", "::ffff:7f00:1", "::ffff:10.0.0.1", "::ffff:169.254.169.254", "::127.0.0.1",
    "fc00::1", "fd12:3456::1", "fe80::1", "febf::1", "fec0::1", "ff02::1", "64:ff9b::7f00:1", "64:ff9b::93.184.216.34", "64:ff9b:1::1",
    "100::1", "2001:db8::1", "2001::1", "2001:0:4136:e378:8000:63bf:3fff:fdd2", "2002:7f00:1::1", "2002:5db8:d822::1", "fe80::1%eth0",
    "4000::1", "::ffff:0:7f00:1"]) {
    assert.equal(privateAddress(ip), true, ip);
  }
});

test("host names: local names and numeric forms are refused", () => {
  assert.deepEqual(checkHost("Registry.NPMjs.org."), { host: "registry.npmjs.org" });
  assert.deepEqual(checkHost("93.184.216.34"), { host: "93.184.216.34", literal: true });
  assert.deepEqual(checkHost("[2606:2800:220:1:248:1893:25c8:1946]"), { host: "2606:2800:220:1:248:1893:25c8:1946", literal: true });
  for (const h of ["localhost", "foo.localhost", "printer.local", "db.internal", "rocket.tail1574a5.ts.net", "nas.home.arpa", "intranet", "x.onion",
    "2130706433", "0177.0.0.1", "0x7f000001", "0x7f.1", "127.1", "127.0.0.1", "10.0.0.1", "[::1]", "[::ffff:127.0.0.1]", "[fe80::1%25eth0]",
    "-bad.example", "a..b", "a_b.example", "x".repeat(64) + ".com", "", "user@host.example"]) {
    assert.ok(checkHost(h).refuse, h);
  }
});

test("CONNECT and http targets", () => {
  assert.deepEqual(connectTarget("example.com:443"), { host: "example.com", port: 443 });
  assert.deepEqual(connectTarget("example.com:80"), { host: "example.com", port: 80 });
  assert.equal(connectTarget("[2606:2800:220:1:248:1893:25c8:1946]:443").port, 443);
  for (const t of ["example.com:22", "example.com:8443", "example.com", "example.com:443/x", "user@example.com:443", "[::1]:443", "127.0.0.1:43181",
    "localhost:443", "0177.0.0.1:443", "2130706433:443", "example.com:0443x"]) {
    assert.ok(connectTarget(t).refuse, t);
  }
  assert.deepEqual(httpTarget("http://example.com/a?b=1"), { host: "example.com", port: 80, path: "/a?b=1" });
  // URL() turns these into 127.0.0.1 / 10.0.0.1 first; they are refused all the same.
  for (const u of ["http://2130706433/", "http://0177.0.0.1/", "http://0x7f.1/", "http://[::1]/", "http://example.com:8080/", "https://example.com/",
    "ftp://example.com/", "/relative", "http://u:p@example.com/", "http://localhost/", "http://169.254.169.254/latest/meta-data/"]) {
    assert.ok(httpTarget(u).refuse, u);
  }
});

test("a public host on 443 gets a working tunnel to the vetted address, looked up once", async () => {
  const p = await proxy();
  const { status, socket } = await connectThrough(p.port, "registry.npmjs.org:443");
  assert.match(status, / 200 /);
  socket.write("ping");
  assert.equal(await new Promise((ok) => socket.once("data", (d) => ok(d.toString()))), "ping");
  socket.destroy();
  assert.deepEqual(p.connected, [{ host: PUBLIC, port: 443 }]);
  assert.deepEqual(p.looked, ["registry.npmjs.org"]);
  assert.deepEqual(p.lines, ["allow registry.npmjs.org:443"]);
});

test("refused targets never reach a lookup or a connection", async () => {
  const p = await proxy();
  for (const target of ["example.com:22", "example.com:25", "localhost:443", "[::1]:443", "127.0.0.1:43181", "10.255.255.254:53",
    "2130706433:443", "0x7f.1:443", "rocket.tail1574a5.ts.net:443", "169.254.169.254:80", "example.com", "a b:443"]) {
    const { status, socket } = await connectThrough(p.port, target);
    assert.match(status, /40[03]|^closed$/, target);
    socket.destroy();
  }
  assert.equal(p.connected.length, 0);
  assert.equal(p.looked.length, 0);
});

test("a name that resolves to any private address is refused (DNS rebinding)", async () => {
  for (const addrs of [["127.0.0.1"], ["10.0.0.5"], ["100.100.1.1"], [PUBLIC, "169.254.169.254"], ["::1"], ["fd00::1"], ["::ffff:127.0.0.1"],
    ["64:ff9b::7f00:1"], ["fe80::1"], []]) {
    const p = await proxy({ lookup: async () => addrs.map((address) => ({ address, family: net.isIP(address) })) });
    const { status, socket } = await connectThrough(p.port, "rebind.example:443");
    assert.match(status, / 403 /, addrs.join(","));
    assert.equal(p.connected.length, 0);
    socket.destroy();
  }
  const p = await proxy({ lookup: async () => { throw new Error("ENOTFOUND"); } });
  const { status, socket } = await connectThrough(p.port, "nowhere.example:443");
  assert.match(status, / 403 /);
  socket.destroy();
});

test("a lookup that hangs is cut by the lookup limit", async () => {
  const p = await proxy({ lookup: () => new Promise(() => {}), limits: { ...LIMITS, lookupMs: 50 } });
  const { status, socket } = await connectThrough(p.port, "slow.example:443");
  assert.match(status, / 403 /);
  socket.destroy();
});

test("plain http goes to the vetted address with its Host header and without proxy credentials", async () => {
  const lines = [];
  const asked = [];
  const real = createProxy({
    log: (l) => lines.push(l), lookup: async () => [{ address: PUBLIC, family: 4 }],
    request: (o, cb) => { asked.push(o); return http.request({ ...o, host: "127.0.0.1", port: webPort }, cb); },
  });
  const port = await listen(real);
  const send = (path, headers) => new Promise((ok, fail) => {
    const r = http.request({ host: "127.0.0.1", port, path, headers }, (res) => {
      let body = "";
      res.on("data", (d) => { body += d; });
      res.on("end", () => ok({ status: res.statusCode, body, headers: res.headers }));
    });
    r.on("error", fail);
    r.end();
  });
  const ok = await send("http://example.com/secret-path?q=1", { host: "example.com", "proxy-authorization": "Basic eDp5" });
  assert.equal(ok.status, 200);
  assert.equal(ok.body, "path=/secret-path?q=1");
  assert.equal(ok.headers["x-seen-host"], "example.com");
  assert.equal(ok.headers["x-seen-pa"], "");
  assert.equal(asked[0].host, PUBLIC);
  assert.equal(asked[0].port, 80);
  for (const path of ["http://localhost/secret-path", "http://2130706433/secret-path", "http://example.com:8080/secret-path", "/secret-path"]) {
    assert.equal((await send(path, { host: "example.com" })).status, 403, path);
  }
  assert.equal(asked.length, 1);
  assert.ok(lines.every((l) => !l.includes("secret-path") && !l.includes("q=1")), lines.join("\n"));
});

test("the log names host, port and verdict only", async () => {
  const p = await proxy();
  const { socket } = await connectThrough(p.port, "example.com:22");
  socket.destroy();
  const a = await connectThrough(p.port, "example.com:443");
  a.socket.destroy();
  assert.deepEqual(p.lines, ["deny example.com port 22", "allow example.com:443"]);
});

test("a tunnel over the size limit is cut", async () => {
  const p = await proxy({ limits: { ...LIMITS, maxBytes: 1000 } });
  const { status, socket } = await connectThrough(p.port, "big.example:443");
  assert.match(status, / 200 /);
  const closed = new Promise((ok) => socket.on("close", ok));
  socket.on("data", () => {});
  socket.write(Buffer.alloc(4000));
  await closed;
  assert.ok(p.lines.includes("cut big.example:443 size limit"), p.lines.join("\n"));
});

test("an idle tunnel is closed", async () => {
  const p = await proxy({ limits: { ...LIMITS, idleMs: 50 } });
  const { status, socket } = await connectThrough(p.port, "idle.example:443");
  assert.match(status, / 200 /);
  await new Promise((ok) => socket.on("close", ok));
  assert.ok(p.lines.includes("cut idle.example:443 idle"));
});
