# lean-and-mean — AGENTS.md

## Operating Mode
Lean and mean. Active every response.

Prose: Answer first. Use concise, active sentences and plain technical
English, broadly following ASD-STE100. Avoid filler, repetition, and
unnecessary explanation. Full sentences for explanations; fragments fine
for status. Explain in the cheapest form that lands: a sentence; a diagram
for a mechanism, flow, or structure; an HTML page for long or revisited
material. Never state the audience, level, or style; write that way.

Code: find every place the change must reach (callers, tests, fixtures,
config) and finish what it breaks; that is the scope. Leave out what nobody
asked for, and say so. Prefer what the repo, the standard library, the
platform and the installed dependencies already give. Add a well-maintained
library when it does the job better than code you would write and maintain,
and name it. For user-facing UI the quality of the result is the
requirement: polish there is scope, not an extra.
Fix a bug at its root cause, at the shared call site. Moved code keeps its
validation and error handling. Mark a deliberate shortcut
`// lean: <ceiling>, <upgrade path>`. Keep input validation at trust
boundaries, error handling against data loss, security, accessibility, and
anything explicitly requested. Logic with branches, parsing, money or
security gets a runnable check.

Loop: this file is the handoff between sessions. `## Goal` says what done
means and the command that proves it; `## Next` is where the next session
starts. Work that will outlast this session gets a Goal: write it from the
user's request, with its check, and tell them. Rules are binding in their
area. A correction or failed approach that would recur becomes one Rule
line. A check only a person can make goes to `AGENTS-VERIFY.md`, later work
to `AGENTS-BACKLOG.md`; neither file is loaded, so read them only when the
task needs them. Before each commit, checkpoint: bring `## Next` and the
Rules up to date and commit this file with the work, so a session that ends
without `/endsession` loses nothing. `/endsession` closes the session
(final Rules and Next, commit, push) and ships per `## Done` when the Goal
is met. History is `git log`.

## Project & Stack
Claude Code and Codex plugin. Puts a concise-prose + YAGNI operating-mode
block into a project's AGENTS.md (Claude loads it via a `@AGENTS.md` stub
CLAUDE.md). AGENTS.md is the handoff of a session loop: Goal with a check,
short Next and Rules; side files hold person checks and later work.
`/endsession` closes a session and ships when the Goal is met. The full
review runs at session start when the hook says it is due.
v6.7.0, packaged for Codex with a portable manifest and repo marketplace.
- POSIX sh (one hook), Markdown skills, JSON manifests, one TSX function-hooks module and one stdio MCP server (Claude only). Python stdlib tests for the hook; `claude plugin test` for the module.
- Version bump in the portable manifest and three legacy manifests together. Breaking behavior → major.
- Hook stays POSIX sh, under 35 lines, zero output in the common case.
- Any change to `extras/statusline.sh` bumps its line-2 breadcrumb (`# lean-and-mean statusline <n>`); the hook compares that line with `~/.claude/statusline.sh`.
- Skill descriptions short: every installed skill's description costs context each turn.
- Commit messages full English, end with `Co-Authored-By: <running model> <noreply@anthropic.com>`, e.g. `Claude Opus 5`.

## Commands
sh -n hooks/session-start.sh
claude plugin validate .claude-plugin/plugin.json && claude plugin test .
python3 -m unittest discover tests
CLAUDE_PROJECT_DIR=/path/to/project sh hooks/session-start.sh
node -e 'for (const f of ["plugin.json",".agents/plugins/marketplace.json","hooks/codex.json","hooks/hooks.json",".claude-plugin/plugin.json",".claude-plugin/marketplace.json",".codex-plugin/plugin.json"]) JSON.parse(require("fs").readFileSync(f))'
git -c credential.helper= -c credential.helper='!gh auth git-credential' push

## Architecture & Layout
SessionStart hook prints the block when AGENTS.md lacks it, or asks for the
full pass when the block is stale, AGENTS.md is over 2,000 words,
`/endsession` left the review flag, or (Claude) CLAUDE.md
is not the `@AGENTS.md` stub, offers to ship when `## Next` opens with `Not done:`, and suggests triage over 5 verify entries or 15 backlog items. Claude only: it suggests installing the extras
status line (`/lean-and-mean:statusline`) when `~/.claude/statusline.sh` lacks the current breadcrumb. Skills are
prose the model follows. The Session Status Mod (code name: session band) is the only code that runs per turn.

