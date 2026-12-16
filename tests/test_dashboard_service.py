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
            self.assertEqual([t['name'] for t in replies[2]['result']['tools']], ['projects', 'items', 'edit'])
            self.assertEqual(len(json.loads(replies[3]['result']['content'][0]['text'])['backlog']), 3)
            self.assertFalse(replies[4]['result']['isError'])
            self.assertTrue(replies[5]['result']['isError'])
            self.assertEqual(replies[6]['error']['code'], -32601)
            self.assertNotIn('second', (proj / 'AGENTS-BACKLOG.md').read_text())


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


if __name__ == '__main__':
    unittest.main()
