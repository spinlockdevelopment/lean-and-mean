"""Dashboard scanner: one fixture per layout, nesting, worktrees, the HTML trust boundary, and hook parity."""
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('dashboard', ROOT / 'skills/dashboard/dashboard.py')
dashboard = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(dashboard)
dashboard.REGISTRY = ROOT / 'no-registry.json'  # never this machine's installed plugin
BLOCK = (ROOT / 'skills/lean-and-mean/operating-mode.md').read_text()
OLD_BLOCK = (ROOT / 'tests/fixtures/block-5.24.0.md').read_text()


def git(cwd, *args):
    subprocess.run(['git', '-C', str(cwd), '-c', 'user.name=t', '-c', 'user.email=t@t', *args],
                   check=True, capture_output=True)


class Dashboard(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='lean dashboard ')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / 'src'
        self.root.mkdir()

    def make(self, name, agents=None, claude='@AGENTS.md\n', **files):
        path = self.root / name
        path.mkdir(parents=True)
        if agents is not None:
            (path / 'AGENTS.md').write_text(agents)
        if claude is not None:
            (path / 'CLAUDE.md').write_text(claude)
        for key, text in files.items():
            (path / {'verify': 'AGENTS-VERIFY.md', 'backlog': 'AGENTS-BACKLOG.md', 'summary': 'SUMMARY.md'}[key]).write_text(text)
        return path

    def index(self):
        return {p['name']: p for p in dashboard.scan([self.root])}

    def fixtures(self):
        self.make('current', BLOCK + '\n## Goal\nShip the pane.\n\nCheck: `npm test`\n\n## Next\nNot done: merge PR 4.\n- step\n',
                  verify='# Verify\n' + '- check it — abc1234\n' * 6,
                  backlog='- P1 — first\n  continued here\n- P3 – third\n- loose item\n')
        self.make('stale', BLOCK.replace('Lean and mean.', 'Old mode.') + '\n## Next\nWork.\n')
        self.make('five', OLD_BLOCK + '\n## Next\nShip.\n\n## Todo\n- P2 — y\n', claude='# notes\n')
        self.make('big', BLOCK + '\n## Rules\n' + 'word ' * 2001 + '\n<!-- lean-and-mean: review -->\n')
        self.make('three', None, claude='# Three\n\n' + BLOCK + '\n## Next\nOld next.\n', summary='old')
        self.make('bare', None, claude='# Plain notes\n', summary='old')
        self.make('box/inner', BLOCK)

    def test_layouts_and_sections(self):
        self.fixtures()
        p = self.index()
        self.assertEqual({k: v['layout'] for k, v in p.items()}, {
            'current': 'current', 'stale': 'stale6', 'five': 'pre6', 'big': 'current',
            'three': 'v3', 'bare': 'none', 'box/inner': 'current'})
        cur = p['current']
        self.assertEqual(cur['reasons'], [])
        self.assertTrue(cur['ship'])
        self.assertTrue(cur['triage'])
        self.assertEqual(cur['goal'], ['Ship the pane.'])
        self.assertEqual(cur['check'], '`npm test`')
        self.assertEqual(cur['next'], ['Not done: merge PR 4.', '- step'])
        self.assertEqual(cur['backlog'], [{'p': 1, 'text': 'first continued here'}, {'p': 3, 'text': 'third'},
                                          {'p': 0, 'text': 'loose item'}])
        self.assertEqual(len(cur['verify']), 6)
        self.assertEqual(p['five']['reasons'], ['Operating Mode block is out of date', 'CLAUDE.md is not the @AGENTS.md stub'])
        self.assertEqual(p['five']['todo'], ['- P2 — y'])
        self.assertIn('over the 2000 cap', ' '.join(p['big']['reasons']))
        self.assertIn('/endsession flagged a review', p['big']['reasons'])
        self.assertEqual(p['three']['next'], ['Old next.'])
        self.assertTrue(p['three']['summary'])
        self.assertEqual(p['bare']['found'], ['CLAUDE.md', 'SUMMARY.md'])

    def test_not_done_only_before_first_item(self):
        self.make('late', BLOCK + '\n## Next\n- step\nNot done: x\n')
        self.assertFalse(self.index()['late']['ship'])

    def test_worktree_is_its_own_row(self):
        main = self.make('repo', BLOCK + '\n## Next\nMain work.\n')
        git(main, 'init', '-q', '-b', 'main')
        git(main, 'add', '.')
        git(main, 'commit', '-qm', 'init')
        git(main, 'worktree', 'add', '-q', '-b', 'side', str(self.root / 'repo-side'))
        p = self.index()
        self.assertIsNone(p['repo']['worktree_of'])
        self.assertEqual(p['repo-side']['worktree_of'], 'repo')
        self.assertEqual(p['repo-side']['branch'], 'side')
        self.assertEqual(p['repo']['dirty'], 0)

    def test_page_escapes_project_text(self):
        self.make('evil', BLOCK + '\n## Next\nnote <!-- x <script> </script><script>alert(1)</script>\n')
        out = Path(self.temp.name) / 'out.html'
        self.assertEqual(dashboard.main([str(self.root), '-o', str(out)]), 0)
        page = out.read_text()
        self.assertNotIn('<!-- x', page)
        self.assertNotIn('</script><script>alert', page)
        raw = page.split('<script id="data" type="application/json">')[1].split('</script>')[0]
        self.assertEqual(json.loads(raw)['projects'][0]['next'], ['note <!-- x <script> </script><script>alert(1)</script>'])

    def test_missing_root_fails(self):
        self.assertEqual(dashboard.main([str(self.root / 'nope'), '--json']), 2)

    def test_matches_the_hook(self):
        self.fixtures()
        home = Path(self.temp.name) / 'home'
        (home / '.claude').mkdir(parents=True)
        shutil.copy(ROOT / 'extras/statusline.sh', home / '.claude/statusline.sh')
        for name, p in self.index().items():
            if p['layout'] == 'none':
                continue
            env = {k: v for k, v in os.environ.items() if k not in ('PLUGIN_ROOT', 'CLAUDE_PROJECT_DIR')}
            env.update(HOME=str(home), CLAUDE_PROJECT_DIR=p['path'])
            out = subprocess.run(['sh', str(ROOT / 'hooks/session-start.sh')], env=env,
                                 capture_output=True, text=True, check=True).stdout
            self.assertEqual('needs the full pass' in out, bool(p['reasons']), name)
            self.assertEqual('opens with "Not done:"' in out, p['ship'], name)
            self.assertEqual('clear them in the dashboard' in out, p['triage'], name)


if __name__ == '__main__':
    unittest.main()
