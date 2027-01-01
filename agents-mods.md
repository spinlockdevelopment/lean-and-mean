# Mods, plugin agents and the status line

Detail for the Session Status Mod (code name session band) and rules for writing mods in this plugin. Read before touching `hooks/*.ts(x)`, `agents/`, or `extras/statusline.sh`.

## What the mod does
- Terminal: `Cache Idle [***---] 21m` bar above the prompt, counting idle minutes to 60, then `cold`. Green under 30m, yellow under 45m, orange under 50m, then red; blue centered `BUSY` while a main-loop turn runs. End session button beside it.
- Desktop: a `session` pane, opened at start or desktop attach. Project folder, branch and worktree; Context and 5h/weekly limit SVG bars from `session.measure`; SVG Cache Idle bar; task list mirrored from `mcp__ccd_turn__update_plan`/`wrap_up`; Next lines parsed from AGENTS.md `## Next` at each turn end; after them `Needs Verification (n)`, one line per `- ` bullet of AGENTS-VERIFY.md (the hook's count), hidden at 0.
- Context is scaled to the 400k autocompact (`COMPACT_AT`): green under 80%, then red; the status line `ctx` matches. The Context bar is solid for growth since the last prompt; the Weekly bar is solid for growth today (day baseline in `$.store`) with a `resets in` caption.
- `cacheAt` is kept per session in `$.store`, so a restart keeps the timer.
- At 5m of cache left it runs `/endsession auto`. On the next prompt after the cache is cold it asks Rehydrate / Clear first / Cancel; a dismiss counts as Cancel.
- In a claude.ai Project thread (`mcp__hearthbot__` tools, or a `projects-relay` prompt) auto-end, the cold-cache question, the End session button and `/endsession` are off. Neither signal is documented: recheck them when a thread gets an auto-end again.
- A session started through Remote Control (`CLAUDE_CODE_ENTRYPOINT=remote-control`, undocumented) gets no auto-end; the button, `/endsession` and the cold-cache question stay. A desktop or terminal session with Remote Control connected keeps its own entrypoint, so its timer runs.
- `userConfig.sessionBand` turns it off.

## Writing mods
- Write `atom({ plugin: 'lean-and-mean', key: '<literal>' })` inline with literals. A shared constant or another owner name fails `claude plugin validate`.
- `ui.render` is pure: an `update` there gets the hook skipped. Decide per-surface facts from `$.session.surfaces()` in a timer or `session.start`; read `e.surface` only to branch the tree.
- Anything a render shows lives in an atom, never a module variable.
- `$.state` dies with the process. Keep what must survive a restart in `$.store`.
- `turn.start` and `turn.complete` also fire for subagents: filter on `e.agentId === undefined`.
- `tool.call` args are flat on `e` (`e.questions`), not under `e.input`.
- A state contract exports only types, and `export {}` fails validate: export a real type alias.
- Call models by alias (`model: 'haiku'`), never a pinned id.
- A desktop plugin pane is its own panel, never the app's session rail. Draw desktop graphics with `Svg`, not ASCII.
- Size pane SVGs in percent (`width="100%"`, no viewBox); a pixel width draws at that width.
- Give every SVG `id` (clipPath, gradient) a per-bar suffix: the pane may inline several Svgs into one document.
- Never name a JSX-scope variable `h`; it hides the JSX factory.
- Engine API types are in the plugin-authoring skill's `types/claude-code.d.ts`, which is not on disk outside the skill: load `plugin-authoring` via Skill. Do not `find /` for them.

## Mod tests
- Register every engine stand-in (`session.start` answering `{ cwd }`, `turn.start`) before the first `$` call.
- Give `turn.complete` a `usage` when cache time matters.
- A `$.clock.now()` with no `mock.clock` stand-in skips the whole hook: read cheap state first and call the clock only when needed.
- `mock.clock` starts at 0: seed `{ now }` when code skips an unset clock.
- The 55m auto-end fires in any test that advances past it.
- `ui.find` does not match a Text's `key`: query Text by `text`. `find({ in })` names only a `Client` key: pick among `findAll` results.
- Stub `$.session.surfaces()`.

## Plugin agents
- Plugin agents cannot enforce a folder scope: they ignore `hooks` and `permissionMode`, and `tools` takes names only. Scope by instruction and by omitting Bash.

## Status line
- Plugins cannot set the main `statusLine` (plugin settings honor only `agent` and `subagentStatusLine`). Ship the script in `extras/`, installed by the user-only `/lean-and-mean:statusline` skill.
- It ticks while idle only with `refreshInterval`. Cache expiry is `prompt_cache.expires_at` (epoch seconds).

## Codex
- Codex has no plugin pane that reads context, limits, tasks or cache time. Its only UI is ChatGPT's MCP `openai/ui` thread side panel, unconfirmed in the Codex app.
