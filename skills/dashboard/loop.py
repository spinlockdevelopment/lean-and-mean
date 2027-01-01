#!/usr/bin/env python3
"""Agent loop for one project: a fresh `claude -p` run, endsession on it, the next run.

service.py starts `loop.py <project>` detached, so a service restart does not end a loop.
Each run gets a git worktree from the default branch on origin; work that did not land
keeps its worktree, and the next run goes on there. The loop is off until `service.py
loop-on <project>` on this machine; MCP callers can only name a project, never a prompt.

It runs on the claude.ai plan only: the run's environment is an allowlist without
credentials, and a run that reports an API key or extra usage is interrupted at once.
Python 3.9, standard library only.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import time
import uuid

try:
    import fcntl
except ImportError:  # Windows: the dashboard works, the loop refuses to start
    fcntl = None

sys.path.insert(0, str(Path(__file__).resolve().parent))
import dashboard  # noqa: E402
import insight  # noqa: E402
from sidefiles import EditError  # noqa: E402

HOME = Path.home()
CONFIG_FILE = Path(os.environ.get('XDG_CONFIG_HOME') or HOME / '.config') / 'lean-and-mean' / 'loop.json'
STATE_ROOT = Path(os.environ.get('XDG_CACHE_HOME') or HOME / '.cache') / 'lean-and-mean' / 'loop'
TREE_ROOT = Path(os.environ.get('XDG_DATA_HOME') or HOME / '.local/share') / 'lean-and-mean' / 'loop'
RUNS, HOURS = 10, 8.0          # caps unless loop-on sets others
USAGE_CAP = 0.9                # of any plan window: past one, extra usage may bill
END_SECONDS = 1800             # one endsession step
GRACE = 60                     # from interrupt to terminate, then half of it to kill
POLL = 1.0

WORK = (
    'Do the work under `## Next` in AGENTS.md. If `## Next` is empty or names no work, do the top P1 item in '
    'AGENTS-BACKLOG.md. Nobody can answer during this run: when you need a decision from the user, stop there and '
    'report it in `questions` with status `question`. Run the project\'s tests before you finish and report the '
    'result in `tests`. Commit your work; the next step pushes and ships it. Status: `done`, `partial` (more '
    'remains for a later run), `question`, `no_work` (nothing to do), or `failed`.')
END = '/lean-and-mean:endsession auto'
REPORT = {'type': 'object', 'required': ['status', 'tests', 'summary'], 'properties': {
    'status': {'enum': ['done', 'partial', 'question', 'no_work', 'failed']},
    'tests': {'enum': ['pass', 'fail', 'none']},
    'summary': {'type': 'string'},
    'questions': {'type': 'array', 'items': {'type': 'string'}}}}


# --- the runner: the only part that knows how a run is started and billed ------

KEEP_ENV = ('HOME', 'USER', 'LOGNAME', 'SHELL', 'TMPDIR', 'LANG', 'LC_ALL', 'LC_CTYPE', 'SSH_AUTH_SOCK',
            'XDG_CONFIG_HOME', 'XDG_CACHE_HOME', 'XDG_DATA_HOME', 'XDG_RUNTIME_DIR', 'DBUS_SESSION_BUS_ADDRESS')
CREDENTIAL = re.compile(r'^(ANTHROPIC_(API_KEY|AUTH_TOKEN|BASE_URL|CUSTOM_HEADERS|PROFILE)|CLAUDE_CODE_(USE_|OAUTH))')


def run_env() -> dict:
    """An allowlist: API keys, base URLs and a parent session's variables never pass."""
    env = {k: os.environ[k] for k in KEEP_ENV if k in os.environ}
    # launchd's PATH has only the system folders.
    env['PATH'] = os.pathsep.join([str(HOME / '.local/bin'), '/opt/homebrew/bin', '/usr/local/bin',
                                   os.environ.get('PATH') or '/usr/bin:/bin:/usr/sbin:/sbin'])
    env['GIT_TERMINAL_PROMPT'] = '0'
    return env


def claude_bin() -> str:
    path = shutil.which('claude', path=run_env()['PATH'])
    if not path:
        raise EditError('claude is not on PATH')
    return path


