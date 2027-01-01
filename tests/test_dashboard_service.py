"""Dashboard service: side-file edits keep every other byte, the HTTP trust boundary, MCP on stdio, install files."""
import http.client
import json
import os
from pathlib import Path
import platform
import re
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'skills/dashboard'))
import service  # noqa: E402
import sidefiles  # noqa: E402

BACKLOG = ('# Backlog — later work, P1 to P3\n\n'
           '- P1 — first\n  - sub a\n    - deeper\n'
           '- P2 — second  \n'
           '<!-- keep me -->\n'
           '- P3 — third\n')
VERIFY = '# Verify — checks only a person can make\n\n- open it — abc1234\n- tap it\n  on the phone — 6.5.0\n'


def setUpModule():
    # Never this machine's real plugin registry: the page's behind notice would depend on it.
    temp = tempfile.TemporaryDirectory()
    unittest.addModuleCleanup(temp.cleanup)
    base = Path(temp.name)
    for owner, name, value in ((service.dashboard, 'REGISTRY', base / 'no-registry.json'),
                               (service.dashboard, 'FOCUS_FILE', base / 'focus.json'),  # nor the user's marks and loops
                               (service.loop, 'CONFIG_FILE', base / 'loop.json'),
                               (service.loop, 'STATE_ROOT', base / 'loop-state')):
        p = mock.patch.object(owner, name, value)
        p.start()
        unittest.addModuleCleanup(p.stop)


AGENTS = '# X\n\n## Next\nWork.\n\n## Notes & Pointers\n- [AGENTS-VERIFY.md](AGENTS-VERIFY.md) — checks only a person can make\n- History: `git log`.\n'


class SideFiles(unittest.TestCase):
    def test_parse_sub_items(self):
        items = sidefiles.parse(BACKLOG)
        self.assertEqual([i['p'] for i in items], [1, 2, 3])
        self.assertEqual(items[0]['sub'], ['- sub a', '- deeper'])
        self.assertEqual(items[0]['raw'], '- P1 — first\n  - sub a\n    - deeper')

    def test_delete_keeps_other_bytes(self):
        it = sidefiles.parse(BACKLOG)[1]
        out = sidefiles.apply(BACKLOG, 'backlog', 'delete', index=1, expect=it['raw'])
        self.assertEqual(out, BACKLOG.replace('- P2 — second  \n', ''))

    def test_stale_expect_refused_and_shift_found(self):
        with self.assertRaises(sidefiles.EditError) as e:
            sidefiles.apply(BACKLOG, 'backlog', 'delete', index=0, expect='- P1 — gone')
        self.assertTrue(e.exception.stale)
        # The item moved: found by its text, not its old index.
        out = sidefiles.apply(BACKLOG, 'backlog', 'delete', index=0, expect='- P3 — third')
        self.assertNotIn('third', out)

    def test_edit_priority_keeps_sub_depth(self):
        it = sidefiles.parse(BACKLOG)[0]
        out = sidefiles.apply(BACKLOG, 'backlog', 'edit', index=0, expect=it['raw'], p=3)
        self.assertIn('- P3 — first\n  - sub a\n    - deeper\n', out)

    def test_add_sorts_into_priority_and_move(self):
        out = sidefiles.apply(BACKLOG, 'backlog', 'add', body='new one\nits detail', p=1)
        self.assertIn('    - deeper\n- P1 — new one\n  its detail\n- P2', out)
        items = sidefiles.parse(out)
        out2 = sidefiles.apply(out, 'backlog', 'move', index=2, expect=items[2]['raw'], to=0)
        self.assertEqual(sidefiles.parse(out2)[0]['head'], 'second')
        self.assertIn('<!-- keep me -->', out2)

    def test_disk_fail_empties_file_and_fixes_pointers(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)
            (p / 'AGENTS.md').write_text(AGENTS)
            (p / 'AGENTS-VERIFY.md').write_text('# Verify — checks only a person can make\n\n- only one — abc\n')
            sidefiles.edit(p, 'verify', 'fail', index=0, expect='- only one — abc', body='it broke')
            self.assertFalse((p / 'AGENTS-VERIFY.md').exists())
            self.assertEqual((p / 'AGENTS-BACKLOG.md').read_text(),
                             '# Backlog — later work, P1 to P3\n\n- P1 — Failed check: only one — abc Seen: it broke\n')
            notes = (p / 'AGENTS.md').read_text()
            self.assertNotIn('AGENTS-VERIFY.md', notes)
            self.assertIn('- [AGENTS-BACKLOG.md](AGENTS-BACKLOG.md)', notes)

    def test_priority_change_refiles_in_order(self):
        it = sidefiles.parse(BACKLOG)[2]
        out = sidefiles.apply(BACKLOG, 'backlog', 'edit', index=2, expect=it['raw'], p=1)
        self.assertEqual([i['head'] for i in sidefiles.parse(out)], ['first', 'third', 'second'])
        self.assertEqual([i['p'] for i in sidefiles.parse(out)], [1, 1, 2])

    def test_crlf_and_no_final_newline_kept(self):
        text = BACKLOG.replace('\n', '\r\n').rstrip('\r\n')
        it = sidefiles.parse(text)[1]
        out = sidefiles.apply(text, 'backlog', 'delete', index=1, expect=it['raw'])
        self.assertEqual(out, text.replace('- P2 — second  \r\n', ''))

    def test_refusals_write_nothing(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)
            (p / 'AGENTS.md').write_text(AGENTS)
            (p / 'AGENTS-BACKLOG.md').write_text(BACKLOG)
            (p / 'AGENTS-VERIFY.md').write_bytes(b'- caf\xe9\n')
            with self.assertRaises(sidefiles.EditError):
                sidefiles.edit(p, 'backlog', 'fail', index=0, expect='- P1 — first\n  - sub a\n    - deeper')
            with self.assertRaises(sidefiles.EditError):
                sidefiles.edit(p, 'backlog', 'add', body=['not', 'text'])
            with self.assertRaises(sidefiles.EditError):
                sidefiles.edit(p, 'verify', 'pass', index=0, expect='- café')
            self.assertEqual((p / 'AGENTS-BACKLOG.md').read_text(), BACKLOG)
            self.assertEqual((p / 'AGENTS.md').read_text(), AGENTS)

    def test_bad_input(self):
        for kw in ({'action': 'fail'}, {'action': 'nope'}, {'action': 'add', 'body': ' '}, {'action': 'add', 'body': 'x', 'p': 7}):
            with self.assertRaises(sidefiles.EditError):
                sidefiles.apply(BACKLOG, 'backlog', **kw)


