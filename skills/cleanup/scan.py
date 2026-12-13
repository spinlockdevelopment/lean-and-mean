#!/usr/bin/env python3
"""Classify a repo's branches and worktrees against its default branch, as JSON.

Read-only: changes nothing, fetches nothing. Run `git fetch --prune` first for
fresh remote refs. Python 3.9 and git 2.38+ (merge-tree --write-tree).
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import subprocess
import sys

HANDOFF = ('AGENTS-VERIFY.md', 'AGENTS-BACKLOG.md')
APP_WORKTREES = '/.claude/worktrees/'


def run(repo: str, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(['git', '-C', repo, *args], capture_output=True, text=True)


def out(repo: str, *args: str) -> str | None:
    r = run(repo, *args)
    return r.stdout.strip() if r.returncode == 0 else None


def default_branch(repo: str) -> tuple[str, str]:
    """(name, ref to compare against): origin's HEAD when set, else main or master."""
    head = out(repo, 'symbolic-ref', '--quiet', '--short', 'refs/remotes/origin/HEAD')
    names = [head.split('/', 1)[1]] if head else []
    for name in names + ['main', 'master']:
        for ref in ('origin/' + name, name):
            if out(repo, 'rev-parse', '--verify', '--quiet', ref + '^{commit}'):
                return name, ref
    raise SystemExit('No default branch: origin/HEAD, main and master are all missing.')


def worktrees(repo: str) -> list[dict]:
    items, cur = [], {}
    for line in (out(repo, 'worktree', 'list', '--porcelain') or '').splitlines() + ['']:
        if not line:
            if cur:
                items.append(cur)
            cur = {}
            continue
        key, _, value = line.partition(' ')
        if key == 'worktree':
            cur = {'path': value, 'branch': None, 'detached': False, 'locked': False, 'prunable': False}
        elif key == 'HEAD':
            cur['head'] = value
        elif key == 'branch':
            cur['branch'] = value.replace('refs/heads/', '', 1)
        elif key in ('detached', 'locked', 'prunable'):
            cur[key] = True
    return items


def lines_of(text: str | None, section: str | None = None) -> list[str]:
    """Non-empty lines of a file, or of one `## section` of it."""
    rows, on = [], section is None
    for line in (text or '').splitlines():
        if section is not None and line.startswith('## '):
            on = line == '## ' + section
            continue
        if on and line.strip():
            rows.append(line.strip())
    return rows


def handoff_only_here(path: str, repo: str, base: str) -> list[str]:
    """Next, verify and backlog lines in this checkout that the default branch lacks."""
    extra = []
    for name, section in [('AGENTS.md', 'Next')] + [(f, None) for f in HANDOFF]:
        try:
            here = (Path(path) / name).read_text(encoding='utf-8', errors='replace')
        except OSError:
            continue
        there = set(lines_of(out(repo, 'show', f'{base}:{name}'), section))
        extra += [f'{name}: {l}' for l in lines_of(here, section) if l not in there and not l.startswith('#')]
    return extra


def patch_ids(repo: str, *log_args: str, diff: bool = False) -> set[str]:
    cmd = ['git', '-C', repo, 'diff' if diff else 'log', *log_args]
    if not diff:
        cmd[4:4] = ['-p', '--no-merges', '--format=commit %H']
    patch = subprocess.run(cmd, capture_output=True).stdout
    ids = subprocess.run(['git', 'patch-id', '--stable'], input=patch, capture_output=True).stdout.decode()
    return {line.split()[0] for line in ids.splitlines() if line.strip()}


def squashed(repo: str, mb: str | None, base: str, ref: str) -> bool:
    """The branch's whole diff matches one commit on the default branch: a squash merge,
    found even when later commits changed the same lines."""
    if not mb:
        return False
    mine = patch_ids(repo, mb, ref, diff=True)
    return bool(mine) and mine <= patch_ids(repo, f'{mb}..{base}')


