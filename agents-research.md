# Research notes

Findings from scans and trials. Read when a question about usage, session habits or adoption comes up.

- Usage scan 2026-10-03: logs start 2026-09-03 and record no rate-limit %. On Max 5x, at most 10 of 39 5h windows and 1 week (all Sep 4–9) would have capped; none since Sep 10. A feature scan of 2,672 prompts found nothing else worth adding.
- Session scan 2026-12-01 (168 sessions, 183 `/endsession`): 110 were `auto`, which then never shipped; PRs sat open across closes and 13 of 160 first prompts were merge cleanup; "merge and promote" was typed 26 times. Of 39 flag-triggered passes with a report, 17 only removed the flag. Cold-cache answers are not recorded in transcripts.
- Scan method: dedupe transcript lines by non-null `uuid`, skip the current session; `<command-args>` is absent on manual runs.
- AGENTS.md scan 2026-12-10 (12 projects, 355 transcripts): Next up to 1,023 words, about half of it checks or questions for the user; about 60% of Rules text was incident narrative; the cap of 15 bullets produced merged bullets of up to 639 words. No transcript cited the YAGNI ladder against a UI library. This led to 6.0.0.
- 6.0.0 review-pass trial on a copy of crousevfd's file: 10,665 → 1,726 loaded words, with about 6,800 words moved to area files, not deleted.
- Explainer stand-in trial 2026-10-05: good page, facts matched the code; its reply added an off-topic false claim, so the reply is now path plus diagrams only.
- graphify: adopt only above about 500 files, as an AGENTS.md section only, with no hook guard; rebuild from a git post-commit, not Stop.