def plan_problem(project: Path) -> str | None:
    """Why a run here might not use the claude.ai plan, or None."""
    files = [HOME / '.claude/settings.json', project / '.claude/settings.json', project / '.claude/settings.local.json',
             Path('/Library/Application Support/ClaudeCode/managed-settings.json'),
             Path('/etc/claude-code/managed-settings.json')]
    for f in files:
        try:
            data = json.loads(f.read_text())
        except FileNotFoundError:
            continue
        except (OSError, ValueError):
            return 'cannot read %s' % f
        names = [k for k in (data.get('env') or {}) if CREDENTIAL.match(k)]
        if data.get('apiKeyHelper') or names:
            return '%s sets %s' % (f, ', '.join(names) or 'apiKeyHelper')
    try:
        out = subprocess.run([claude_bin(), 'auth', 'status'], cwd=str(project), env=run_env(),
                             stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30)
        st = json.loads(out.stdout)
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return '`claude auth status` gave no answer'
    if not (st.get('loggedIn') and st.get('authMethod') == 'claude.ai' and st.get('apiProvider') == 'firstParty'
            and st.get('subscriptionType')):
        return 'the claude.ai plan login is not active; run `claude auth login`'
    return None


def launch(prompt: str, session: str, resume: bool, cwd: Path, out, err, lock: int) -> subprocess.Popen:
    """Start one run. The child holds the project lock too, so a crashed loop cannot leave
    a run behind that a second loop would join."""
    cmd = [claude_bin(), '-p', prompt, '--resume' if resume else '--session-id', session,
           '--permission-mode', 'auto', '--permission-prompts', 'none',
           '--output-format', 'stream-json', '--verbose',
           '--strict-mcp-config',  # no connectors: an unattended run gets no mail, no browser, no loop_start
           # The Session Status Mod's timer would run a second endsession.
           '--settings', json.dumps({'pluginConfigs': {'lean-and-mean@lean-and-mean': {
               'options': {'sessionBand': False}}}}),
           # On both steps: the format is a tool, and another tool list misses the work step's prompt cache.
           '--json-schema', json.dumps(REPORT)]
    return subprocess.Popen(cmd, cwd=str(cwd), env=run_env(), stdin=subprocess.DEVNULL, stdout=out, stderr=err,
                            start_new_session=True, pass_fds=(lock,))


class Outcome:
    """What one run reported. `cut` is why the loop interrupted it, if it did."""

    def __init__(self):
        self.code: int | None = None
        self.cut: str | None = None
        self.closing = False
        self.said = ''  # the last message written as text
        self.result: dict = {}
        self.usage: dict[str, float] = {}

    def event(self, e: dict) -> str | None:
        """Take one stream-json event; return a reason to interrupt the run."""
        kind = e.get('type')
        if kind == 'system' and e.get('subtype') == 'init':
            if e.get('apiKeySource') != 'none':
                return 'login'
            if END[1:].split()[0] not in (e.get('slash_commands') or []):
                return 'plugin'
        elif kind == 'rate_limit_event':
            info = e.get('rate_limit_info') or {}
            for name, w in (info.get('unifiedWindows') or {}).items():
                if isinstance(w.get('utilization'), (int, float)):
                    self.usage[name] = w['utilization']
            if info.get('isUsingOverage'):
                return 'overage'
            if any(v >= USAGE_CAP for v in self.usage.values()):
                return 'usage'
        elif kind == 'assistant' and not e.get('parent_tool_use_id'):
            parts = (e.get('message') or {}).get('content')
            said = [str(c.get('text') or '') for c in parts if isinstance(c, dict) and c.get('type') == 'text'] \
                if isinstance(parts, list) else []
            self.said = '\n'.join(said).strip() or self.said
        elif kind == 'result':
            self.result = e
        return None

    @property
    def report(self) -> dict:
        r = self.result.get('structured_output')
        return r if isinstance(r, dict) else {}

    @property
    def text(self) -> str:
        if self.closing and self.said:  # endsession's summary; its report only restates it in a line
            return self.said
        return str(self.report.get('summary') or self.result.get('result') or '')

    @property
    def failed(self) -> bool:
        return self.code != 0 or not self.result or bool(self.result.get('is_error'))

    @property
    def denied(self) -> list[str]:
        out = []
        for d in self.result.get('permission_denials') or []:
            args = d.get('tool_input') or {}
            out.append(('%s: %s' % (d.get('tool_name'), args.get('command') or args.get('file_path') or ''))[:300])
        return out


