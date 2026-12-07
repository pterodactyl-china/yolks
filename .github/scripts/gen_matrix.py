#!/usr/bin/env python3
"""从各分类 workflow 解析出全部镜像构建目标，生成统一矩阵。

构建定义（context / file / platforms / tags）完全取自原 workflow，
这里是唯一读取入口，保证分类 workflow 仍是唯一事实来源。
"""
import glob
import json
import os
import sys

import yaml

WORKFLOW_DIR = ".github/workflows"
# 自身不是"分类构建"的 workflow
SKIP = {"build-all.yml", "upload-images.yml"}
# 承载构建定义的步骤：原版 docker/build-push-action 或统一入口
BUILD_STEPS = ("docker/build-push-action", "./.github/actions/publish-image")


def sub(value, combo):
    if not isinstance(value, str):
        return value
    out = value
    for key, val in combo.items():
        out = out.replace("${{ matrix.%s }}" % key, str(val))
    return out


def collect():
    entries = {}
    for path in sorted(glob.glob(os.path.join(WORKFLOW_DIR, "*.yml"))):
        workflow = os.path.basename(path)
        if workflow in SKIP:
            continue
        with open(path, encoding="utf-8") as fh:
            doc = yaml.safe_load(fh) or {}
        for job in (doc.get("jobs") or {}).values():
            if not isinstance(job, dict):
                continue
            step = None
            for candidate in job.get("steps") or []:
                if isinstance(candidate, dict) and any(
                    str(candidate.get("uses", "")).startswith(name) for name in BUILD_STEPS
                ):
                    step = candidate
                    break
            if step is None:
                continue
            inputs = step.get("with") or {}
            matrix = (job.get("strategy") or {}).get("matrix") or {}
            combos = [{}]
            for key, values in matrix.items():
                if key == "include":
                    continue
                nxt = []
                for combo in combos:
                    for value in values or []:
                        item = dict(combo)
                        item[key] = value
                        nxt.append(item)
                combos = nxt
            combos.extend(dict(item) for item in matrix.get("include") or [])
            for combo in combos:
                dockerfile = sub(inputs.get("file"), combo)
                tags = [t.strip() for t in str(inputs.get("tags", "")).splitlines() if t.strip()]
                if not dockerfile or not tags:
                    continue
                tags = [sub(t, combo) for t in tags]
                platforms = {
                    p.strip()
                    for p in sub(inputs.get("platforms") or "linux/amd64", combo).split(",")
                    if p.strip()
                }
                key = (dockerfile, tuple(tags))
                entry = entries.get(key)
                if entry:
                    entry["_platforms"] |= platforms
                    continue
                entries[key] = {
                    "name": dockerfile.lstrip("./").replace("/Dockerfile", ""),
                    "workflow": workflow,
                    "context": sub(inputs.get("context"), combo),
                    "file": dockerfile,
                    "tags": "\n".join(tags),
                    "_platforms": platforms,
                }
    result = []
    for entry in entries.values():
        entry["platforms"] = ",".join(sorted(entry.pop("_platforms")))
        result.append(entry)
    return sorted(result, key=lambda item: item["file"])


def main():
    group = sys.argv[1].strip("/") if len(sys.argv) > 1 else ""
    items = collect()
    if group:
        items = [i for i in items if i["file"].lstrip("./").startswith(group + "/")]
    json.dump({"include": items}, sys.stdout, ensure_ascii=False)


if __name__ == "__main__":
    main()
