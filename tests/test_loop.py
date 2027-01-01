"""Agent loop against a fake `claude`: every stop reason, the guards, and the MCP trust boundary."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'skills/dashboard'))
sys.path.insert(0, str(ROOT / 'tests'))
import loop  # noqa: E402
import service  # noqa: E402
import sidefiles  # noqa: E402
import test_dashboard_service as service_tests  # noqa: E402

# One scenario entry per work run. It commits `n.txt` unless told not to; endsession pushes to main unless `keep`.
FAKE = r'''#!%s
import json, os, signal, subprocess, sys, time
home = os.environ['HOME']
plan = json.load(open(home + '/scenario.json'))
if sys.argv[1:3] == ['auth', 'status']:
    print(json.dumps(plan.get('auth', {'loggedIn': True, 'authMethod': 'claude.ai', 'apiProvider': 'firstParty', 'subscriptionType': 'max'})))
    sys.exit(0)
argv = sys.argv[1:]
end = '--resume' in argv
calls = home + '/calls.jsonl'
done = [json.loads(l) for l in open(calls)] if os.path.exists(calls) else []
n = sum(1 for c in done if not c['end']) - (1 if end else 0)
with open(calls, 'a') as f:
    f.write(json.dumps({'end': end, 'argv': argv, 'env': sorted(os.environ), 'cwd': os.getcwd()}) + '\n')
run = plan['runs'][min(n, len(plan['runs']) - 1)]
sid = argv[argv.index('--resume' if end else '--session-id') + 1]
say = lambda **e: print(json.dumps(dict(e, session_id=sid)), flush=True)
def git(*a): subprocess.run(['git', *a], check=True, capture_output=True)
def result(**kw):
    cost = {'m': {'outputTokens': 20 if end else 10, 'costUSD': 2 if end else 1}}  # endsession's totals include the work step
    say(type='result', duration_ms=60000, total_cost_usd=cost['m']['costUSD'], modelUsage=cost, **dict({'is_error': False, 'result': json.dumps(kw.get('structured_output')), 'permission_denials': run.get('denied', [])}, **kw))
def cut(*_):
    result(is_error=True, result='')
    sys.exit(0)
signal.signal(signal.SIGINT, cut)
say(type='system', subtype='init', cwd=os.getcwd(), apiKeySource=run.get('key', 'none'), slash_commands=run.get('commands', ['lean-and-mean:endsession']))
if run.get('key'): time.sleep(20)
if run.get('usage', 0.3) is not None:
    say(type='rate_limit_event', rate_limit_info={'isUsingOverage': run.get('overage', False), 'unifiedWindows': {'seven_day': {'utilization': run.get('usage', 0.3)}}})
if end:
    say(type='assistant', message={'content': [{'type': 'text', 'text': 'Session closed. https://github.com/o/r/pull/%%d' %% (n + 1)}]})
    if 'next' in run:
        s = open('AGENTS.md').read()
        open('AGENTS.md', 'w').write(s[:s.index('## Next')] + '## Next\n' + run['next'] + '\n')
        git('commit', '-qam', 'next')
    if not run.get('keep'):
        git('push', '-q', 'origin', 'HEAD:main')
    result(structured_output=dict({'status': 'done', 'tests': 'pass', 'summary': 'short'}, **run.get('report', {})))
    sys.exit(run.get('end_exit', 0))
if run.get('commit', True):
    open('%%d.txt' %% n, 'w').write('x')
    git('add', '-A'); git('commit', '-qm', 'work %%d' %% n)
if run.get('hang') or run.get('overage') or run.get('usage', 0) and run['usage'] >= 0.9: time.sleep(20)
result(structured_output=dict({'status': 'done', 'tests': 'pass', 'summary': 'did %%d' %% n}, **run.get('report', {})))
sys.exit(run.get('exit', 0))
''' % sys.executable

AGENTS = '# P\n\n## Next\nBuild it.\n'


class Case(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(os.path.realpath(temp.name))
        fake = self.home / '.local/bin/claude'
        fake.parent.mkdir(parents=True)
        fake.write_text(FAKE)
        fake.chmod(0o755)
        self.gh(None)
        (self.home / '.gitconfig').write_text('[user]\nname = T\nemail = t@example.com\n[init]\ndefaultBranch = main\n')
        env = {'HOME': str(self.home), 'PATH': os.environ['PATH'], 'ANTHROPIC_API_KEY': 'sk-secret',
               'ANTHROPIC_BASE_URL': 'https://proxy.example', 'CLAUDECODE': '1', 'CLAUDE_CODE_OAUTH_TOKEN': 'x'}
        p = mock.patch.dict(os.environ, env, clear=True)
        p.start()
        self.addCleanup(p.stop)
        for name, value in (('HOME', self.home), ('CONFIG_FILE', self.home / '.config/lean-and-mean/loop.json'),
                            ('STATE_ROOT', self.home / '.cache/lean-and-mean/loop'),
                            ('TREE_ROOT', self.home / '.local/share/lean-and-mean/loop'), ('POLL', 0.02), ('GRACE', 5)):
            p = mock.patch.object(loop, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.proj = self.home / 'src/proj'
        origin = self.home / 'origin.git'
        subprocess.run(['git', 'init', '-q', '--bare', str(origin)], check=True)
        subprocess.run(['git', 'clone', '-q', str(origin), str(self.proj)], check=True, capture_output=True)
        self.write(AGENTS)

    def gh(self, pr):
        """What `gh pr view` answers; None: no pull request. Never the real gh."""
        f = self.home / '.local/bin/gh'
        f.write_text("#!/bin/sh\n" + ("echo '%s'\n" % json.dumps(pr) if pr else 'exit 1\n'))
        f.chmod(0o755)

    def git(self, *a):
        return subprocess.run(['git', '-C', str(self.proj), *a], check=True, capture_output=True, text=True).stdout.strip()

    def write(self, agents, backlog=None):
        (self.proj / 'AGENTS.md').write_text(agents)
        if backlog:
            (self.proj / 'AGENTS-BACKLOG.md').write_text(backlog)
        self.git('add', '-A')
        self.git('commit', '-qm', 'set up')
        self.git('push', '-q', '-u', 'origin', 'HEAD:main')

    def go(self, *runs, on=True, caps=(3, 1.0), **plan):
        """Run the loop here, to its end, and return its status."""
        (self.home / 'scenario.json').write_text(json.dumps(dict(plan, runs=list(runs))))
        if on:
            loop.turn_on(self.proj, *caps)
        loop.main([str(self.proj)])
        return loop.status(self.proj)

    def calls(self):
        f = self.home / 'calls.jsonl'
        return [json.loads(l) for l in f.read_text().splitlines()] if f.exists() else []


class Runs(Case):
    def test_runs_land_until_the_cap(self):
        st = self.go({})
        self.assertEqual((st['state'], st['reason'], st['runs']), ('stopped', 'run cap reached', 3))
        self.assertEqual(st['prs'], ['https://github.com/o/r/pull/%d' % i for i in (1, 2, 3)])
        self.assertEqual(st['usage'], {'seven_day': 0.3})
        self.git('fetch', '-q')
        self.assertEqual(self.git('ls-tree', '--name-only', 'origin/main').split(), ['0.txt', '1.txt', '2.txt', 'AGENTS.md'])
        self.assertEqual(len(self.git('worktree', 'list').splitlines()), 1)  # landed worktrees are gone
        calls = self.calls()
        self.assertEqual([c['end'] for c in calls], [False, True] * 3)
        self.assertEqual(len({c['cwd'] for c in calls}), 3)

    def test_command_and_environment(self):
        self.go({}, caps=(1, 1.0))
        work, end = self.calls()
        session = work['argv'][work['argv'].index('--session-id') + 1]
        self.assertEqual(end['argv'][:4], ['-p', '/lean-and-mean:endsession auto', '--resume', session])
        for c in (work, end):
            self.assertEqual(c['argv'][c['argv'].index('--permission-mode') + 1], 'auto')
            self.assertEqual(c['argv'][c['argv'].index('--permission-prompts') + 1], 'none')
            self.assertFalse([a for a in c['argv'] if a == '--bare' or 'dangerously' in a])
            self.assertFalse([k for k in c['env'] if k.startswith(('ANTHROPIC', 'CLAUDE'))])
            self.assertIn('"sessionBand": false', ' '.join(c['argv']))
        # Same flags after the prompt and session, or the closing step misses the work step's prompt cache.
        self.assertEqual(work['argv'][4:], end['argv'][4:])
        self.assertIn('--json-schema', end['argv'])

    def test_unlanded_work_goes_on_in_its_worktree(self):
        st = self.go({'keep': True}, {'keep': True}, caps=(2, 1.0))
        self.assertEqual(st['reason'], 'run cap reached')
        self.assertEqual(len({c['cwd'] for c in self.calls()}), 1)
        self.assertTrue((Path(st['worktree']) / '1.txt').exists())

    def test_next_start_goes_on_in_the_kept_worktree(self):
        kept = self.go({'keep': True, 'next': 'Not done: merge it'})['worktree']
        st = self.go({'keep': True})  # still not merged: say so, do not redo the work elsewhere
        self.assertEqual((st['reason'], st['worktree'], st['runs']), ('Not done: merge it', kept, 0))
        subprocess.run(['git', '-C', kept, 'push', '-q', 'origin', 'HEAD:main'], check=True)
        self.write_next()
        st = self.go({}, caps=(1, 1.0))
        self.assertEqual((st['reason'], st['worktree']), ('run cap reached', None))
        self.assertFalse(Path(kept).exists())

    def test_pull_request_squash_merged_by_hand(self):
        kept = self.go({'keep': True, 'next': 'Not done: merge it'})['worktree']
        at = lambda *a: subprocess.run(['git', '-C', kept, *a], check=True, capture_output=True, text=True).stdout.strip()
        # The user adds a commit to the pull request elsewhere, squash-merges it, and main gets a new Next.
        run_head = at('rev-parse', 'HEAD')
        at('commit', '-q', '--allow-empty', '-m', 'fix the conflict')
        head = at('rev-parse', 'HEAD')
        at('push', '-q', 'origin', 'HEAD:refs/pull/9/head')
        at('reset', '-q', '--hard', run_head)
        (self.proj / '0.txt').write_text('x')
        self.write(AGENTS + 'Go on.\n')
        pr = {'state': 'OPEN', 'number': 9, 'baseRefName': 'main', 'headRefOid': head}

        def stays(**kw):
            self.gh(dict(pr, **kw))
            st = self.go({}, caps=(1, 1.0))
            self.assertEqual((st['reason'], st['worktree'], st['runs']), ('Not done: merge it', kept, 0), kw)
        stays()  # still open
        stays(state='CLOSED')
        stays(state='MERGED', baseRefName='other')
        (Path(kept) / 'left.txt').write_text('x')  # merged, but work is left here
        stays(state='MERGED')
        (Path(kept) / 'left.txt').unlink()
        at('commit', '-q', '--allow-empty', '-m', 'not in the pull request')
        stays(state='MERGED')
        at('reset', '-q', '--hard', run_head)
        self.gh(dict(pr, state='MERGED'))
        st = self.go({}, caps=(1, 1.0))
        self.assertEqual((st['reason'], st['worktree'], st['runs']), ('run cap reached', None, 1))
        self.assertFalse(Path(kept).exists())
        self.assertNotEqual(self.calls()[-1]['cwd'], kept)
        self.assertEqual([r['landed'] for r in st['last_runs']], [True, True])

    def write_next(self):
        """The user's merge, then a new handoff on main."""
        self.git('pull', '-q', 'origin', 'main')
        self.write(AGENTS + 'Go on.\n')

    def test_backlog_p1_when_next_is_empty(self):
        self.write('# P\n\n## Next\n', '- P1 — do this\n')
        self.assertEqual(self.go({}, caps=(1, 1.0))['runs'], 1)


