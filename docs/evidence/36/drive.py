#!/usr/bin/env python3
# Issue #36 jorah-dev driver: send one chat.send turn to a session, wait for it to settle, print a summary.
# Prints roles, short text heads of our own probe turns and usage numbers; never config or secrets.
import json, subprocess, sys, time
OC = ["openclaw", "--profile", "jorah-dev"]
def call(method, params, timeout=60000):
    r = subprocess.run(OC + ["gateway", "call", method, "--params", json.dumps(params), "--json", "--timeout", str(timeout)], capture_output=True, text=True)
    out = r.stdout[r.stdout.find("{"):] if "{" in r.stdout else r.stdout
    try: return json.loads(out)
    except Exception: return {"_raw": (r.stdout + r.stderr)[-300:]}
def text(m):
    c = m.get("content"); return c if isinstance(c, str) else " ".join(p.get("text", "") for p in (c or []) if isinstance(p, dict))
def hist(key, n=40):
    return call("chat.history", {"sessionKey": key, "limit": n})
def show(key, since):
    d = hist(key); ms = d.get("messages", [])
    si = d.get("sessionInfo") or {}
    print(f"  [{key}] total={d.get('totalMessages')} sessionTokens={si.get('totalTokens')}")
    for m in ms:
        seq = (m.get("__openclaw") or {}).get("seq", 0)
        if seq <= since: continue
        u = m.get("usage") or {}
        cu = u.get("contextUsage") or {}
        print(f"   seq={seq} {m.get('role')}/{m.get('customType') or m.get('stopReason') or ''} {text(m)[:110]!r} prompt={cu.get('promptTokens')} out={u.get('output')}")
    return max([(m.get("__openclaw") or {}).get("seq", 0) for m in ms] or [0])
def lastseq(key):
    ms = hist(key).get("messages", []); return max([(m.get("__openclaw") or {}).get("seq", 0) for m in ms] or [0])
if __name__ == "__main__":
    key, msg, tag = sys.argv[1], sys.argv[2], sys.argv[3]
    watch = sys.argv[4:] or [key]
    before = {k: lastseq(k) for k in watch}
    t0 = time.time()
    print("send", call("chat.send", {"sessionKey": key, "message": msg, "idempotencyKey": tag}))
    for _ in range(40):
        time.sleep(6)
        ms = hist(key, 4).get("messages", [])
        if ms and ms[-1].get("role") != "user" and (ms[-1].get("__openclaw") or {}).get("seq", 0) > before[key]: break
    print(f"settled after {time.time()-t0:.0f}s")
    for k in watch: show(k, before[k])