# These end the loop with no endsession: another request could bill, or the skill is not there.
HARD = {'overage': 'a run started to use extra usage, which bills',
        'login': 'a run did not use the claude.ai plan login',
        'plugin': 'the lean-and-mean plugin is not loaded in runs'}


def follow(proc: subprocess.Popen, path: Path, until: float, stop=None, closing: bool = False,
           on_usage=None) -> Outcome:
    """Read the run's stream until it exits. SIGINT ends its turn and keeps the session resumable.
    `closing`: an endsession step, which the usage cap and loop_stop leave to finish."""
    o, buf, sent = Outcome(), b'', 0.0
    o.closing = closing
    with open(path, 'rb') as f:
        while True:
            code = proc.poll()
            buf += f.read()
            *lines, buf = buf.split(b'\n')
            want = None
            for line in lines:
                try:
                    e = json.loads(line)
                except ValueError:
                    continue
                want = (o.event(e) if isinstance(e, dict) else None) or want
                if on_usage and isinstance(e, dict) and e.get('type') == 'rate_limit_event':
                    on_usage(o.usage)
            if code is not None:
                o.code = code
                if want in HARD:
                    o.cut = want
                return o
            if closing and want == 'usage':
                want = None
            if not want and not o.cut:
                want = 'stop' if stop and stop() else 'time' if time.time() > until else None
            if want and (not o.cut or (want in HARD and o.cut not in HARD)):
                o.cut = want
                if not sent:
                    sent = time.time()
                    proc.send_signal(signal.SIGINT)
            if sent and time.time() > sent + GRACE * 1.5:
                kill_group(proc, signal.SIGKILL)
            elif sent and time.time() > sent + GRACE:
                kill_group(proc, signal.SIGTERM)
            time.sleep(POLL)


def kill_group(proc: subprocess.Popen, sig: int) -> None:
    try:
        os.killpg(proc.pid, sig)
    except (ProcessLookupError, PermissionError):
        pass


# --- decisions ---------------------------------------------------------------

NO_WORK = 'No work queued.'  # endsession writes this line; any other wording costs a run that finds nothing


def next_problem(tree: Path) -> str | None:
    """Why no run should start from this handoff, or None."""
    text = dashboard.read(tree / 'AGENTS.md')
    if text is None:
        return 'no AGENTS.md'
    lines = [l.strip() for l in dashboard.section(text, 'Next') or [] if l.strip()]
    if dashboard.not_done(text) or any(l.startswith('Unpushed:') for l in lines[:1]):
        return next(l for l in lines if l.startswith(('Not done:', 'Unpushed:')))
    if (not lines or lines[0].startswith(NO_WORK)) and not any(b['p'] == 1 for b in dashboard.backlog(dashboard.read(tree / 'AGENTS-BACKLOG.md'))):
        return 'no work left'
    return None


def verdict(work: Outcome, end: Outcome | None) -> str | None:
    """Why the loop stops after this run, or None to go on."""
    for o in (work, end):
        if o and o.cut in HARD:
            return HARD[o.cut]
    usage = dict(work.usage, **(end.usage if end else {}))
    full = ['%s at %d%%' % (k, v * 100) for k, v in sorted(usage.items()) if v >= USAGE_CAP]
    status = work.report.get('status')
    if work.cut == 'stop':
        return 'stopped by loop_stop'
    if work.cut == 'time':
        return 'time cap reached'
    if full:
        return 'plan limit: ' + ', '.join(full)
    if work.failed:
        return 'the run failed: ' + (work.text[:300] or 'exit %s' % work.code)
    if not work.report:
        return 'the run gave no status report'
    if work.report.get('questions') or status == 'question':
        return 'a question for the user'
    if work.report.get('tests') == 'fail' or status == 'failed':
        return 'a failed check'
    if status == 'no_work':
        return 'no work left'
    if end and (end.cut or end.failed):
        return 'endsession failed: ' + (end.cut or end.text[:300] or 'exit %s' % end.code)
    if 'seven_day' not in usage:
        return 'the run did not report the weekly limit'
    return None


# --- git ---------------------------------------------------------------------

