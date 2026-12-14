# -*- coding: utf-8 -*-
"""把 merged.jsonl 筛成"问题候选 + 上下文"，为问答抽取做准备。

只做三件事：
  1. 丢掉明显没用的消息（寒暄、确认、纯表情、链接、文件）
  2. 找出像"问题"的消息（宽松规则，宁可多留）
  3. 给每个问题带上前后文，方便后面判断"这句话当时是怎么回的"

注意：这里不做"工作相关"判断——白名单穷举不了，交给后面的模型，
      并且模型判为无关的也不直接删，单独落到「已过滤」文档里备查。

用法：
  python scripts/qa_prefilter.py --in merged.jsonl --out qa_candidates.jsonl --slices qa_slices
  python scripts/qa_prefilter.py --in merged.jsonl --max-blocks 200   # 大文件自动拆

输出：
  qa_candidates.jsonl        一条候选一行（机器用）
  qa_slices/<会话名>.txt      按会话分组的可读片段（给 agent 读）

退出码：0 正常 / 5 一条候选都没有
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections import defaultdict
from datetime import datetime

# 纯寒暄/确认，没有信息量
ACK_RE = re.compile(
    r"^(好的?|好嘞|好滴|收到|谢谢|多谢|感谢|嗯+|哦+|噢+|ok|OK|行|可以|没问题|"
    r"辛苦了?|麻烦了?|在吗|在不在|哈+|1|11|早|晚安|午安|赞)[。！!.~～\s]*$")
LINK_RE = re.compile(r"^(https?://|www\.)", re.I)
# 宽松的问题信号：宁可多留，后面还有模型把关
Q_WORDS = ("怎么", "如何", "为什么", "为啥", "能不能", "可否", "可以吗", "行不行",
           "是否", "多少", "多久", "几天", "什么时候", "哪天", "哪里", "哪个",
           "要不要", "需不需要", "有没有", "是不是", "会不会", "对不对",
           "请问", "咨询", "问一下", "问下", "求问")
Q_TAIL = ("吗", "呢", "么")

BEFORE_SEC = 10 * 60
AFTER_SEC = 30 * 60


def parse_ts(s):
    if not s:
        return None
    try:
        return datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    except Exception:
        return None


def has_text(s):
    for ch in s:
        if "\u4e00" <= ch <= "\u9fff" or ch.isalnum():
            return True
    return False


def is_noise(row):
    if row.get("msg_type") and row["msg_type"] != "text":
        return True
    c = (row.get("content") or "").strip()
    if len(c) < 2:
        return True
    if ACK_RE.match(c):
        return True
    if LINK_RE.match(c):
        return True
    if not has_text(c):
        return True
    return False


def is_question(s):
    s = s.strip()
    if "?" in s or "？" in s:
        return True
    if any(w in s for w in Q_WORDS):
        return True
    tail = s.rstrip("。！!~～ ")
    return tail.endswith(Q_TAIL) and len(s) >= 4


def safe_name(name, fallback):
    name = (name or "").strip() or fallback
    name = re.sub(r'[\\/:*?"<>|\r\n\t]+', "_", name)
    return name[:40]


def build_candidates(rows):
    """rows 已按 chat 分组、组内按时间排序。返回 (候选列表, 每会话统计)。"""
    out, stats = [], {}
    for cid, msgs in rows.items():
        cand_idx = [i for i, m in enumerate(msgs) if not is_noise(m) and is_question(m["content"])]
        cand_set = set(cand_idx)
        stats[cid] = (msgs[0].get("chat_name") or cid, len(msgs), len(cand_idx))
        for i in cand_idx:
            m = msgs[i]
            t0 = parse_ts(m.get("create_time"))
            ctx = []
            # 往前 2 条（10 分钟内），用来判断这是在问谁；碰到上一个问题就停
            for j in range(i - 1, max(i - 3, -1), -1):
                if j in cand_set:
                    break
                p = msgs[j]
                tp = parse_ts(p.get("create_time"))
                if t0 and tp and (t0 - tp).total_seconds() > BEFORE_SEC:
                    break
                ctx.append({"time": p.get("create_time"), "sender": p.get("sender_name"),
                            "content": (p.get("content") or "").strip(), "pos": "before"})
            # 往后最多 6 条（30 分钟内），当作可能的回答；碰到下一个问题就停
            for j in range(i + 1, min(i + 7, len(msgs))):
                if j in cand_set:
                    break
                n = msgs[j]
                tn = parse_ts(n.get("create_time"))
                if t0 and tn and (tn - t0).total_seconds() > AFTER_SEC:
                    break
                if is_noise(n):
                    continue
                ctx.append({"time": n.get("create_time"), "sender": n.get("sender_name"),
                            "content": (n.get("content") or "").strip(), "pos": "after"})
            out.append({
                "chat_id": cid,
                "chat_name": m.get("chat_name") or cid,
                "source": m.get("source"),
                "q_time": m.get("create_time"),
                "q_sender": m.get("sender_name"),
                "question": (m.get("content") or "").strip(),
                "context": ctx,
            })
    return out, stats


def fmt_time(s):
    t = parse_ts(s)
    return t.strftime("%m-%d %H:%M") if t else str(s)


def render_block(rec):
    lines = ["=== Q [%s] %s ===" % (fmt_time(rec["q_time"]), rec["q_sender"] or "?"),
             rec["question"]]
    if rec["context"]:
        lines.append("--- 上下文 ---")
        for c in rec["context"]:
            lines.append("[%s] %s: %s" % (fmt_time(c["time"]), c["sender"] or "?", c["content"]))
    lines.append("")
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser(description="筛出问题候选并附上下文")
    ap.add_argument("--in", dest="inp", default="merged.jsonl")
    ap.add_argument("--out", default="qa_candidates.jsonl")
    ap.add_argument("--slices", default="qa_slices", help="按会话拆成可读 txt 的目录")
    ap.add_argument("--max-blocks", type=int, default=0,
                    help="单个 txt 最多放多少条候选，超过自动拆分（0=不限）")
    args = ap.parse_args()

    if not os.path.exists(args.inp):
        print("ERROR: 输入文件不存在：%s" % args.inp, file=sys.stderr)
        return 2

    grouped = defaultdict(list)
    total = 0
    for line in open(args.inp, encoding="utf-8-sig"):
        line = line.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
        except Exception:
            continue
        total += 1
        grouped[row.get("chat_id") or row.get("chat_name") or "unknown"].append(row)
    for msgs in grouped.values():
        msgs.sort(key=lambda r: (r.get("create_time") or "", r.get("message_id") or ""))

    cands, stats = build_candidates(grouped)

    with open(args.out, "w", encoding="utf-8") as f:
        for c in cands:
            f.write(json.dumps(c, ensure_ascii=False) + "\n")

    os.makedirs(args.slices, exist_ok=True)
    per_chat = defaultdict(list)
    for c in cands:
        per_chat[c["chat_id"]].append(c)
    for cid, items in per_chat.items():
        name = safe_name(items[0].get("chat_name"), cid)
        step = args.max_blocks if args.max_blocks > 0 else len(items)
        parts = [items[i:i + step] for i in range(0, len(items), step)] or [[]]
        for k, part in enumerate(parts, 1):
            suffix = "" if len(parts) == 1 else "-%02d" % k
            path = os.path.join(args.slices, name + suffix + ".txt")
            with open(path, "w", encoding="utf-8") as f:
                f.write("\n".join(render_block(r) for r in part))

    print("输入消息 %s 条，会话 %s 个" % (total, len(stats)))
    print("问题候选 %s 条，写入 %s + %s/" % (len(cands), args.out, args.slices))
    top = sorted(stats.values(), key=lambda x: x[2], reverse=True)[:15]
    if top:
        print("候选数 TOP:")
        for name, n, qn in top:
            print("  %4d 候选 / %5d 条  %s" % (qn, n, name))

    if not cands:
        print("ERROR: 一条问题候选都没有。检查 merged.jsonl 是否为空、"
              "或时间范围内确实没有提问。", file=sys.stderr)
        return 5
    return 0


if __name__ == "__main__":
    sys.exit(main())