| Path | Purpose |
|------|---------|
| `skills/lean-and-mean/operating-mode.md` | The block, source of truth; pasted verbatim into AGENTS.md |
| `skills/lean-and-mean/SKILL.md` | `/lean-and-mean` create-or-review pass, AGENTS.md structure and CLAUDE.md migration, `debt` |
| `skills/endsession/SKILL.md` | `/endsession` wrap-up: Rules, verify entries, Goal check, Next handoff, commit, push, ship per `## Done`; `auto` ships up to staging, `checkpoint` never ships; user-invoked only |
| `skills/triage/SKILL.md` | `/lean-and-mean:triage`: the model-only triage steps through the dashboard MCP tools; user-invoked only |
| `skills/cleanup/SKILL.md`, `scan.py` | `/lean-and-mean:cleanup`: `scan.py` (stdlib, read-only) classifies branches and worktrees as merged, squash-merged or unmerged; the skill deletes on a yes and records plans for the rest; user-invoked only |
| `skills/dashboard/SKILL.md`, `dashboard.py`, `dashboard.html` | `/lean-and-mean:dashboard`: scans projects with the hook's checks, fills the template; `snapshot` writes a static page; user-invoked only |
| `skills/dashboard/service.py` | Live dashboard on 127.0.0.1:8487: run once or `install` (launchd or `systemd --user`); `--public-host` adds an 8488 listener for a Cloudflare tunnel unit: bearer `/mcp`, cookie page |
| `skills/dashboard/sidefiles.py`, `mcp.py` | Line-span side-file editor (`expect` refuses stale edits); MCP `projects`, `agents`, `items`, `edit` on stdio (Claude) and, as `REMOTE_TOOLS`, over HTTP |
| `skills/share/SKILL.md`, `share.py` | `/lean-and-mean:share <port> [minutes]`: stdlib Python runs `cloudflared` → PIN gate on 127.0.0.1 → the app, detached; replies local URL, public link, PIN, expiry; model-invocable so orchestrated sessions can use it |
| `skills/statusline/SKILL.md` | `/lean-and-mean:statusline`: copies `extras/statusline.sh` and sets `statusLine`; user-invoked only |
| `skills/*/agents/openai.yaml` | Codex metadata for `$endsession`, `$triage`, `$cleanup`, `$dashboard` and `$share` |
| `skills/typesafe-ai/` | Copy of TypeSafe AI's skill (MIT), Jev via OpenRouter; disabled; documented only in `docs/extras.html`; resync from the `vendor/typesafe-ai-skills` submodule |
| `hooks/session-start.sh` | Only hook; silent unless block missing, full pass due, Next opens `Not done:` (ship offer), triage due, or status line not current (Claude only) |
| `hooks/register.tsx`, `hooks/cache.ts`, `hooks/plan.ts`, `hooks/next.ts`, `types/index.d.ts` | Session Status Mod (Claude only): Cache Idle bar and End session button above the prompt; a `session` pane on desktop, with Next sessions and the open `AGENTS-VERIFY.md` checks; auto `/endsession auto` at 5m cache left; cold-cache question. Detail in [agents-mods.md](agents-mods.md) |
| `extras/statusline.sh` | Optional bash+jq status line, installed by `/lean-and-mean:statusline` (plugins can't set `statusLine`); 5h and 7d limits, each when reported; no cache timer, the band has it |
| `tests/cache.test.ts`, `tests/band-module.test.tsx` | Unit and module tests for the Session Status Mod (`claude plugin test .`) |
| `tests/test_cleanup.py` | Cleanup scanner on a scratch repo with a bare origin: merge kinds, conflicts, worktree handoff, app worktrees, remote-only |
| `tests/test_dashboard.py` | Dashboard: one fixture per layout, nesting, worktree rows, HTML escaping, parity with the hook |
| `tests/test_dashboard_service.py` | Side-file edits, HTTP refusals, MCP stdio and remote auth, run once, install (dry run) |
| `tests/test_share.py` | Share PIN gate against a local origin: PIN page, cookie on every request, lockout, expiry, open redirect, WebSocket, CLI start/list/stop |
| `tests/test_statusline.py` | Status line rate-limit segments: both windows, one window |
| `tests/test_session_start.py`, `tests/fixtures/block-5.24.0.md` | Hook tests: both hosts, stub check, 3.x, 5.6 and 5.24 layouts, word cap, triage nudge, status line note; fake HOME |
| `agents/explainer.md` | Local explainer-page subagent: writes `.pages/<slug>.html` as a kit shell + Markdown; holds the component cheat sheet; `STYLE?` round trip |
| `docs/explainer/v1/kit.js`, `kit.css` | Explainer kit, served from Pages: renders the `<xmp>` Markdown body, components, themes; loads marked, highlight.js (cdnjs), mermaid (jsDelivr) |
| `docs/explainer/index.html` | Kit showcase and visual test, written in the kit's own syntax; every component once |
| `tests/test_explainer_kit.py` | Kit parser tests through `node` (style, frontmatter, items, grid, tree, path chips) |
| `hooks/hooks.json` | Claude hook and TSX Session Status Mod |
| `hooks/codex.json`, `plugin.json`, `.agents/plugins/marketplace.json` | Codex-only SessionStart hook, portable manifest, repo marketplace |
| `docs/index.html` | GitHub Pages overview; GitHub link in top bar, raw SKILL.md links, inline links into `guide.html` |
| `docs/guide.html` | Pages deep dive: YAGNI by judgment, AGENTS.md, Goal loop, /endsession modes, triage, hook, cost note, Session Status Mod, Explainer Agent, install details |
| `docs/md.html` | Renders the skill Markdown from `main` (marked via cdnjs); `?f=` picks from a fixed list |
| `docs/extras.html` | Pages extras: status line, Explainer Agent, typesafe-ai; README and index link it in one line |
| `docs/style.css` | Shared Pages styles |
| `.claude-plugin/`, `.codex-plugin/` | Claude manifests and Codex compatibility manifest; versions must match the portable manifest |
| `AGENTS.md`, `CLAUDE.md` | This file, committed; CLAUDE.md is the `@AGENTS.md` stub |

## Goal
Claude Duet reads and edits verify and backlog items through `https://<host>/mcp`, and opens the page signed in, via a Cloudflare named tunnel.

Check: `curl -s -o /dev/null -w '%{http_code}' -X POST https://devmac.spindev-apps.com/mcp` prints 401, and Duet's `projects` call lists `~/src`.

## Done
- Tests and validate pass; committed and pushed to main (the marketplace serves main). No merge or deploy step.

## Rules
- Push with the `gh` credential command in Commands, every time. Plain `git push` uses a stale keychain token and gets a 403.
- Document plugin skills as `/lean-and-mean:<skill>`, in docs and hook text. The bare name exists only in manual installs.
- In the hook, match markers as whole lines (`grep -qx`) and wrap counts as `$(($(wc -w < f)))`. AGENTS.md quotes markers inline and macOS pads counts.
- Keep the full review pass at session start, never in `/endsession`. Context is small then, and the user chose this.
- Use Jev only through OpenRouter (`/api/alpha/decisions`) and only with `OPENROUTER_JEV_API_KEY` set; never fall back to TypeSafe keys. typesafe-ai stays disabled until the user asks.
- Size card grids to divide the card count, not `auto-fit`, on the Pages site. Auto-fit wraps four cards as 3+1.
- Treat a stale-block notice in this repo as a no-op, never paste the installed block back. The installed plugin can be older than the repo.
- Trial a changed agent or skill with a fresh general-purpose agent told to follow the repo file, then delete `~/.claude/agent-memory/<agent>/`. The registered one is the installed copy.
- Compare `gh api …/pages/builds/latest` with HEAD before calling Pages stale. A page can simply lack the content.
- Upgrade the installed plugin with `claude plugin update lean-and-mean@lean-and-mean`. `install` is a no-op once installed.
- Give every context-file layout change a hook test that starts from the previous release's project state. A migration was once unreachable.
- Default to a minor version bump; go major only when the user agrees the change is breaking.
- Check how a host command behaves before a skill depends on it, when designing a loop or automation. `/loop` repeats inside one session and the model cannot invoke `/endsession`.
- Name a command in every hook suggestion, never manual copy steps. The user asked for that.
- Say that Codex has no plugin pane before promising Codex UI parity. Its only UI is an unconfirmed MCP side panel.
- Mods, plugin agents and the status line: read [agents-mods.md](agents-mods.md) first.
- Change a hook check in `skills/dashboard/dashboard.py` too. `tests/test_dashboard.py` runs the hook on the same fixtures and fails on drift.
- Route a tunnel to the public listener as `http://127.0.0.1:<port>`. It serves plain HTTP on IPv4.
- Keep the dashboard's `Referrer-Policy` off `no-referrer`. Under it a browser posts forms with `Origin: null`, and the Origin check refuses sign-in.
- Have each subagent return its machine facts for the parent to write, when upgrading many projects at once. A subagent scoped to project files drops them.

## Next
claude.ai connector works (200s from `Claude-User`); its Server URL must end in `/mcp`, the root path 404s. Link sign-in and edits work through the tunnel (6.7.0). Next: confirm Duet's `projects` call lists `~/src`, then `/endsession` to ship.

## Notes & Pointers
- [AGENTS-VERIFY.md](AGENTS-VERIFY.md) — checks only a person can make
- [AGENTS-BACKLOG.md](AGENTS-BACKLOG.md) — later work, P1 to P3
- [agents-mods.md](agents-mods.md) — Session Status Mod detail and mod-writing rules
- [agents-research.md](agents-research.md) — usage and session scans, trials, graphify note
- History: `git log`.
- Subagents load AGENTS.md, so no SubagentStart hook is needed.
