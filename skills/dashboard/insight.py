#!/usr/bin/env python3
"""What runs and sessions are doing and what they cost: read-only views for the page and MCP.

Loop runs are read from the stream files loop.py keeps (`N-work.jsonl`, `N-endsession.jsonl`);
finished ones go to `history.json`, which a new start does not clear. Sessions come from
`claude agents --json` plus the end of each transcript. Output leaves this machine through the
tunnel, so it holds short bounded fields and never a tool's result.
Python 3.9, standard library only.
"""
from __future__ import annotations

import datetime as dt
import json
import os
from pathlib import Path
import re
import subprocess
import time

HISTORY = 'history.json'
KEEP_RUNS = 200
TAIL = 1_000_000               # bytes of a transcript read for its cache age and last prompt
PR_LINK = re.compile(r'https://github\.com/[\w.-]+/[\w.-]+/pull/\d+')
END_COMMAND = re.compile(r'<command-name>/(?:lean-and-mean:)?endsession</command-name>')


def stamp(value) -> float | None:
    """Epoch seconds of an ISO time, `Z` and `+0000` included (3.9's fromisoformat takes neither)."""
    try:
        s = re.sub(r'([+-]\d\d)(\d\d)$', r'\1:\2', str(value).replace('Z', '+00:00'))
        return dt.datetime.fromisoformat(s).timestamp()
    except ValueError:
        return None


def iso(t: float) -> str:
    return dt.datetime.fromtimestamp(t).astimezone().isoformat(timespec='seconds')


def clip(text, n: int) -> str:
    s = ' '.join(str(text or '').split())
    return s if len(s) <= n else s[:n - 1] + '…'


# --- one step's stream -----------------------------------------------------------

def events(path: Path):
    """The stream's events without tool results, which are most of its bytes."""
    try:
        with open(path, 'rb') as f:
            for line in f:
                if b'"type":"user"' in line[:200] or not line.endswith(b'\n'):
                    continue
                try:
                    e = json.loads(line)
                except ValueError:
                    continue
                if isinstance(e, dict):
                    yield e
    except OSError:
        return


def what(tool: str, args: dict, tree: str) -> str:
    text = args.get('description') or args.get('command') or args.get('file_path') or args.get('pattern') \
        or args.get('query') or args.get('skill') or args.get('url') or ''
    if tree:
        text = str(text).replace('cd %s && ' % tree, '').replace(tree + '/', '').replace(tree, '.')
    return clip(text, 140)


class Step:
    """One stream file, summed up."""

    def __init__(self, path: Path):
        self.id = self.tree = self.model = None
        self.first = self.last = None
        self.said, self.final, self.context, self.usage, self.result = '', '', None, {}, {}
        self.actions: list[dict] = []
        turns, tools = set(), 0
        for e in events(path):
            t = stamp(e.get('timestamp') or e.get('written_at')) if e.get('timestamp') or e.get('written_at') else None
            if t:
                self.first, self.last = self.first or t, t
            kind = e.get('type')
            self.id = e.get('session_id') or self.id
            if kind == 'system' and e.get('subtype') == 'init':
                self.tree, self.model = e.get('cwd'), e.get('model')
            elif kind == 'rate_limit_event':
                for name, w in ((e.get('rate_limit_info') or {}).get('unifiedWindows') or {}).items():
                    if isinstance(w.get('utilization'), (int, float)):
                        self.usage[name] = w['utilization']
            elif kind == 'result':
                self.result = e
            elif kind == 'assistant' and not e.get('parent_tool_use_id'):
                m = e.get('message') or {}
                turns.add(m.get('id'))
                u = m.get('usage') or {}
                # Input is final when a message starts; its output count here is only a placeholder.
                self.context = sum(u.get(k) or 0 for k in (
                    'input_tokens', 'cache_read_input_tokens', 'cache_creation_input_tokens')) or self.context
                for b in m.get('content') or []:
                    if b.get('type') == 'text' and b.get('text', '').strip():
                        self.said, self.final = clip(b['text'], 400), b['text']
                    elif b.get('type') == 'tool_use':
                        tools += 1
                        self.actions = (self.actions + [{
                            'at': iso(t) if t else None, 'tool': clip(b.get('name'), 60),
                            'what': what(b.get('name'), b.get('input') or {}, self.tree or '')}])[-8:]
        self.turns, self.tools = len(turns), tools


def live(folder: Path, st: dict) -> dict | None:
    """What the running step is doing now, or None between steps."""
    m = re.match(r'run (\d+): (\w+)$', st.get('step') or '')
    if not m:
        return None
    path = folder / ('%s-%s.jsonl' % m.groups())
    if not path.exists():
        return None
    s, now = Step(path), time.time()
    return {'run': int(m.group(1)), 'step': m.group(2), 'model': s.model,
            'step_minutes': round((now - s.first) / 60, 1) if s.first else None,
            'quiet_seconds': round(now - s.last) if s.last else None,
            'turns': s.turns, 'tool_calls': s.tools, 'context_tokens': s.context,
            'usage': s.usage, 'said': s.said, 'actions': s.actions}


