---
name: dashboard
description: Live local dashboard of every project's AGENTS.md, with verify and backlog editing; run once or install as a service. User-invoked only.
disable-model-invocation: true
license: MIT
---

# Dashboard — index the projects, triage them in place

Codex invokes it as `$dashboard`. Arguments: folders that hold the projects
(default: the parent of the current project), then optionally `install`,
`public <host> <tunnel>`, `loop on|off <project>`, `uninstall`, `stop` or `snapshot`. It needs only Python 3.9 and git.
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
- `loop on <project>` → print `S loop-on <project> [--runs N] [--hours H]` for
  the user to run in a terminal; never turn it on yourself. Say first that
  anyone with the remote token can then start Claude runs in that project, and
  pick the task: their `edit` tool can add the P1 backlog item a run takes.
  `loop off <project>` → `S loop-off <project>`, which also stops a running loop.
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

Each project takes a mark on the page: Forefront, Back burner or none, kept in
`~/.config/lean-and-mean/focus.json`. The `projects` tool returns it as `focus`:
work on `forefront` first and leave `back_burner` alone unless the user names
one. Only the user sets marks. **Now** shows running loops and open sessions.

Claude also gets the same edits as MCP tools (`projects`, `agents`, `items`,
`edit`); the triage skill uses them. Remote, `project` takes a scanned path or
folder name, `open_dashboard` returns a single-use sign-in link for a
browser tab, valid 5 minutes, and `sessions` lists open Claude sessions with
their cache state. Do not message one with `start_fresh`: start a new session.

## Agent loop

Remote tools `loop_start`, `loop_status` and `loop_stop` take a project name and
nothing else; the page also starts and stops a loop that is on. A loop starts `claude -p` in a new worktree from origin's
default branch, does `## Next` or the top P1 backlog item, resumes that session
with `/lean-and-mean:endsession auto`, then starts the next run. Work that did
not land keeps its worktree, and the next run or start goes on there; once its
pull request is merged, also by hand (asked through `gh`), the next start is fresh. It stops on a
question, a failed check or run, `Not done:`, no work, a run without a commit,
10 runs or 8 hours, or 90% of any plan window. `loop_status` gives the reason,
what the running step does now, and time, tokens and list price for the last
runs, in total and per merged pull request.

- It needs the claude.ai plan login. Runs get no API credentials; one that
  reports an API key or extra usage is interrupted at once.
- Runs use auto mode with nobody to answer: what would prompt is denied and
  listed under `denied`. They load no MCP servers.
- Runs land on the default branch only as far as `## Done` says: name the merge
  there (a pull request, or a command).