class Http(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / 'src'
        self.proj = self.root / 'proj'
        self.proj.mkdir(parents=True)
        (self.proj / 'AGENTS.md').write_text(AGENTS)
        (self.proj / 'AGENTS-VERIFY.md').write_text(VERIFY)
        (self.root / 'outside').mkdir()
        (self.root.parent / 'secret').mkdir()
        (self.root.parent / 'secret' / 'AGENTS.md').write_text('x')
        ready = threading.Event()
        box = {}

        def up(httpd):
            box['httpd'] = httpd
            ready.set()
        self.port = 0
        app_port = self.free_port()
        self.port = app_port
        t = threading.Thread(target=service.serve, args=([self.root], app_port, up), daemon=True)
        with mock.patch('signal.signal'):
            t.start()
            ready.wait(5)
        self.addCleanup(box['httpd'].shutdown)
        status, page = self.req('GET', '/')
        self.assertEqual(status, 200)
        self.token = re.search(r'"token": "([^"]+)"', page).group(1)

    def free_port(self):
        import socket
        s = socket.socket()
        s.bind(('127.0.0.1', 0))
        port = s.getsockname()[1]
        s.close()
        return port

    def req(self, method, path, body=None, headers=None):
        c = http.client.HTTPConnection('127.0.0.1', self.port, timeout=5)
        h = {'Host': '127.0.0.1:%d' % self.port}
        h.update(headers or {})
        c.request(method, path, body=json.dumps(body) if body is not None else None, headers=h)
        r = c.getresponse()
        return r.status, r.read().decode()

    def edit(self, body, **headers):
        h = {'Content-Type': 'application/json', 'X-LAM-Token': self.token}
        h.update(headers)
        return self.req('POST', '/api/edit', body, h)

    def test_round_trip(self):
        status, out = self.edit({'project': str(self.proj), 'file': 'verify', 'action': 'pass', 'index': 0,
                                 'expect': '- open it — abc1234'})
        self.assertEqual(status, 200, out)
        data = json.loads(out)
        self.assertEqual(len(data['project']['verify_items']), 1)
        self.assertNotIn('open it', (self.proj / 'AGENTS-VERIFY.md').read_text())

    def test_stale_is_409_with_fresh_project(self):
        status, out = self.edit({'project': str(self.proj), 'file': 'verify', 'action': 'pass', 'index': 0, 'expect': '- old'})
        self.assertEqual(status, 409)
        self.assertIn('project', json.loads(out))

    def test_refusals(self):
        good = {'project': str(self.proj), 'file': 'verify', 'action': 'add', 'body': 'x'}
        self.assertEqual(self.edit(good, **{'X-LAM-Token': 'wrong'})[0], 403)
        self.assertEqual(self.edit(good, Origin='http://evil.example')[0], 403)
        self.assertEqual(self.edit(good, Host='evil.example:%d' % self.port)[0], 421)
        self.assertEqual(self.req('GET', '/', headers={'Host': 'rebind.example'})[0], 421)
        # share.py and cloudflared rewrite Host to localhost but add forwarding headers.
        self.assertEqual(self.req('GET', '/', headers={'X-Forwarded-Host': 'x.trycloudflare.com'})[0], 421)
        self.assertEqual(self.edit(good, **{'X-Forwarded-For': '1.2.3.4'})[0], 421)
        self.assertEqual(self.edit(good, **{'Content-Type': 'text/plain'})[0], 415)
        for path in (str(self.root.parent / 'secret'), str(self.proj) + '/../../secret', '/etc'):
            self.assertEqual(self.edit(dict(good, project=path))[0], 400, path)
        self.assertFalse((self.root.parent / 'secret' / 'AGENTS-VERIFY.md').exists())
        self.assertEqual(self.edit(dict(good, file='../AGENTS'))[0], 400)
        self.assertEqual((self.proj / 'AGENTS-VERIFY.md').read_text(), VERIFY)


    def test_focus_loop_and_live(self):
        h = {'Content-Type': 'application/json', 'X-LAM-Token': self.token}
        mark = {'project': str(self.proj), 'focus': 'back_burner'}
        for path in ('/api/focus', '/api/loop'):
            self.assertEqual(self.req('POST', path, mark, dict(h, **{'X-LAM-Token': 'no'}))[0], 403)
            self.assertEqual(self.req('POST', path, mark, dict(h, Origin='http://evil.example'))[0], 403)
        focus = service.dashboard.FOCUS_FILE
        self.addCleanup(lambda: focus.exists() and focus.unlink())
        status, out = self.req('POST', '/api/focus', mark, h)
        self.assertEqual((status, json.loads(out)['project']['focus']), (200, 'back_burner'))
        self.assertEqual(self.req('POST', '/api/focus', dict(mark, focus='x'), h)[0], 400)
        self.assertEqual(self.req('POST', '/api/focus', dict(mark, project='/etc'), h)[0], 400)
        self.assertIsNone(json.loads(self.req('POST', '/api/focus', dict(mark, focus=None), h)[1])['project']['focus'])
        focus.write_text('{broken')
        self.assertEqual(self.req('GET', '/')[0], 200)  # the page still opens
        self.assertEqual(self.req('POST', '/api/focus', mark, h)[0], 400)
        self.assertEqual(focus.read_text(), '{broken')
        status, out = self.req('POST', '/api/loop', {'project': str(self.proj), 'action': 'start'}, h)
        self.assertEqual(status, 400)
        self.assertIn('the loop is off', out)
        self.assertEqual(self.req('POST', '/api/loop', {'project': str(self.proj), 'action': 'on'}, h)[0], 400)
        with mock.patch.object(service.insight, 'sessions', return_value=[]):
            status, out = self.req('GET', '/api/live')
        self.assertEqual((status, json.loads(out)['loops']), (200, {}))
        self.assertEqual(self.req('GET', '/api/live', headers={'Host': 'evil.example'})[0], 421)


class Mcp(unittest.TestCase):
    def test_initialize_list_call(self):
        with tempfile.TemporaryDirectory() as d:
            proj = Path(d) / 'proj'
            proj.mkdir()
            (proj / 'AGENTS.md').write_text(AGENTS)
            (proj / 'AGENTS-BACKLOG.md').write_text(BACKLOG)
            msgs = [
                {'jsonrpc': '2.0', 'id': 1, 'method': 'initialize',
                 'params': {'protocolVersion': '2025-06-18', 'capabilities': {}, 'clientInfo': {'name': 't', 'version': '1'}}},
                {'jsonrpc': '2.0', 'method': 'notifications/initialized'},
                {'jsonrpc': '2.0', 'id': 2, 'method': 'tools/list'},
                {'jsonrpc': '2.0', 'id': 3, 'method': 'tools/call', 'params': {'name': 'items', 'arguments': {}}},
                {'jsonrpc': '2.0', 'id': 4, 'method': 'tools/call', 'params': {'name': 'edit', 'arguments': {
                    'file': 'backlog', 'action': 'delete', 'index': 1, 'expect': '- P2 — second  '}}},
                {'jsonrpc': '2.0', 'id': 5, 'method': 'tools/call', 'params': {'name': 'edit', 'arguments': {
                    'file': 'backlog', 'action': 'delete', 'index': 1, 'expect': '- P2 — second  '}}},
                {'jsonrpc': '2.0', 'id': 6, 'method': 'server/discover'},
            ]
            out = subprocess.run([sys.executable, str(ROOT / 'skills/dashboard/mcp.py')],
                                 input='\n'.join(json.dumps(m) for m in msgs) + '\n', capture_output=True, text=True,
                                 env=dict(os.environ, CLAUDE_PROJECT_DIR=str(proj)), timeout=20)
            replies = {r['id']: r for r in map(json.loads, out.stdout.splitlines())}
            self.assertEqual(sorted(replies), [1, 2, 3, 4, 5, 6])
            self.assertEqual(replies[1]['result']['protocolVersion'], '2025-06-18')
            self.assertEqual([t['name'] for t in replies[2]['result']['tools']], ['projects', 'agents', 'items', 'edit'])
            self.assertEqual(len(json.loads(replies[3]['result']['content'][0]['text'])['backlog']), 3)
            self.assertFalse(replies[4]['result']['isError'])
            self.assertTrue(replies[5]['result']['isError'])
            self.assertEqual(replies[6]['error']['code'], -32601)
            self.assertNotIn('second', (proj / 'AGENTS-BACKLOG.md').read_text())


HOST = 'dash.example.com'


class Remote(unittest.TestCase):
    """The tunnel listener: bearer /mcp, single-use links, cookie page, scanned projects only."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        base = Path(self.temp.name)
        self.root = base / 'src'
        self.proj = self.root / 'proj'
        self.proj.mkdir(parents=True)
        (self.proj / 'AGENTS.md').write_text(AGENTS + '\n' + service.dashboard.BLOCK_FILE.read_text())
        (self.proj / 'AGENTS-VERIFY.md').write_text(VERIFY)
        (base / 'secret').mkdir()
        (base / 'secret' / 'AGENTS.md').write_text(AGENTS)
        for name, value in (('CONFIG', base / 'config'), ('TOKEN_FILE', base / 'config' / 'remote-token')):
            p = mock.patch.object(service, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.secret_token = service.make_token()
        self.local, self.port = Http.free_port(None), Http.free_port(None)
        ready, box = threading.Event(), {}

        def up(*servers):
            box['servers'] = servers
            ready.set()
        t = threading.Thread(target=service.serve, args=([self.root], self.local, up),
                             kwargs={'public_host': HOST, 'public_port': self.port}, daemon=True)
        with mock.patch('signal.signal'):
            t.start()
            ready.wait(5)
        for srv in box['servers']:
            self.addCleanup(srv.shutdown)
        self.n = 0

    def req(self, method, path, body=None, headers=None, raw=None):
        c = http.client.HTTPConnection('127.0.0.1', self.port, timeout=5)
        h = {'Host': HOST, 'X-Forwarded-For': '1.2.3.4', 'CF-Connecting-IP': '1.2.3.4'}  # a tunnel adds these
        h.update(headers or {})
        c.request(method, path, body=raw if raw is not None else (json.dumps(body) if body is not None else None),
                  headers=h)
        r = c.getresponse()
        return r.status, r.read().decode(), r

    def rpc(self, method, params=None, token=None):
        self.n += 1
        h = {'Content-Type': 'application/json',
             'Authorization': 'Bearer ' + (self.secret_token if token is None else token)}
        return self.req('POST', '/mcp', {'jsonrpc': '2.0', 'id': self.n, 'method': method, 'params': params or {}}, h)

    def tool(self, name, **args):
        status, out, _ = self.rpc('tools/call', {'name': name, 'arguments': args})
        self.assertEqual(status, 200, out)
        res = json.loads(out)['result']
        return res['isError'], res['content'][0]['text']

    def test_mcp_needs_bearer(self):
        for token in ('', 'wrong', self.secret_token[:-1]):
            status, _, r = self.rpc('tools/list', token=token)
            self.assertEqual(status, 401, token)
            self.assertIn('Bearer', r.getheader('WWW-Authenticate'))
        self.assertEqual(self.rpc('tools/list')[0], 200)
        self.assertEqual(self.req('GET', '/mcp')[0], 405)
        self.assertEqual(self.req('GET', '/.well-known/oauth-protected-resource')[0], 404)
        self.assertEqual(self.req('GET', '/.well-known/oauth-authorization-server')[0], 404)
        self.assertEqual(self.rpc('tools/list', token='')[0], 401)
        status, _, _ = self.req('POST', '/mcp', {'jsonrpc': '2.0', 'method': 'notifications/initialized'},
                                {'Content-Type': 'application/json', 'Authorization': 'Bearer ' + self.secret_token})
        self.assertEqual(status, 202)

    def test_tools_reach_scanned_projects_only(self):
        tools = {t['name']: t for t in json.loads(self.rpc('tools/list')[1])['result']['tools']}
        self.assertEqual(sorted(tools), ['agents', 'edit', 'items', 'loop_start', 'loop_status', 'loop_stop',
                                         'open_dashboard', 'projects', 'sessions'])
        self.assertNotIn('roots', tools['projects']['inputSchema']['properties'])
        err, out = self.tool('projects', roots=[str(self.root.parent)])
        self.assertFalse(err)
        self.assertEqual([p['name'] for p in json.loads(out)], ['proj'])
        err, out = self.tool('items', project='proj')
        self.assertFalse(err, out)
        self.assertEqual(len(json.loads(out)['verify']), 2)
        self.assertFalse(self.tool('agents', project=str(self.proj))[0])
        for bad in (str(self.root.parent / 'secret'), 'secret', str(self.proj) + '/../../secret', '/etc', ''):
            err, out = self.tool('items', project=bad)
            self.assertTrue(err, bad)
        err, out = self.tool('edit', project='secret', file='verify', action='add', text='x')
        self.assertTrue(err)
        self.assertFalse((self.root.parent / 'secret' / 'AGENTS-VERIFY.md').exists())
        err, out = self.tool('edit', project='proj', file='verify', action='pass', index=0, expect='- open it — abc1234')
        self.assertFalse(err, out)
        self.assertNotIn('open it', (self.proj / 'AGENTS-VERIFY.md').read_text())

    def test_marks_order_the_projects_answer(self):
        for name in ('aaa', 'zzz'):
            (self.root / name).mkdir()
            (self.root / name / 'AGENTS.md').write_text((self.proj / 'AGENTS.md').read_text())
        self.addCleanup(service.dashboard.FOCUS_FILE.unlink)
        service.dashboard.set_focus(self.root / 'aaa', 'back_burner')
        service.dashboard.set_focus(self.root / 'zzz', 'forefront')
        rows = json.loads(self.tool('projects')[1])
        self.assertEqual([(r['name'], r['focus']) for r in rows], [('zzz', 'forefront'), ('proj', None), ('aaa', 'back_burner')])
        self.assertEqual(sorted(rows[2]), ['focus', 'name', 'path'])
        with mock.patch.object(service.insight, 'sessions', return_value=[{'project': 'x'}]):
            self.assertEqual(json.loads(self.tool('sessions')[1]), [{'project': 'x'}])

    def test_page_routes_need_a_session(self):
        self.assertEqual(self.req('GET', '/api/live')[0], 401)
        h = {'Content-Type': 'application/json', 'Origin': 'https://' + HOST}
        for path in ('/api/focus', '/api/loop'):
            self.assertEqual(self.req('POST', path, {'project': str(self.proj)}, h)[0], 401)
            self.assertEqual(self.req('POST', path, {'project': str(self.proj)}, dict(h, Origin='https://x.example'))[0], 403)

    def test_page_routes_signed_in(self):
        code = json.loads(self.tool('open_dashboard')[1])['url'].split('code=', 1)[1]
        origin = {'Origin': 'https://' + HOST}
        r = self.req('POST', '/login', raw='code=' + code, headers=dict(origin, **{'Content-Type': 'application/x-www-form-urlencoded'}))[2]
        cookie = {'Cookie': r.getheader('Set-Cookie').split(';')[0]}
        token = re.search(r'"token": "([^"]+)"', self.req('GET', '/', headers=cookie)[1]).group(1)
        h = dict(origin, **cookie, **{'Content-Type': 'application/json', 'X-LAM-Token': token})
        path = str(self.proj)
        self.addCleanup(lambda: service.dashboard.FOCUS_FILE.unlink())
        status, out, _ = self.req('POST', '/api/focus', {'project': path, 'focus': 'forefront'}, h)
        self.assertEqual((status, json.loads(out)['project']['focus']), (200, 'forefront'))
        with mock.patch.object(service.insight, 'sessions', return_value=[]), \
                mock.patch.object(service.loop, 'start') as start, mock.patch.object(service.loop, 'stop') as stop:
            self.assertEqual(self.req('GET', '/api/live', headers=cookie)[0], 200)
            for action, called in (('start', start), ('stop', stop)):
                status, out, _ = self.req('POST', '/api/loop', {'project': path, 'action': action}, h)
                self.assertEqual((status, sorted(json.loads(out))), (200, ['at', 'loops', 'sessions']))
                self.assertEqual([str(a.args[0]) for a in called.call_args_list], [path])
            self.assertEqual(self.req('POST', '/api/loop', {'project': path, 'action': 'stop'}, dict(h, **{'X-LAM-Token': 'x'}))[0], 403)

    def test_link_signs_in_once(self):
        status, _, r = self.req('GET', '/')
        self.assertEqual((status, r.getheader('Location')), (303, '/login'))
        url = json.loads(self.tool('open_dashboard')[1])['url']
        self.assertTrue(url.startswith('https://%s/login?code=' % HOST))
        code = url.split('code=', 1)[1]
        status, page, r = self.req('GET', url[len('https://' + HOST):])  # a preview: shows a button only
        self.assertEqual(status, 200)
        self.assertIn('value="%s"' % code, page)
        self.assertIsNone(r.getheader('Set-Cookie'))
        # Under no-referrer a browser posts the form with `Origin: null`, which the check refuses.
        self.assertEqual(r.getheader('Referrer-Policy'), 'same-origin')
        form = {'Content-Type': 'application/x-www-form-urlencoded', 'Origin': 'https://' + HOST}
        for bad in ('null', 'https://evil.example', 'http://' + HOST):
            self.assertEqual(self.req('POST', '/login', headers=dict(form, Origin=bad), raw='code=' + code)[0], 403)
        status, _, r = self.req('POST', '/login', headers=form, raw='code=' + code)
        self.assertEqual(status, 303)
        cookie = r.getheader('Set-Cookie')
        for flag in ('HttpOnly', 'Secure', 'SameSite=Lax'):
            self.assertIn(flag, cookie)
        self.assertEqual(self.req('POST', '/login', headers=form, raw='code=' + code)[0], 403)  # single use
        self.assertIn('&lt;', self.req('GET', '/login?code=<x>')[1])
        session = cookie.split(';')[0]
        status, page, _ = self.req('GET', '/', headers={'Cookie': session})
        self.assertEqual(status, 200)
        page_token = re.search(r'"token": "([^"]+)"', page).group(1)
        good = {'project': str(self.proj), 'file': 'verify', 'action': 'add', 'body': 'from the tab'}
        h = {'Content-Type': 'application/json', 'X-LAM-Token': page_token, 'Cookie': session,
             'Origin': 'https://' + HOST}
        self.assertEqual(self.req('POST', '/api/edit', good, dict(h, Origin='https://evil.example'))[0], 403)
        self.assertEqual(self.req('POST', '/api/edit', good, {k: v for k, v in h.items() if k != 'Origin'})[0], 403)
        self.assertEqual(self.req('POST', '/api/edit', good, dict(h, Cookie='lam_session=1.x'))[0], 401)
        self.assertEqual(self.req('POST', '/api/edit', good, h)[0], 200)
        self.assertIn('from the tab', (self.proj / 'AGENTS-VERIFY.md').read_text())
        service.make_token(rotate=True)  # rotation ends every session
        self.assertEqual(self.req('GET', '/', headers={'Cookie': session})[0], 303)

    def test_post_root_points_to_mcp(self):
        status, body, _ = self.req('POST', '/', {})
        self.assertEqual(status, 404)
        self.assertIn('https://%s/mcp' % HOST, json.loads(body)['error'])
        self.assertEqual(self.req('POST', '/', {}, {'Host': 'evil.example'})[0], 421)

    def test_expired_link(self):
        code = json.loads(self.tool('open_dashboard')[1])['url'].split('code=', 1)[1]
        later = __import__('time').time() + service.LINK_TTL + 1
        form = {'Content-Type': 'application/x-www-form-urlencoded', 'Origin': 'https://' + HOST}
        with mock.patch('time.time', return_value=later):
            self.assertEqual(self.req('POST', '/login', headers=form, raw='code=' + code)[0], 403)

    def test_token_login_and_lockout(self):
        form = {'Content-Type': 'application/x-www-form-urlencoded', 'Origin': 'https://' + HOST}
        self.assertEqual(self.req('GET', '/login')[0], 200)
        status, _, r = self.req('POST', '/login', headers=form, raw='token=' + self.secret_token)
        self.assertEqual(status, 303)
        self.assertIn('lam_session=', r.getheader('Set-Cookie'))
        for _ in range(service.MAX_FAILS):
            self.assertEqual(self.req('POST', '/login', headers=form, raw='token=wrong')[0], 403)
        self.assertEqual(self.req('POST', '/login', headers=form, raw='token=' + self.secret_token)[0], 429)

    def test_access_log_hides_secrets(self):
        import io
        buf = io.StringIO()
        with mock.patch('sys.stderr', buf):
            self.rpc('tools/list')
            self.req('POST', '/mcp', {'jsonrpc': '2.0', 'id': 1, 'method': 'tools/list'},
                     {'Content-Type': 'application/json'})
            self.req('POST', '/mcp', {'jsonrpc': '2.0', 'id': 1, 'method': 'tools/list'},
                     {'Content-Type': 'application/json', 'Authorization': self.secret_token})  # no "Bearer "
            self.rpc('tools/list', token='Bearer ' + self.secret_token)
            self.req('GET', '/login?code=secretcode123')
        log = buf.getvalue()
        self.assertIn('POST /mcp 401 auth=other', log)
        self.assertIn('POST /mcp 401 auth=bearer len=%d doubled' % (len(self.secret_token) + 7), log)
        self.assertIn('POST /mcp 200 auth=bearer', log)
        self.assertIn('POST /mcp 401 auth=none', log)
        self.assertIn('GET /login 200', log)
        self.assertNotIn(self.secret_token, log)
        self.assertNotIn('secretcode123', log)

    def test_wrong_host_and_local_unchanged(self):
        self.assertEqual(self.req('GET', '/', headers={'Host': 'evil.example'})[0], 421)
        self.assertEqual(self.rpc('tools/list', token=None)[0], 200)
        c = http.client.HTTPConnection('127.0.0.1', self.local, timeout=5)
        c.request('GET', '/', headers={'Host': '127.0.0.1:%d' % self.local, 'X-Forwarded-For': '1.2.3.4'})
        self.assertEqual(c.getresponse().status, 421)
        c = http.client.HTTPConnection('127.0.0.1', self.local, timeout=5)
        c.request('POST', '/mcp', body='{}', headers={'Host': '127.0.0.1:%d' % self.local,
                                                       'Authorization': 'Bearer ' + self.secret_token})
        self.assertEqual(c.getresponse().status, 403)  # no MCP on the local listener


class Behind(unittest.TestCase):
    """The page flags a service copy older than the installed plugin, and only that."""

    def newer(self, registry, mine='6.7.0'):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / 'installed_plugins.json'
            if registry is not None:
                f.write_text(registry if isinstance(registry, str) else json.dumps(registry))
            with mock.patch.object(service.dashboard, 'REGISTRY', f), \
                    mock.patch.object(service.dashboard, 'version', return_value=mine):
                return service.dashboard.newer_plugin()

    def test_versions(self):
        reg = lambda *vs: {'plugins': {'lean-and-mean@lean-and-mean': [{'version': v} for v in vs]}}
        self.assertEqual(self.newer(reg('6.8.0')), '6.8.0')
        self.assertEqual(self.newer(reg('6.10.0'), mine='6.9.0'), '6.10.0')  # numbers, not strings
        self.assertEqual(self.newer(reg('6.6.1', '6.8.0')), '6.8.0')
        self.assertIsNone(self.newer(reg('6.7.0')))
        self.assertIsNone(self.newer(reg('6.6.1')))  # a repo copy ahead of the plugin stays quiet
        for bad in (None, 'not json', {}, {'plugins': {}}, reg(), {'plugins': {'lean-and-mean@lean-and-mean': 3}}):
            self.assertIsNone(self.newer(bad))

    def test_an_older_copy_compares_with_the_installed_block(self):
        # Else a project that carries the new block shows as out of date until the service is installed again.
        dash = service.dashboard
        with tempfile.TemporaryDirectory() as d:
            new = Path(d) / '6.8.0' / dash.BLOCK_FILE.relative_to(dash.PLUGIN)
            new.parent.mkdir(parents=True)
            new.write_text('## Operating Mode\nLoop: this file is the handoff between sessions. New.\n')
            proj = Path(d) / 'proj'
            proj.mkdir()
            (proj / 'AGENTS.md').write_text(new.read_text() + '\n## Next\nWork.\n')
            (proj / 'CLAUDE.md').write_text('@AGENTS.md\n')
            reg = Path(d) / 'reg.json'
            reg.write_text(json.dumps({'plugins': {'lean-and-mean@lean-and-mean': [
                {'version': '6.8.0', 'installPath': str(Path(d) / '6.8.0')}]}}))
            with mock.patch.object(dash, 'REGISTRY', reg):
                for mine, layout in (('6.7.0', 'current'), ('6.9.0', 'stale6')):
                    with mock.patch.object(dash, 'version', return_value=mine):
                        self.assertEqual(dash.classify(proj, dash.block_text())['layout'], layout)
                new.unlink()  # a cleared plugin cache: this copy's own block
                with mock.patch.object(dash, 'version', return_value='6.7.0'):
                    self.assertEqual(dash.block_text(), dash.BLOCK_FILE.read_text())

    def test_page_notice(self):
        page = service.dashboard.render({'version': '6.7.0', 'newer': '6.8.0', 'roots': [], 'projects': [],
                                         'generated': '2026-01-01T00:00:00+00:00'})
        self.assertIn('id="behind"', page)
        self.assertIn('/lean-and-mean:dashboard install', page)


class RunOnce(unittest.TestCase):
    def test_start_status_stop(self):
        with tempfile.TemporaryDirectory() as d:
            port = str(Http.free_port(None))
            env = dict(os.environ, HOME=d, XDG_CACHE_HOME=d + '/cache')
            run = lambda *a: subprocess.run([sys.executable, str(ROOT / 'skills/dashboard/service.py'), *a],
                                            capture_output=True, text=True, env=env, timeout=30)
            r = run('start', d, '--port', port)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.addCleanup(run, 'stop')
            self.assertIn('started: http://127.0.0.1:' + port, r.stdout)
            self.assertIn('already running', run('start', d, '--port', port).stdout)
            self.assertIn('running (run once)', run('status').stdout)
            self.assertIn('stopped', run('stop').stdout)


class Install(unittest.TestCase):
    def test_bootstrap_waits_for_the_old_job_to_go(self):
        codes = [5, 5, 0]
        fake = lambda cmd, **kw: subprocess.CompletedProcess(cmd, codes.pop(0), '', 'Bootstrap failed: 5')
        with mock.patch.object(service.subprocess, 'run', fake), mock.patch.object(service.time, 'sleep'), \
                mock.patch.dict(os.environ):
            os.environ.pop('LAM_SERVICE_DRY_RUN', None)
            self.assertTrue(service.bootstrap(Path('/x.plist')))
            self.assertEqual(codes, [])
            codes[:] = [5]
            with mock.patch('sys.stderr'):
                self.assertFalse(service.bootstrap(Path('/x.plist'), seconds=0))

    def test_install_writes_unit_and_copy(self):
        if platform.system() not in ('Darwin', 'Linux'):
            self.skipTest('install is macOS and Linux only')
        with tempfile.TemporaryDirectory() as d:
            home = Path(d)
            env = {'HOME': d, 'XDG_DATA_HOME': d + '/data', 'XDG_CACHE_HOME': d + '/cache',
                   'XDG_CONFIG_HOME': d + '/config', 'LAM_SERVICE_DRY_RUN': '1'}
            run = lambda *a: subprocess.run([sys.executable, str(ROOT / 'skills/dashboard/service.py'), *a],
                                            capture_output=True, text=True, env=dict(os.environ, **env), timeout=20)
            r = run('install', d, '--port', '9999')
            self.assertEqual(r.returncode, 0, r.stderr)
            copy = home / 'data/lean-and-mean/dashboard-service'
            self.assertTrue((copy / 'skills/dashboard/service.py').is_file())
            self.assertTrue((copy / 'skills/lean-and-mean/operating-mode.md').is_file())
            unit = (home / 'Library/LaunchAgents' / (service.LABEL + '.plist')) if platform.system() == 'Darwin' \
                else home / 'config/systemd/user/lean-and-mean-dashboard.service'
            text = unit.read_text()
            self.assertIn(str(copy / 'skills/dashboard/service.py'), text)
            self.assertIn('9999', text)
            if platform.system() == 'Darwin':
                subprocess.run(['plutil', '-lint', str(unit)], check=True, capture_output=True)
            r = run('uninstall')
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertFalse(unit.exists())
            self.assertFalse(copy.exists())

    def test_public_install_keeps_settings(self):
        if platform.system() not in ('Darwin', 'Linux'):
            self.skipTest('install is macOS and Linux only')
        with tempfile.TemporaryDirectory() as d:
            home = Path(d)
            fake = home / 'bin' / 'cloudflared'
            fake.parent.mkdir()
            fake.write_text('#!/bin/sh\n')
            fake.chmod(0o755)
            env = {'HOME': d, 'XDG_DATA_HOME': d + '/data', 'XDG_CACHE_HOME': d + '/cache',
                   'XDG_CONFIG_HOME': d + '/config', 'LAM_SERVICE_DRY_RUN': '1',
                   'PATH': str(fake.parent) + ':' + os.environ['PATH']}
            run = lambda *a: subprocess.run([sys.executable, str(ROOT / 'skills/dashboard/service.py'), *a],
                                            capture_output=True, text=True, env=dict(os.environ, **env), timeout=20)
            mac = platform.system() == 'Darwin'
            unit = lambda sfx: (home / 'Library/LaunchAgents' / (service.LABEL + sfx + '.plist')) if mac \
                else home / ('config/systemd/user/lean-and-mean-dashboard%s.service' % sfx.replace('.', '-'))
            self.assertEqual(run('install', d, '--tunnel', 'lam').returncode, 2)  # --tunnel needs --public-host
            r = run('install', d, '--public-host', HOST, '--tunnel', 'lam')
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn('--public-host', unit('').read_text())
            tunnel = unit('.tunnel').read_text()
            for word in (str(fake), 'run', 'http://127.0.0.1:8488', 'lam'):
                self.assertIn(word, tunnel)
            if mac:
                subprocess.run(['plutil', '-lint', str(unit('.tunnel'))], check=True, capture_output=True)
            r = run('install', d)  # after a plugin update
            self.assertIn('keeping public ' + HOST, r.stdout)
            self.assertIn(HOST, unit('').read_text())
            self.assertTrue(unit('.tunnel').exists())
            r = run('install', d, '--no-public')
            self.assertNotIn(HOST, unit('').read_text())
            self.assertFalse(unit('.tunnel').exists())
            run('install', d, '--public-host', HOST, '--tunnel', 'lam')
            run('uninstall')  # forgets the public settings too
            self.assertNotIn('keeping public', run('install', d).stdout)
            self.assertFalse(unit('.tunnel').exists())
            run('uninstall')


if __name__ == '__main__':
    unittest.main()