# --- finished runs -----------------------------------------------------------------

def spent(work: dict, end: dict) -> dict:
    """{model: usage row} of one run. A resumed session reports totals that include the step
    before it, so the endsession result replaces the work result unless it is smaller."""
    a, b = work.get('modelUsage') or {}, end.get('modelUsage') or {}
    if not a or not b:
        return b or a
    if (end.get('total_cost_usd') or 0) >= (work.get('total_cost_usd') or 0):
        return b
    out = {k: dict(v) for k, v in a.items()}
    for model, row in b.items():
        have = out.setdefault(model, {})
        for k, v in row.items():
            if isinstance(v, (int, float)) and k not in ('contextWindow', 'maxOutputTokens'):
                have[k] = (have.get(k) or 0) + v
    return out


def record(folder: Path, n: int) -> dict | None:
    """One run's time, tokens and outcome, from its stream files."""
    path = folder / ('%d-work.jsonl' % n)
    if not path.exists():
        return None
    work, end = Step(path), Step(folder / ('%d-endsession.jsonl' % n))
    models = spent(work.result, end.result)
    # A step can hold several results (a background task wakes it again), each timing only its own turn.
    seconds = sum(max((s.result.get('duration_ms') or 0) / 1000, (s.last or 0) - (s.first or 0)) for s in (work, end))
    report = work.result.get('structured_output')
    report = report if isinstance(report, dict) else {}
    # Both steps end in a report, so endsession's summary, with its links, is only in its last message.
    text = '\n'.join(str(s) for s in (report.get('summary'), work.result.get('result'), end.final, end.result.get('result')) if s)

    def total(key: str) -> int:
        return sum(row.get(key) or 0 for row in models.values())
    return {'id': work.id or '%d-%d' % (n, path.stat().st_mtime), 'run': n,
            'started': iso(work.first or path.stat().st_mtime), 'minutes': round(seconds / 60, 1),
            'status': report.get('status'), 'tests': report.get('tests'), 'summary': clip(report.get('summary'), 300),
            'prs': list(dict.fromkeys(PR_LINK.findall(text))), 'landed': False,
            'tree': Path(work.tree).name if work.tree else None, 'turns': work.turns + end.turns,
            'tokens': {'input': total('inputTokens'), 'output': total('outputTokens'),
                       'cache_read': total('cacheReadInputTokens'), 'cache_write': total('cacheCreationInputTokens')},
            'list_price_usd': round(total('costUSD'), 2),
            'by_model': {m: round(row.get('costUSD') or 0, 2) for m, row in models.items()}}


def read_json(path: Path, default):
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return default
    return data if isinstance(data, type(default)) else default


def write_history(folder: Path, runs: list[dict]) -> None:
    path = folder / HISTORY
    tmp = path.with_name('%s.%d.tmp' % (HISTORY, os.getpid()))
    tmp.write_text(json.dumps(runs[-KEEP_RUNS:], indent=1))
    os.replace(str(tmp), str(path))


def session_of(path: Path) -> str | None:
    return next((e['session_id'] for e in events(path) if e.get('session_id')), None)


def history(folder: Path, st: dict) -> list[dict]:
    """Recorded runs, then those whose stream files are here but which nothing recorded yet
    (a loop.py from before 6.10.0, or a crash). The run in progress is not one of them."""
    runs = read_json(folder / HISTORY, [])
    seen = {r.get('id') for r in runs}
    busy = st.get('runs') if st.get('state') == 'running' else None
    for n in sorted(int(p.name.split('-')[0]) for p in folder.glob('*-work.jsonl') if p.name.split('-')[0].isdigit()):
        if n == busy or session_of(folder / ('%d-work.jsonl' % n)) in seen:
            continue  # recorded: do not read the whole stream again on each poll
        r = record(folder, n)
        if r and r['id'] not in seen:
            kept = Path(st['worktree']).name if st.get('worktree') else None
            runs.append(dict(r, landed=bool(r['tree']) and r['tree'] != kept))
    return runs


def archive(folder: Path, st: dict) -> None:
    """Record what the stream files hold. loop.py calls it before a new start deletes them."""
    runs = history(folder, dict(st, state='stopped'))
    if runs:
        write_history(folder, runs)


def mark_landed(folder: Path, tree: str) -> None:
    """The worktree's commits reached the default branch: every run that worked in it landed."""
    runs = read_json(folder / HISTORY, [])
    if any(r.get('tree') == tree and not r.get('landed') for r in runs):
        write_history(folder, [dict(r, landed=True) if r.get('tree') == tree else r for r in runs])


def settle(folder: Path, gh: str, env: dict) -> None:
    """Ask GitHub about runs that did not land: a pull request the user squash-merged by hand never shows
    in the worktree. Only a pull request from the run's own branch counts."""
    for r in read_json(folder / HISTORY, []):
        for url in [] if r.get('landed') or not r.get('tree') else r.get('prs') or []:
            try:
                out = subprocess.run([gh, 'pr', 'view', url, '--json', 'state,headRefName'], env=env,
                                     stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=20)
                pr = json.loads(out.stdout)
            except (OSError, ValueError, subprocess.TimeoutExpired):
                continue
            if pr.get('state') == 'MERGED' and pr.get('headRefName') == 'loop/' + r['tree']:
                mark_landed(folder, r['tree'])


