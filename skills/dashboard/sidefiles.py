"""Read and edit AGENTS-VERIFY.md and AGENTS-BACKLOG.md line by line.

An item is a `- ` line at column 0 plus its indented continuation lines (sub
items). Edits touch only the lines of the items they name; every other byte
stays. Each edit carries the item's raw text as last read, and is refused when
the file no longer holds it (a session may have edited the file meanwhile).
Python 3.9, standard library only.
"""
from __future__ import annotations

import os
from pathlib import Path
import re
import tempfile
import threading

FILES = {'verify': 'AGENTS-VERIFY.md', 'backlog': 'AGENTS-BACKLOG.md'}
HEADINGS = {'verify': '# Verify — checks only a person can make',
            'backlog': '# Backlog — later work, P1 to P3'}
POINTERS = {'verify': '- [AGENTS-VERIFY.md](AGENTS-VERIFY.md) — checks only a person can make',
            'backlog': '- [AGENTS-BACKLOG.md](AGENTS-BACKLOG.md) — later work, P1 to P3'}
PRIO = re.compile(r'P([1-3])\s*[—–-]+\s*(.*)')
ACTIONS = {'pass', 'drop', 'fail', 'delete', 'add', 'edit', 'move'}
_lock = threading.Lock()  # one writer per process; `expect` guards against other processes


class EditError(Exception):
    """A refused edit. `stale` is True when the file changed under the caller."""

    def __init__(self, message: str, stale: bool = False):
        super().__init__(message)
        self.stale = stale


def parse(text: str | None) -> list[dict]:
    """Items with their line span [start, end) in `text.splitlines()`."""
    lines = (text or '').splitlines()
    items: list[dict] = []
    open_ = False
    for n, line in enumerate(lines):
        if line.startswith('- '):
            items.append({'start': n, 'end': n + 1})
            open_ = True
        elif open_ and line[:1] in (' ', '\t') and line.strip():
            items[-1]['end'] = n + 1  # blank lines inside an item stay part of it
        elif line.strip():
            open_ = False
    for i, it in enumerate(items):
        own = lines[it['start']:it['end']]
        head = own[0][2:].strip()
        m = PRIO.match(head)
        it.update({
            'i': i,
            'raw': '\n'.join(own),
            'p': int(m.group(1)) if m else 0,
            'head': m.group(2) if m else head,
            'sub': [l.strip() for l in own[1:] if l.strip()],
        })
        it['text'] = ' '.join([own[0][2:].strip()] + it['sub'])
    return items


def public(items: list[dict]) -> list[dict]:
    return [{k: it[k] for k in ('i', 'raw', 'p', 'head', 'sub')} for it in items]


def item_lines(kind: str, text: str, p: int | None) -> list[str]:
    """`text`: first line is the item, later lines are its sub items."""
    rows = [r.rstrip() for r in str(text).replace('\r\n', '\n').split('\n')]
    rows = [r for r in rows if r.strip()]
    if not rows:
        raise EditError('text is empty')
    head = rows[0].strip()
    if head.startswith('- '):
        head = head[2:].strip()
    if kind == 'backlog':
        m = PRIO.match(head)
        if m:
            head, p = m.group(2), p or int(m.group(1))
        head = 'P%d — %s' % (p or 2, head)
    # Indented sub lines keep their depth; unindented ones become first-level sub items.
    return ['- ' + head] + [r if r[:1] in (' ', '\t') else '  ' + r.strip() for r in rows[1:]]


def _find(items: list[dict], index, expect: str) -> dict:
    if expect is None:
        raise EditError('expect (the item as last read) is required')
    if isinstance(index, int) and 0 <= index < len(items) and items[index]['raw'] == expect:
        return items[index]
    same = [it for it in items if it['raw'] == expect]
    if len(same) == 1:
        return same[0]
    raise EditError('the file changed since it was read; reload it', stale=True)


def _insert_at(kind: str, items: list[dict], p: int) -> int:
    """Line number for a new item: after the last item of its priority or better."""
    if not items:
        return -1
    if kind == 'backlog':
        before = [it for it in items if it['p'] and it['p'] <= p]
        if before:
            return before[-1]['end']
        return items[0]['start']
    return items[-1]['end']


def _split(text: str) -> tuple:
    """Lines plus the file's newline style and final newline, so a rewrite keeps both."""
    nl = '\r\n' if '\r\n' in text else '\n'
    return text.splitlines(), nl, text.endswith(('\n', '\r'))


def _join(lines: list[str], nl: str, final: bool) -> str:
    out = nl.join(lines)
    return out + nl if out and final else out


def _check(kind, action, index, expect, body, p, to) -> None:
    if kind not in FILES:
        raise EditError('file must be verify or backlog')
    if action not in ACTIONS or (action == 'fail' and kind != 'verify'):
        raise EditError('unknown action %r for %s' % (action, kind))
    if p is not None and (type(p) is not int or p not in (1, 2, 3)):
        raise EditError('p must be 1, 2 or 3')
    for name, value, kind_ in (('index', index, int), ('to', to, int), ('expect', expect, str), ('text', body, str)):
        if value is not None and (type(value) is not kind_):
            raise EditError('%s must be %s' % (name, 'an integer' if kind_ is int else 'a string'))