class History(Case):
    def test_totals_survive_the_next_start(self):
        t = self.go({}, caps=(1, 1.0))['totals']
        self.assertEqual((t['runs'], t['landed_runs'], t['merged_prs'], t['list_price_usd']), (1, 1, 1, 2))
        st = self.go({'keep': True}, caps=(1, 1.0))  # its worktree stays: not landed, its cost still counts
        self.assertEqual([r['landed'] for r in st['last_runs']], [True, False])
        self.assertEqual(st['totals']['per_merged_pr'], {'minutes': 4.0, 'output_tokens': 40, 'list_price_usd': 4.0})
        subprocess.run(['git', '-C', st['worktree'], 'push', '-q', 'origin', 'HEAD:main'], check=True)
        st = self.go({}, caps=(1, 1.0))  # merged by the user in between
        self.assertEqual([r['landed'] for r in st['last_runs']], [True] * 3)

    def test_an_accounting_error_does_not_end_the_loop(self):
        with mock.patch.object(loop.insight, 'archive', side_effect=ValueError('x')), mock.patch('sys.stderr'):
            self.assertEqual(self.go({}, caps=(2, 1.0))['reason'], 'run cap reached')

    def test_usage_is_saved_while_the_step_runs(self):
        saved, save = [], loop.Loop.save

        def spy(this, **kw):
            save(this, **kw)
            saved.append((this.st['step'], sorted(kw), dict(this.st['usage'])))
        with mock.patch.object(loop.Loop, 'save', spy):
            self.go({}, caps=(1, 1.0))
        self.assertIn(('run 1: work', ['usage'], {'seven_day': 0.3}), saved)  # at the event, not at the step's end

    def test_asking_makes_no_state_folder(self):
        self.assertEqual(loop.status(self.proj)['state'], 'never ran')
        self.assertFalse(loop.folder(self.proj).exists())


