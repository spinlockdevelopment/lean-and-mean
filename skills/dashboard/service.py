#!/usr/bin/env python3
"""Serve the dashboard live on 127.0.0.1, with triage and backlog editing.

  service.py start [roots] [--port N] [--open]   detached run until `stop` or logout
  service.py stop | status
  service.py serve [roots] [--port N]            foreground (what the OS service runs)
  service.py install [roots] [--port N]          launchd (macOS) or systemd --user (Linux)
  service.py uninstall
  service.py token [--rotate]                    make or replace the remote bearer token
  service.py loop-on <project> [--runs N] [--hours H] | loop-off <project>
                                                 let the loop_start tool run Claude there (loop.py)

--public-host NAME (serve, install) adds a second listener on 127.0.0.1:--public-port
for a tunnel (--tunnel NAME runs a Cloudflare named tunnel to it). It answers only
Host NAME: POST /mcp takes `Authorization: Bearer <token>`; the page and its edits take
a session cookie from /login (the token, or a single-use link from the open_dashboard
tool). The 127.0.0.1:--port listener stays local only.

Edits write only AGENTS-VERIFY.md, AGENTS-BACKLOG.md and their Notes & Pointers
line, in projects the scan found. Never commits. Python 3.9, standard library only.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hmac
import html
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import platform
import secrets
import shutil
import signal
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
import webbrowser

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import dashboard  # noqa: E402
import insight  # noqa: E402
import loop  # noqa: E402
import mcp  # noqa: E402
import sidefiles  # noqa: E402

DEFAULT_PORT = 8487
PUBLIC_PORT = 8488
MAX_BODY = 65536
FORWARDED = ('Forwarded', 'X-Forwarded-For', 'X-Forwarded-Host', 'X-Real-IP', 'CF-Connecting-IP', 'Via')
LABEL = 'dev.spinlock.lean-and-mean.dashboard'
CACHE = Path(os.environ.get('XDG_CACHE_HOME') or Path.home() / '.cache') / 'lean-and-mean'
STATE = CACHE / 'dashboard-service.json'
DATA_HOME = Path(os.environ.get('XDG_DATA_HOME') or Path.home() / '.local/share')
INSTALL_DIR = DATA_HOME / 'lean-and-mean' / 'dashboard-service'
CONFIG = Path(os.environ.get('XDG_CONFIG_HOME') or Path.home() / '.config') / 'lean-and-mean'
TOKEN_FILE = CONFIG / 'remote-token'
PUBLIC_FILE = CONFIG / 'remote.json'  # the last install's public host, port and tunnel
LIVE_TTL = 3                   # one read of loops and sessions serves this many seconds
LINK_TTL = 300                 # single-use sign-in link, seconds
SESSION_TTL = 30 * 86400       # page session cookie, seconds
MAX_FAILS, FAIL_WINDOW = 10, 900  # wrong logins before /login locks, and for how long
# Files the service needs, as paths under the plugin root, so dashboard.py finds them in the copy.
SHIPPED = ['skills/dashboard/dashboard.py', 'skills/dashboard/dashboard.html',
           'skills/dashboard/sidefiles.py', 'skills/dashboard/service.py', 'skills/dashboard/mcp.py',
           'skills/dashboard/loop.py', 'skills/dashboard/insight.py',
           'skills/lean-and-mean/operating-mode.md', 'plugin.json']


class App:
    def __init__(self, roots: list[Path], port: int):
        self.roots, self.port = roots, port
        self.token = secrets.token_urlsafe(24)
        self.hosts = {'127.0.0.1:%d' % port, 'localhost:%d' % port}
        self.known: dict[str, Path] = {}
        self.lock = threading.Lock()
        self.cached: tuple[float, dict] = (0.0, {})

    def sessions(self) -> list[dict]:
        if not self.known:
            self.scan()
        try:
            claude = loop.claude_bin()
        except sidefiles.EditError:
            return []
        trees = {str(loop.TREE_ROOT / loop.key(p)): k for k, p in self.known.items()}
        return insight.sessions(self.known, claude, loop.run_env(), trees)

    def live(self, fresh: bool = False) -> dict:
        """Loops and sessions now. Shared for LIVE_TTL, so more open pages cost no more reads."""
        with self.lock:
            at, data = self.cached
            if fresh or time.time() - at > LIVE_TTL:
                if not self.known:
                    self.scan()
                loops = {k: loop.status(p) for k, p in list(self.known.items())
                         if loop.caps(p) is not None or (loop.folder(p) / 'state.json').exists()}
                data = {'at': dt.datetime.now().astimezone().isoformat(timespec='seconds'),
                        'loops': loops, 'sessions': self.sessions()}
                self.cached = (time.time(), data)
            return data

    def scan(self) -> dict:
        projects = dashboard.scan(self.roots)
        self.known = {p['path']: Path(p['path']) for p in projects}
        return {'version': dashboard.version(), 'roots': [str(r) for r in self.roots],
                'generated': dt.datetime.now().astimezone().isoformat(timespec='seconds'),
                'projects': projects, 'live': {'token': self.token}, 'newer': dashboard.newer_plugin()}

    def resolve(self, value) -> Path:
        """A scanned project by path or unique folder name (remote callers)."""
        value = str(value or '')
        if value not in self.known:
            self.scan()
        if value in self.known:
            return self.known[value]
        named = [p for k, p in self.known.items() if p.name == value and (p / 'AGENTS.md').is_file()]
        if len(named) == 1:
            return named[0]
        raise sidefiles.EditError(('%d projects are named %s; pass the path' % (len(named), value)) if named
                                  else 'no project %r; call projects for the list' % value)

    def project(self, path: str) -> Path:
        """A project the scan found, never a path the client made up."""
        if path not in self.known:
            self.scan()
        if path not in self.known:
            raise sidefiles.EditError('not a project under ' + ', '.join(map(str, self.roots)))
        return self.known[path]

    def row(self, path: Path) -> dict:
        block = dashboard.block_text()
        root = next((r for r in self.roots if path == r or r in path.parents), path)
        return dashboard.project(path, root, block)


def token_text() -> str | None:
    try:
        t = TOKEN_FILE.read_text().strip()
    except OSError:
        return None
    return t if len(t) >= 32 else None


def make_token(rotate: bool = False) -> str:
    t = None if rotate else token_text()
    if t:
        return t
    CONFIG.mkdir(parents=True, exist_ok=True)
    os.chmod(str(CONFIG), 0o700)
    t = secrets.token_urlsafe(32)
    tmp = str(TOKEN_FILE) + '.tmp'
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, 'w') as f:
        f.write(t + '\n')
    os.replace(tmp, str(TOKEN_FILE))
    return t


class Gate:
    """Remote auth. The token file is read on every check, so `token --rotate` takes effect
    at once and ends every page session (their signature is keyed on the token)."""

    def __init__(self):
        self.lock = threading.Lock()
        self.links: dict[str, float] = {}
        self.fails: list[float] = []

    def bearer_ok(self, header: str) -> bool:
        t = token_text()
        scheme, _, value = header.partition(' ')
        return bool(t) and scheme.lower() == 'bearer' and hmac.compare_digest(value.strip().encode(), t.encode())

    def token_ok(self, value: str) -> bool:
        t = token_text()
        return bool(t) and hmac.compare_digest(value.strip().encode(), t.encode())

    def mint_link(self) -> str:
        code = secrets.token_urlsafe(24)
        now = time.time()
        with self.lock:
            self.links = {c: e for c, e in self.links.items() if e > now}
            self.links[code] = now + LINK_TTL
        return code

    def use_link(self, code: str) -> bool:
        with self.lock:
            exp = self.links.pop(code, None)
        return exp is not None and exp > time.time()

    def _sig(self, exp: int) -> str:
        return hmac.new((token_text() or '').encode(), b'session:%d' % exp, 'sha256').hexdigest()

    def session(self) -> str:
        exp = int(time.time()) + SESSION_TTL
        return '%d.%s' % (exp, self._sig(exp))

    def session_ok(self, cookie_header: str) -> bool:
        for part in cookie_header.split(';'):
            name, _, value = part.strip().partition('=')
            if name == 'lam_session':
                exp, _, sig = value.partition('.')
                if exp.isdigit() and int(exp) > time.time() and token_text() and \
                        hmac.compare_digest(sig.encode(), self._sig(int(exp)).encode()):
                    return True
        return False

    def locked(self) -> bool:
        now = time.time()
        with self.lock:
            self.fails = [t for t in self.fails if t > now - FAIL_WINDOW]
            return len(self.fails) >= MAX_FAILS

    def fail(self) -> None:
        with self.lock:
            self.fails.append(time.time())


LOOPS = {'loop_start': loop.start, 'loop_status': loop.status, 'loop_stop': loop.stop}

LOGIN_PAGE = """<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Sign in · lean-and-mean</title>
<style>body{margin:0;min-height:100vh;display:grid;place-items:center;background:#f5f5f3;color:#1b1b1a;
font:14px/1.5 ui-sans-serif,system-ui,-apple-system,sans-serif}
@media (prefers-color-scheme:dark){body{background:#111;color:#ececea}form{background:#1a1a1a!important}
input{background:#232323!important;color:#ececea!important}}
form{background:#fff;border:1px solid rgba(128,128,128,.2);border-radius:12px;padding:24px;width:min(360px,90vw)}
h1{font-size:17px;margin:0 0 4px}p{margin:0 0 14px;color:#8b8b88;font-size:13px}
input{width:100%%;box-sizing:border-box;font:inherit;padding:8px 10px;border-radius:8px;
border:1px solid rgba(128,128,128,.35);margin-bottom:10px}
button{font:inherit;width:100%%;padding:8px;border:0;border-radius:8px;background:#257de0;color:#fff;cursor:pointer}
.err{color:#dc3c3d}</style></head><body><form method="post" action="/login">
<h1>lean-and-mean dashboard</h1>%s</form></body></html>"""
TOKEN_FORM = ('<p>Paste the remote token, or ask Claude for a sign-in link (open_dashboard).</p>%s'
              '<input type="password" name="token" autocomplete="current-password" aria-label="Token" '
              'autofocus required><button type="submit">Sign in</button>')
# A link only shows this button: a link preview that fetches the URL must not use it up.
CODE_FORM = ('<p>Sign in to the dashboard on this device.</p>'
             '<input type="hidden" name="code" value="%s"><button type="submit" autofocus>Sign in</button>')


def handler(app: App):
    class H(BaseHTTPRequestHandler):
        server_version = 'lean-and-mean-dashboard'

        def log_message(self, *a):  # quiet: launchd keeps stderr
            pass

        def send(self, status: int, body: bytes, ctype: str = 'application/json', extra=()) -> None:
            self.send_response(status)
            for k, v in extra:
                self.send_header(k, v)
            self.send_header('Content-Type', ctype + '; charset=utf-8')
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('X-Frame-Options', 'DENY')
            # Not no-referrer: under it a browser sends `Origin: null` with a form POST, even to its
            # own origin, and the sign-in form's Origin check refuses it. same-origin sends the real one.
            self.send_header('Referrer-Policy', 'same-origin')
            self.end_headers()
            self.wfile.write(body)

        def json(self, status: int, data: dict) -> None:
            self.send(status, json.dumps(data).encode())

        def host_ok(self) -> bool:
            # DNS rebinding: a foreign name resolving to 127.0.0.1 still sends its own Host.
            # A proxy or tunnel in front (share.py, cloudflared) adds forwarding headers: local only.
            if any(h in self.headers for h in FORWARDED):
                return False
            return self.headers.get('Host', '') in app.hosts

        def do_GET(self):
            if not self.host_ok():
                return self.send(421, b'wrong host', 'text/plain')
            if self.path in ('/', '/index.html'):
                return self.send(200, dashboard.render(app.scan()).encode(), 'text/html')
            if self.path == '/api/live':
                return self.live()
            if self.path == '/healthz':
                return self.json(200, {'ok': True, 'version': dashboard.version(), 'pid': os.getpid()})
            self.send(404, b'not found', 'text/plain')

        def do_POST(self):
            if not self.host_ok():
                return self.send(421, b'wrong host', 'text/plain')
            origin = self.headers.get('Origin')
            if origin is not None and origin.split('://', 1)[-1] not in app.hosts:
                return self.json(403, {'error': 'foreign origin'})
            if not hmac.compare_digest(self.headers.get('X-LAM-Token', ''), app.token):
                return self.json(403, {'error': 'missing or wrong token; reload the page'})
            self.api(self.path)

        def live(self):
            try:
                self.json(200, app.live())
            except Exception as e:  # noqa: BLE001 - answer the page instead of dropping the connection
                self.json(500, {'error': 'no live view: %s' % e})

        def api(self, path: str):
            """The page's writes; the caller has checked host, origin, session and token."""
            if path == '/api/edit':
                return self.edit()
            if path not in ('/api/focus', '/api/loop'):
                return self.json(404, {'error': 'not found'})
            req = self.body_json()
            if req is None:
                return
            try:
                if not isinstance(req, dict):
                    raise sidefiles.EditError('bad JSON')
                project = app.project(str(req.get('project', '')))
                if path == '/api/focus':
                    dashboard.set_focus(project, req.get('focus'))
                    return self.json(200, {'project': app.row(project)})
                action = {'start': loop.start, 'stop': loop.stop}.get(str(req.get('action')))
                if not action:
                    raise sidefiles.EditError('action is start or stop')
                action(project)
                self.json(200, app.live(fresh=True))
            except sidefiles.EditError as e:
                self.json(400, {'error': str(e)})
            except Exception as e:  # noqa: BLE001
                self.json(500, {'error': 'failed: %s' % e})

        def body_json(self):
            """The JSON request body, or None after answering the error."""
            if not self.headers.get('Content-Type', '').startswith('application/json'):
                return self.json(415, {'error': 'send JSON'})
            try:
                n = int(self.headers.get('Content-Length', '0'))
            except ValueError:
                n = -1
            if not 0 < n <= MAX_BODY:
                return self.json(413, {'error': 'body too large or empty'})
            try:
                return json.loads(self.rfile.read(n))
            except ValueError:
                return self.json(400, {'error': 'bad JSON'})

        def edit(self):
            req = self.body_json()
            if req is None:
                return
            if not isinstance(req, dict):
                return self.json(400, {'error': 'bad JSON'})
            try:
                path = app.project(str(req.get('project', '')))
                kw = {k: req[k] for k in ('index', 'expect', 'body', 'p', 'to') if req.get(k) is not None}
                result = sidefiles.edit(path, str(req.get('file')), str(req.get('action')), **kw)
            except sidefiles.EditError as e:
                status = 409 if e.stale else 400
                body = {'error': str(e)}
                if str(req.get('project', '')) in app.known:
                    body['project'] = app.row(app.known[str(req['project'])])
                return self.json(status, body)
            except OSError as e:
                return self.json(500, {'error': 'could not write: ' + str(e.strerror or e)})
            except Exception as e:  # noqa: BLE001 - answer the page instead of dropping the connection
                return self.json(500, {'error': 'edit failed: %s' % e})
            self.json(200, dict(result, project=app.row(path)))
    return H


def public_handler(app: App, gate: Gate, host: str):
    """The tunnel's listener: same page and edits as the local one, every route behind auth."""
    origin = 'https://' + host

    class P(handler(app)):
        def host_ok(self) -> bool:
            return self.headers.get('Host', '') == host

        def log_request(self, code='-', size='-') -> None:
            # Access log for connector debugging, to the service log. No query (sign-in codes),
            # no header values: only the auth scheme on /mcp.
            path = urllib.parse.urlsplit(self.path).path
            auth = ''
            if path == '/mcp':
                scheme = (self.headers.get('Authorization') or '').split(' ', 1)[0].lower()
                # A bare token has no scheme word: never log a first word that is not a known scheme.
                auth = ' auth=' + ('none' if not scheme else scheme if scheme in ('bearer', 'basic') else 'other')
                if code == 401 and scheme == 'bearer':
                    # The shape of a refused credential, never its value: length, doubled scheme, quotes.
                    value = (self.headers.get('Authorization') or '').split(' ', 1)[-1].strip()
                    auth += ' len=%d%s%s' % (len(value), ' doubled' if value.lower().startswith('bearer ') else '',
                                             ' quoted' if value[:1] in '"\'' and value else '')
            sys.stderr.write('%s %s %s %s%s ua=%r\n' % (self.log_date_time_string(), self.command, path[:200],
                                                         code, auth, (self.headers.get('User-Agent') or '')[:80]))

        def signed_in(self) -> bool:
            return gate.session_ok(self.headers.get('Cookie', ''))

        def login_page(self, status: int = 200, error: str = '', code: str = '') -> None:
            if code:
                inner = CODE_FORM % html.escape(code, quote=True)
            else:
                inner = TOKEN_FORM % ('<p class="err">%s</p>' % error if error else '')
            self.send(status, (LOGIN_PAGE % inner).encode(), 'text/html')

        def start_session(self) -> None:
            cookie = 'lam_session=%s; Path=/; Max-Age=%d; HttpOnly; Secure; SameSite=Lax' % (gate.session(), SESSION_TTL)
            self.send(303, b'', 'text/plain', [('Location', '/'), ('Set-Cookie', cookie)])

        def do_GET(self):
            if not self.host_ok():
                return self.send(421, b'wrong host', 'text/plain')
            url = urllib.parse.urlsplit(self.path)
            if url.path == '/healthz':
                return self.json(200, {'ok': True})
            if url.path == '/login':
                return self.login_page(code=urllib.parse.parse_qs(url.query).get('code', [''])[0][:64])
            if url.path == '/mcp':
                return self.send(405, b'POST only', 'text/plain', [('Allow', 'POST')])
            if url.path == '/api/live':
                return self.live() if self.signed_in() else self.json(401, {'error': 'signed out; reload the page'})
            if url.path in ('/', '/index.html'):
                if not self.signed_in():
                    return self.send(303, b'', 'text/plain', [('Location', '/login')])
                return self.send(200, dashboard.render(app.scan()).encode(), 'text/html')
            self.send(404, b'not found', 'text/plain')

        def do_POST(self):
            if not self.host_ok():
                return self.send(421, b'wrong host', 'text/plain')
            path = urllib.parse.urlsplit(self.path).path
            if path == '/mcp':
                return self.mcp()
            if path == '/login':
                return self.login()
            if path in ('/', '/index.html'):  # a connector URL without the path
                return self.json(404, {'error': 'not found; the MCP endpoint is https://%s/mcp' % host})
            if path not in ('/api/edit', '/api/focus', '/api/loop'):
                return self.json(404, {'error': 'not found'})
            if self.headers.get('Origin') != origin:
                return self.json(403, {'error': 'foreign origin'})
            if not self.signed_in():
                return self.json(401, {'error': 'signed out; reload the page'})
            if not hmac.compare_digest(self.headers.get('X-LAM-Token', ''), app.token):
                return self.json(403, {'error': 'missing or wrong token; reload the page'})
            self.api(path)

        def login(self):
            if self.headers.get('Origin') not in (None, origin):
                return self.send(403, b'foreign origin', 'text/plain')
            if gate.locked():
                return self.login_page(429, 'Too many wrong tokens. Try again in 15 minutes.')
            try:
                n = int(self.headers.get('Content-Length', '0'))
            except ValueError:
                n = -1
            if not 0 < n <= 4096:
                return self.login_page(400, 'Paste the token.')
            form = urllib.parse.parse_qs(self.rfile.read(n).decode('utf-8', 'replace'))
            code = form.get('code', [''])[0]
            if code:
                if gate.use_link(code):
                    return self.start_session()
                return self.login_page(403, 'That link is used or expired. Ask for a new one, or paste the token.')
            if gate.token_ok(form.get('token', [''])[0]):
                return self.start_session()
            gate.fail()
            self.login_page(403, 'Wrong token.')

        def mcp(self):
            if not gate.bearer_ok(self.headers.get('Authorization', '')):
                return self.send(401, b'{"error":"bearer token required"}', 'application/json',
                                 [('WWW-Authenticate', 'Bearer realm="lean-and-mean"')])
            msg = self.body_json()
            if msg is None:
                return
            if not isinstance(msg, dict):
                return self.json(400, {'jsonrpc': '2.0', 'id': None,
                                       'error': {'code': -32600, 'message': 'send one JSON-RPC message'}})

            def run(name: str, args: dict):
                if not isinstance(args, dict):
                    raise sidefiles.EditError('arguments must be an object')
                if name == 'projects':
                    return mcp.summary(app.scan()['projects'])
                if name == 'sessions':
                    app.scan()
                    return app.sessions()
                if name == 'open_dashboard':
                    return {'url': '%s/login?code=%s' % (origin, gate.mint_link()), 'expires_in': LINK_TTL,
                            'single_use': True}
                if name in LOOPS:
                    if set(args) != {'project'}:
                        raise sidefiles.EditError(name + ' takes a project and nothing else')
                    return LOOPS[name](app.resolve(args['project']))
                if name not in ('agents', 'items', 'edit'):
                    raise sidefiles.EditError('unknown tool ' + name)
                return mcp.call(name, args, path=app.resolve(args.get('project')))

            reply = mcp.handle(msg, mcp.REMOTE_TOOLS, run)
            if reply is None:
                return self.send(202, b'')
            self.json(200, reply)
    return P


def serve(roots: list[Path], port: int, ready=None, public_host: str | None = None,
          public_port: int = PUBLIC_PORT) -> None:
    app = App(roots, port)
    httpd = ThreadingHTTPServer(('127.0.0.1', port), handler(app))
    httpd.daemon_threads = True
    servers = [httpd]
    if public_host:
        make_token()
        pub = ThreadingHTTPServer(('127.0.0.1', public_port), public_handler(app, Gate(), public_host))
        pub.daemon_threads = True
        servers.append(pub)
        threading.Thread(target=pub.serve_forever, daemon=True).start()
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    if ready:
        ready(*servers)
    try:
        httpd.serve_forever()
    finally:
        for s in servers:
            s.server_close()


# --- run once (detached) ---------------------------------------------------

def health(port: int) -> dict | None:
    try:
        with urllib.request.urlopen('http://127.0.0.1:%d/healthz' % port, timeout=2) as r:
            return json.loads(r.read())
    except (OSError, ValueError):
        return None


def read_state() -> dict | None:
    try:
        return json.loads(STATE.read_text())
    except (OSError, ValueError):
        return None


def cmd_start(roots: list[Path], port: int, open_: bool) -> int:
    url = 'http://127.0.0.1:%d/' % port
    up = health(port)
    if up:
        print('already running: %s (version %s)' % (url, up.get('version')))
    else:
        CACHE.mkdir(parents=True, exist_ok=True)
        log = open(CACHE / 'dashboard-service.log', 'ab')
        proc = subprocess.Popen([sys.executable, str(HERE / 'service.py'), 'serve', '--port', str(port),
                                 *map(str, roots)], start_new_session=True, stdin=subprocess.DEVNULL,
                                stdout=log, stderr=log)
        deadline = time.time() + 10
        while not health(port):
            if proc.poll() is not None or time.time() > deadline:
                print('did not start; see ' + str(CACHE / 'dashboard-service.log'), file=sys.stderr)
                return 1
            time.sleep(0.1)
        STATE.write_text(json.dumps({'pid': proc.pid, 'port': port, 'url': url}))
        print('started: ' + url)
    if open_:
        webbrowser.open(url)
    return 0


def cmd_stop() -> int:
    st = read_state()
    if not st:
        print('no run-once dashboard; an installed service stops with `uninstall`')
        return 0
    h = health(st['port'])
    if h and h.get('pid') == st['pid']:
        os.kill(st['pid'], signal.SIGTERM)
        print('stopped ' + st['url'])
    else:
        print('not running')
    STATE.unlink()
    return 0


def cmd_status(port: int) -> int:
    st = read_state()
    port = st['port'] if st else port
    h = health(port)
    kind = 'run once' if st and h and h.get('pid') == st.get('pid') else 'service'
    print(('running (%s): http://127.0.0.1:%d/ version %s' % (kind, port, h.get('version'))) if h
          else 'not running on port %d' % port)
    return 0


# --- install as an OS service ------------------------------------------------

TUNNEL = '.tunnel'  # suffix of the second unit, which runs cloudflared


def service_file(suffix: str = '') -> Path:
    if platform.system() == 'Darwin':
        return Path.home() / 'Library/LaunchAgents' / (LABEL + suffix + '.plist')
    return (Path(os.environ.get('XDG_CONFIG_HOME') or Path.home() / '.config') /
            ('systemd/user/lean-and-mean-dashboard%s.service' % suffix.replace('.', '-')))


def unit_text(argv: list[str], suffix: str = '') -> str:
    if platform.system() == 'Darwin':
        from xml.sax.saxutils import escape
        args = ''.join('\n    <string>%s</string>' % escape(a) for a in argv)
        log = escape(str(CACHE / ('dashboard-service%s.log' % suffix)))
        return ('<?xml version="1.0" encoding="UTF-8"?>\n'
                '<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n'
                '<plist version="1.0">\n<dict>\n  <key>Label</key><string>%s</string>\n'
                '  <key>ProgramArguments</key>\n  <array>%s\n  </array>\n'
                '  <key>RunAtLoad</key><true/>\n  <key>KeepAlive</key><true/>\n'
                '  <key>StandardOutPath</key><string>%s</string>\n'
                '  <key>StandardErrorPath</key><string>%s</string>\n</dict>\n</plist>\n') % (LABEL + suffix, args, log, log)
    quoted = ' '.join('"%s"' % a.replace('\\', '\\\\').replace('"', '\\"') for a in argv)
    return ('[Unit]\nDescription=lean-and-mean dashboard%s\n\n'
            '[Service]\nExecStart=%s\nRestart=on-failure\n\n[Install]\nWantedBy=default.target\n') % (
                ' tunnel' if suffix else ' on 127.0.0.1', quoted)


def dry() -> bool:
    return bool(os.environ.get('LAM_SERVICE_DRY_RUN'))


def run(*cmd: str, quiet: bool = False) -> bool:
    if dry():
        print('would run: ' + ' '.join(cmd))
        return True
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode and not quiet:
        print('%s failed: %s' % (' '.join(cmd), (r.stderr or r.stdout).strip()), file=sys.stderr)
    return r.returncode == 0


def wait_free(port: int, seconds: float = 5) -> None:
    deadline = time.time() + seconds
    while health(port) and time.time() < deadline and not dry():
        time.sleep(0.2)


def bootstrap(unit: Path, seconds: float = 10) -> bool:
    """Load a launchd unit. `bootout` returns before the old job is gone, and until then this fails with error 5."""
    cmd = ('launchctl', 'bootstrap', 'gui/%d' % os.getuid(), str(unit))
    deadline = time.time() + seconds
    while time.time() < deadline:
        if run(*cmd, quiet=True):
            return True
        time.sleep(0.5)
    return run(*cmd)


def load_unit(suffix: str, argv: list[str]) -> bool:
    """Write and (re)load one unit; the dashboard is '' and the tunnel TUNNEL."""
    unit = service_file(suffix)
    unit.parent.mkdir(parents=True, exist_ok=True)
    if platform.system() == 'Darwin':
        domain = 'gui/%d' % os.getuid()
        run('launchctl', 'bootout', domain + '/' + LABEL + suffix, quiet=True)
        unit.write_text(unit_text(argv, suffix))
        return bootstrap(unit)
    unit.write_text(unit_text(argv, suffix))
    return run('systemctl', '--user', 'daemon-reload') and run('systemctl', '--user', 'enable', unit.name) \
        and run('systemctl', '--user', 'restart', unit.name)


def drop_unit(suffix: str) -> bool:
    unit = service_file(suffix)
    if platform.system() == 'Darwin':
        run('launchctl', 'bootout', 'gui/%d/%s' % (os.getuid(), LABEL + suffix), quiet=True)
    elif unit.exists():
        run('systemctl', '--user', 'disable', '--now', unit.name, quiet=True)
    existed = unit.exists()
    if existed:
        unit.unlink()
    return existed


def cmd_install(roots: list[Path], port: int, public_host: str | None = None,
                public_port: int = PUBLIC_PORT, tunnel: str | None = None) -> int:
    system = platform.system()
    if system not in ('Darwin', 'Linux'):
        print('install supports macOS and Linux; use `service.py start` here', file=sys.stderr)
        return 2
    if read_state():
        cmd_stop()  # the run-once server would hold the port and the service would respawn forever
    # Copy, not link: the plugin's install path changes with every version.
    if INSTALL_DIR.exists():
        shutil.rmtree(INSTALL_DIR)
    for rel in SHIPPED:
        dst = INSTALL_DIR / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(str(dashboard.PLUGIN / rel), str(dst))
    argv = [sys.executable, str(INSTALL_DIR / 'skills/dashboard/service.py'), 'serve', '--port', str(port),
            *map(str, roots)]
    if public_host:
        argv += ['--public-host', public_host, '--public-port', str(public_port)]
        if not dry():
            make_token()
    unit = service_file()
    unit.parent.mkdir(parents=True, exist_ok=True)
    CACHE.mkdir(parents=True, exist_ok=True)
    if system == 'Darwin':
        domain = 'gui/%d' % os.getuid()
        run('launchctl', 'bootout', domain + '/' + LABEL, quiet=True)  # an older install, if any
        wait_free(port)
        if health(port) and not dry():
            print('port %d is taken by another process; pick one with --port' % port, file=sys.stderr)
            return 1
        unit.write_text(unit_text(argv))
        ok = bootstrap(unit)
    else:
        unit.write_text(unit_text(argv))
        ok = run('systemctl', '--user', 'daemon-reload') and run('systemctl', '--user', 'enable', unit.name) \
            and run('systemctl', '--user', 'restart', unit.name)
    if not dry():
        deadline = time.time() + 10
        while ok and not health(port) and time.time() < deadline:
            time.sleep(0.2)
        if not ok or not health(port):
            print('the service did not answer on port %d; see %s' % (port, CACHE / 'dashboard-service.log'),
                  file=sys.stderr)
            return 1
    print('installed: http://127.0.0.1:%d/ (%s, version %s)\n%s' % (port, unit, dashboard.version(),
          'Run install again after a plugin update to refresh the copy.'))
    if tunnel:
        cloudflared = shutil.which('cloudflared')
        if not cloudflared:
            print('cloudflared is not on PATH; install it, then run install again', file=sys.stderr)
            return 1
        if not load_unit(TUNNEL, [cloudflared, 'tunnel', '--no-autoupdate', 'run', '--url',
                                  'http://127.0.0.1:%d' % public_port, tunnel]):
            return 1
        print('tunnel %s: https://%s -> 127.0.0.1:%d (log %s)' % (
            tunnel, public_host, public_port, CACHE / ('dashboard-service%s.log' % TUNNEL)))
    elif drop_unit(TUNNEL):
        print('removed the tunnel unit')
    if public_host:
        print('MCP: https://%s/mcp with Authorization: Bearer <token>; page: https://%s/\n'
              'Token: %s (copy it with `pbcopy < %s`)' % (public_host, public_host, TOKEN_FILE, TOKEN_FILE))
    return 0


def cmd_uninstall() -> int:
    if drop_unit(TUNNEL):
        print('removed the tunnel unit')
    if PUBLIC_FILE.exists():
        PUBLIC_FILE.unlink()  # or a later plain install would bring the tunnel back
    unit = service_file()
    if platform.system() == 'Darwin':
        run('launchctl', 'bootout', 'gui/%d/%s' % (os.getuid(), LABEL), quiet=True)
    elif unit.exists():
        run('systemctl', '--user', 'disable', '--now', unit.name, quiet=True)
    existed = unit.exists()
    if existed:
        unit.unlink()
    if INSTALL_DIR.exists():
        shutil.rmtree(INSTALL_DIR)
    print('uninstalled' if existed else 'no service was installed')
    return 0


def cmd_loop(on: bool, roots: list[str], runs: int, hours: float) -> int:
    if len(roots) != 1:
        print('name one project folder', file=sys.stderr)
        return 2
    project = Path(roots[0]).expanduser().resolve()
    if not on:
        loop.turn_off(project)
        print('loop off: %s' % project)
        return 0
    if not sys.stdin.isatty():  # a person's step: an agent's shell has no terminal
        print('run loop-on yourself, in a terminal', file=sys.stderr)
        return 2
    try:
        loop.turn_on(project, runs, hours)
    except sidefiles.EditError as e:
        print(e, file=sys.stderr)
        return 2
    print('loop on: %s, at most %d runs and %g hours a start. Anyone with the remote token can now start '
          'Claude runs there.\nTurn it off with loop-off.' % (project, runs, hours))
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('command', choices=['start', 'stop', 'status', 'serve', 'install', 'uninstall', 'token', 'loop-on',
                                        'loop-off'])
    ap.add_argument('roots', nargs='*', help='folders that hold projects (default: parent of this repo)')
    ap.add_argument('--port', type=int, default=DEFAULT_PORT)
    ap.add_argument('--open', action='store_true', help='open the page in the default browser')
    ap.add_argument('--public-host', help='public name a tunnel sends as Host; adds the authenticated listener')
    ap.add_argument('--public-port', type=int, default=PUBLIC_PORT)
    ap.add_argument('--tunnel', help='Cloudflare named tunnel to run to the public listener (install)')
    ap.add_argument('--rotate', action='store_true', help='token: replace it, ending every session')
    ap.add_argument('--no-public', action='store_true', help='install: local only, forget the public settings')
    ap.add_argument('--runs', type=int, default=loop.RUNS, help='loop-on: most runs per start')
    ap.add_argument('--hours', type=float, default=loop.HOURS, help='loop-on: most hours per start')
    args = ap.parse_intermixed_args(argv)  # roots may come before or after --port
    if args.command in ('loop-on', 'loop-off'):
        return cmd_loop(args.command == 'loop-on', args.roots, args.runs, args.hours)
    if args.command == 'install':
        # A later plain `install` (after a plugin update) keeps the public listener and tunnel.
        if args.no_public:
            if PUBLIC_FILE.exists():
                PUBLIC_FILE.unlink()
        elif args.public_host:
            CONFIG.mkdir(parents=True, exist_ok=True)
            PUBLIC_FILE.write_text(json.dumps({'host': args.public_host, 'port': args.public_port,
                                               'tunnel': args.tunnel}))
        else:
            try:
                saved = json.loads(PUBLIC_FILE.read_text())
                args.public_host, args.public_port, args.tunnel = saved['host'], saved['port'], saved.get('tunnel')
                print('keeping public %s (--no-public drops it)' % args.public_host)
            except (OSError, ValueError, KeyError):
                pass
    if args.command == 'token':
        existed = token_text() is not None
        make_token(args.rotate)
        print('%s token: %s\nCopy it with: pbcopy < %s' % (
            'new' if args.rotate or not existed else 'existing', TOKEN_FILE, TOKEN_FILE))
        return 0
    if args.tunnel and not args.public_host:
        print('--tunnel needs --public-host', file=sys.stderr)
        return 2
    roots = [Path(r).expanduser().resolve() for r in args.roots] or dashboard.default_roots()
    missing = [str(r) for r in roots if not r.is_dir()]
    if missing and args.command in ('start', 'serve', 'install'):
        print('Not a folder: ' + ', '.join(missing), file=sys.stderr)
        return 2
    if args.command == 'serve':
        serve(roots, args.port, public_host=args.public_host, public_port=args.public_port)
        return 0
    return {'start': lambda: cmd_start(roots, args.port, args.open), 'stop': cmd_stop,
            'status': lambda: cmd_status(args.port),
            'install': lambda: cmd_install(roots, args.port, args.public_host, args.public_port, args.tunnel),
            'uninstall': cmd_uninstall}[args.command]()


if __name__ == '__main__':
    sys.exit(main())
