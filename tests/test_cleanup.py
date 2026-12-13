"""Cleanup scanner against a scratch repo with a bare origin: every branch and worktree state."""
import importlib.util
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('cleanup_scan', ROOT / 'skills/cleanup/scan.py')
scan = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(scan)


class CleanupScan(unittest.TestCase):
    def git(self, *args, cwd=None):
        return subprocess.run(['git', '-C', str(cwd or self.repo), '-c', 'user.name=t', '-c', 'user.email=t@t', *args],
                              check=True, capture_output=True, text=True).stdout.strip()

    def commit(self, name, text, msg, cwd=None):
        (Path(cwd or self.repo) / name).write_text(text)
        self.git('add', name, cwd=cwd)
        self.git('commit', '-qm', msg, cwd=cwd)

    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix='lean cleanup ')
        self.addCleanup(temp.cleanup)
        self.tmp = Path(temp.name).resolve()
        origin = self.tmp / 'origin.git'
        subprocess.run(['git', 'init', '-q', '--bare', '-b', 'main', str(origin)], check=True)
        self.repo = self.tmp / 'repo'
        self.repo.mkdir()
        self.git('init', '-q', '-b', 'main')
        self.git('remote', 'add', 'origin', str(origin))
        self.commit('AGENTS.md', '# P\n\n## Next\nMain next.\n\n## Notes\n', 'init')
        self.commit('a.txt', 'one\ntwo\n', 'a')
        self.git('push', '-qu', 'origin', 'main')
        self.git('remote', 'set-head', 'origin', 'main')

        self.git('switch', '-qc', 'merged')                      # true merge
        self.commit('m.txt', 'm\n', 'merged work')
        self.git('switch', '-q', 'main')
        self.git('merge', '-q', '--no-ff', 'merged', '-m', 'merge')

        self.git('switch', '-qc', 'squashed')                    # squash-merged, then deleted on origin
        self.commit('s.txt', 's1\n', 's1')
        self.commit('s.txt', 's1\ns2\n', 's2')
        self.git('push', '-qu', 'origin', 'squashed')
        self.git('switch', '-q', 'main')
        self.git('merge', '-q', '--squash', 'squashed')
        self.git('commit', '-qm', 'squash')
        self.git('push', '-q', 'origin', 'main', ':squashed')
        self.git('fetch', '-q', '--prune')

        self.git('switch', '-qc', 'clash')                       # conflicts with main
        self.commit('a.txt', 'ONE\ntwo\n', 'clash')
        self.git('switch', '-q', 'main')
        self.commit('a.txt', 'uno\ntwo\n', 'main edit')
        self.git('push', '-q', 'origin', 'main')

        self.git('switch', '-qc', 'feature')                     # clean, unpushed, in a worktree
        self.git('switch', '-q', 'main')
        self.wt = self.tmp / 'repo-feature'
        self.git('worktree', 'add', '-q', str(self.wt), 'feature')
        self.commit('f.txt', 'f\n', 'feature work', cwd=self.wt)
        (self.wt / 'AGENTS.md').write_text('# P\n\n## Next\nFeature next.\n\n## Notes\n')
        (self.wt / 'AGENTS-BACKLOG.md').write_text('- P1 — feature item\n')
        (self.wt / 'scratch.txt').write_text('untracked\n')

        self.app = self.repo / '.claude/worktrees/quiet-fox'      # app-made worktree, already merged
        self.git('worktree', 'add', '-q', '-b', 'claude/quiet-fox', str(self.app), 'main')

        other = self.tmp / 'other'                               # remote-only branch pushed by someone else
        self.git('clone', '-q', str(origin), str(other), cwd=self.tmp)
        self.git('switch', '-qc', 'remote-work', cwd=other)
        self.commit('r.txt', 'r\n', 'remote work', cwd=other)
        self.git('push', '-q', 'origin', 'remote-work', cwd=other)
        self.git('fetch', '-q')

    def test_states(self):
        d = scan.scan(str(self.repo))
        self.assertEqual((d['default'], d['base']), ('main', 'origin/main'))
        b = {x['name']: x for x in d['branches']}
        self.assertEqual(set(b), {'merged', 'squashed', 'clash', 'feature', 'claude/quiet-fox', 'origin/remote-work'})
        self.assertEqual(b['merged']['state'], 'merged')
        self.assertEqual(b['squashed']['state'], 'squash-merged')
        self.assertTrue(b['squashed']['upstream_gone'])
        self.assertEqual(b['clash']['state'], 'unmerged')
        self.assertEqual(b['clash']['conflicts'], ['a.txt'])
        self.assertEqual(b['clash']['overlap'], ['a.txt'])
        f = b['feature']
        self.assertEqual((f['state'], f['ahead'], f['conflicts'], f['worktree']), ('unmerged', 1, [], str(self.wt)))
        self.assertEqual(f['commits'][0].split(' ', 1)[1], 'feature work')
        self.assertTrue(b['claude/quiet-fox']['app'])
        self.assertEqual(b['claude/quiet-fox']['state'], 'merged')
        self.assertTrue(b['origin/remote-work']['remote_only'])
        self.assertEqual(b['origin/remote-work']['state'], 'unmerged')

    def test_worktrees(self):
        d = scan.scan(str(self.repo))
        w = {Path(x['path']).name: x for x in d['worktrees']}
        self.assertTrue(w['repo']['main'] and w['repo']['current'])
        feat = w['repo-feature']
        self.assertEqual(feat['dirty'], 3)  # AGENTS.md, backlog, scratch: untracked files count
        self.assertEqual(feat['handoff'], ['AGENTS.md: Feature next.', 'AGENTS-BACKLOG.md: - P1 — feature item'])
        self.assertTrue(w['quiet-fox']['app'])
        self.assertEqual(w['quiet-fox']['handoff'], [])

    def test_from_inside_a_worktree(self):
        d = scan.scan(str(self.wt))
        self.assertEqual(Path(d['repo']).name, 'repo-feature')
        self.assertTrue(next(w for w in d['worktrees'] if w['path'] == str(self.wt))['current'])

    def test_squash_after_later_main_edit_still_detected(self):
        self.git('switch', '-q', 'main')
        self.commit('s.txt', 's1\ns2\ns3\n', 'main extends s')
        b = {x['name']: x for x in scan.scan(str(self.repo))['branches']}
        self.assertEqual(b['squashed']['state'], 'squash-merged')


if __name__ == '__main__':
    unittest.main()
