"""PIN gate for /lean-and-mean:share against a local origin; no cloudflared."""
import http.client
import http.server
import importlib.util
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from urllib.parse import urlencode

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'skills/share/share.py'
SPEC = importlib.util.spec_from_file_location('share', SCRIPT)
share = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(share)


class Echo(http.server.BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'

    def do_GET(self):
        if self.headers.get('Upgrade') == 'websocket':
            self.send_response(101)
            self.send_header('Upgrade', 'websocket')
            self.send_header('Connection', 'Upgrade')
            self.end_headers()
            self.wfile.flush()
            data = self.rfile.read(4)
            self.wfile.write(b'echo:' + data)
            self.wfile.flush()
            self.close_connection = True
            return
        body = json.dumps({'path': self.path, 'host': self.headers.get('Host'),
                           'cookie': self.headers.get('Cookie')}).encode()
        self.send_response(200)
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


class ShareGate(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.origin = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Echo)
        threading.Thread(target=cls.origin.serve_forever, daemon=True).start()
        cls.port = cls.origin.server_address[1]

    @classmethod
    def tearDownClass(cls):
        cls.origin.shutdown()
        cls.origin.server_close()

    def gate(self, expires_in=600):
        gate = share.Gate('127.0.0.1', self.port, '123456', time.time() + expires_in)
        server = share.start_gate(gate)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return gate, server.server_address[1]

    def req(self, gport, method='GET', path='/', body=None, headers=None):
        c = http.client.HTTPConnection('127.0.0.1', gport, timeout=5)
        h = {'Host': 'abc.trycloudflare.com', **(headers or {})}
        if body is not None:
            h['Content-Type'] = 'application/x-www-form-urlencoded'
        c.request(method, path, body=body, headers=h)
        r = c.getresponse()
        body = r.read()
        c.close()
        return r, body

    def login(self, gport, pin='123456', nxt='/'):
        return self.req(gport, 'POST', share.PIN_PATH, urlencode({'pin': pin, 'next': nxt}))

    def test_no_cookie_gets_pin_page(self):
        _, g = self.gate()
        r, body = self.req(g, path='/app?x=1')
        self.assertEqual(r.status, 401)
        self.assertIn(b'Enter the PIN', body)
        self.assertIn(b'value="/app?x=1"', body)

    def test_right_pin_sets_cookie_and_forwards(self):
        gate, g = self.gate()
        r, _ = self.login(g, nxt='/deep/page')
        self.assertEqual(r.status, 303)
        self.assertEqual(r.getheader('Location'), '/deep/page')
        cookie = r.getheader('Set-Cookie')
        for attr in ('HttpOnly', 'Secure', 'SameSite=Lax'):
            self.assertIn(attr, cookie)
        r, body = self.req(g, path='/deep/page', headers={'Cookie': 'a=1; ' + cookie.split(';')[0]})
        self.assertEqual(r.status, 200)
        seen = json.loads(body)
        self.assertEqual(seen['path'], '/deep/page')
        self.assertEqual(seen['host'], 'localhost:%d' % self.port)
        self.assertEqual(seen['cookie'], 'a=1')

    def test_every_request_is_checked(self):
        gate, g = self.gate()
        ok = '%s=%s' % (share.COOKIE, gate.token)
        self.assertEqual(self.req(g, headers={'Cookie': ok})[0].status, 200)
        self.assertEqual(self.req(g, headers={'Cookie': share.COOKIE + '=forged'})[0].status, 401)

    def test_open_redirect_blocked(self):
        _, g = self.gate()
        for bad in ('//evil.com', 'https://evil.com', '/\\evil.com'):
            r, _ = self.login(g, nxt=bad)
            self.assertEqual(r.getheader('Location'), '/')

    def test_wrong_pins_lock_out(self):
        gate, g = self.gate()
        for _ in range(share.MAX_FAILS - 1):
            r, body = self.login(g, pin='000000')
            self.assertEqual(r.status, 401)
            self.assertIn(b'Wrong PIN', body)
        r, _ = self.login(g, pin='000000')
        self.assertEqual(r.status, 410)
        self.assertEqual(self.login(g)[0].status, 410)
        self.assertFalse(gate.open())

    def test_expired_share_is_gone(self):
        gate, g = self.gate(expires_in=-1)
        ok = '%s=%s' % (share.COOKIE, gate.token)
        self.assertEqual(self.req(g, headers={'Cookie': ok})[0].status, 410)

    def test_websocket_upgrade_passes_through(self):
        gate, g = self.gate()
        s = socket.create_connection(('127.0.0.1', g), timeout=5)
        s.sendall(('GET /ws HTTP/1.1\r\nHost: x\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n'
                   'Cookie: %s=%s\r\n\r\n' % (share.COOKIE, gate.token)).encode())
        got = b''
        while b'\r\n\r\n' not in got:
            got += s.recv(1024)
        self.assertIn(b' 101 ', got)
        s.sendall(b'ping')
        rest = got.split(b'\r\n\r\n', 1)[1]
        while len(rest) < 9:
            rest += s.recv(1024)
        self.assertEqual(rest, b'echo:ping')
        s.close()

    def test_cli_start_list_stop(self):
        with tempfile.TemporaryDirectory() as d:
            env = {**os.environ, 'LAM_SHARE_DIR': d}

            def run(*a):
                p = subprocess.run([sys.executable, str(SCRIPT), *a], capture_output=True, text=True, env=env, timeout=90)
                return json.loads(p.stdout)

            out = run('start', str(self.port), '--minutes', '5', '--no-tunnel')
            self.assertRegex(out['pin'], r'^\d{6}$')
            self.assertEqual(out['local'], 'http://localhost:%d' % self.port)
            self.assertEqual(run('start', str(self.port), '--no-tunnel')['pin'], out['pin'])
            self.assertEqual([s['port'] for s in run('list')], [self.port])
            self.assertEqual(run('stop', 'all'), {'stopped': [self.port]})
            self.assertEqual(run('list'), [])

    def test_cli_refuses_dead_port(self):
        s = socket.socket()
        s.bind(('127.0.0.1', 0))
        dead = s.getsockname()[1]
        s.close()
        p = subprocess.run([sys.executable, str(SCRIPT), 'start', str(dead), '--no-tunnel'], capture_output=True, text=True)
        self.assertEqual(p.returncode, 1)
        self.assertIn('nothing answers', json.loads(p.stdout)['error'])


if __name__ == '__main__':
    unittest.main()