def totals(runs: list[dict]) -> dict | None:
    """Sums, and the averages per merged pull request. The cost of runs that did not land counts too.
    lean: a merged PR is a PR link in a landed run's report; ask GitHub if a report names other PRs."""
    if not runs:
        return None
    prs = {u for r in runs if r.get('landed') for u in r.get('prs') or []}
    out = {'runs': len(runs), 'landed_runs': sum(1 for r in runs if r.get('landed')), 'merged_prs': len(prs),
           'minutes': round(sum(r.get('minutes') or 0 for r in runs), 1),
           'tokens': {k: sum((r.get('tokens') or {}).get(k) or 0 for r in runs)
                      for k in ('input', 'output', 'cache_read', 'cache_write')},
           'list_price_usd': round(sum(r.get('list_price_usd') or 0 for r in runs), 2)}
    if prs:
        out['per_merged_pr'] = {'minutes': round(out['minutes'] / len(prs), 1),
                                'output_tokens': round(out['tokens']['output'] / len(prs)),
                                'list_price_usd': round(out['list_price_usd'] / len(prs), 2)}
    return out


# --- sessions ------------------------------------------------------------------------

def transcript(claude_home: Path, session: str) -> Path | None:
    if not re.fullmatch(r'[0-9a-fA-F-]{36}', session):
        return None
    return next(iter((claude_home / 'projects').glob('*/%s.jsonl' % session)), None)


def last_state(path: Path) -> dict:
    """When the session last called the model, how full it is, and whether /endsession was its last prompt."""
    size = path.stat().st_size
    with open(path, 'rb') as f:
        f.seek(max(0, size - TAIL))
        lines = f.read().split(b'\n')[1 if size > TAIL else 0:]
    at = context = None
    ttl, closed = 3600, False
    for line in lines:
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if not isinstance(e, dict) or e.get('isSidechain'):
            continue
        m = e.get('message') if isinstance(e.get('message'), dict) else {}
        if e.get('type') == 'assistant' and m.get('usage'):
            u = m['usage']
            n = sum(u.get(k) or 0 for k in ('input_tokens', 'cache_read_input_tokens', 'cache_creation_input_tokens'))
            if not n:
                continue  # an error the client wrote, not a request
            at, context = stamp(e.get('timestamp')) or at, n
            made = u.get('cache_creation') or {}
            if made.get('ephemeral_1h_input_tokens') or made.get('ephemeral_5m_input_tokens'):
                ttl = 3600 if made.get('ephemeral_1h_input_tokens') else 300
        elif e.get('type') == 'user' and not e.get('isMeta'):
            c = m.get('content')
            if isinstance(c, list):
                if any(isinstance(b, dict) and b.get('type') == 'tool_result' for b in c):
                    continue
                c = ' '.join(str(b.get('text', '')) for b in c if isinstance(b, dict))
            c = str(c or '')
            if END_COMMAND.search(c):
                closed = True
            elif c.strip() and not c.startswith(('<task-notification', '<local-command', 'This session is being continued')):
                closed = False
    return {'at': at, 'context': context, 'ttl': ttl, 'closed': closed}


def sessions(projects: dict[str, Path], claude: str, env: dict, trees: dict[str, str],
             claude_home: Path | None = None) -> list[dict]:
    """Open Claude sessions in the scanned projects. `trees` maps a project's loop worktree folder to it."""
    home = claude_home or Path.home() / '.claude'
    try:
        out = subprocess.run([claude, 'agents', '--json'], env=env, stdin=subprocess.DEVNULL,
                             capture_output=True, text=True, timeout=10)
        rows = json.loads(out.stdout)
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return []
    places = sorted([(p, p, False) for p in projects] + [(t, p, True) for t, p in trees.items()],
                    key=lambda x: -len(x[0]))
    found, now = [], time.time()
    for row in rows if isinstance(rows, list) else []:
        cwd = str(row.get('cwd') or '')
        place = next((x for x in places if cwd == x[0] or cwd.startswith(x[0] + '/')), None)
        if not place:
            continue  # not a scanned project: say nothing about it
        path = transcript(home, str(row.get('sessionId') or ''))
        try:
            s = last_state(path) if path else {}
        except OSError:
            s = {}
        left = s['at'] + s['ttl'] - now if s.get('at') else None
        cold = left is not None and left <= 0
        found.append({'project': place[1], 'id': row.get('sessionId'), 'name': clip(row.get('name'), 80),
                      'kind': 'loop' if place[2] else 'session', 'status': row.get('status'),
                      'idle_minutes': round((now - s['at']) / 60) if s.get('at') else None,
                      'cache': None if left is None else 'cold' if cold else 'warm',
                      'cache_minutes_left': max(0, round(left / 60)) if left is not None else None,
                      'context_tokens': s.get('context'), 'wrapped_up': bool(s.get('closed')),
                      'start_fresh': bool(s.get('closed')) and cold and row.get('status') != 'busy'})
    return found
