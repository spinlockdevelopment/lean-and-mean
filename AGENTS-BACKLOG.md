# Backlog — later work, P1 to P3

- P1 — Run the new auto close and `/endsession checkpoint` once each in a real project and fix what is unclear.
- P1 — Decide: Codex session info as a `$session` status skill (text, works today) or an MCP `openai/ui` side panel (no bars; test that Codex shows it first).
- P1 — Avoid Rehydrate on a session that endsession closed. Chris, 2026-12-24: "if we get rehydrate prompt, it means we did save off our work in agents.md". The service part is done in 6.10.0 (`sessions`, `start_fresh`).
  A message from another session that meets the cold-cache prompt should run on a cleared context, with the message kept. Check first whether Clear first keeps it.
- P1 — Dashboard overhaul, rest: steer from the page (answer a loop's questions, pick the item its next run takes), backlog and verify across projects in one list, and AGENTS.md views (words per section, stale Next).
- P1 — Compare the loop with Duet-orchestrated sessions: time, tokens and list price per merged pull request for ordinary sessions too, from their transcripts.
- P2 — Loop runs conflict in AGENTS.md when main moves during a run (portfolio-balancer PR 9, 2026-12-24): let endsession merge the default branch in before it opens the pull request.
- P2 — Run `/endsession` on a GitHub branch whose PR was squash-merged and confirm it lands on main; 6.8.1 tested this only without `gh`.
- P2 — Checkpoint near the context limit: the band fires only on the cache timer.
- P2 — A/B one UI polish prompt with and without the block, to see whether the block still holds libraries back.
- P2 — The review pass moves long detail to `agents-<area>.md` files without pruning them: decide whether those files get a cap.
- P2 — Decide: keep or drop `/lean-and-mean debt` (see `.pages/lean-debt.html`; the `// lean:` marker stays either way).
- P2 — Trial-run the real `@agent-lean-and-mean:explainer` once, then delete `~/.claude/agent-memory/explainer/`.
- P2 — Decide: allow entries per project (pacman `Bash(npm run deploy)`; crousevfd its merge and `git push origin main:staging`), and whether crousevfd keeps its per-merge-yes Rule.
- P2 — Agent loop: each squash merge leaves a local `loop/…` branch, which `git branch -d` refuses; decide whether the loop deletes it or `/lean-and-mean:cleanup` stays the way.
- P3 — Decide: rename the terminal band's `end session` button to `End Session` to match the pane.
- P3 — Decide: move the Pages site to the explainer kit (`.pages/compare.html` shows both).
- P3 — Decide: log `rate_limits.five_hour.used_percentage` with a timestamp from `extras/statusline.sh`.
