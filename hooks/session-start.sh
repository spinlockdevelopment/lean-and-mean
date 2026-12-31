#!/bin/sh
# lean-and-mean SessionStart hook, silent in the common case. Block missing: print it. Stale, over 2000 words,
# review flag, or (Claude) CLAUDE.md not the stub: ask for the full pass (project thread: the block alone). Next `Not done:`: offer to ship. Over 5
# checks or 15 backlog items: suggest the dashboard. Codex sets PLUGIN_ROOT and runs hooks in the session working directory.
if [ -n "${PLUGIN_ROOT:-}" ]; then
  project=$(git rev-parse --show-toplevel 2>/dev/null) || project=$PWD
  invoke='$lean-and-mean' triage='$dashboard' np=
else
  project=${CLAUDE_PROJECT_DIR:-.}
  invoke=/lean-and-mean triage=/lean-and-mean:dashboard np=' Skip this in a claude.ai Project thread (you have mcp__hearthbot__ tools).'
fi
md="$project/AGENTS.md" block="$(dirname "$0")/../skills/lean-and-mean/operating-mode.md"
if ! grep -qx '## Operating Mode' "$md" 2>/dev/null; then
  # 3.x Claude project: block lives in CLAUDE.md and already loads; migrate it.
  [ -z "${PLUGIN_ROOT:-}" ] && grep -qx '## Operating Mode' "$project/CLAUDE.md" 2>/dev/null &&
    printf 'lean-and-mean: %s needs the full pass — CLAUDE.md holds the block, not the @AGENTS.md stub; Run the lean-and-mean skill (%s) before the user task, then re-read AGENTS.md: it replaces the copy loaded at session start. Then continue with the task.%s\n' "$md" "$invoke" "$np" && exit 0
  cat "$block"; echo
  printf 'Not in %s yet — run %s to write it there. This notice stops once it is.\n' "$md" "$invoke"
  exit 0
fi; why="" one=
[ "$(awk '/^## /{p=($0=="## Operating Mode")} p' "$md")" = "$(cat "$block")" ] || { why="$why Operating Mode block is out of date;" one=${np:+" In a claude.ai Project thread (you have mcp__hearthbot__ tools) skip that pass: in your first pull request here, replace only the Operating Mode section with $block, word for word."}; }
n=$(($(wc -w < "$md"))); [ "$n" -gt 2000 ] && why="$why $n words, over the 2000 cap;"
grep -qxF '<!-- lean-and-mean: review -->' "$md" && why="$why /endsession flagged a review;"
[ -n "${PLUGIN_ROOT:-}" ] || [ "$(cat "$project/CLAUDE.md" 2>/dev/null)" = '@AGENTS.md' ] || why="$why CLAUDE.md is not the @AGENTS.md stub;"
[ -n "$why" ] && printf 'lean-and-mean: %s needs the full pass —%s Run the lean-and-mean skill (%s) before the user task, then re-read AGENTS.md: it replaces the copy loaded at session start. Then continue with the task.%s\n' "$md" "$why" "$invoke" "${one:-$np}"
sed -n '/^## Next$/,/^[-#]/p' "$md" | grep -q '^Not done:' &&
  printf 'lean-and-mean: ## Next in %s opens with "Not done:". Before the user task, ask once, in one line naming those items, whether to ship them now per ## Done; once shipped, delete that line.%s\n' "$md" "$np"
v=$(grep -c '^- ' "$project/AGENTS-VERIFY.md" 2>/dev/null); b=$(grep -c '^- ' "$project/AGENTS-BACKLOG.md" 2>/dev/null)
[ "${v:-0}" -gt 5 ] || [ "${b:-0}" -gt 15 ] && printf 'lean-and-mean: %s checks wait in AGENTS-VERIFY.md and %s items in AGENTS-BACKLOG.md. Tell the user once, in one line, to clear them in the dashboard (%s).%s\n' "${v:-0}" "${b:-0}" "$triage" "$np"
# Claude only: suggest the extras status line until ~/.claude/statusline.sh has its version line.
sl="$(cd "$(dirname "$0")/.." && pwd)/extras/statusline.sh"
[ -n "${PLUGIN_ROOT:-}" ] || [ ! -f "$sl" ] || grep -qxF "$(sed -n 2p "$sl")" "$HOME/.claude/statusline.sh" 2>/dev/null ||
  printf 'lean-and-mean: ~/.claude/statusline.sh is missing or not the current extras version. Tell the user once, in one line, to run /lean-and-mean:statusline.%s\n' "$np"
exit 0
