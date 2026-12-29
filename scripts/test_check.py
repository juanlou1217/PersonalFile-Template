"""只用临时 Git 仓库和虚构材料，不读工作区中的笔记。"""
from pathlib import Path
import os
import subprocess
import sys
import tempfile
import unittest

CHECK = Path(__file__).with_name('check.py').resolve()


class MarkdownCheck(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.git('init', '-q')
        self.write('README.md', '[入口](主题.md#旧标题)\n')
        self.write('主题.md', '# 旧标题\n')
        self.git('add', '.')
        self.git('commit', '-qm', 'base')

    def git(self, *args):
        env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
        env['GIT_CONFIG_GLOBAL'] = os.devnull
        subprocess.run(['git', '-c', 'user.name=Fixture', '-c', 'user.email=test@example.invalid',
                        '-c', 'commit.gpgSign=false', *args], cwd=self.root, env=env, check=True)

    def write(self, name, value):
        p = self.root / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(value, encoding='utf-8')

    def check(self, error=None, staged=False, unstaged=None):
        self.git('add', '.')
        if unstaged:
            self.write('示例.md', unstaged)
        if not staged:
            self.git('commit', '-qm', 'change')
        arg = '--staged' if staged else 'HEAD^'
        r = subprocess.run([sys.executable, str(CHECK), arg], cwd=self.root,
                           text=True, capture_output=True)
        self.assertNotIn('fixtureValue', r.stdout + r.stderr)
        self.assertEqual(r.returncode, int(bool(error)), r.stdout + r.stderr)
        if error:
            self.assertIn(error, r.stdout)

    def test_valid_targets(self):
        self.write('目录/A B.md', '# 标题\n示例 ^abc\n')
        self.write('示例.md', '[去](目录/A%20B.md#标题) [[A B#^abc|说明]] [站外](https://example.org)')
        self.check()

    def test_missing_relative(self):
        self.write('示例.md', '[误](不存在.md)')
        self.check('相对链接')

    def test_ambiguous_wiki(self):
        self.write('目录/主题.md', '同名')
        self.write('示例.md', '[[主题|说明]]')
        self.check('双链')

    def test_removed_heading_breaks_unchanged_entry(self):
        self.write('主题.md', '# 新标题\n')
        self.check('README.md:1')

    def test_deleted_target(self):
        (self.root / '主题.md').unlink()
        self.check('README.md:1')

    def test_fixed_inbound_link(self):
        self.write('主题.md', '# 新标题\n')
        self.write('README.md', '[入口](主题.md#新标题)\n')
        self.check()

    def test_duplicate_headings(self):
        self.write('示例.md', '# 例\n# 例\n[第二个](#例-1)')
        self.check()

    def test_ignore_code_links(self):
        self.write('示例.md', '行内 `[[示意]]`\n~~~md\n[示例](missing.md)\n~~~\n')
        self.check()

    def test_code_is_not_heading(self):
        self.write('示例.md', '```md\n# 示例\n```\n[误](#示例)')
        self.check('锚点')

    def test_diff_prefix_and_line_number(self):
        self.write('示例.md', '普通\n++ token=fixtureValue\n')
        self.check('示例.md:2')

    def test_quoted_value_in_code(self):
        self.write('示例.md', '```json\n{"password":"fixtureValue"}\n```')
        self.check('疑似敏感值')

    def test_check_before_commit(self):
        self.write('示例.md', '密码：fixtureValue')
        self.check('疑似敏感值', staged=True)


    def test_staged_only(self):
        self.write('示例.md', '# 提交版\n[链接](#提交版)')
        self.check(staged=True, unstaged='token=fixtureValue')

    def test_new_ambiguous_target_breaks_old_link(self):
        self.write('INDEX.md', '[[主题]]')
        self.git('add', '.')
        self.git('commit', '-qm', 'existing wiki')
        self.write('目录/主题.md', '同名')
        self.check('INDEX.md:1')

    def test_existing_unrelated_error(self):
        self.write('INDEX.md', '[[遗留断链]]\n')
        self.git('add', '.')
        self.git('commit', '-qm', 'legacy')
        self.write('INDEX.md', '[[遗留断链]]\n一段新增文字')
        self.check()

    def test_block_anchor_missing(self):
        self.write('示例.md', '[[主题#^wrong|标签]]')
        self.check('锚点')


if __name__ == '__main__':
    unittest.main()