class Stops(Case):
    def stops(self, reason, *runs, count=1, **kw):
        st = self.go(*runs, **kw)
        self.assertIn(reason, st['reason'])
        self.assertEqual(st['state'], 'stopped')
        self.assertEqual(st['runs'], count)
        return st

    def test_question(self):
        st = self.stops('question', {'report': {'status': 'question', 'questions': ['Red or blue?']}})
        self.assertEqual(st['questions'], ['Red or blue?'])  # once, though the closing report repeats it
        self.assertEqual(st['summary'], 'Session closed. https://github.com/o/r/pull/1')
        self.assertEqual(len(self.calls()), 2)  # endsession still saved the handoff

    def test_failed_check(self):
        self.stops('failed check', {'report': {'tests': 'fail'}})

    def test_failed_status(self):
        self.stops('failed check', {'report': {'status': 'failed'}})

    def test_run_error(self):
        self.stops('the run failed', {'exit': 1})

    def test_endsession_error(self):
        self.stops('endsession failed', {'end_exit': 1})

    def test_not_done_after_a_run(self):
        self.stops('Not done: merge it', {'next': 'Not done: merge it'})

    def test_not_done_before_a_run(self):
        self.write('# P\n\n## Next\nNot done: deploy\n')
        self.stops('Not done: deploy', {}, count=0)
        self.assertEqual(self.calls(), [])

    def test_no_work_left(self):
        self.write('# P\n\n## Next\n', '- P2 — later\n')
        self.stops('no work left', {}, count=0)

    def test_no_work_after_a_run(self):
        self.stops('no work left', {'next': ''})

    def test_no_work_line(self):
        self.assertIn('`%s`' % loop.NO_WORK, ' '.join((ROOT / 'skills/endsession/SKILL.md').read_text().split()))
        self.stops('no work left', {'next': loop.NO_WORK + ' Month comparison is finished.'})
        self.assertEqual(len(self.calls()), 2)

    def test_a_p1_item_outranks_the_no_work_line(self):
        self.write('# P\n\n## Next\n%s\n' % loop.NO_WORK, '- P1 — do this\n')
        self.stops('run cap', {}, caps=(1, 1.0))

    def test_run_without_a_commit(self):
        self.stops('no commit', {'commit': False})

    def test_time_cap_interrupts_and_closes(self):
        self.stops('time cap', {'hang': True}, caps=(3, 0.0003))
        self.assertEqual([c['end'] for c in self.calls()], [False, True])

    def test_weekly_limit_interrupts_and_closes(self):
        self.stops('seven_day at 90%', {'usage': 0.9})
        self.assertEqual([c['end'] for c in self.calls()], [False, True])

    def test_unreported_limit_stops(self):
        self.stops('weekly limit', {'usage': None})

    def test_denials_are_reported(self):
        st = self.stops('run cap', {'denied': [{'tool_name': 'Bash', 'tool_input': {'command': 'git push -f'}}]}, caps=(1, 1.0))
        self.assertIn('Bash: git push -f', st['denied'])

    def test_billing_signs_end_it_without_another_request(self):
        self.stops('extra usage', {'overage': True})
        self.assertEqual(len(self.calls()), 1)
        self.setUp()
        self.stops('plan login', {'key': 'ANTHROPIC_API_KEY'})
        self.assertEqual(len(self.calls()), 1)

    def test_plugin_missing(self):
        self.stops('plugin is not loaded', {'commands': [], 'hang': True})