def apply(text: str | None, kind: str, action: str, index=None, expect: str | None = None,
          body: str | None = None, p: int | None = None, to: int | None = None) -> str:
    """Return the new file text. `text` None means the file does not exist."""
    _check(kind, action, index, expect, body, p, to)
    lines, nl, final = _split(text if text is not None else HEADINGS[kind] + '\n')
    items = parse('\n'.join(lines))

    def put(new: list[str], prio: int) -> None:
        """Insert where the format's sort order puts it."""
        at = _insert_at(kind, parse('\n'.join(lines)), prio)
        if at < 0:
            while lines and not lines[-1].strip():
                lines.pop()
            lines.extend([''] + new if lines else new)
        else:
            lines[at:at] = new

    if action == 'add':
        put(item_lines(kind, body or '', p), p or 2)
    else:
        it = _find(items, index, expect)
        if action in ('pass', 'drop', 'delete', 'fail'):
            del lines[it['start']:it['end']]
        elif action == 'edit':
            if body is None:
                body = '\n'.join([it['head']] + it['raw'].split('\n')[1:])
            new = item_lines(kind, body, p or it['p'] or None)
            if kind == 'backlog' and p and p != it['p']:
                del lines[it['start']:it['end']]  # a new priority re-files the item in sorted order
                put(new, p)
            else:
                lines[it['start']:it['end']] = new
        elif action == 'move':
            if to is None or not 0 <= to < len(items):
                raise EditError('to must be an item index')
            own, target = lines[it['start']:it['end']], items[to]
            if to > it['i']:
                lines[target['end']:target['end']] = own
                del lines[it['start']:it['end']]
            elif to < it['i']:
                del lines[it['start']:it['end']]
                lines[target['start']:target['start']] = own
    return _join(lines, nl, final or text is None)


def _write(path: Path, text: str) -> None:
    fd, tmp = tempfile.mkstemp(prefix='.' + path.name + '.', dir=str(path.parent))
    try:
        with os.fdopen(fd, 'w', encoding='utf-8', newline='') as f:
            f.write(text)
        os.chmod(tmp, path.stat().st_mode & 0o777 if path.exists() else 0o644)
        os.replace(tmp, str(path))
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def _read(path: Path) -> str | None:
    try:
        with open(path, encoding='utf-8', newline='') as f:
            return f.read()
    except FileNotFoundError:
        return None
    except UnicodeDecodeError:
        raise EditError(path.name + ' is not UTF-8; edit it by hand')


def _pointer(project: Path, kind: str, present: bool) -> None:
    """Keep the Notes & Pointers line in step with the side file's existence."""
    agents = project / 'AGENTS.md'
    text = _read(agents)
    if text is None:
        return
    lines, nl, final = _split(text)
    name = FILES[kind]
    has = [n for n, l in enumerate(lines) if l.startswith('- [%s](%s)' % (name, name))]
    if present and not has and '## Notes & Pointers' in lines:
        at = lines.index('## Notes & Pointers') + 1
        while at < len(lines) and not lines[at].startswith('- ') and not lines[at].startswith('## '):
            at += 1
        lines.insert(at, POINTERS[kind])
    elif not present and has:
        del lines[has[0]]
    else:
        return
    _write(agents, _join(lines, nl, final))


def edit(project: Path, kind: str, action: str, **kw) -> dict:
    """Apply one action to a project's side file on disk; return what changed."""
    _check(kind, action, kw.get('index'), kw.get('expect'), kw.get('body'), kw.get('p'), kw.get('to'))
    with _lock:
        path = project / FILES[kind]
        before = _read(path)
        if before is None and action != 'add':
            raise EditError(FILES[kind] + ' does not exist', stale=True)
        after = apply(before, kind, action, **kw)  # validates before anything is written
        if action == 'fail':
            it = _find(parse(before), kw.get('index'), kw.get('expect'))
            note = (kw.get('body') or '').strip()
            failed = 'Failed check: ' + it['text'] + ((' Seen: ' + note) if note else '')
            # Write the backlog first: a crash between the two leaves the check, not a lost failure.
            edit_unlocked(project, 'backlog', 'add', body=failed, p=1)
        if parse(after):
            _write(path, after)
            if before is None:
                _pointer(project, kind, True)
        else:
            path.unlink()
            _pointer(project, kind, False)
        return {'file': FILES[kind], 'deleted': not parse(after)}


def edit_unlocked(project: Path, kind: str, action: str, **kw) -> None:
    path = project / FILES[kind]
    before = _read(path)
    _write(path, apply(before, kind, action, **kw))
    if before is None:
        _pointer(project, kind, True)
