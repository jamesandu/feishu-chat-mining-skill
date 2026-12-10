# -*- coding: utf-8 -*-
"""合并群聊 + 私聊 → 去重 jsonl。

用法：python merge_all.py --groups msgs --p2p p2p6m --out merged.jsonl
"""
import json, os, glob, argparse

NOISE_TYPES = {"system", "sticker", "audio", "media", "video_chat", "folder"}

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

    # 群聊
    gf = glob.glob(os.path.join(args.groups, "*.json"))
    for p in gf:
        try:
            d = json.load(open(p, encoding="utf-8-sig"))
        except Exception:
            continue
        for m in d.get("data", {}).get("messages", []) or []:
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
    print(f"group loaded {len(gf)} files → {len(all_msgs)} unique")

    # 私聊
    pf = glob.glob(os.path.join(args.p2p, "*.json"))
    for p in pf:
        try:
            d = json.load(open(p, encoding="utf-8-sig"))
        except Exception:
            continue
        for m in d.get("data", {}).get("messages", []) or []:
            mid = m.get("message_id")
            if not mid or mid in all_msgs or m.get("msg_type") in NOISE_TYPES:
                continue
            sender = m.get("sender") or {}
            c = m.get("body")
            content = c.get("content", "") if isinstance(c, dict) else m.get("content", "")
            cid = os.path.basename(p)[:-5]
            all_msgs[mid] = {
                "chat_id": cid,
                "chat_name": names.get(cid, "") + " [私聊]",
                "source": "p2p",
                "create_time": m.get("create_time", ""),
                "sender_name": sender.get("name", ""),
                "content": (content or "").strip(),
                "msg_type": m.get("msg_type", ""),
            }
    print(f"p2p loaded {len(pf)} files → deduped total {len(all_msgs)}")

    rows = sorted(all_msgs.values(), key=lambda x: x["create_time"])
    with open(args.out, "w", encoding="utf-8") as f:
        for r in rows:
            if r["content"]:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")

    print(f"saved {args.out}, lines={sum(1 for _ in open(args.out, encoding='utf-8'))}")
    from collections import Counter
    cc = Counter(r["chat_name"] for r in rows)
    print("TOP chats:")
    for name, n in cc.most_common(20):
        print(f"  {n:5d}  {name}")

if __name__ == "__main__":
    main()
