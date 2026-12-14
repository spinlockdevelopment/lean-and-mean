#!/usr/bin/env python3
"""Share a localhost port over a PIN-gated Cloudflare quick tunnel.

  share.py start PORT [--minutes N]   -> one JSON line: local, public, pin, expires
  share.py list                       -> JSON list of live shares
  share.py stop PORT|all

`start` spawns a detached daemon and returns once the public URL is known.
The daemon runs: cloudflared -> PIN gate on 127.0.0.1 -> the app on PORT.
It stops at expiry, after MAX_FAILS wrong PINs, or on `stop`.
Stdlib only (Python 3.9).
"""
import argparse
import hmac
import html
import json
import os
from pathlib import Path
import re
import secrets
import signal
import socket
import socketserver
import subprocess
import sys
import threading
import time
from urllib.parse import parse_qs

STATE_DIR = Path(os.environ.get('LAM_SHARE_DIR') or Path.home() / '.cache/lean-and-mean/share')
COOKIE = 'lam_share'
PIN_PATH = '/__share_pin'
MAX_FAILS = 10
DEFAULT_MINUTES = 60
MAX_MINUTES = 720
HEAD_LIMIT = 65536
DROP = {b'connection', b'keep-alive', b'proxy-connection', b'host', b'upgrade', b'te', b'trailer'}


class Gate:
    """PIN state shared by all connections. Checked on every request, never per connection:
    cloudflared reuses upstream connections across visitors."""

    def __init__(self, host, port, pin, expires):
        self.host, self.port, self.pin, self.expires = host, port, pin, expires
        self.token = secrets.token_urlsafe(32)
        self.fails = 0
        self.lock = threading.Lock()
        self.closed = threading.Event()

    def open(self):
        return not self.closed.is_set() and time.time() < self.expires and self.fails < MAX_FAILS

    def check_pin(self, value):
        ok = hmac.compare_digest(value.strip().encode(), self.pin.encode())
        if not ok:
            with self.lock:
                self.fails += 1
                if self.fails >= MAX_FAILS:
                    self.closed.set()
        return ok

    def authed(self, cookie_header):
        for part in cookie_header.split(';'):
            name, _, value = part.strip().partition('=')
            if name == COOKIE and hmac.compare_digest(value.encode(), self.token.encode()):
                return True
        return False


def read_head(sock, buf=b''):
    while b'\r\n\r\n' not in buf:
        if len(buf) > HEAD_LIMIT:
            return None, b''
        chunk = sock.recv(65536)
        if not chunk:
            return None, b''
        buf += chunk
    head, _, rest = buf.partition(b'\r\n\r\n')
    return head, rest


def parse_headers(lines):
    out = []
    for line in lines:
        name, sep, value = line.partition(b':')
        if sep:
            out.append((name.strip(), value.strip()))
    return out


def get(headers, name):
    return b', '.join(v for n, v in headers if n.lower() == name).decode('latin-1')


def pipe(src, dst):
    try:
        while True:
            data = src.recv(65536)
            if not data:
                break
            dst.sendall(data)
    except OSError:
        pass
    for s in (dst,):
        try:
            s.shutdown(socket.SHUT_WR)
        except OSError:
            pass


PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="noindex">
<title>PIN required</title><style>
:root{{color-scheme:light dark;--bg:#f6f6f4;--fg:#1b1b1b;--card:#fff;--mute:#666;--line:#d8d8d4;--acc:#2f6fdf;--bad:#c0392b}}
@media(prefers-color-scheme:dark){{:root{{--bg:#141414;--fg:#eee;--card:#1e1e1e;--mute:#9a9a9a;--line:#333;--acc:#6c9cff;--bad:#ff7a6b}}}}
*{{box-sizing:border-box}}body{{margin:0;min-height:100vh;display:grid;place-items:center;background:var(--bg);color:var(--fg);font:16px/1.4 system-ui,-apple-system,sans-serif}}
form{{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:28px;width:min(340px,92vw)}}
h1{{font-size:20px;margin:0 0 6px}}p{{margin:0 0 18px;color:var(--mute);font-size:14px}}
label{{display:block;font-size:13px;margin-bottom:6px}}
input{{width:100%;font:600 28px/1 ui-monospace,monospace;letter-spacing:.35em;text-align:center;padding:12px;border:1px solid var(--line);border-radius:10px;background:transparent;color:inherit}}
input:focus{{outline:2px solid var(--acc);outline-offset:1px}}
button{{margin-top:14px;width:100%;padding:12px;border:0;border-radius:10px;background:var(--acc);color:#fff;font:600 16px system-ui,sans-serif;cursor:pointer}}
.err{{color:var(--bad);margin:10px 0 0;font-size:14px}}</style></head><body>
<form method="post" action="{action}"><h1>Enter the PIN</h1><p>This preview is private. It closes in {left}.</p>
<label for="pin">PIN</label><input id="pin" name="pin" inputmode="numeric" autocomplete="one-time-code" pattern="[0-9]*" maxlength="12" required autofocus>
<input type="hidden" name="next" value="{next}">{error}<button type="submit">Open</button></form></body></html>"""


def left_text(seconds):
    m = max(0, int(seconds // 60))
    return '{} h {} min'.format(m // 60, m % 60) if m >= 60 else '{} min'.format(max(m, 1))


class Handler(socketserver.BaseRequestHandler):
    def respond(self, status, body=b'', extra=()):
        head = ['HTTP/1.1 ' + status, 'Content-Type: text/html; charset=utf-8', 'Cache-Control: no-store',
                'X-Robots-Tag: noindex', 'Content-Length: %d' % len(body), 'Connection: close', *extra]
        self.request.sendall(('\r\n'.join(head) + '\r\n\r\n').encode() + body)

    def pin_page(self, target, error=''):
        gate = self.server.gate
        body = PAGE.format(action=PIN_PATH, next=html.escape(target, quote=True),
                           left=left_text(gate.expires - time.time()),
                           error='<p class="err" role="alert">{}</p>'.format(error) if error else '')
        self.respond('401 Unauthorized', body.encode())

    def handle(self):
        sock = self.request
        sock.settimeout(30)
        gate = self.server.gate
        try:
            head, rest = read_head(sock)
            if head is None:
                return
            lines = head.split(b'\r\n')
            parts = lines[0].split(b' ')
            if len(parts) != 3:
                return self.respond('400 Bad Request')
            method, target = parts[0].decode('latin-1'), parts[1].decode('latin-1')
            headers = parse_headers(lines[1:])
            if not gate.open():
                return self.respond('410 Gone', b'<h1>This share has ended.</h1>')
            if method == 'POST' and target.split('?')[0] == PIN_PATH:
                return self.post_pin(headers, rest)
            if not gate.authed(get(headers, b'cookie')):
                return self.pin_page(target if target.startswith('/') else '/')
            self.forward(lines[0], headers, rest)
        except OSError:
            pass

    def post_pin(self, headers, rest):
        gate = self.server.gate
        try:
            length = int(get(headers, b'content-length') or 0)
        except ValueError:
            length = -1
        if not 0 <= length <= 2048:
            return self.respond('413 Payload Too Large')
        while len(rest) < length:
            chunk = self.request.recv(length - len(rest))
            if not chunk:
                break
            rest += chunk
        form = parse_qs(rest[:length].decode('utf-8', 'replace'))
        nxt = form.get('next', ['/'])[0]
        if not nxt.startswith('/') or nxt.startswith('//') or '\\' in nxt or re.search(r'[\r\n]', nxt):
            nxt = '/'
        if gate.check_pin(form.get('pin', [''])[0]):
            cookie = '{}={}; Path=/; Max-Age={}; HttpOnly; Secure; SameSite=Lax'.format(
                COOKIE, gate.token, max(1, int(gate.expires - time.time())))
            return self.respond('303 See Other', extra=('Location: ' + nxt, 'Set-Cookie: ' + cookie))
        if not gate.open():
            return self.respond('410 Gone', b'<h1>This share has ended.</h1>')
        self.pin_page(nxt, 'Wrong PIN.')

    def forward(self, reqline, headers, rest):
        gate = self.server.gate
        upgrade = get(headers, b'upgrade')
        is_upgrade = bool(upgrade) and 'upgrade' in get(headers, b'connection').lower()
        out = [reqline, b'Host: localhost:%d' % gate.port]
        for name, value in headers:
            low = name.lower()
            if low in DROP:
                continue
            if low == b'cookie':
                value = b'; '.join(p.strip() for p in value.split(b';')
                                   if p.strip() and not p.strip().startswith(COOKIE.encode() + b'='))
                if not value:
                    continue
            out.append(name + b': ' + value)
        out.append(b'X-Forwarded-Host: ' + get(headers, b'host').encode('latin-1'))
        out.append(b'X-Forwarded-Proto: https')
        out += [b'Connection: Upgrade', b'Upgrade: ' + upgrade.encode('latin-1')] if is_upgrade else [b'Connection: close']
        try:
            up = socket.create_connection((gate.host, gate.port), timeout=10)
        except OSError:
            return self.respond('502 Bad Gateway', b'<h1>The local app is not answering.</h1>')
        client = self.request
        client.settimeout(None)
        up.settimeout(None)
        try:
            up.sendall(b'\r\n'.join(out) + b'\r\n\r\n' + rest)
            t = threading.Thread(target=pipe, args=(client, up), daemon=True)
            t.start()
            if not is_upgrade:
                rhead, rrest = read_head(up)
                if rhead is None:
                    return
                rlines = rhead.split(b'\r\n')
                if b' 101 ' not in rlines[0] + b' ':
                    rlines = [rlines[0]] + [l for l in rlines[1:] if not l.lower().startswith((b'connection:', b'keep-alive:'))]
                    rlines.append(b'Connection: close')
                client.sendall(b'\r\n'.join(rlines) + b'\r\n\r\n' + rrest)
            pipe(up, client)
        finally:
            for s in (up, client):
                try:
                    s.close()
                except OSError:
                    pass


class Server(socketserver.ThreadingTCPServer):
    daemon_threads = True
    allow_reuse_address = True


def start_gate(gate):
    server = Server(('127.0.0.1', 0), Handler)
    server.gate = gate
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def upstream_host(port):
    for host in ('127.0.0.1', '::1'):
        try:
            socket.create_connection((host, port), timeout=1).close()
            return host
        except OSError:
            continue
    return None


def state_file(port):
    return STATE_DIR / '{}.json'.format(port)


def write_state(path, data):
    tmp = path.with_suffix('.tmp')
    fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, 'w') as f:
        json.dump(data, f)
    os.replace(str(tmp), str(path))


def alive(pid):
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    cmd = subprocess.run(['ps', '-p', str(pid), '-o', 'command='], capture_output=True, text=True).stdout
    return 'share.py' in cmd and '_serve' in cmd


def read_state(path):
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return None
    if not alive(data.get('pid', -1)):
        path.unlink(missing_ok=True)
        return None
    return data


def serve(port, minutes, tunnel):
    """Daemon body: gate + cloudflared until expiry, lockout or SIGTERM."""
    path = state_file(port)
    host = upstream_host(port)
    if not host:
        return write_state(path, {'pid': os.getpid(), 'error': 'nothing answers on localhost:%d' % port})
    expires = time.time() + minutes * 60
    gate = Gate(host, port, ''.join(secrets.choice('0123456789') for _ in range(6)), expires)
    server = start_gate(gate)
    signal.signal(signal.SIGTERM, lambda *_: gate.closed.set())
    proc, public = None, None
    if tunnel:
        log = path.with_suffix('.log')
        proc = subprocess.Popen(['cloudflared', 'tunnel', '--no-autoupdate', '--url',
                                 'http://127.0.0.1:%d' % server.server_address[1]],
                                stdout=open(str(log), 'w'), stderr=subprocess.STDOUT)
        deadline = time.time() + 45
        while time.time() < deadline and proc.poll() is None:
            m = re.search(r'https://[a-z0-9-]+\.trycloudflare\.com', log.read_text(errors='replace'))
            if m:
                public = m.group(0)
                break
            time.sleep(0.5)
        if not public:
            proc.terminate()
            return write_state(path, {'pid': os.getpid(), 'error': 'cloudflared gave no URL; see ' + str(log)})
    write_state(path, {'pid': os.getpid(), 'port': port, 'local': 'http://localhost:%d' % port,
                       'gate': 'http://127.0.0.1:%d' % server.server_address[1], 'public': public,
                       'pin': gate.pin, 'expires': time.strftime('%Y-%m-%dT%H:%M:%S%z', time.localtime(expires)),
                       'expires_epoch': int(expires)})
    while gate.open() and (proc is None or proc.poll() is None):
        gate.closed.wait(1)
    gate.closed.set()
    if proc and proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(5)
        except subprocess.TimeoutExpired:
            proc.kill()
    server.shutdown()
    path.unlink(missing_ok=True)


def cmd_start(port, minutes, tunnel=True):
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    path = state_file(port)
    current = read_state(path)
    if current and not current.get('error'):
        current['reused'] = True
        return current
    if not upstream_host(port):
        return {'error': 'nothing answers on localhost:%d; start the app first' % port}
    if tunnel and subprocess.run(['sh', '-c', 'command -v cloudflared'], capture_output=True).returncode:
        return {'error': 'cloudflared is not installed (brew install cloudflared)'}
    path.unlink(missing_ok=True)
    args = [sys.executable, os.path.abspath(__file__), '_serve', str(port), '--minutes', str(minutes)]
    if not tunnel:
        args.append('--no-tunnel')
    subprocess.Popen(args, start_new_session=True, stdin=subprocess.DEVNULL,
                     stdout=open(str(path.with_suffix('.daemon.log')), 'w'), stderr=subprocess.STDOUT)
    deadline = time.time() + 60
    while time.time() < deadline:
        if path.exists():
            data = json.loads(path.read_text())
            if data.get('error'):
                path.unlink(missing_ok=True)
            return data
        time.sleep(0.25)
    return {'error': 'share did not start in 60 s; see ' + str(path.with_suffix('.daemon.log'))}


def cmd_list():
    if not STATE_DIR.is_dir():
        return []
    return [d for d in (read_state(p) for p in sorted(STATE_DIR.glob('*.json'))) if d and not d.get('error')]


def cmd_stop(which):
    stopped = []
    for d in cmd_list():
        if which == 'all' or str(d['port']) == which:
            os.kill(d['pid'], signal.SIGTERM)
            stopped.append(d['port'])
    for port in stopped:
        deadline = time.time() + 10
        while state_file(port).exists() and time.time() < deadline:
            time.sleep(0.2)
    return {'stopped': stopped}


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = p.add_subparsers(dest='cmd', required=True)
    for name in ('start', '_serve'):
        s = sub.add_parser(name)
        s.add_argument('port', type=int)
        s.add_argument('--minutes', type=int, default=DEFAULT_MINUTES)
        s.add_argument('--no-tunnel', action='store_true', help=argparse.SUPPRESS)
    sub.add_parser('list')
    sub.add_parser('stop').add_argument('which')
    a = p.parse_args(argv)
    if a.cmd in ('start', '_serve'):
        if not 1 <= a.port <= 65535 or not 1 <= a.minutes <= MAX_MINUTES:
            p.error('port 1-65535, minutes 1-%d' % MAX_MINUTES)
    if a.cmd == '_serve':
        return serve(a.port, a.minutes, not a.no_tunnel)
    out = {'start': lambda: cmd_start(a.port, a.minutes, not a.no_tunnel),
           'list': cmd_list, 'stop': lambda: cmd_stop(a.which)}[a.cmd]()
    print(json.dumps(out))
    return 1 if isinstance(out, dict) and out.get('error') else 0


if __name__ == '__main__':
    sys.exit(main())
