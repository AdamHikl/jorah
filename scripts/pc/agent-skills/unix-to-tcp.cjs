// Preload for playwright-cli inside a coding job's box (issue #40, ADR 0018).
// Claude Code's sandbox refuses AF_UNIX sockets (seccomp), and playwright-cli talks to its daemon
// over <dir>/<name>.sock. This maps every *.sock listen and connect to 127.0.0.1:<port>, with
// the port taken from the path's hash, inside the box's own network namespace (never the host's).
// The daemon checks its socket file with stat().isSocket() and quits when it disappears, so
// listen() leaves a marker file at the path and stat() reports a marker as a socket.
// Loaded by bin/playwright-cli through NODE_OPTIONS=--require. Node stdlib only.
'use strict';
const net = require('net');
const fs = require('fs');
const crypto = require('crypto');

const MARK = 'jorah-unix-to-tcp\n';
const isSock = (p) => typeof p === 'string' && p.endsWith('.sock');
const portOf = (p) => 30000 + (crypto.createHash('sha1').update(p).digest().readUInt32BE(0) % 20000);
const pathArg = (a) => (isSock(a) ? a : a && typeof a === 'object' && isSock(a.path) ? a.path : null);

function isMarker(p) {
  try {
    const fd = fs.openSync(p, 'r');
    try {
      const buf = Buffer.alloc(MARK.length);
      return fs.readSync(fd, buf, 0, buf.length, 0) === buf.length && buf.toString() === MARK;
    } finally {
      fs.closeSync(fd);
    }
  } catch {
    return false;
  }
}

function asSocket(st, p) {
  if (st && st.isFile() && isSock(String(p)) && isMarker(String(p))) {
    st.isSocket = () => true;
    st.isFile = () => false;
  }
  return st;
}

const realListen = net.Server.prototype.listen;
net.Server.prototype.listen = function listen(...args) {
  const p = pathArg(args[0]);
  if (!p) return realListen.apply(this, args);
  const cb = args.find((a) => typeof a === 'function');
  this.once('listening', () => {
    fs.writeFileSync(p, MARK, { mode: 0o600 });
    this.once('close', () => { if (isMarker(p)) fs.rmSync(p, { force: true }); });
  });
  return cb ? realListen.call(this, portOf(p), '127.0.0.1', cb) : realListen.call(this, portOf(p), '127.0.0.1');
};

const realConnect = net.Socket.prototype.connect;
net.Socket.prototype.connect = function connect(...args) {
  // net.connect/createConnection normalise to ([options, cb]) before calling this.
  const first = Array.isArray(args[0]) ? args[0][0] : args[0];
  const p = pathArg(first);
  if (!p) return realConnect.apply(this, args);
  const cb = (Array.isArray(args[0]) ? args[0] : args).find((a) => typeof a === 'function');
  const opts = { port: portOf(p), host: '127.0.0.1' };
  return cb ? realConnect.call(this, opts, cb) : realConnect.call(this, opts);
};

const realStat = fs.promises.stat;
fs.promises.stat = async function stat(p, ...rest) { return asSocket(await realStat.call(this, p, ...rest), p); };
const realLstat = fs.promises.lstat;
fs.promises.lstat = async function lstat(p, ...rest) { return asSocket(await realLstat.call(this, p, ...rest), p); };
const realStatSync = fs.statSync;
fs.statSync = function statSync(p, ...rest) { return asSocket(realStatSync.call(this, p, ...rest), p); };
const realLstatSync = fs.lstatSync;
fs.lstatSync = function lstatSync(p, ...rest) { return asSocket(realLstatSync.call(this, p, ...rest), p); };

module.exports = { portOf, isMarker };
