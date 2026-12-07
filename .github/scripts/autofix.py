#!/usr/bin/env python3
"""根据构建失败日志修复已知问题。

用法: autofix.py --job <job 名> --log <日志文件路径>

只处理有明确特征的错误，返回码 0 表示成功执行（不代表一定有修改），
有修改时会打印 "PATCHED <file>" 供工作流判断。
"""
import argparse
import json
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
ARCHIVE_PRELUDE = """RUN         sed -i -E -e 's|deb\\.debian\\.org|archive.debian.org|g' \\
                -e 's|security\\.debian\\.org|archive.debian.org|g' \\
                -e '/-updates/d' /etc/apt/sources.list \\
            && echo 'Acquire::Check-Valid-Until "false";' > /etc/apt/apt.conf.d/99no-check-valid-until

"""


def targets():
    out = subprocess.run([sys.executable, os.path.join(ROOT, '.github/scripts/gen_matrix.py')],
                         capture_output=True, text=True, encoding='utf-8', cwd=ROOT).stdout
    return json.loads(out)['include']


def resolve_file(job):
    """job 形如 yolks:java_8 / games:source，按 "<命名空间>:<tag>" 精确匹配到 Dockerfile。"""
    namespace, _, tag = job.partition(':')
    suffix = f'/{namespace}:{tag}'
    for item in targets():
        if any(t.endswith(suffix) for t in item['tags'].splitlines()):
            return os.path.join(ROOT, item['file'].lstrip('./'))
    return None


def text_of(path):
    with open(path, encoding='utf-8') as fh:
        return fh.read()


def write(path, text):
    with open(path, 'w', encoding='utf-8', newline='\n') as fh:
        fh.write(text)


def insert_after_from(text):
    if 'archive.debian.org' in text:
        return text
    match = re.search(r'^FROM[^\n]*\n', text, re.M)
    if not match:
        return text
    return text[:match.end()] + '\n' + ARCHIVE_PRELUDE + text[match.end():].lstrip('\n')


def apply_patches(job, log):
    path = resolve_file(job)
    if not path or not os.path.exists(path):
        print('SKIP no dockerfile for', job)
        return 0
    text = text_of(path)
    original = text
    notes = []

    if 'icu-data-full' in text and re.search(r'no such package.*icu-data-full', log, re.S):
        text = text.replace('icu-data-full', 'icu-libs')
        notes.append('icu-data-full -> icu-libs')

    if re.search(r"does not have a Release file|404  Not Found|EXPKEYSIG|Release' is not signed", log):
        if re.search(r"'(http[^']*debian[^']*)' (does not have a Release file|is not signed)", log) \
                or '404  Not Found' in log:
            text = insert_after_from(text)
            if 'archive.debian.org' in text:
                notes.append('archive.debian.org sources')

    if 'mongodb-org' in log and 'EXPKEYSIG' in log:
        line = 'RUN         rm -f /etc/apt/sources.list.d/mongodb-org*.list\n\n'
        if line not in text:
            text = text.replace('RUN         apt update', line + 'RUN         apt update', 1)
            notes.append('drop expired mongodb repo')

    if re.search(r"Package 'locales' has no installation candidate", log):
        marker = 'apt-get install -y locales'
        if marker in text and 'apt-get update' not in text.split(marker)[0][-200:]:
            text = text.replace('RUN 		apt-get install -y locales',
                                'RUN         apt-get update\n\nRUN 		apt-get install -y locales', 1)
            notes.append('apt-get update before locales')

    if re.search(r'EEXIST.*(/usr/local/bin/pnpm)', log):
        text = re.sub(r'npm install -g pnpm@(\S+)', r'npm install -g pnpm@\1 --force', text)
        notes.append('pnpm --force')

    if re.search(r'npm error.*notsup Required:.*node', log) and 'npm@latest' in text:
        text = text.replace('npm@latest', 'npm@10')
        notes.append('npm@latest -> npm@10')

    if text != original:
        write(path, text)
        print('PATCHED', os.path.relpath(path, ROOT), '|', '; '.join(notes))
    else:
        print('NOFIX', job)
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--job', required=True)
    ap.add_argument('--log', required=True)
    args = ap.parse_args()
    log = text_of(args.log)
    return apply_patches(args.job, log)


if __name__ == '__main__':
    sys.exit(main())
