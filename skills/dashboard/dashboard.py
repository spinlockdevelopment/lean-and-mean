#!/usr/bin/env python3
"""Index lean-and-mean projects into one local HTML dashboard.

Scans each root's child folders (and one level below a folder that is not a
project), reads AGENTS.md, AGENTS-VERIFY.md and AGENTS-BACKLOG.md, and applies
the same checks as hooks/session-start.sh. Python 3.9, standard library only.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import webbrowser

HERE = Path(__file__).resolve().parent
PLUGIN = HERE.parents[1]
BLOCK_FILE = PLUGIN / 'skills/lean-and-mean/operating-mode.md'
LOOP_MARKER = 'Loop: this file is the handoff between sessions.'  # first in 6.0.0
REVIEW_MARKER = '<!-- lean-and-mean: review -->'
WORD_CAP, VERIFY_CAP, BACKLOG_CAP = 2000, 5, 15
SKIP = {'node_modules', '__pycache__'}


def read(path: Path) -> str | None:
    try:
        return path.read_text(encoding='utf-8', errors='replace')
    except OSError:
        return None


def git(path: Path, *args: str) -> str | None:
    try:
        out = subprocess.run(['git', '-C', str(path), *args], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return out.stdout.strip() if out.returncode == 0 else None


def section(text: str, name: str) -> list[str] | None:
    """Lines under `## name` up to the next `## ` heading, or None if absent."""
    lines = text.splitlines()
    try:
        start = lines.index('## ' + name)
    except ValueError:
        return None
    out = []
    for line in lines[start + 1:]:
        if line.startswith('## '):
            break
        out.append(line)
    return out


def block_of(text: str) -> str:
    """The hook's awk: from `## Operating Mode` to the next `## ` line."""
    out, on = [], False
    for line in text.splitlines():
        if line.startswith('## '):
            on = line == '## Operating Mode'
        if on:
            out.append(line)
    return '\n'.join(out).rstrip('\n')


def entries(text: str | None) -> list[str]:
    """`- ` lines with their indented continuation lines joined on."""
    out: list[str] = []
    for line in (text or '').splitlines():
        if line.startswith('- '):
            out.append(line[2:].strip())
        elif out and line[:1] in (' ', '\t') and line.strip():
            out[-1] += ' ' + line.strip()
    return out


def backlog(text: str | None) -> list[dict]:
    out = []
    for item in entries(text):
        m = re.match(r'P([1-3])\s*[—–-]+\s*(.*)', item)
        out.append({'p': int(m.group(1)), 'text': m.group(2)} if m else {'p': 0, 'text': item})
    return out


def paragraphs(lines: list[str] | None) -> list[str]:
    """Blank-line-separated blocks, with list items kept apart."""
    out: list[str] = []
    cur = ''
    for line in lines or []:
        s = line.strip()
        if not s or s.startswith('<!--'):
            if cur:
                out.append(cur)
            cur = ''
        elif s.startswith(('- ', '* ')) or re.match(r'\d+\. ', s):
            if cur:
                out.append(cur)
            cur = s
        else:
            cur = (cur + ' ' + s) if cur else s
    if cur:
        out.append(cur)
    return out


def not_done(text: str) -> bool:
    """The hook's sed range: `## Next` to the first line opening with `-` or `#`."""
    lines = text.splitlines()
    if '## Next' not in lines:
        return False
    for line in lines[lines.index('## Next') + 1:]:
        if line.startswith('Not done:'):
            return True
        if line.startswith(('-', '#')):
            return False
    return False


def classify(path: Path, block: str) -> dict:
    """Layout and the hook's full-pass reasons for one project folder."""
    agents = read(path / 'AGENTS.md')
    claude = read(path / 'CLAUDE.md')
    reasons: list[str] = []
    if agents is not None and '## Operating Mode' in agents.splitlines():
        own = block_of(agents)
        if own == block.rstrip('\n'):
            layout = 'current'
        else:
            layout = 'stale6' if LOOP_MARKER in own else 'pre6'
            reasons.append('Operating Mode block is out of date')
        words = len(agents.split())
        if words > WORD_CAP:
            reasons.append(f'{words} words, over the {WORD_CAP} cap')
        if REVIEW_MARKER in agents.splitlines():
            reasons.append('/endsession flagged a review')
        if (claude or '').rstrip('\n') != '@AGENTS.md':
            reasons.append('CLAUDE.md is not the @AGENTS.md stub')
    elif claude is not None and '## Operating Mode' in claude.splitlines():
        layout = 'v3'
        reasons.append('CLAUDE.md holds the block, not the @AGENTS.md stub')
    else:
        layout = 'none'
    if (path / 'SUMMARY.md').exists() and layout != 'none':
        reasons.append('SUMMARY.md is left from a pre-3.0 layout')
    return {'layout': layout, 'reasons': reasons, 'ship': agents is not None and not_done(agents)}


