#!/usr/bin/env python3
"""自动解决与上游合并时的冲突。

策略：
- `.github/workflows/*.yml`：取上游版本，再重新套用本仓的上传改造
  （去掉 login 步骤、build-push 换成统一入口、并发/定时对齐），
  这样上游新增的镜像和 action 版本都能自动带进来；
- `README.md`：保留本仓的中文版本；
- 其余文件（Dockerfile 等）：取上游版本，构建期问题交给 ci-autofix 再修。
未处理的冲突返回码 1，交由工作流开 PR 人工处理。
"""
import os
import re
import subprocess
import sys

WORKFLOW_DIR = '.github/workflows'


def checkout(path, side):
    subprocess.run(['git', 'checkout', f'--{side}', '--', path], check=True)
    subprocess.run(['git', 'add', '--', path], check=True)


def rewrite_workflow(path):
    """把上游 workflow 改回本仓的形态：统一上传入口 + 定时对齐。"""
    with open(path, encoding='utf-8') as fh:
        lines = fh.read().split('\n')
    out, i, n = [], 0, 0
    while i < len(lines):
        line = lines[i]
        login = re.match(r'^(\s*)- uses: docker/login-action@v\d+$', line)
        if login:
            indent = login.group(1)
            i += 1
            while i < len(lines):
                nxt = lines[i]
                if re.match(r'^%s- uses: ' % re.escape(indent), nxt):
                    break
                if nxt.strip() and not nxt.startswith(indent):
                    break
                i += 1
            n += 1
            continue
        build = re.match(r'^(\s*)- uses: docker/build-push-action@v\d+$', line)
        if build:
            out.append(f'{build.group(1)}- uses: ./.github/actions/publish-image')
            n += 1
            i += 1
            continue
        if re.match(r'^\s+push: true$', line):
            i += 1
            continue
        out.append(line)
        i += 1
    text = '\n'.join(out)
    # 上游新镜像的标签指向 ghcr.io/pelican-eggs 或 parkervcp，改成本仓的阿里云命名空间
    text = re.sub(r'ghcr\.io/(?:pelican-eggs|parkervcp|pterodactyl)/([a-z0-9-]+):',
                  r'registry.cn-shanghai.aliyuncs.com/pterodactyl-china/\1:', text)
    with open(path, 'w', encoding='utf-8', newline='\n') as fh:
        fh.write(text)
    return n


def main():
    conflicted = subprocess.run(['git', 'diff', '--name-only', '--diff-filter=U'],
                                capture_output=True, text=True, encoding='utf-8').stdout.split()
    if not conflicted:
        print('no conflicts')
        return 0
    left = []
    for path in conflicted:
        norm = path.replace('\\', '/')
        if norm.startswith(WORKFLOW_DIR + '/'):
            checkout(norm, 'theirs')
            rewrite_workflow(norm)
            print('resolved workflow:', norm)
        elif norm == 'README.md':
            checkout(norm, 'ours')
            print('kept ours:', norm)
        elif norm.endswith('Dockerfile') or norm.endswith('.sh') or norm.endswith('.py'):
            checkout(norm, 'theirs')
            print('took upstream:', norm)
        else:
            left.append(norm)
    for path in left:
        print('UNRESOLVED', path)
    return 1 if left else 0


if __name__ == '__main__':
    sys.exit(main())
