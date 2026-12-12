# Backlog — later work, P1 to P3

- P1 — `/endsession` on a 5.x-layout file deletes the old Next before the full pass has sorted it: make it run the full pass first, or move the old Next to the backlog.
- P1 — `/endsession` step 6 writes `Not done:` for any incomplete session (an unmet Goal, every `checkpoint`), and the hook then offers to ship unfinished work: let only step 10 write it; needs a hook test and a trial.
- P1 — Run the new auto close and `/endsession checkpoint` once each in a real project and fix what is unclear.
- P1 — Decide: Codex session info as a `$session` status skill (text, works today) or an MCP `openai/ui` side panel (no bars; test that Codex shows it first).
- P2 — Loop runner: `/loop` gives no fresh context between iterations; find or build a way to start each iteration as a new session from Next. Check first what Claude Code `/goal` does with a completion check.
- P2 — Checkpoint near the context limit: the band fires only on the cache timer.
- P2 — Show the verify and backlog counts in the Session pane.
- P2 — A/B one UI polish prompt with and without the block, to see whether the block still holds libraries back.
- P2 — The review pass moves long detail to `agents-<area>.md` files without pruning them: decide whether those files get a cap.
- P2 — Review pass gaps from its first real run: step 5 has no route for a check a command can make (it went to the backlog), and step 6 has none for a general lesson that is neither a project rule nor a machine fact.
- P2 — Pane header shows the full Windows path: `base()` in `hooks/register.tsx` splits only on `/`; split on `\` too.
- P2 — Decide: keep or drop `/lean-and-mean debt` (see `.pages/lean-debt.html`; the `// lean:` marker stays either way).
- P2 — Trial-run the real `@agent-lean-and-mean:explainer` once, then delete `~/.claude/agent-memory/explainer/`.
- P2 — Decide: allow entries per project (pacman `Bash(npm run deploy)`; crousevfd its merge and `git push origin main:staging`), and whether crousevfd keeps its per-merge-yes Rule.
- P3 — Check with headless Chrome that `md.html` renders all five skill tabs.
- P3 — Decide: rename the terminal band's `end session` button to `End Session` to match the pane.
- P3 — Decide: move the Pages site to the explainer kit (`.pages/compare.html` shows both).
- P3 — Decide: log `rate_limits.five_hour.used_percentage` with a timestamp from `extras/statusline.sh`.