def project(path: Path, root: Path, block: str) -> dict:
    info = classify(path, block)
    agents = read(path / 'AGENTS.md') or ''
    claude = read(path / 'CLAUDE.md') or ''
    source = agents if info['layout'] != 'v3' else claude
    goal = paragraphs(section(source, 'Goal'))
    check = next((g for g in goal if g.startswith('Check:')), None)
    verify_text, backlog_text = read(path / 'AGENTS-VERIFY.md'), read(path / 'AGENTS-BACKLOG.md')
    status = git(path, 'status', '--porcelain')
    info.update({
        'name': os.path.relpath(path, root),
        'path': str(path),
        'goal': [g for g in goal if g is not check],
        'check': check[len('Check:'):].strip() if check else None,
        'next': paragraphs(section(source, 'Next')),
        'todo': paragraphs(section(source, 'Todo')),
        'verify': entries(verify_text),
        'backlog': backlog(backlog_text),
        'has_verify': verify_text is not None,
        'has_backlog': backlog_text is not None,
        'words': len(agents.split()) if agents else None,
        'summary': (path / 'SUMMARY.md').exists(),
        'found': [f for f in ('AGENTS.md', 'CLAUDE.md', 'SUMMARY.md', '.git') if (path / f).exists()],
        'branch': git(path, 'symbolic-ref', '--quiet', '--short', 'HEAD'),
        'dirty': None if status is None else len([l for l in status.splitlines() if l.strip()]),
        'ahead': _int(git(path, 'rev-list', '--count', '@{u}..HEAD')),
        'last_commit': git(path, 'log', '-1', '--format=%cI'),
        'worktree_of': None,
    })
    info['triage'] = len(info['verify']) > VERIFY_CAP or len(info['backlog']) > BACKLOG_CAP
    return info


def _int(value: str | None) -> int | None:
    return int(value) if value and value.isdigit() else None


def is_project(path: Path) -> bool:
    return any((path / f).exists() for f in ('AGENTS.md', 'CLAUDE.md', '.git'))


def children(path: Path) -> list[Path]:
    try:
        return sorted(p for p in path.iterdir()
                      if p.is_dir() and not p.name.startswith('.') and p.name not in SKIP)
    except OSError:
        return []


def discover(root: Path) -> list[Path]:
    found = [root] if is_project(root) else []
    for child in children(root):
        if is_project(child):
            found.append(child)
        else:
            found.extend(g for g in children(child) if is_project(g))
    return found


def scan(roots: list[Path]) -> list[dict]:
    block = BLOCK_FILE.read_text()
    out, seen = [], set()
    for root in roots:
        for path in discover(root):
            if path in seen:
                continue
            seen.add(path)
            item = project(path, root, block)
            # Each worktree keeps its own branch and Next, so it stays a row of its own.
            common = git(path, 'rev-parse', '--path-format=absolute', '--git-common-dir')
            if common and (path / '.git').is_file():
                c = Path(common)
                item['worktree_of'] = c.parent.name if c.name == '.git' else c.name
            out.append(item)
    return out


def version() -> str:
    try:
        return json.loads((PLUGIN / 'plugin.json').read_text())['version']
    except (OSError, ValueError, KeyError):
        return '?'


def default_roots() -> list[Path]:
    top = git(Path.cwd(), 'rev-parse', '--show-toplevel')
    return [Path(top).parent if top else Path.cwd()]


def default_output() -> Path:
    cache = os.environ.get('XDG_CACHE_HOME') or str(Path.home() / '.cache')
    return Path(cache) / 'lean-and-mean' / 'dashboard.html'


def render(data: dict) -> str:
    payload = json.dumps(data).replace('</', '<\\/')
    return (HERE / 'dashboard.html').read_text().replace('/*DATA*/null', payload)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('roots', nargs='*', help='folders that hold projects (default: parent of this repo)')
    ap.add_argument('-o', '--output', type=Path, default=None, help=f'HTML path (default {default_output()})')
    ap.add_argument('--json', action='store_true', help='print the index as JSON instead')
    ap.add_argument('--open', action='store_true', help='open the page in the default browser')
    args = ap.parse_args(argv)
    roots = [Path(r).expanduser().resolve() for r in args.roots] or default_roots()
    missing = [str(r) for r in roots if not r.is_dir()]
    if missing:
        print('Not a folder: ' + ', '.join(missing), file=sys.stderr)
        return 2
    projects = scan(roots)
    data = {'version': version(), 'roots': [str(r) for r in roots],
            'generated': dt.datetime.now().astimezone().isoformat(timespec='seconds'),
            'projects': projects}
    if args.json:
        print(json.dumps(data, indent=2))
        return 0
    out = (args.output or default_output()).expanduser()
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render(data), encoding='utf-8')
    counts = {}
    for p in projects:
        counts[p['layout']] = counts.get(p['layout'], 0) + 1
    print(f'{out}\n{len(projects)} projects: ' + ', '.join(f'{v} {k}' for k, v in sorted(counts.items())))
    if args.open:
        webbrowser.open(out.as_uri())
    return 0


if __name__ == '__main__':
    sys.exit(main())
