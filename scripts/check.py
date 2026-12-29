"""检查提交区间或暂存区。诊断只给路径、行号和类别。"""
import argparse
from functools import lru_cache
import posixpath
import re
import subprocess
import sys
from urllib.parse import unquote

# 未改动页面仅回查公共规则入口，避免为找入链遍历私人正文。
ENTRIES = {
    'AGENTS.md', 'README.md', 'INDEX.md', '访谈提纲.md',
    '维护规范/访谈提纲维护.md', '维护规范/接入与维护.md',
    '数字分身/数字分身索引.md', '数字分身/行为模拟指南.md', '数字分身/System-Prompt.md',
}
SECRET = re.compile(
    r'-----BEGIN (?:[A-Z]+ )?PRIVATE KEY-----|gh[pousr]_[\w]{30,}|'
    r'github_pat_[\w]{30,}|sk-[\w-]{24,}|'
    r"""(?:密码|口令|私钥|password|api[_-]?key|token)["']?\s*[:=：]\s*["']?[^\s<>"']{6,}""",
    re.I)
LINK = re.compile(r'\]\(([^)]+)\)|\[\[([^\]]+)\]\]')


def git(*args):
    return subprocess.check_output(['git', *args]).decode('utf-8')


def prose(lines):
    """链接和标题跳过行内代码与围栏。敏感值始终检查原行。"""
    fence = ''
    for n, line in enumerate(lines, 1):
        if fence:
            if re.fullmatch(r' {0,3}' + fence + fence[0] + r'*\s*', line):
                fence = ''
        elif match := re.match(r' {0,3}(`{3,}|~{3,})', line):
            fence = match[1]
        else:
            yield n, re.sub(r'(`+).*?\1', '', line)


@lru_cache(None)
def lines_at(rev, path):
    return git('show', f'{rev}:{path}').split('\n')


@lru_cache(None)
def anchors(rev, path):
    result = set()
    for _, line in prose(lines_at(rev, path)):
        result.update(re.findall(r'<a\s+id="([^"]+)"', line))
        result.update(re.findall(r'(?:^|\s)(\^[\w-]+)\s*$', line))
        if match := re.match(r' {0,3}#{1,6}\s+(.+)', line):
            title = match[1].strip()
            slug = re.sub(r'[^\w -]', '', title.lower()).replace(' ', '-')
            key = slug
            suffix = 0
            while key in result:
                suffix += 1
                key = f'{slug}-{suffix}'
            result.update((key, title))
    return result


def validate(src, target, wiki, rev, files):
    raw, _, fragment = target.split('|')[0].partition('#')
    path, anchor = unquote(raw), unquote(fragment)
    if re.match(r'^(https?://|mailto:)', path):
        return
    dest = src
    if path and wiki:
        key = path.removesuffix('.md') + '.md'
        matches = [p for p in files if p == key or p.endswith('/'+key)]
        if len(matches) != 1:
            return '双链目标缺失或不唯一'
        dest = matches[0]
    elif path:
        dest = posixpath.normpath(posixpath.join(posixpath.dirname(src), path))
    if dest not in files:
        return '相对链接失效'
    if anchor and anchor not in anchors(rev, dest):
        return '锚点缺失'


def added_lines(diff, path):
    # 只读 @@ 的新行区间，正文中的 ++ 前缀不会被误认成文件头。
    patch = git('diff', '-U0', '--no-color', '--no-ext-diff', '--text', *diff, '--', path)
    for start, count in re.findall(r'^@@ .*? \+(\d+)(?:,(\d+))? @@', patch, re.M):
        yield from range(int(start), int(start) + int(count or 1))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('base', nargs='?', default='HEAD')
    parser.add_argument('--staged', action='store_true')
    args = parser.parse_args()
    if not args.staged and args.base == 'HEAD':
        parser.error('请指定基准提交，或使用 --staged')
    base = git('rev-parse', '--verify', '--end-of-options', args.base+'^{commit}').strip()
    rev = '' if args.staged else 'HEAD'
    diff = ['--cached', base] if args.staged else [base, rev]
    old = set(git('ls-tree', '-rz', '--name-only', base).split('\0'))
    listing = git('ls-files', '-z') if args.staged else git('ls-tree', '-rz', '--name-only', rev)
    files = set(listing.split('\0'))
    changed = set(git('diff', '--no-renames', '--name-only', '-z', *diff).split('\0'))
    issues = []
    links = additions = 0
    for src in sorted((changed | ENTRIES) & files):
        if not src.lower().endswith('.md'):
            continue
        lines = lines_at(rev, src)
        new = set(added_lines(diff, src)) if src in changed else set()
        additions += len(new)
        for n in sorted(new):
            if SECRET.search(lines[n-1]):
                issues.append((src, n, '疑似敏感值'))
        for n, line in prose(lines):
            for url, wiki in LINK.findall(line):
                links += 1
                issue = validate(src, url or wiki, bool(wiki), rev, files)
                if issue and (n in new or not validate(src, url or wiki, bool(wiki), base, old)):
                    issues.append((src, n, issue))
    for src, n, issue in issues:
        print(f'{src}:{n} {issue}')
    print(f'Markdown 新增行 {additions}，复核链接 {links}，新增问题 {len(issues)}')
    return int(bool(issues))


if __name__ == '__main__':
    sys.exit(main())
