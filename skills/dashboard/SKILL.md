---
name: dashboard
description: Live local dashboard of every project's AGENTS.md, with verify and backlog editing; run once or install as a service. User-invoked only.
disable-model-invocation: true
license: MIT
---

# Dashboard — index the projects, triage them in place

Codex invokes it as `$dashboard`. Arguments: folders that hold the projects
(default: the parent of the current project), then optionally `install`,
`public <host> <tunnel>`, `uninstall`, `stop` or `snapshot`. It needs only Python 3.9 and git.
`S` is `python3 <this skill's folder>/service.py`.

- No keyword → `S start --open <folders>`. A detached server on
  `http://127.0.0.1:8487/` runs until `S stop` or logout; if one already
  answers, it opens that one.
- `install` → `S install <folders>`: launchd (macOS) or `systemd --user`
  (Linux) keeps it running across logins. It copies its files out of the
  plugin, so after a plugin update run `install` again. Windows: run once only.
- `public <host> <tunnel>` → `S install <folders> --public-host <host> --tunnel
  <tunnel>`: also serves the MCP tools and the page to a Cloudflare named
  tunnel. Needs `cloudflared tunnel login`, `cloudflared tunnel create
  <tunnel>` and `cloudflared tunnel route dns <tunnel> <host>` first (the last
  two change the user's Cloudflare account: ask). Later plain `install` runs
  keep it; `S install <folders> --no-public` ends it. Connector: URL
  `https://<host>/mcp`, header `Authorization: Bearer <token>`; the token sits
  in `~/.config/lean-and-mean/remote-token` (`S token --rotate` replaces it).
  Never print the token: give `pbcopy < <file>`.
- `uninstall` → `S uninstall`. `stop` → `S stop`.
- `snapshot` → `python3 <this skill's folder>/dashboard.py --open <folders>`:
  the old read-only page in `~/.cache/lean-and-mean/dashboard.html`.

Report the URL and one line from the page's counts. On the page each check
takes Pass, Fail (adds a `- P1 —` backlog line with what you saw), Drop or
Edit; each backlog item takes a priority, up, down, Edit or Delete; Undo
follows a removal. Edits write `AGENTS-VERIFY.md` and `AGENTS-BACKLOG.md`
directly, keep every other line, refuse an item that changed on disk, and are
never committed. The server holds text from every project: it listens on
127.0.0.1, and only `public` puts it behind a tunnel, where everything but
`/login` and `/healthz` needs the token or its session. Never share it any other way.

Claude also gets the same edits as MCP tools (`projects`, `agents`, `items`,
`edit`); the triage skill uses them. Remote, `project` takes a scanned path or
folder name, and `open_dashboard` returns a single-use sign-in link for a
browser tab, valid 5 minutes.
