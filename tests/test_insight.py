"""Run and session views: what a stream says now, what a run cost, and which sessions to leave alone."""
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'skills/dashboard'))
import insight  # noqa: E402

SID = '11111111-2222-3333-4444-555555555555'
PR = 'https://github.com/o/r/pull/7'


def model(out, cost):
    return {'inputTokens': 10, 'outputTokens': out, 'cacheReadInputTokens': 100, 'cacheCreationInputTokens': 5,
            'costUSD': cost, 'contextWindow': 1000000}


def assistant(mid, *content, at='2026-12-24T16:00:10.000Z', **usage):
    return {'type': 'assistant', 'timestamp': at, 'session_id': SID,
            'message': {'id': mid, 'content': list(content), 'usage': dict({'input_tokens': 2, 'output_tokens': 3}, **usage)}}


def tool(name, **args):
    return {'type': 'tool_use', 'name': name, 'input': args}


INIT = {'type': 'system', 'subtype': 'init', 'cwd': '/t/tree-1', 'model': 'm', 'session_id': SID,
        'written_at': '2026-12-24T16:00:00.000Z'}
WORK = {'type': 'result', 'duration_ms': 60000, 'total_cost_usd': 3.0, 'session_id': SID,
        'modelUsage': {'big': model(100, 2.0), 'judge': model(50, 1.0)},
        'structured_output': {'status': 'done', 'tests': 'pass', 'summary': 'built it'}}
END = {'type': 'result', 'duration_ms': 30000, 'total_cost_usd': 3.5, 'result': 'merged ' + PR, 'session_id': SID,
       'modelUsage': {'big': model(120, 2.5), 'judge': model(50, 1.0)}}


class Folder(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name)

    def stream(self, name, *events, tail=''):
        (self.dir / name).write_text(''.join(json.dumps(e, separators=(',', ':')) + '\n' for e in events) + tail)


class Runs(Folder):
    def test_live_step(self):
        self.stream('1-work.jsonl', INIT,
                    {'type': 'rate_limit_event', 'rate_limit_info': {'unifiedWindows': {'seven_day': {'utilization': 0.6}}}},
                    assistant('a', {'type': 'text', 'text': 'Reading  the\nplan'}, cache_read_input_tokens=1000),
                    assistant('a', tool('Bash', command='cd /t/tree-1 && cat /t/tree-1/x.py ' + 'y' * 400),
                              cache_read_input_tokens=1000),
                    {'type': 'user', 'message': {'content': [{'type': 'tool_result', 'content': 'SECRET'}]}},
                    dict(assistant('sub', tool('Read', file_path='/z')), parent_tool_use_id='t'),
                    tail='{"type":"assistant","half')
        v = insight.live(self.dir, {'step': 'run 1: work', 'state': 'running', 'runs': 1})
        self.assertEqual((v['turns'], v['tool_calls'], v['context_tokens']), (1, 1, 1002))  # one message, two events
        self.assertEqual((v['said'], v['usage'], v['model']), ('Reading the plan', {'seven_day': 0.6}, 'm'))
        self.assertTrue(v['actions'][0]['what'].startswith('cat x.py yyy'))
        self.assertLessEqual(len(v['actions'][0]['what']), 140)
        self.assertNotIn('SECRET', json.dumps(v))
        self.assertIsNone(insight.live(self.dir, {'step': None}))
        self.assertIsNone(insight.live(self.dir, {'step': 'run 2: work'}))

    def test_resumed_result_is_not_added_twice(self):
        self.stream('1-work.jsonl', INIT, WORK)
        self.stream('1-endsession.jsonl', INIT, END)
        r = insight.record(self.dir, 1)
        self.assertEqual((r['minutes'], r['list_price_usd'], r['tokens']['output']), (1.5, 3.5, 170))
        self.assertEqual((r['prs'], r['status'], r['tests'], r['tree']), ([PR], 'done', 'pass', 'tree-1'))
        # A host that reports the step alone: the two are added.
        self.stream('1-endsession.jsonl', INIT, dict(END, total_cost_usd=0.5, modelUsage={'big': model(20, 0.5)}))
        r = insight.record(self.dir, 1)
        self.assertEqual((r['list_price_usd'], r['tokens']['output']), (3.5, 170))

    def test_minutes_of_a_step_with_two_results(self):
        # The second result times only the turn that a background task woke.
        self.stream('1-work.jsonl', INIT, WORK, dict(WORK, duration_ms=9000, timestamp='2026-12-24T16:16:00.000Z'))
        self.stream('1-endsession.jsonl', INIT, END)
        self.assertEqual(insight.record(self.dir, 1)['minutes'], 16.5)

    def test_history_survives_and_lands(self):
        self.stream('1-work.jsonl', INIT, WORK)
        self.stream('1-endsession.jsonl', INIT, END)
        kept = {'state': 'stopped', 'runs': 1, 'worktree': '/t/tree-1'}
        self.assertEqual(insight.history(self.dir, dict(kept, state='running')), [])  # still in progress
        self.assertFalse(insight.history(self.dir, kept)[0]['landed'])
        self.assertTrue(insight.history(self.dir, dict(kept, worktree=None))[0]['landed'])
        insight.archive(self.dir, kept)
        insight.archive(self.dir, kept)
        self.assertEqual(len(insight.history(self.dir, kept)), 1)  # recorded once
        for f in self.dir.glob('*.jsonl'):
            f.unlink()
        self.assertNotIn('per_merged_pr', insight.totals(insight.history(self.dir, kept)))
        insight.mark_landed(self.dir, 'tree-1')
        t = insight.totals(insight.history(self.dir, kept))
        self.assertEqual((t['landed_runs'], t['merged_prs']), (1, 1))
        self.assertEqual(t['per_merged_pr'], {'minutes': 1.5, 'output_tokens': 170, 'list_price_usd': 3.5})
        self.assertIsNone(insight.totals([]))

    def test_a_pull_request_merged_by_hand(self):
        gh = self.dir / 'gh'
        for state, branch, landed in (('OPEN', 'loop/tree-1', False), ('MERGED', 'other', False), ('MERGED', 'loop/tree-1', True)):
            insight.write_history(self.dir, [{'id': 'a', 'tree': 'tree-1', 'landed': False, 'prs': [PR]}])
            gh.write_text("#!/bin/sh\necho '%s'\n" % json.dumps({'state': state, 'headRefName': branch}))
            gh.chmod(0o755)
            insight.settle(self.dir, str(gh), dict(os.environ))
            self.assertEqual(insight.history(self.dir, {})[0]['landed'], landed, (state, branch))


