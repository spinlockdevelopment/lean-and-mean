# Backlog — later work, P1 to P3

- P1 — Loop run on a private GitHub scratch repo: see `/endsession auto` open and merge its own pull request with nobody to answer; `bugchk` may not create repos, so the user makes it.
- P1 — Run the new auto close and `/endsession checkpoint` once each in a real project and fix what is unclear.
- P1 — Decide: Codex session info as a `$session` status skill (text, works today) or an MCP `openai/ui` side panel (no bars; test that Codex shows it first).
- P2 — Run `/endsession` on a GitHub branch whose PR was squash-merged and confirm it lands on main; 6.8.1 tested this only without `gh`.
- P2 — Checkpoint near the context limit: the band fires only on the cache timer.
- P2 — A/B one UI polish prompt with and without the block, to see whether the block still holds libraries back.
- P2 — The review pass moves long detail to `agents-<area>.md` files without pruning them: decide whether those files get a cap.
- P2 — Decide: keep or drop `/lean-and-mean debt` (see `.pages/lean-debt.html`; the `// lean:` marker stays either way).
- P2 — Trial-run the real `@agent-lean-and-mean:explainer` once, then delete `~/.claude/agent-memory/explainer/`.
- P2 — Decide: allow entries per project (pacman `Bash(npm run deploy)`; crousevfd its merge and `git push origin main:staging`), and whether crousevfd keeps its per-merge-yes Rule.
- P3 — Decide: rename the terminal band's `end session` button to `End Session` to match the pane.
- P3 — Decide: move the Pages site to the explainer kit (`.pages/compare.html` shows both).
- P3 — Decide: log `rate_limits.five_hour.used_percentage` with a timestamp from `extras/statusline.sh`.