class Start(Case):
    def detached(self, *runs, **plan):
        (self.home / 'scenario.json').write_text(json.dumps(dict(plan, runs=list(runs))))
        return loop.start(self.proj)

    def refused(self, text, *runs, **plan):
        with self.assertRaises(sidefiles.EditError) as e:
            self.detached(*(runs or ({},)), **plan)
        self.assertIn(text, str(e.exception))
        self.assertEqual(self.calls(), [])

    def test_off_by_default(self):
        self.refused('the loop is off')
        self.assertFalse(loop.status(self.proj)['enabled'])
        loop.turn_on(self.proj, 1, 1)
        loop.turn_off(self.proj)
        self.refused('the loop is off')

    def test_needs_the_plan_login(self):
        loop.turn_on(self.proj, 1, 1)
        plan = {'loggedIn': True, 'authMethod': 'claude.ai', 'apiProvider': 'firstParty', 'subscriptionType': 'max'}
        for bad in ({'loggedIn': False}, {'authMethod': 'api_key'}, {'apiProvider': 'bedrock'}, {'subscriptionType': None}):
            self.refused('plan login is not active', auth=dict(plan, **bad))
        settings = self.proj / '.claude/settings.json'
        settings.parent.mkdir()
        for bad in ({'env': {'ANTHROPIC_API_KEY': 'x'}}, {'apiKeyHelper': 'x'}, {'env': {'CLAUDE_CODE_USE_BEDROCK': '1'}}):
            settings.write_text(json.dumps(bad))
            self.refused('settings.json sets')

    def test_unpushed_default_branch(self):
        loop.turn_on(self.proj, 1, 1)
        self.git('commit', '-q', '--allow-empty', '-m', 'local only')
        self.refused('not on origin')

    def test_one_at_a_time_then_stop_keeps_the_work(self):
        loop.turn_on(self.proj, 3, 1)
        st = self.detached({'hang': True, 'keep': True})
        self.assertEqual(st['state'], 'running')
        with self.assertRaises(sidefiles.EditError):
            loop.start(self.proj)
        deadline = time.time() + 15
        while not list(Path(self.home).glob('.local/share/lean-and-mean/loop/*/*/0.txt')) and time.time() < deadline:
            time.sleep(0.05)
        self.assertTrue(loop.stop(self.proj)['stopping'])
        while loop.running(self.proj) and time.time() < deadline:
            time.sleep(0.05)
        st = loop.status(self.proj)
        self.assertEqual((st['state'], st['reason']), ('stopped', 'stopped by loop_stop'))
        self.assertTrue((Path(st['worktree']) / '0.txt').exists())
        self.assertEqual([c['end'] for c in self.calls()], [False, True])
        with self.assertRaises(sidefiles.EditError):
            loop.stop(self.proj)

    def test_crash_is_reported(self):
        loop.write_json(loop.folder(self.proj) / 'state.json', {'state': 'running', 'step': 'run 1: work'})
        st = loop.status(self.proj)
        self.assertEqual((st['state'], st['step']), ('stopped', None))
        self.assertIn('ended early', st['reason'])