class Sessions(Folder):
    def session(self, *lines, cwd='/src/a', status='idle'):
        d = self.dir / 'projects/x'
        d.mkdir(parents=True, exist_ok=True)
        (d / (SID + '.jsonl')).write_text(''.join(json.dumps(l) + '\n' for l in lines))
        fake = self.dir / 'claude'
        rows = [{'cwd': cwd, 'sessionId': SID, 'name': 'n', 'status': status}, {'cwd': '/elsewhere', 'sessionId': SID}]
        fake.write_text('#!/bin/sh\ncat <<X\n%s\nX\n' % json.dumps(rows))
        fake.chmod(0o755)
        return insight.sessions({'/src/a': Path('/src/a')}, str(fake), dict(os.environ), {'/trees/a-1': '/src/a'}, self.dir)

    def reply(self, minutes):
        at = insight.iso(time.time() - minutes * 60)
        return assistant('a', at=at, cache_read_input_tokens=500, cache_creation={'ephemeral_1h_input_tokens': 9})

    def test_cold_and_wrapped_up(self):
        end = {'type': 'user', 'message': {'content': '<command-name>/lean-and-mean:endsession</command-name>'}}
        skill = {'type': 'user', 'isMeta': True, 'message': {'content': [{'type': 'text', 'text': 'Base directory'}]}}
        more = {'type': 'user', 'message': {'content': 'one more thing'}}
        s, = self.session(end, skill, self.reply(90))  # and nothing about /elsewhere
        self.assertEqual((s['cache'], s['wrapped_up'], s['start_fresh'], s['idle_minutes']), ('cold', True, True, 90))
        s, = self.session(end, skill, self.reply(20))
        self.assertEqual((s['cache'], s['cache_minutes_left'], s['start_fresh']), ('warm', 40, False))
        s, = self.session(end, skill, more, self.reply(90))
        self.assertEqual((s['wrapped_up'], s['start_fresh']), (False, False))

    def test_places(self):
        self.assertEqual(self.session(self.reply(1), cwd='/src/a/.claude/worktrees/w')[0]['kind'], 'session')
        self.assertEqual(self.session(self.reply(1), cwd='/trees/a-1/2026')[0]['kind'], 'loop')
        self.assertEqual(self.session(self.reply(1), cwd='/src/ab'), [])


if __name__ == '__main__':
    unittest.main()