def branch_facts(repo: str, base: str, ref: str) -> dict:
    behind, ahead = (int(n) for n in (out(repo, 'rev-list', '--left-right', '--count', f'{base}...{ref}') or '0 0').split())
    facts = {'ahead': ahead, 'behind': behind, 'conflicts': [], 'patches_upstream': 0, 'overlap': []}
    if run(repo, 'merge-base', '--is-ancestor', ref, base).returncode == 0:
        facts['state'] = 'merged'
        return facts
    # Merging it into the default branch would change nothing → squashed, rebased or picked in already.
    mt = run(repo, 'merge-tree', '--write-tree', '--name-only', base, ref)
    rows = mt.stdout.splitlines()
    mb = out(repo, 'merge-base', base, ref)
    if (mt.returncode == 0 and rows and rows[0] == out(repo, 'rev-parse', base + '^{tree}')) or squashed(repo, mb, base, ref):
        facts['state'] = 'squash-merged'
        return facts
    facts['state'] = 'unmerged'
    if mt.returncode == 1:
        facts['conflicts'] = [r for r in rows[1:rows.index('')] if r] if '' in rows else rows[1:]
    cherry = (out(repo, 'cherry', base, ref) or '').splitlines()
    facts['patches_upstream'] = sum(1 for c in cherry if c.startswith('-'))
    if mb:
        mine = set((out(repo, 'diff', '--name-only', mb, ref) or '').splitlines())
        theirs = set((out(repo, 'diff', '--name-only', mb, base) or '').splitlines())
        facts['files'] = len(mine)
        facts['overlap'] = sorted(mine & theirs)
    facts['commits'] = (out(repo, 'log', '--format=%h %s', '-n', '15', f'{base}..{ref}') or '').splitlines()
    return facts


def scan(repo: str) -> dict:
    top = out(repo, 'rev-parse', '--show-toplevel')
    if not top:
        raise SystemExit(f'Not a git repository: {repo}')
    name, base = default_branch(top)
    trees = worktrees(top)
    by_branch = {w['branch']: w for w in trees if w['branch']}
    current = str(Path(top).resolve())
    for i, w in enumerate(trees):
        w['main'] = i == 0
        w['current'] = str(Path(w['path']).resolve()) == current
        w['app'] = APP_WORKTREES in w['path'] + '/'
        status = out(w['path'], 'status', '--porcelain') if Path(w['path']).is_dir() else None
        w['dirty'] = None if status is None else len(status.splitlines())
        w['handoff'] = handoff_only_here(w['path'], top, base) if not w['main'] and Path(w['path']).is_dir() else []
        if not w['branch'] and w.get('head'):
            w.update(branch_facts(top, base, w['head']))

    fmt = '%(refname:short)%09%(upstream:short)%09%(upstream:track)%09%(committerdate:iso-strict)%09%(subject)'
    branches, tracked = [], set()
    for row in (out(top, 'for-each-ref', '--format=' + fmt, 'refs/heads') or '').splitlines():
        b, up, track, date, subject = (row.split('\t') + [''] * 5)[:5]
        if up:
            tracked.add(up)
        if b == name:
            continue
        w = by_branch.get(b)
        item = {'name': b, 'remote_only': False, 'upstream': up or None, 'upstream_gone': 'gone' in track,
                'unpushed': _ahead(track), 'date': date, 'subject': subject,
                'worktree': w['path'] if w else None, 'app': bool(w and w['app']),
                'current': bool(w and w['current'])}
        item.update(branch_facts(top, base, b))
        branches.append(item)
    remote_fmt = '%(refname:short)%09%(committerdate:iso-strict)%09%(subject)'
    for row in (out(top, 'for-each-ref', '--format=' + remote_fmt, 'refs/remotes/origin') or '').splitlines():
        ref, date, subject = (row.split('\t') + [''] * 3)[:3]
        if ref in tracked or ref in ('origin', 'origin/HEAD', 'origin/' + name):
            continue
        item = {'name': ref, 'remote_only': True, 'upstream': None, 'upstream_gone': False, 'unpushed': 0,
                'date': date, 'subject': subject, 'worktree': None, 'app': False, 'current': False}
        item.update(branch_facts(top, base, ref))
        branches.append(item)

    local_behind = None
    if base != name:
        lb = out(top, 'rev-list', '--count', f'{name}..{base}')
        local_behind = int(lb) if lb and lb.isdigit() else None
    return {'repo': top, 'default': name, 'base': base, 'local_default_behind': local_behind,
            'worktrees': trees, 'branches': branches}


def _ahead(track: str) -> int:
    for part in track.strip('[]').split(','):
        part = part.strip()
        if part.startswith('ahead '):
            return int(part.split()[1])
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('repo', nargs='?', default='.')
    args = ap.parse_args(argv)
    print(json.dumps(scan(args.repo), indent=2))
    return 0


if __name__ == '__main__':
    sys.exit(main())
