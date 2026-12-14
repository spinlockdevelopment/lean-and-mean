---
name: share
description: Share a localhost server as a short-lived public Cloudflare link behind a PIN. Use when a local server should be seen from another device or session, or the user asks to share or expose localhost.
license: MIT
---

# Share — localhost behind a PIN on a public link

Codex invokes it as `$share`. `share.py` (stdlib Python, needs `cloudflared`)
runs `cloudflared → PIN gate on 127.0.0.1 → the app`. Every request needs the
PIN cookie. Ten wrong PINs, the time limit or `stop` end the share.

1. Find the port: the one you just started, the one the user names, or
   `lsof -nP -iTCP -sTCP:LISTEN` and pick the dev server. Nothing listening →
   start the app first.
2. `python3 <this skill's folder>/share.py start <port> [--minutes N]`
   (default 60, max 720; the user's time limit wins). It returns at once with
   one JSON line; the share runs detached. A live share on that port is
   reused (`"reused": true`): same PIN and expiry, `--minutes` ignored.
3. Reply with these four lines, values pasted as given:
   - Local: `local`
   - Public: `public`
   - PIN: `pin`
   - Expires: `expires`
4. `share.py list` shows live shares (JSON); `share.py stop <port>` ends
   one. Stop only a port you shared; `all` only when the user asks. To
   rotate the PIN or change the time: stop, then start.

`error` in the output → report it and stop. Never put the PIN in a URL,
commit, or file in the repo. Do not share a server that holds real secrets or
production data. Dev servers that check the Host header see
`localhost:<port>`; WebSocket upgrades pass through.

State and logs: `~/.cache/lean-and-mean/share/<port>.json` (mode 600).
