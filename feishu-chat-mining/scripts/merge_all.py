# -*- coding: utf-8 -*-
"""合并群聊 + 私聊 → 去重 jsonl。

用法：
  python scripts/merge_all.py --groups msgs --p2p p2p6m --out merged.jsonl

与旧版的区别：
  - 跳过 ok:false 的坏文件并打印原因（旧版会当成空数据继续）
  - 0 条结果 → 退出码 5，避免「跑完了但什么都没挖到」被当成成功
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from collections import Counter

NOISE_TYPES = {"system", "sticker", "audio", "media", "video_chat", "folder"}


def _load(path):
    try:
        d = json.load(open(path, encoding="utf-8-sig"))
    except Exception as e:
        print("WARN 读不了 %s：%s" % (os.path.basename(path), e))
        return None
    if isinstance(d, dict) and d.get("ok") is False:
        err = d.get("error") or {}
        print("WARN 跳过失败文件 %s：%s %s" % (
            os.path.basename(path), err.get("subtype"), err.get("message")))
        return None
    return d


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--groups", default="msgs", help="群聊 json 目录")
    ap.add_argument("--p2p", default="p2p6m", help="私聊 json 目录（要有 _names.json）")
    ap.add_argument("--out", default="merged.jsonl")
    args = ap.parse_args()

    names = {}
    nm_path = os.path.join(args.p2p, "_names.json")
    if os.path.exists(nm_path):
        names = json.load(open(nm_path, encoding="utf-8"))

    all_msgs = {}

    gf = [p for p in _glob_json(args.groups)]
    for p in gf:
        d = _load(p)
        if not d:
            continue
        for m in (d.get("data") or {}).get("messages") or []:
            mid = m.get("message_id")
            if not mid or mid in all_msgs or m.get("msg_type") in NOISE_TYPES:
                continue
            sender = m.get("sender") or {}
            c = m.get("body")
            content = c.get("content", "") if isinstance(c, dict) else m.get("content", "")
            all_msgs[mid] = {
                "chat_id": os.path.basename(p)[:-5],
                "chat_name": m.get("_chat_name") or m.get("chat_name") or "",
                "source": "group",
                "create_time": m.get("create_time", ""),
                "sender_name": sender.get("name", ""),
                "content": (content or "").strip(),
                "msg_type": m.get("msg_type", ""),
            }
    print("group loaded %s files → %s unique" % (len(gf), len(all_msgs)))

    pf = [p for p in _glob_json(args.p2p)]
    for p in pf:
        d = _load(p)
        if not d:
            continue
        for m in (d.get("data") or {}).get("messages") or []:
            mid = m.get("message_id")
            if not mid or mid in all_msgs or m.get("msg_type") in NOISE_TYPES:
                continue
            sender = m.get("sender") or {}
            c = m.get("body")
            content = c.get("content", "") if isinstance(c, dict) else m.get("content", "")
            cid = os.path.basename(p)[:-5]
            cname = m.get("_chat_name") or names.get(cid, "")
            all_msgs[mid] = {
                "chat_id": cid,
                "chat_name": (cname + " [私聊]").strip(),
                "source": "p2p",
                "create_time": m.get("create_time", ""),
                "sender_name": sender.get("name", ""),
                "content": (content or "").strip(),
                "msg_type": m.get("msg_type", ""),
            }
    print("p2p loaded %s files → deduped total %s" % (len(pf), len(all_msgs)))

    rows = sorted(all_msgs.values(), key=lambda x: x["create_time"])
    with open(args.out, "w", encoding="utf-8") as f:
        for r in rows:
            if r["content"]:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")

    n = sum(1 for _ in open(args.out, encoding="utf-8"))
    print("saved %s, lines=%s" % (args.out, n))

    if n == 0:
        print("ERROR: 合并结果为 0 条消息。多半是没拉到数据（未登录 / 时间范围不对 / "
              "CLI 报错）。先跑 python scripts/ensure_env.py --check", file=sys.stderr)
        return 5

    cc = Counter(r["chat_name"] for r in rows)
    print("TOP chats:")
    for name, cnt in cc.most_common(20):
        print("  %5d  %s" % (cnt, name))
    return 0


def _glob_json(d):
    if not os.path.isdir(d):
        print("WARN 目录不存在：%s" % d)
        return []
    return sorted(os.path.join(d, p) for p in os.listdir(d)
                  if p.endswith(".json") and p != "_names.json")


if __name__ == "__main__":
    sys.exit(main())
