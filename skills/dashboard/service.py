#!/usr/bin/env python3
"""Serve the dashboard live on 127.0.0.1, with triage and backlog editing.

  service.py start [roots] [--port N] [--open]   detached run until `stop` or logout
  service.py stop | status
  service.py serve [roots] [--port N]            foreground (what the OS service runs)
  service.py install [roots] [--port N]          launchd (macOS) or systemd --user (Linux)
  service.py uninstall

Edits write only AGENTS-VERIFY.md, AGENTS-BACKLOG.md and their Notes & Pointers
line, in projects the scan found. Never commits. Python 3.9, standard library only.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hmac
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
import time
import urllib.request
import webbrowser

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import dashboard  # noqa: E402
import sidefiles  # noqa: E402

DEFAULT_PORT = 8487
MAX_BODY = 65536
FORWARDED = ('Forwarded', 'X-Forwarded-For', 'X-Forwarded-Host', 'X-Real-IP', 'CF-Connecting-IP', 'Via')
LABEL = 'dev.spinlock.lean-and-mean.dashboard'
CACHE = Path(os.environ.get('XDG_CACHE_HOME') or Path.home() / '.cache') / 'lean-and-mean'
STATE = CACHE / 'dashboard-service.json'
DATA_HOME = Path(os.environ.get('XDG_DATA_HOME') or Path.home() / '.local/share')
INSTALL_DIR = DATA_HOME / 'lean-and-mean' / 'dashboard-service'
# Files the service needs, as paths under the plugin root, so dashboard.py finds them in the copy.
SHIPPED = ['skills/dashboard/dashboard.py', 'skills/dashboard/dashboard.html',
           'skills/dashboard/sidefiles.py', 'skills/dashboard/service.py',
           'skills/lean-and-mean/operating-mode.md', 'plugin.json']


class App:
    def __init__(self, roots: list[Path], port: int):
        self.roots, self.port = roots, port
        self.token = secrets.token_urlsafe(24)
        self.hosts = {'127.0.0.1:%d' % port, 'localhost:%d' % port}
        self.known: dict[str, Path] = {}

    def scan(self) -> dict:
        projects = dashboard.scan(self.roots)
        self.known = {p['path']: Path(p['path']) for p in projects}
        return {'version': dashboard.version(), 'roots': [str(r) for r in self.roots],
                'generated': dt.datetime.now().astimezone().isoformat(timespec='seconds'),
                'projects': projects, 'live': {'token': self.token}}

    def project(self, path: str) -> Path:
        """A project the scan found, never a path the client made up."""
        if path not in self.known:
            self.scan()
        if path not in self.known:
            raise sidefiles.EditError('not a project under ' + ', '.join(map(str, self.roots)))
        return self.known[path]

    def row(self, path: Path) -> dict:
        block = dashboard.BLOCK_FILE.read_text()
        root = next((r for r in self.roots if path == r or r in path.parents), path)
        return dashboard.project(path, root, block)


def handler(app: App):
    class H(BaseHTTPRequestHandler):
        server_version = 'lean-and-mean-dashboard'

        def log_message(self, *a):  # quiet: launchd keeps stderr
            pass

        def send(self, status: int, body: bytes, ctype: str = 'application/json') -> None:
            self.send_response(status)
            self.send_header('Content-Type', ctype + '; charset=utf-8')
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('X-Frame-Options', 'DENY')
            self.send_header('Referrer-Policy', 'no-referrer')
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
            if self.path != '/api/edit':
                return self.json(404, {'error': 'not found'})
            if not self.headers.get('Content-Type', '').startswith('application/json'):
                return self.json(415, {'error': 'send JSON'})
            try:
                n = int(self.headers.get('Content-Length', '0'))
            except ValueError:
                n = -1
            if not 0 < n <= MAX_BODY:
                return self.json(413, {'error': 'body too large or empty'})
            try:
                req = json.loads(self.rfile.read(n))
                if not isinstance(req, dict):
                    raise ValueError
            except ValueError:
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


def serve(roots: list[Path], port: int, ready=None) -> None:
    app = App(roots, port)
    httpd = ThreadingHTTPServer(('127.0.0.1', port), handler(app))
    httpd.daemon_threads = True
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    if ready:
        ready(httpd)
    try:
        httpd.serve_forever()
    finally:
        httpd.server_close()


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

def service_file() -> Path:
    if platform.system() == 'Darwin':
        return Path.home() / 'Library/LaunchAgents' / (LABEL + '.plist')
    return Path(os.environ.get('XDG_CONFIG_HOME') or Path.home() / '.config') / 'systemd/user/lean-and-mean-dashboard.service'


def unit_text(argv: list[str]) -> str:
    if platform.system() == 'Darwin':
        from xml.sax.saxutils import escape
        args = ''.join('\n    <string>%s</string>' % escape(a) for a in argv)
        log = escape(str(CACHE / 'dashboard-service.log'))
        return ('<?xml version="1.0" encoding="UTF-8"?>\n'
                '<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n'
                '<plist version="1.0">\n<dict>\n  <key>Label</key><string>%s</string>\n'
                '  <key>ProgramArguments</key>\n  <array>%s\n  </array>\n'
                '  <key>RunAtLoad</key><true/>\n  <key>KeepAlive</key><true/>\n'
                '  <key>StandardOutPath</key><string>%s</string>\n'
                '  <key>StandardErrorPath</key><string>%s</string>\n</dict>\n</plist>\n') % (LABEL, args, log, log)
    quoted = ' '.join('"%s"' % a.replace('\\', '\\\\').replace('"', '\\"') for a in argv)
    return ('[Unit]\nDescription=lean-and-mean dashboard on 127.0.0.1\n\n'
            '[Service]\nExecStart=%s\nRestart=on-failure\n\n[Install]\nWantedBy=default.target\n') % quoted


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


def cmd_install(roots: list[Path], port: int) -> int:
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
        ok = run('launchctl', 'bootstrap', domain, str(unit))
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
    return 0


def cmd_uninstall() -> int:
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


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('command', choices=['start', 'stop', 'status', 'serve', 'install', 'uninstall'])
    ap.add_argument('roots', nargs='*', help='folders that hold projects (default: parent of this repo)')
    ap.add_argument('--port', type=int, default=DEFAULT_PORT)
    ap.add_argument('--open', action='store_true', help='open the page in the default browser')
    args = ap.parse_intermixed_args(argv)  # roots may come before or after --port
    roots = [Path(r).expanduser().resolve() for r in args.roots] or dashboard.default_roots()
    missing = [str(r) for r in roots if not r.is_dir()]
    if missing and args.command in ('start', 'serve', 'install'):
        print('Not a folder: ' + ', '.join(missing), file=sys.stderr)
        return 2
    if args.command == 'serve':
        serve(roots, args.port)
        return 0
    return {'start': lambda: cmd_start(roots, args.port, args.open), 'stop': cmd_stop,
            'status': lambda: cmd_status(args.port), 'install': lambda: cmd_install(roots, args.port),
            'uninstall': cmd_uninstall}[args.command]()


if __name__ == '__main__':
    sys.exit(main())
