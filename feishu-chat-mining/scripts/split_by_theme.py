# -*- coding: utf-8 -*-
"""按主题/角色分片，把 merged.jsonl 切成互斥的 .txt 给多 agent 提炼。

分片配置 JSON 结构：
{
  "output_dir": "analysis",
  "group_keywords": ["群聊A的关键词", "群聊B的关键词"],
  "slices": [
    {"name": "A_主题X", "chat_keywords": ["拍板人A [私聊]", "主题X群"]},
    {"name": "B_主题Y", "chat_keywords": ["拍板人B [私聊]", "主题Y群", "群聊关键词"]}
  ],
  "extras": [
    {"name": "Z_其他", "chat_keywords": ["某人 [私聊]", "某群"]}
  ]
}

用法：python split_by_theme.py merged.jsonl --config slices.json
不指定 --config 时，脚本会给出交互式提示：列 TOP 30 chat，让用户输入分片关键词。
"""
import json, os, re, argparse
from collections import Counter

def interactive_slices(rows, outdir):
    cc = Counter(r["chat_name"] for r in rows)
    print("\n=== TOP 30 chat (请为每个分片输入 chat_name 关键词) ===")
    for name, n in cc.most_common(30):
        print(f"  {n:5d}  {name}")
    print("\n=== 输入分片 ===")
    print("格式：分片名:关键词1,关键词2,关键词3（关键词匹配 chat_name 子串）")
    print("空行结束\n")
    slices = []
    while True:
        line = input(f"分片{len(slices)+1}: ").strip()
        if not line:
            break
        if ":" not in line:
            print("格式错，跳过"); continue
        name, kws = line.split(":", 1)
        slices.append({"name": name.strip(), "chat_keywords": [k.strip() for k in kws.split(",") if k.strip()]})
    return slices

def do_slice(rows, slice):
    kws = slice.get("chat_keywords", [])
    return [r for r in rows if any(k in r["chat_name"] for k in kws)]

def format_line(r):
    c = re.sub(r"\s*\n\s*", " / ", r["content"])[:300]
    return f"[{r['create_time']}] {r['chat_name']}｜{r['sender_name']}: {c}"

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("jsonl")
    ap.add_argument("--config", help="分片配置 JSON")
    ap.add_argument("--outdir", default="analysis")
    ap.add_argument("--interactive", action="store_true", help="交互模式")
    args = ap.parse_args()

    rows = [json.loads(l) for l in open(args.jsonl, encoding="utf-8")]
    print(f"total rows={len(rows)}")

    os.makedirs(args.outdir, exist_ok=True)

    if args.config and os.path.exists(args.config):
        cfg = json.load(open(args.config, encoding="utf-8"))
        slices = cfg.get("slices", [])
    elif args.interactive:
        slices = interactive_slices(rows, args.outdir)
    else:
        print("请传 --config slices.json 或 --interactive")
        return

    for s in slices:
        sel = do_slice(rows, s)
        sel.sort(key=lambda x: x["create_time"])
        out = os.path.join(args.outdir, s["name"] + ".txt")
        with open(out, "w", encoding="utf-8") as f:
            f.write("\n".join(format_line(r) for r in sel))
        print(f"[{s['name']:25s}] {len(sel):5d} lines -> {out}")
    print("done")

if __name__ == "__main__":
    main()
