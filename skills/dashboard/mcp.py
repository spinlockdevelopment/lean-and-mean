#!/usr/bin/env python3
"""MCP server on stdio: list projects, read and edit their verify and backlog files.

The plugin manifest starts it. One JSON-RPC message per line; logs go to stderr.
service.py serves the same handler over HTTP with REMOTE_TOOLS, behind a bearer token.
Python 3.9, standard library only.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import dashboard  # noqa: E402
import sidefiles  # noqa: E402

PROTOCOLS = ('2025-11-25', '2025-06-18', '2025-03-26', '2024-11-05')
PROJECT = {'type': 'string', 'description': 'Project folder; default the current project'}
TOOLS = [
    {'name': 'projects',
     'description': ('Projects under folders, with verify, backlog and P1 counts. focus is the user\'s mark: work on '
                     'forefront projects first; leave back_burner ones alone unless the user names one (only path, '
                     'name and focus are listed for them); null is unmarked.'),
     'inputSchema': {'type': 'object', 'properties': {
         'roots': {'type': 'array', 'items': {'type': 'string'},
                   'description': 'Folders that hold projects; default the parent of the current project'}}}},
    {'name': 'agents',
     'description': "A project's Goal, Check and Next from AGENTS.md.",
     'inputSchema': {'type': 'object', 'properties': {'project': PROJECT}}},
    {'name': 'items',
     'description': "A project's AGENTS-VERIFY.md and AGENTS-BACKLOG.md items, numbered, with raw text.",
     'inputSchema': {'type': 'object', 'properties': {'project': PROJECT}}},
    {'name': 'edit',
     'description': ('Edit one verify or backlog item in place. pass, drop, delete remove it; fail removes a '
                     'check and adds a P1 backlog item (text: what was seen); add, edit (text, p), move (to). '
                     'expect is the item raw text from items; a changed file is refused.'),
     'inputSchema': {'type': 'object', 'required': ['file', 'action'], 'properties': {
         'project': PROJECT,
         'file': {'type': 'string', 'enum': ['verify', 'backlog']},
         'action': {'type': 'string', 'enum': sorted(sidefiles.ACTIONS)},
         'index': {'type': 'integer'},
         'expect': {'type': 'string'},
         'text': {'type': 'string', 'description': 'Item text; later lines become sub items'},
         'p': {'type': 'integer', 'enum': [1, 2, 3]},
         'to': {'type': 'integer', 'description': 'New index for move'}}}},
]


# Remote: no free roots, projects only by the path or folder name `projects` returns,
# and a single-use sign-in link for the dashboard page.
REMOTE_PROJECT = {'type': 'string', 'description': 'Project path or folder name from projects'}


def _remote(tool: dict) -> dict:
    tool = json.loads(json.dumps(tool))
    props = tool['inputSchema']['properties']
    props.pop('roots', None)
    if 'project' in props:
        props['project'] = REMOTE_PROJECT
        tool['inputSchema']['required'] = ['project'] + tool['inputSchema'].get('required', [])
    return tool


def _loop(name: str, description: str) -> dict:
    # Only a project: a caller with the remote token must not be able to hand a run its prompt.
    return {'name': name, 'description': description, 'inputSchema': {
        'type': 'object', 'required': ['project'], 'additionalProperties': False,
        'properties': {'project': REMOTE_PROJECT}}}


LOOP_TOOLS = [
    _loop('loop_start', 'Start the agent loop on a project: a Claude run does ## Next (or the top P1 backlog item), '
                        'endsession closes it, the next run starts. Only for projects the user turned the loop on for.'),
    _loop('loop_status', 'The loop on a project: what the running step does now (live), last summary, open questions, '
                         'PR links, denied actions, plan usage, why it stopped, and time, tokens and list price for the '
                         'last runs, in total and per merged pull request.'),
    _loop('loop_stop', 'End the running step, close the session with endsession, and stop. The work is kept.')]

REMOTE_TOOLS = [_remote(t) for t in TOOLS] + LOOP_TOOLS + [
    {'name': 'sessions',
     'description': ('Open Claude sessions in the projects: status, idle minutes, prompt cache warm or cold, context '
                     'size. start_fresh: /endsession closed it and its cache is cold, so do not message it; its work is '
                     'in AGENTS.md: start a new session or loop_start.'),
     'inputSchema': {'type': 'object', 'properties': {}}},
    {'name': 'open_dashboard',
     'description': 'A single-use link, valid 5 minutes, that signs a browser tab in to the dashboard page.',
     'inputSchema': {'type': 'object', 'properties': {}}}]


def base() -> Path:
    return Path(os.environ.get('CLAUDE_PROJECT_DIR') or os.getcwd())


def project_dir(value) -> Path:
    path = (base() / str(value)).resolve() if value else base().resolve()
    if not (path / 'AGENTS.md').is_file():
        raise sidefiles.EditError('no AGENTS.md in ' + str(path))
    return path


def summary(projects: list[dict]) -> list[dict]:
    """Forefront first, back burner last and short: a caller should spend nothing on those."""
    order = {'forefront': 0, None: 1, 'back_burner': 2}
    out = []
    for p in sorted((p for p in projects if p['layout'] != 'none'), key=lambda p: order[p['focus']]):
        row = {'path': p['path'], 'name': p['name'], 'focus': p['focus']}
        if p['focus'] != 'back_burner':
            row.update(layout=p['layout'], verify=len(p['verify']), backlog=len(p['backlog']),
                       p1=sum(1 for b in p['backlog'] if b['p'] == 1), not_done=p['ship'], triage_due=p['triage'])
        out.append(row)
    return out


def call(name: str, args: dict, path: Path | None = None):
    """Run a tool. The HTTP server passes `path`, already resolved to a project it scanned."""
    if name == 'projects':
        roots = [Path(r).expanduser().resolve() for r in args.get('roots') or []]
        if not roots:
            top = dashboard.git(base(), 'rev-parse', '--show-toplevel')
            roots = [Path(top).parent if top else base().parent]
        return summary(dashboard.scan(roots))
    path = path or project_dir(args.get('project'))
    if name == 'agents':
        row = dashboard.project(path, path.parent, dashboard.BLOCK_FILE.read_text())
        return {'project': str(path), 'goal': row['goal'], 'check': row['check'], 'next': row['next']}
    if name == 'items':
        return items(path)
    if name == 'edit':
        kw = {'index': args.get('index'), 'expect': args.get('expect'), 'body': args.get('text'),
              'p': args.get('p'), 'to': args.get('to')}
        result = sidefiles.edit(path, str(args.get('file')), str(args.get('action')),
                                **{k: v for k, v in kw.items() if v is not None})
        return dict(result, **items(path))
    raise sidefiles.EditError('unknown tool ' + name)


def items(path: Path) -> dict:
    out = {'project': str(path)}
    for kind, name in sidefiles.FILES.items():
        f = path / name
        out[kind] = sidefiles.public(sidefiles.parse(f.read_text(encoding='utf-8'))) if f.exists() else None
    return out


def handle(msg: dict, tools: list | None = None, run=None) -> dict | None:
    method, mid, params = msg.get('method'), msg.get('id'), msg.get('params') or {}
    if mid is None:
        return None  # notification
    if method == 'initialize':
        asked = params.get('protocolVersion')
        result = {'protocolVersion': asked if asked in PROTOCOLS else PROTOCOLS[0],
                  'capabilities': {'tools': {}},
                  'serverInfo': {'name': 'lean-and-mean-dashboard', 'version': dashboard.version()}}
    elif method == 'ping':
        result = {}
    elif method == 'tools/list':
        result = {'tools': tools or TOOLS}
    elif method == 'tools/call':
        try:
            data = (run or call)(str(params.get('name')), params.get('arguments') or {})
            result = {'content': [{'type': 'text', 'text': json.dumps(data, ensure_ascii=False)}], 'isError': False}
        except sidefiles.EditError as e:
            result = {'content': [{'type': 'text', 'text': str(e)}], 'isError': True}
        except Exception as e:  # noqa: BLE001 - a tool error must not end the server
            result = {'content': [{'type': 'text', 'text': 'failed: %s' % e}], 'isError': True}
    else:
        return {'jsonrpc': '2.0', 'id': mid, 'error': {'code': -32601, 'message': 'method not found'}}
    return {'jsonrpc': '2.0', 'id': mid, 'result': result}


def main() -> int:
    for line in sys.stdin:
        if not line.strip():
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            reply = {'jsonrpc': '2.0', 'id': None, 'error': {'code': -32700, 'message': 'parse error'}}
        else:
            reply = handle(msg) if isinstance(msg, dict) else None
        if reply is not None:
            sys.stdout.write(json.dumps(reply) + '\n')
            sys.stdout.flush()
    return 0


if __name__ == '__main__':
    sys.exit(main())
