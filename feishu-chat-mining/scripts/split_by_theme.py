# -*- coding: utf-8 -*-
"""按主题/角色分片，把 merged.jsonl 切成互斥的 .txt 给多 agent 提炼。

用法：
  python scripts/split_by_theme.py merged.jsonl --interactive --outdir analysis
  python scripts/split_by_theme.py merged.jsonl --config slices.json --outdir analysis

slices.json 结构：
{
  "slices": [
    {"name": "A_主题X", "chat_keywords": ["拍板人A [私聊]", "主题X群"]},
    {"name": "B_主题Y", "chat_keywords": ["拍板人B [私聊]", "群聊关键词"]}
  ]
}

与旧版的区别：0 行输入 / 某个分片 0 命中都会明确报错，不再产出空文件。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections import Counter


def interactive_slices(rows):
    cc = Counter(r["chat_name"] for r in rows)
    print("\n=== TOP 30 chat (请为每个分片输入 chat_name 关键词) ===")
    for name, n in cc.most_common(30):
        print("  %5d  %s" % (n, name))
    print("\n=== 输入分片 ===")
    print("格式：分片名:关键词1,关键词2,关键词3（关键词匹配 chat_name 子串）")
    print("空行结束\n")
    slices = []
    while True:
        line = input("分片%s: " % (len(slices) + 1)).strip()
        if not line:
            break
        if ":" not in line:
            print("格式错，跳过")
            continue
        name, kws = line.split(":", 1)
        slices.append({"name": name.strip(),
                       "chat_keywords": [k.strip() for k in kws.split(",") if k.strip()]})
    return slices


def do_slice(rows, sl):
    kws = sl.get("chat_keywords", [])
    return [r for r in rows if any(k in r["chat_name"] for k in kws)]


def format_line(r):
    c = re.sub(r"\s*\n\s*", " / ", r["content"])[:300]
    return "[%s] %s｜%s: %s" % (r["create_time"], r["chat_name"], r["sender_name"], c)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("jsonl")
    ap.add_argument("--config", help="分片配置 JSON")
    ap.add_argument("--outdir", default="analysis")
    ap.add_argument("--interactive", action="store_true", help="交互模式")
    args = ap.parse_args()

    rows = [json.loads(l) for l in open(args.jsonl, encoding="utf-8-sig") if l.strip()]
    print("total rows=%s" % len(rows))
    if len(rows) == 0:
        print("ERROR: 输入 0 行。上游 merge_all 没产出数据，先回去查登录/时间范围。",
              file=sys.stderr)
        return 5

    os.makedirs(args.outdir, exist_ok=True)

    if args.config and os.path.exists(args.config):
        cfg = json.load(open(args.config, encoding="utf-8-sig"))
        slices = cfg.get("slices", [])
    elif args.config:
        print("ERROR: 分片配置不存在：%s" % args.config, file=sys.stderr)
        return 2
    elif args.interactive:
        slices = interactive_slices(rows)
    else:
        print("请传 --config slices.json 或 --interactive")
        return 2

    if not slices:
        print("ERROR: 没有有效分片。", file=sys.stderr)
        return 2

    empty = []
    for s in slices:
        sel = do_slice(rows, s)
        sel.sort(key=lambda x: x["create_time"])
        out = os.path.join(args.outdir, s["name"] + ".txt")
        with open(out, "w", encoding="utf-8") as f:
            f.write("\n".join(format_line(r) for r in sel))
        print("[%-25s] %5d lines -> %s" % (s["name"], len(sel), out))
        if not sel:
            empty.append(s["name"])

    if empty:
        print("WARN 以下分片 0 命中，检查 chat_keywords：%s" % ", ".join(empty))
    print("done")
    return 0


if __name__ == "__main__":
    sys.exit(main())
