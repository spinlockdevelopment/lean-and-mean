# lean-and-mean

**Overview → [spinlockdevelopment.github.io/lean-and-mean](https://spinlockdevelopment.github.io/lean-and-mean/) · [in-depth guide](https://spinlockdevelopment.github.io/lean-and-mean/guide.html)**

A Claude Code and Codex plugin. It writes concise prose and YAGNI code rules
into your project's `AGENTS.md` once, so they apply every session with no
plugin code in the loop. `/endsession` closes a session: it writes what was
learned back into that file, commits, pushes, then stops.

- **Prose.** Answer first. Concise, active sentences in plain technical
  English, broadly following ASD-STE100. No filler or repetition. A diagram or
  an HTML page when that explains it better.
- **Code.** Map what the change must reach and could break, finish all of it,
  then YAGNI by judgment: leave out what nobody asked for, prefer what the
  repo, stdlib, platform or an installed dependency gives, and add a
  well-maintained library when it beats code you would maintain. For
  user-facing UI, polish is scope.
  Never cut input validation, data-loss handling, security, or accessibility.
- **Memory.** Each correction becomes one binding line under `## Rules` (about
  25 words, no story), so it does not happen twice. `## Next` is a short
  handoff, kept current at each commit and rewritten at every `/endsession`. Checks only a person can make go
  to `AGENTS-VERIFY.md`, later work to `AGENTS-BACKLOG.md`; the host does not
  load either.
- **Loop.** An optional `## Goal` (one or two sentences plus `Check: <command
  that exits 0>`) says when the work is done. Each session reads `## Next`,
  works toward the Goal and closes with `/endsession`; the next session
  starts on a fresh context from Next.
- **Projects.** In a claude.ai Project thread the coordinator holds the
  handoff, so Next, Goal, checkpoints, `/endsession`, its timer and the start
  reminders are off by themselves. Rules, backlog and verify stay.

## Why use it

Faster, fewer tokens, lower cost: short answers, less code to review, and
short sessions that keep each request's context small. The measured numbers:
[why sessions should be short](https://spinlockdevelopment.github.io/lean-and-mean/guide.html#cost).

## Install

**Claude Code** (or `/plugin marketplace add …` and `/plugin install …` in the app):

```sh
claude plugin marketplace add https://github.com/spinlockdevelopment/lean-and-mean
claude plugin install lean-and-mean@lean-and-mean
```

Restart Claude Code, then run `/lean-and-mean:lean-and-mean` once per project.

**Codex desktop and CLI** (run these commands in a terminal):

```sh
codex plugin marketplace add https://github.com/spinlockdevelopment/lean-and-mean
codex plugin add lean-and-mean@lean-and-mean
```

Reopen the desktop app or CLI after installing. Review the plugin's SessionStart
hook in desktop **Settings → Hooks** or CLI `/hooks`, then start a chat at the
project root and run `$lean-and-mean` once.

To refresh an existing Git marketplace, run
`codex plugin marketplace upgrade lean-and-mean` and reopen Codex.

For the floating Session panel on macOS, build and install
[Codex Companion](extras/codex-companion/README.md) from a checkout. The
companion uses its own activity hooks and shows estimated cache idle time.

Local checkouts, manual installs, and Codex notes:
[install details](https://spinlockdevelopment.github.io/lean-and-mean/guide.html#manual).

## Use

| Claude Code | Codex | Effect |
|-------------|-------|--------|
| `/lean-and-mean:lean-and-mean` | `$lean-and-mean` | Create or review `AGENTS.md`: refresh the block, reorder, verify commands and paths, prune, split past 2,000 words. Usually runs on its own |
| `/lean-and-mean:lean-and-mean debt` | `$lean-and-mean debt` | List every `// lean:` shortcut with its upgrade path |
| `/lean-and-mean:endsession` | `$endsession` | Save Rules and Next, commit, push, and run `## Done` steps when the work is complete (and the Goal is met). Returns to the default branch once the branch is merged, so notes need no extra PR. Then stop. `auto` merges a PR that has no issues and deploys to staging or lower, never to production; `checkpoint` saves the same handoff mid-session, ships nothing and does not stop. [Details](https://spinlockdevelopment.github.io/lean-and-mean/guide.html#endsession) |
| `/lean-and-mean:triage` | `$triage` | Settle what a model can in `AGENTS-VERIFY.md` (replaced code, checks a command can run), delete done backlog items, ask about the rest. Uses the dashboard MCP tools. User-invoked only |
| `/lean-and-mean:cleanup` | `$cleanup` | In one project: list worktrees and branches, delete the ones the default branch already holds (squash merges included) on your yes, and judge each unmerged one (ready, needs work, already done, obsolete). Records a finish-merge-remove plan per branch in the backlog and the first action in Next. Ends on the default branch when the checkout is clean. Never merges. User-invoked only. [Details](https://spinlockdevelopment.github.io/lean-and-mean/guide.html#cleanup) |
| `/lean-and-mean:dashboard [folders] [install]` | `$dashboard` | Live page on `127.0.0.1` that indexes every project under the folders (default: the parent of this one): what to upgrade, which need the full pass, Next, Goal, and the verify list and backlog, which you triage and edit in place (Pass, Fail, Drop, priority, reorder, edit, add). Marks projects forefront or back burner, and shows running loops and open sessions live. Runs once, or `install` keeps it running (launchd or `systemd --user`). Claude also gets the edits as MCP tools, and a remote Claude can run an [agent loop](https://spinlockdevelopment.github.io/lean-and-mean/guide.html#loop) on projects you turn it on for. User-invoked only. [Details](https://spinlockdevelopment.github.io/lean-and-mean/guide.html#dashboard) |
| `/lean-and-mean:share <port> [minutes]` | `$share` | Share a localhost server as a public Cloudflare quick-tunnel link behind a 6-digit PIN. Replies with the local URL, public link, PIN and expiry (default 60 min). Ten wrong PINs end it. Needs `cloudflared`. [Details](https://spinlockdevelopment.github.io/lean-and-mean/guide.html#share) |
| Session Status Mod | — | Cache Idle bar (minutes since the last reply) and End session button (a Session pane on desktop with project, branch, context and 5h/weekly limit bars (growth since the last prompt and today in a darker shade, time to the weekly reset), the task list, and a brief Next sessions list of the `## Next` handoff lines, and a Needs Verification (n) list of the checks waiting in `AGENTS-VERIFY.md`), auto `/endsession` with 5 minutes of cache left, a Rehydrate / Clear first / Cancel question when the cache has gone cold. The last three are off in a claude.ai Project thread. Off in `/config`. [Details](https://spinlockdevelopment.github.io/lean-and-mean/guide.html#band) |
| `@agent-lean-and-mean:explainer` | — | Explainer Agent: local `.pages/<slug>.html` page, written as short Markdown and rendered by the [explainer kit](https://spinlockdevelopment.github.io/lean-and-mean/explainer/) |

A manual install into `~/.claude/skills/` gives the bare `/lean-and-mean`,
`/endsession`, `/triage`, `/cleanup`, `/dashboard` and `/share`.

Extras (`/lean-and-mean:statusline`, `/lean-and-mean:typesafe-ai`): [extras](https://spinlockdevelopment.github.io/lean-and-mean/extras.html).

## How it works

Claude Code loads `AGENTS.md` through a one-line `CLAUDE.md` stub
(`@AGENTS.md`); Codex loads it directly. Once the `## Operating Mode` block is
in it, the mode is on. One SessionStart hook stays silent unless the block is
missing, a review is due, or the last session left work
unshipped. [Hook details](https://spinlockdevelopment.github.io/lean-and-mean/guide.html#hook).

Off: disable the plugin **and** delete the Operating Mode block. Disabling
alone leaves the rules active.

It governs code shape, prose, and context files, not correctness. Pair it with
`/code-review`; `/simplify` reviews code bloat.

## Development

```sh
python3 -m unittest discover -s tests -v
claude plugin validate .claude-plugin/plugin.json && claude plugin test .
```

The Codex skill validators reject Claude's `argument-hint` and
`disable-model-invocation` frontmatter. That is a known exception: the fields
stay for Claude, and Codex's explicit-only policy is in
`skills/endsession/agents/openai.yaml`.

## License

MIT. See [LICENSE](LICENSE).

`skills/typesafe-ai/` is copied from
[typesafe-ai/skills](https://github.com/typesafe-ai/skills), tracked as the
`vendor/typesafe-ai-skills` submodule. Copyright and credit belong to
TypeSafe AI (MIT, Copyright (c) 2026 TypeSafe AI; see
[skills/typesafe-ai/LICENSE](skills/typesafe-ai/LICENSE)). The only change is
routing Jev calls through OpenRouter.
