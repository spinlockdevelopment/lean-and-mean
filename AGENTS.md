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
task needs them. `/endsession` checkpoints (Rules, Next, commit, push) and
ships per `## Done` when the Goal is met. History is `git log`.

## Project & Stack
Claude Code and Codex plugin. Puts a concise-prose + YAGNI operating-mode
block into a project's AGENTS.md (Claude loads it via a `@AGENTS.md` stub
CLAUDE.md) so it runs natively. AGENTS.md is the handoff between sessions of
a loop: `## Goal` with a check command, a short `## Next`, short Rules; checks
for a person and later work sit in unloaded side files. `/endsession`
checkpoints (Rules, Next, commit, push, PR if needed), ships when the Goal is
met, then hard-stops. Full AGENTS.md review runs at next session start when
the hook says it is due.
v6.0.0 (draft on branch `6.0.0-draft`), packaged for Codex with a portable manifest and repo marketplace.
- POSIX sh (one hook), Markdown skills, JSON manifests, one TSX function-hooks module (Claude only). Python stdlib tests for the hook; `claude plugin test` for the module.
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
| `skills/endsession/SKILL.md` | `/endsession` light hard-stop wrap-up: Rules, auto-memory promotion, verify entries, Goal check, Next handoff, review flag, commit, push/PR, then ship per `## Done`; `auto` and `checkpoint` never ship; `disable-model-invocation: true` |
| `skills/triage/SKILL.md` | `/lean-and-mean:triage`: clears `AGENTS-VERIFY.md` one check at a time, prunes `AGENTS-BACKLOG.md`; user-invoked only |
| `skills/statusline/SKILL.md` | `/lean-and-mean:statusline`: copies `extras/statusline.sh` and sets `statusLine`; user-invoked only |
| `skills/endsession/agents/openai.yaml`, `skills/triage/agents/openai.yaml` | Codex metadata for `$endsession` and `$triage` |
| `skills/typesafe-ai/` | Copy of TypeSafe AI's skill (MIT, their credit), Jev routed via OpenRouter; disabled (`disable-model-invocation: true`); an extra, documented only in `docs/extras.html`; resync from `vendor/typesafe-ai-skills` submodule |
| `hooks/session-start.sh` | Only hook; silent unless block missing, full pass due, Next opens `Not done:` (ship offer), triage due, or status line not current (Claude only) |
| `hooks/register.tsx`, `hooks/cache.ts`, `hooks/plan.ts`, `hooks/next.ts`, `types/index.d.ts` | Session Status Mod, code name session band (Claude only): `Cache Idle [***---] 21m` bar counting idle minutes up to 60 then `cold` (green <30m, yellow <45m, orange <50m, red; blue centered `BUSY` while a main-loop turn runs) and End session button above the prompt, in a `session` pane on desktop (opened at start or desktop attach; project folder, branch and worktree, Context and 5h/weekly limit SVG bars from `session.measure`, Context scaled to 400k autocompact (`COMPACT_AT`; green <80%, red; status line `ctx` the same), Context bar solid for growth since the last prompt, Weekly bar solid for growth today (day baseline in `$.store`) with a `resets in` caption, SVG Cache Idle bar, task list mirrored from `mcp__ccd_turn__update_plan`/`wrap_up`, Next sessions parsed from AGENTS.md `## Next` at each turn end); cacheAt kept per session in `$.store` so restarts keep the timer; auto `/endsession auto` (merges and deploys up to staging, never production) at 5m cache left; cold-cache question on the next prompt (Rehydrate / Clear first / Cancel; dismiss = Cancel); `userConfig.sessionBand` toggles it |
| `extras/statusline.sh` | Optional bash+jq status line, installed by `/lean-and-mean:statusline` (plugins can't set `statusLine`); 5h and 7d limits, each when reported; no cache timer, the band has it |
| `tests/cache.test.ts`, `tests/band-module.test.tsx` | Cache Idle color, bar, two-tone bar, weekly day baseline, reset caption, plan mirror, Next parser and auto-end threshold tests; module tests for band vs desktop pane, pane header and usage meters, mocked-clock auto-end and Cache Idle timer, cold-cache question, and the `sessionBand: false` toggle (`claude plugin test .`) |
| `tests/test_statusline.py` | Status line rate-limit segments: both windows, one window |
| `tests/test_session_start.py`, `tests/fixtures/block-5.24.0.md` | Hook tests: both hosts, stub check, 3.x, 5.6 and 5.24 layouts, word cap, triage nudge, status line note; fake HOME |
| `agents/explainer.md` | Local explainer-page subagent: writes `.pages/<slug>.html` as a kit shell + Markdown; holds the component cheat sheet; `STYLE?` round trip |
| `docs/explainer/v1/kit.js`, `kit.css` | Explainer kit, served from Pages: renders the `<xmp>` Markdown body, components, themes; loads marked, highlight.js (cdnjs), mermaid (jsDelivr) |
| `docs/explainer/index.html` | Kit showcase and visual test, written in the kit's own syntax; every component once |
| `tests/test_explainer_kit.py` | Kit parser tests through `node` (style, frontmatter, items, grid, tree, path chips) |
| `hooks/hooks.json` | Claude hook and TSX Session Status Mod |
| `hooks/codex.json`, `plugin.json`, `.agents/plugins/marketplace.json` | Codex-only SessionStart hook, portable manifest, repo marketplace |
| `docs/index.html` | GitHub Pages overview; GitHub link in top bar, raw SKILL.md links, inline links into `guide.html` |
| `docs/guide.html` | Pages deep dive: YAGNI ladder, AGENTS.md, /endsession, hook, brief cost note, Session Status Mod, Explainer Agent, install details |
| `docs/md.html` | Renders the skill Markdown from `main` (marked via cdnjs); `?f=` picks from a fixed list |
| `docs/extras.html` | Pages extras: status line, Explainer Agent, typesafe-ai; README and index link it in one line |
| `docs/style.css` | Shared Pages styles |
| `.claude-plugin/`, `.codex-plugin/` | Claude manifests and Codex compatibility manifest; versions must match the portable manifest |
| `AGENTS.md`, `CLAUDE.md` | This file, committed; CLAUDE.md is the `@AGENTS.md` stub |

## Done
- Tests and validate pass; committed and pushed to main (the marketplace serves main). No merge or deploy step.

## Rules
- Push with the `gh` credential command in Commands; plain `git push` uses a stale keychain token (403'd three times). A fine-grained PAT needs resource owner `spinlockdevelopment` plus Contents write, and Pages write to enable Pages via API; reading a public repo proves nothing about push rights. 2026-09-17
- Document plugin skills as `/lean-and-mean:<skill>`. Bare `/endsession` only exists for manual installs. 2026-09-15
- In the hook, match markers as whole lines (`grep -qx`) and wrap `wc -l` as `$(($(wc -l < f)))`. AGENTS.md quotes the review flag inline, so a substring match fired falsely; macOS pads the count with spaces. 2026-09-17. The full pass stays at session start (small context, cheap), never in `/endsession`; after it, the model re-reads AGENTS.md, which replaces the copy loaded at start. User chose this over pruning in `/endsession` 2026-10-08.
- On Fable, spawn subagents as fresh agents with `model: opus` or `sonnet` (Sonnet 5.5 via the alias, `effort: medium` in agent files; planner's pick), never `fork`: forks inherit Fable and ignore the override. Fable only when the user asks. Fable output costs 2× Opus, 5× Sonnet. 2026-09-17
- Jev is OpenRouter-only: no `OPENROUTER_JEV_API_KEY` means don't use Jev, never fall back to `TYPESAFE_API_KEY` or `api.typesafe.ai`. typesafe-ai stays disabled (out of the Operating Mode block, `disable-model-invocation: true`) until the user asks to check it again. Jev is on OpenRouter at `/api/alpha/decisions`, absent from `/api/v1/models`: check provider docs before calling a model unavailable. 2026-10-01
- Size card grids to divide the card count (4 cards → 2×2), not `auto-fit`. Auto-fit wrapped four cards to 3+1 on the Pages site. 2026-09-17
- Shell limits: hand the user a `!` command for pushes of third-party routing text and for `git restore` of their changes (auto mode blocks both; retrying wastes turns); `source ~/.zshrc` in the same Bash call after they add an env var (the tool env is snapshotted at session start). 2026-09-28. The Bash tool is zsh: never start a word with `=` (`echo ====` died as a `=cmd` expansion 2026-10-06). Check pages with headless Chrome (`--screenshot`, `--virtual-time-budget`) against a `run_in_background` http.server: the Chrome extension showed an error page for localhost, a `&` server died with its shell, and headless floors the viewport at 500px, so test phone width in a 390px iframe. 2026-10-14
- In this repo the installed plugin can be older than the repo. A stale-block notice from the hook then means: report the pass as a no-op, never paste the installed block back (5.2.0 vs 5.3.0, 2026-10-05). To trial a changed agent, run a fresh general-purpose agent told to follow the repo's `agents/<name>.md`; the registered agent type is the installed copy (5.7.0 explainer vs 5.9.0 repo, 2026-10-27). Delete `~/.claude/agent-memory/<agent>/` after any trial: one saved an invented style that would have skipped `STYLE?` (2026-10-03). Before calling Pages stale, compare `gh api .../pages/builds/latest` with HEAD: the "missing" explainer was simply never on extras.html. 2026-10-27. Upgrade an installed plugin with `claude plugin update lean-and-mean@lean-and-mean`; `install` is a no-op once installed (told the user wrong 2026-10-31).
- Plugin agents can't enforce a folder scope: they ignore `hooks` and `permissionMode`, and `tools` takes names only. Scope by instruction plus omitting Bash. 2026-09-28
- Read x.com posts via `curl -s https://api.fxtwitter.com/<user>/status/<id>`. WebFetch on x.com returns 402. 2026-09-30
- Give every context-file layout change a hook test that starts from the previous release's project state. 4.0.0 nearly shipped with the 3.x migration unreachable behind the block-missing exit; only the advisor caught it. 2026-10-01
- In mods, write `atom({ plugin: '<literal>', key: '<literal>' })` inline, the literal being the owning plugin's name; rename it when porting a mod into this plugin. A shared `const P` and a leftover `session-band` owner both failed `claude plugin validate`. In mod tests, register every engine stand-in (`session.start` answering `{ cwd }`, `turn.start`) before the first `$` call, and give `turn.complete` a `usage` when cache time matters; each omission failed a run. 2026-10-03. `ui.render` is pure: an `update` there gets the hook skipped (blanked the band 2026-10-06); decide per-surface facts from `$.session.surfaces()` in a timer or `session.start`, stub it in tests, and read `e.surface` only to branch the tree. A `$.clock.now()` with no `mock.clock` stand-in skips the whole hook, so read cheap state first and call the clock only when needed; the 55m auto-end fires in any test that advances past it; `tool.call` args are flat on `e` (`e.questions`), not `e.input`; `ui.find` does not match a Text's `key`, so query Text by `text`; `find({ in })` names only a `Client` key, so pick among `findAll` results instead (2026-10-31). Each cost a failed run 2026-10-07. Call models by alias (`model: 'haiku'`), never a pinned id: the user reverted `claude-haiku-5-5` 2026-10-07. A state contract exports only types: `export {}` failed validate; export a real type alias. 2026-10-30 A desktop plugin pane is its own panel, never the app's session rail (the guide claimed the rail); draw desktop graphics with `Svg`, not ASCII (user, 2026-10-30); `$.state` dies with the process, keep what must survive a restart in `$.store`. Look up engine API (`$.fs`, events, mock stand-ins) in the plugin-authoring skill's `types/claude-code.d.ts`; a `find /` for typings hung 120s 2026-10-31. The file is not on disk outside the skill: load `plugin-authoring` via Skill to read it; `find ~/.claude` and `find /` both came up empty 2026-12-09. Anything a render shows lives in an atom, never a module variable (the Cache Idle bar kept counting mid-turn); `turn.start`/`turn.complete` also fire for subagents, so filter on `e.agentId === undefined`. 2026-11-01 `mock.clock` starts at 0, so seed `{ now }` when code skips an unset clock; give every SVG `id` (clipPath, gradient) a per-bar suffix, the pane may inline several Svgs into one document (two bars shared `f`, caught by the advisor). 2026-11-05 Size pane SVGs in percent (`width="100%"`, no viewBox): a pixel width draws at that width, and the desktop stopped stretching bars 2026-12-10. Never name a JSX-scope variable `h`; it hides the JSX factory (`h is not a function`, probe mod 2026-12-10).
- Plugins can't set the main `statusLine` (plugin settings honor only `agent`, `subagentStatusLine`); ship status line scripts in `extras/`, installed by a user-only skill (`/lean-and-mean:statusline`); any hook suggestion names a command, never manual copy steps (the user had asked for the command before, 2026-10-08). It ticks while idle only with `refreshInterval`; cache expiry is `prompt_cache.expires_at` (epoch s). 2026-10-03
- Codex has no plugin pane that reads context, limits, tasks or cache time; its only UI is ChatGPT's MCP `openai/ui` thread side panel, unconfirmed in the Codex app. Say so before promising Codex UI parity (user asked for a Codex Session pane 2026-11-11). 2026-11-11
- Default to a minor version bump; major only when the user agrees the change is breaking. 5.0.0 was called too aggressive for an additive release. 2026-10-03

## Next
User to answer: draft the AGENTS.md redesign as 6.0.0? Proposed 2026-12-10 after a scan of 12 projects and 355 transcripts, nothing changed yet: (1) Next becomes a handoff of about 10 lines, rewritten from scratch at each close; manual checks and questions go in the close summary only, never stored; the backlog moves to a file not loaded every session. (2) Rules become imperatives of about 25 words, no story or date; budget in words, drop on overflow, never merge; machine facts (zsh, browser pane, auto mode) go once in `~/.claude/CLAUDE.md`. (3) The YAGNI ladder becomes one sentence of judgment that allows a maintained library, and UI quality is scope, not an extra; no transcript shows the ladder cited against a UI library, so first A/B one polish prompt with and without the block. Also: size trigger by words not lines (crousevfd is 148 lines, 10.6k words); drop the `confirm: define ## Done` boilerplate (unanswered in 8 of 12 projects). A layout change needs a hook test from the 5.24.0 state.
5.24.0 pushed and installed 2026-12-10 (pane bars fill the pane width again, sized in percent): restart the app, and check every Session pane bar spans the pane, BUSY text centered.
5.23.0 pushed 2026-12-09 (cold-cache question adds Cancel; only Rehydrate sends, a skip drops the prompt): run `claude plugin update lean-and-mean@lean-and-mean`, restart, and check Cancel and a skipped question both show "Not sent". Then the 5.22.0 checks: 5.22.0 pushed and installed 2026-12-07 (Context bar scaled to the user's 400k autocompact, green <80% then red): restart the app, check the pane's Context % (e.g. 42% of 200k shows 21%) and run `/lean-and-mean:statusline` for breadcrumb 4. If `ctx` shows the raw model-window %, the status line JSON lacks `context_window.context_window_size`: find the real field. Then the P1s below (5.21.0 session-management checks still open).
6.0.0 is reserved for the next feature set (user, 2026-10-30); stay on 5.x minors until then.
Pane features from 5.17.0–5.18.1 (two-tone Context/Weekly bars, weekly reset caption, pane header, meters, Next sessions, BUSY bar), still unchecked: check the desktop Session pane: project name (heading size), `⎇ branch` (mono, plus worktree when in one), Context and 5h/Weekly limit bars (absent if `session.measure` brings no `rateLimits` on desktop), Context bar solid for growth since the last prompt with `+N%`, Weekly solid for today's growth and a dim `resets in …` caption (absent if `rateLimits` carry no `resetsAt`), Cache Idle bar counting up from 0m and blue `BUSY` while a reply runs, task list, Next sessions (brief, with P1–P3), primary `⏻ End Session` button. If it still says "waiting for a reply" after a reply finished, `turn.complete` on desktop carries neither usage nor `reason: 'answer'`: debug that first. In the terminal status line (v3 installed 2026-10-31), confirm `5h` and `7d` both show where the plan has both, `7d` alone on Ultra (assumes `rate_limits.seven_day` mirrors `five_hour`). Check the `Cache Idle` block bar in the terminal band. Trial-run the real `@agent-lean-and-mean:explainer` once (delete `~/.claude/agent-memory/explainer/` after). Check `md.html` renders all four skill tabs. Still unverified from 5.7.0: band countdown colors, auto-end at 55m, cold-cache question, `/config` toggle.
- P1 — 5.21.0 session-management fixes (scan 2026-12-01): after `claude plugin update`, check in a protected-main project (crousevfd, RadioCalls-Platform) that an `auto` close puts notes on the open PR's branch or merges the notes-only PR, and that the next start asks to ship a `Not done:` Next. Per project, user adds the allow entries: pacman `Bash(npm run deploy)`; crousevfd its merge and `git push origin main:staging`. crousevfd's per-merge-yes Rule now yields to `/endsession`; drop it there if the user agrees.
- P1 — user to choose Codex session info: a `$session` status skill (text, works today) or an MCP `openai/ui` thread side panel (project, branch, Next, End Session; no bars; test that Codex shows it first).
- P2 — pane header shows the full Windows path (`C:\…\fusion`): `base()` in `hooks/register.tsx` splits only on `/`; split on `/` and `\`.
- P2 — decide on `/lean-and-mean debt`: keep or drop (see `.pages/lean-debt.html`; the `// lean:` marker rule stays either way).
- P2 — compress Rules with the user, carefully (the mods rule is ~10 lines); no merges without asking.
- P3 — confirm: rename the terminal band's `end session` button to `End Session` to match the pane.
- P3 — decide whether the Pages site moves to the explainer kit: `.pages/compare.html` (serve the repo root) shows each page beside the explainer stand-in's version, about half the bytes with more diagrams; 2026-10-27.
- P3 — confirm: append `rate_limits.five_hour.used_percentage` with a timestamp to a log in `extras/statusline.sh`, so plan-limit questions get measured numbers. Only usage-scan candidate worth adding.

## Notes & Pointers
- History: `git log`.
- Subagents load AGENTS.md (checked 2026-10-03), so no SubagentStart hook is needed.
- explainer stand-in trial 2026-10-05 (session band page): good page, facts checked against code; its reply added an off-topic false claim, so the reply is now path + diagrams only.
- Usage scan 2026-10-03: logs from 2026-09-03 only, no rate-limit % recorded anywhere. On Max 5x, ≤10 of 39 5h windows and ≤1 week (all Sep 4–9) would have capped; none since Sep 10. Feature scan of 2,672 prompts: nothing else clears the bar.
- Session scan 2026-12-01 (168 sessions, 183 `/endsession`): 110 were `auto`, which never ships; PRs sat open across closes (RadioCalls #70 through 6) and 13/160 first prompts were merge cleanup; "merge and promote" typed 26×. Of 39 flag-triggered passes with a report, 17 only removed the flag. Cold-cache answers not recorded in transcripts. Scan method: dedupe by non-null `uuid`, skip the current session, `<command-args>` is absent on manual runs.
- graphify: adopt only above ~500 files, AGENTS.md section only, no hook-guard, rebuild from git post-commit not Stop.