def git(path: Path, *args: str) -> str:
    try:
        r = subprocess.run(['git', '-C', str(path), *args], capture_output=True, text=True, timeout=120,
                           env=run_env(), stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        raise EditError('git %s timed out' % args[0])
    if r.returncode:
        raise EditError('git %s failed: %s' % (args[0], (r.stderr or r.stdout).strip()[:300]))
    return r.stdout.strip()


def default_branch(project: Path) -> str:
    ref = dashboard.git(project, 'symbolic-ref', '--short', 'refs/remotes/origin/HEAD')
    return ref.split('/', 1)[1] if ref else 'main'


def new_tree(project: Path, branch: str) -> Path:
    git(project, 'fetch', 'origin', branch)
    stamp = time.strftime('%Y%m%d-%H%M%S-') + uuid.uuid4().hex[:4]
    tree = TREE_ROOT / key(project) / stamp
    tree.parent.mkdir(parents=True, exist_ok=True)
    git(project, 'worktree', 'add', '--no-track', '-b', 'loop/' + stamp, str(tree), 'origin/' + branch)
    return tree


def landed(project: Path, tree: Path, branch: str) -> bool:
    """HEAD's work is on origin's default branch and nothing is left in the worktree. After its own
    squash merge endsession moves the worktree there; one the user made shows only on GitHub."""
    git(project, 'fetch', 'origin', branch)
    return dashboard.git(tree, 'status', '--porcelain') == '' and (
        dashboard.git(tree, 'merge-base', '--is-ancestor', 'HEAD', 'origin/' + branch) is not None
        or merged_on_github(tree, branch))


def merged_on_github(tree: Path, branch: str) -> bool:
    """The pull request from this worktree's own branch is merged into the default branch, and it held
    every commit here. No `gh` or no answer counts as not merged: the worktree is kept."""
    gh = shutil.which('gh', path=run_env()['PATH'])
    if not gh:
        return False
    try:
        out = subprocess.run([gh, 'pr', 'view', 'loop/' + tree.name, '--json', 'state,number,baseRefName,headRefOid'],
                             cwd=str(tree), env=run_env(), stdin=subprocess.DEVNULL, capture_output=True, text=True,
                             timeout=30)
        pr = json.loads(out.stdout)
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return False
    if pr.get('state') != 'MERGED' or pr.get('baseRefName') != branch or not pr.get('headRefOid'):
        return False
    if dashboard.git(tree, 'rev-parse', 'HEAD') == pr['headRefOid']:
        return True
    # Commits may have been added to the pull request elsewhere; its ref outlives a deleted branch.
    return dashboard.git(tree, 'fetch', 'origin', 'refs/pull/%d/head' % pr['number']) is not None \
        and dashboard.git(tree, 'merge-base', '--is-ancestor', 'HEAD', pr['headRefOid']) is not None


# --- state, one folder per project ---------------------------------------------

def key(project: Path) -> str:
    return '%s-%s' % (project.name, hashlib.sha1(str(project).encode()).hexdigest()[:8])


def folder(project: Path) -> Path:
    return STATE_ROOT / key(project)


def write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    tmp = path.with_name(path.name + '.%d.tmp' % os.getpid())
    tmp.write_text(json.dumps(data, indent=2))
    os.replace(str(tmp), str(path))


def read_json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def take_lock(project: Path) -> int | None:
    """The project's lock, or None while a loop or its run holds it. The OS frees it on a crash."""
    if fcntl is None:
        raise EditError('the loop needs macOS or Linux')
    folder(project).mkdir(parents=True, exist_ok=True, mode=0o700)
    fd = os.open(str(folder(project) / 'lock'), os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(fd)
        return None
    return fd


def free_lock(fd: int) -> None:
    fcntl.flock(fd, fcntl.LOCK_UN)  # also for a leftover child that inherited it
    os.close(fd)


def keep_history(where: Path, st: dict, settle: bool = False) -> None:
    """Record finished runs. Accounting must never end a loop: an error goes to loop.log."""
    try:
        insight.archive(where, st)
        gh = shutil.which('gh', path=run_env()['PATH']) if settle else None
        if gh:
            insight.settle(where, gh, run_env())
    except Exception as e:  # noqa: BLE001
        print('no run history: %r' % e, file=sys.stderr)


def running(project: Path) -> bool:
    if not (folder(project) / 'lock').exists():
        return False  # asking must not make a state folder
    fd = take_lock(project)
    if fd is None:
        return True
    free_lock(fd)
    return False


# --- on and off, from this machine only ------------------------------------------

def caps(project: Path) -> dict | None:
    """The project's caps when the loop is on for it."""
    entry = read_json(CONFIG_FILE).get(str(project))
    return entry if isinstance(entry, dict) else None


def turn_on(project: Path, runs: int, hours: float) -> None:
    if not (project / 'AGENTS.md').is_file():
        raise EditError('no AGENTS.md in %s' % project)
    if runs < 1 or hours <= 0:
        raise EditError('--runs and --hours must be positive')
    write_json(CONFIG_FILE, dict(read_json(CONFIG_FILE), **{str(project): {'runs': runs, 'hours': hours}}))


def turn_off(project: Path) -> None:
    data = read_json(CONFIG_FILE)
    if data.pop(str(project), None) is not None:
        write_json(CONFIG_FILE, data)
    if fcntl and running(project):
        (folder(project) / 'stop').touch()


# --- the three tools ---------------------------------------------------------------

def start(project: Path) -> dict:
    if caps(project) is None:
        raise EditError('the loop is off for %s; only the user can turn it on, on that machine: '
                        'python3 %s loop-on %s' % (project.name, Path(__file__).with_name('service.py'), project))
    if running(project):
        raise EditError('a loop already runs for %s' % project.name)
    problem = plan_problem(project)
    if problem:
        raise EditError('not started: ' + problem)
    branch = default_branch(project)
    git(project, 'fetch', 'origin', branch)
    ahead = dashboard.git(project, 'rev-list', '--count', 'origin/%s..%s' % (branch, branch))
    if ahead and ahead != '0':
        raise EditError('not started: %s has %s commits that are not on origin; runs start from origin'
                        % (branch, ahead))
    folder(project).mkdir(parents=True, exist_ok=True, mode=0o700)
    with open(folder(project) / 'loop.log', 'ab') as log:
        proc = subprocess.Popen([sys.executable, str(Path(__file__).resolve()), str(project)],
                                stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True)
    deadline = time.time() + 15
    while time.time() < deadline:
        if read_json(folder(project) / 'state.json').get('pid') == proc.pid:
            return status(project)
        if proc.poll() is not None:
            break
        time.sleep(0.1)
    raise EditError('the loop did not start; see %s' % (folder(project) / 'loop.log'))


def stop(project: Path) -> dict:
    if not running(project):
        raise EditError('no loop runs for %s' % project.name)
    (folder(project) / 'stop').touch()
    return dict(status(project), stopping=True)


def brief(project: Path) -> dict:
    """The saved state, corrected when the process is gone."""
    st = read_json(folder(project) / 'state.json')
    # The lock is asked only when the state says running: the page polls this, and must not hold the
    # lock at the moment a loop starts.
    live = st.get('state') == 'running' and fcntl is not None and running(project)
    if st.get('state') == 'running' and not live:
        st.update(state='stopped', step=None, reason='the loop process ended early; its worktree is kept')
    st.pop('pid', None)
    return dict({'state': 'never ran'}, **st, project=str(project),
                enabled=caps(project) is not None, caps=caps(project))


def status(project: Path) -> dict:
    """`brief` with what the running step does now, the last runs and the totals."""
    st, runs = brief(project), []
    if folder(project).is_dir():
        runs = insight.history(folder(project), st)
    now = insight.live(folder(project), st)
    if now and now['usage']:
        st['usage'] = dict(st.get('usage') or {}, **now['usage'])  # a loop.py from before 6.10.0 saves it late
    return dict(st, live=now, last_runs=runs[-5:], totals=insight.totals(runs))


# --- the loop --------------------------------------------------------------------------

class Loop:
    def __init__(self, project: Path, lock: int):
        kept = read_json(folder(project) / 'state.json').get('worktree')
        self.project, self.lock, self.dir = project, lock, folder(project)
        self.st = {'state': 'running', 'pid': os.getpid(), 'step': 'starting', 'runs': 0,
                   'started': time.strftime('%Y-%m-%dT%H:%M:%S%z'), 'summary': '', 'questions': [], 'prs': [],
                   'denied': [], 'usage': {}, 'worktree': None, 'reason': None}
        # Work the last loop could not land: go on there, or a new tree would do the old Next again.
        self.tree: Path | None = Path(kept) if kept and (Path(kept) / '.git').exists() else None
        self.st['worktree'] = kept if self.tree else None

    def save(self, **kw) -> None:
        self.st.update(kw, updated=time.strftime('%Y-%m-%dT%H:%M:%S%z'))
        write_json(self.dir / 'state.json', self.st)

    def asked_to_stop(self) -> bool:
        return (self.dir / 'stop').exists()

    def step(self, name: str, prompt: str, session: str, until: float, closing: bool = False) -> Outcome:
        self.save(step='run %d: %s' % (self.st['runs'], name))
        path = self.dir / ('%d-%s.jsonl' % (self.st['runs'], name))
        with open(path, 'wb') as out, open(path.with_suffix('.err'), 'wb') as err:
            proc = launch(prompt, session, closing, self.tree, out, err, self.lock)
            try:
                o = follow(proc, path, until, None if closing else self.asked_to_stop, closing,
                           lambda usage: self.save(usage=dict(self.st['usage'], **usage)))
            finally:
                if proc.poll() is None:  # the loop itself failed: never leave a run unwatched
                    kill_group(proc, signal.SIGTERM)
        text = o.text + '\n' + str(o.result.get('result') or '')
        self.save(summary=o.text or self.st['summary'], usage=dict(self.st['usage'], **o.usage),
                  # The closing step's report repeats the work step's questions.
                  questions=self.st['questions'] + [str(q) for q in ([] if closing else o.report.get('questions') or [])],
                  prs=list(dict.fromkeys(self.st['prs'] + insight.PR_LINK.findall(text))),
                  denied=self.st['denied'] + o.denied)
        return o

    def run(self) -> str:
        """Run until something stops the loop; return why."""
        cap = caps(self.project)
        if cap is None:
            return 'the loop is off for this project'
        deadline = time.time() + float(cap['hours']) * 3600
        branch = default_branch(self.project)
        self.drop_tree(branch)  # merged since the last loop
        for n in range(1, int(cap['runs']) + 1):
            if self.asked_to_stop():
                return 'stopped by loop_stop'
            if caps(self.project) is None:
                return 'turned off on this machine'
            if time.time() > deadline:
                return 'time cap reached'
            if self.tree is None:
                self.tree = new_tree(self.project, branch)
                self.save(worktree=str(self.tree))
            why = next_problem(self.tree) or plan_problem(self.tree)
            if why:
                self.drop_tree(branch)
                return why
            before, session = git(self.tree, 'rev-parse', 'HEAD'), str(uuid.uuid4())
            self.save(runs=n)
            work = self.step('work', WORK, session, deadline)
            end = None
            if work.cut not in HARD:
                end = self.step('endsession', END, session, time.time() + END_SECONDS, closing=True)
            why = verdict(work, end) or next_problem(self.tree)
            moved = git(self.tree, 'rev-parse', 'HEAD') != before
            keep_history(self.dir, self.st)
            self.drop_tree(branch)
            if why:
                return why
            if not moved:
                return 'the run made no commit'
        return 'run cap reached'

    def drop_tree(self, branch: str) -> None:
        """Remove the worktree once its work is on origin; otherwise keep it, the next run goes on in it."""
        if self.tree and landed(self.project, self.tree, branch):
            # No --force: git refuses when anything would be lost.
            if dashboard.git(self.project, 'worktree', 'remove', str(self.tree)) is not None:
                dashboard.git(self.project, 'branch', '-d', 'loop/' + self.tree.name)  # a refusal leaves it for cleanup
                insight.mark_landed(self.dir, self.tree.name)
                self.tree = None
                self.save(worktree=None)


def main(argv: list[str]) -> int:
    project = Path(argv[0]).resolve()
    lock, deadline = take_lock(project), time.time() + 2
    while lock is None and time.time() < deadline:  # a status call may hold it for an instant
        time.sleep(0.05)
        lock = take_lock(project)
    if lock is None:
        print('a loop already runs for %s' % project, file=sys.stderr)
        return 1
    keep_history(folder(project), read_json(folder(project) / 'state.json'), settle=True)
    for old in folder(project).iterdir():
        if old.name == 'stop' or old.suffix in ('.jsonl', '.err'):
            old.unlink()
    loop = Loop(project, lock)
    loop.save()
    reason = 'the loop failed'
    try:
        reason = loop.run()
    except Exception as e:  # noqa: BLE001 - the status must say why it ended
        reason = 'the loop failed: %s' % e
        raise
    finally:
        loop.save(state='stopped', step=None, reason=reason)
        free_lock(lock)
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