class Switch(Case):
    def cli(self, *args, tty):
        with mock.patch.object(sys, 'stdin', mock.Mock(isatty=lambda: tty)), \
                mock.patch('sys.stdout'), mock.patch('sys.stderr'):
            return service.main([*args])

    def test_command_needs_a_terminal(self):
        self.assertEqual(self.cli('loop-on', str(self.proj), tty=False), 2)
        self.assertIsNone(loop.caps(self.proj))
        self.assertEqual(self.cli('loop-on', str(self.proj), '--runs', '2', tty=True), 0)
        self.assertEqual(loop.caps(self.proj), {'runs': 2, 'hours': loop.HOURS})
        self.assertEqual(self.cli('loop-off', str(self.proj), tty=False), 0)
        self.assertIsNone(loop.caps(self.proj))

    def test_shipped_with_the_service(self):
        for name in ('loop.py', 'insight.py'):
            self.assertIn('skills/dashboard/' + name, service.SHIPPED)


class Remote(service_tests.Remote):
    """The tools over the tunnel listener. Inherits only the set-up and helpers."""

    def test_loop_tools(self):
        base = Path(self.temp.name)
        with mock.patch.object(loop, 'CONFIG_FILE', base / 'loop.json'), \
                mock.patch.object(loop, 'STATE_ROOT', base / 'state'):
            err, out = self.tool('loop_start', project='proj')
            self.assertTrue(err)
            self.assertIn('the loop is off', out)
            for extra in ({'prompt': 'x'}, {'runs': 99}, {'enable': True}):
                err, out = self.tool('loop_start', project='proj', **extra)
                self.assertIn('nothing else', out)
            self.assertTrue(self.tool('loop_start', project='secret')[0])
            self.assertTrue(self.tool('loop_on', project='proj')[0])
            self.assertTrue(self.tool('loop_stop', project='proj')[0])
            self.assertFalse((base / 'state').exists())
            err, out = self.tool('loop_status', project='proj')
            self.assertFalse(err, out)
            self.assertEqual(json.loads(out)['state'], 'never ran')
            self.assertFalse((base / 'loop.json').exists())
            self.assertEqual(list(base.glob('state/*/loop.log')), [])  # nothing was started


for _name in dir(service_tests.Remote):  # run the inherited tests once, in their own module
    if _name.startswith('test_'):
        setattr(Remote, _name, None)


if __name__ == '__main__':
    unittest.main()
