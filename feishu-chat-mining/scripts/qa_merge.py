# -*- coding: utf-8 -*-
"""把多 agent 抽出的问答对合并、聚类、计数，生成一份 Markdown 问答库。

输入：qa_raw/*.jsonl，每行一个问答对，字段：
  question, answer, topic, work_related, relevance_reason,
  asker_role, answer_role, confidence, chat, date

规则：
  - work_related=false 的不删除，单独写进「已过滤」文档备查
  - 相似问题按文本相似度合并，出现次数累加（不做高频/低频切分，低频也保留）
  - 答复只取聊天里的原文；没有答复的归到「未找到明确答复」

用法：
  python scripts/qa_merge.py --dir qa_raw --out qa/问答库.md --dropped qa/已过滤.md

退出码：0 正常 / 2 参数错误 / 5 没有任何有效问答对
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections import Counter, defaultdict
from datetime import datetime
from difflib import SequenceMatcher

TOPIC_ORDER = ["课程", "排课", "学员学习", "家长沟通", "退费续费转班",
               "教师授课", "教师备课教研", "系统操作", "流程制度", "其他"]
PUNCT = re.compile(r"[\s，。、？！?!,.:：;；\"'“”‘’（）()【】\[\]<>《》…~～]+")


def norm(s):
    s = PUNCT.sub("", (s or "").strip())
    s = s.lstrip("请问咨询问一下问下求问")
    return s.lower()


def similar(a, b):
    if a == b:
        return True
    if min(len(a), len(b)) >= 6 and (a in b or b in a):
        return True
    return SequenceMatcher(None, a, b).ratio() >= 0.78


def load(dirpath):
    rows, bad = [], 0
    for name in sorted(os.listdir(dirpath)):
        if not name.endswith(".jsonl"):
            continue
        for line in open(os.path.join(dirpath, name), encoding="utf-8-sig"):
            line = line.strip()
            if not line:
                continue
            if not line.startswith("{"):
                bad += 1
                continue
            try:
                obj = json.loads(line)
            except Exception:
                bad += 1
                continue
            if obj.get("question"):
                rows.append(obj)
    return rows, bad


def cluster(rows):
    clusters = []
    for r in rows:
        q = (r.get("question") or "").strip()
        if not q:
            continue
        nq = norm(q)
        hit = None
        for c in clusters:
            if similar(c["norm"], nq):
                hit = c
                break
        if hit is None:
            clusters.append({"norm": nq, "questions": Counter(), "rows": []})
            hit = clusters[-1]
        hit["questions"][q] += 1
        hit["rows"].append(r)
    return clusters


def pick_topic(rows):
    c = Counter((r.get("topic") or "其他").strip() or "其他" for r in rows)
    return c.most_common(1)[0][0]


def pick_answer(rows):
    c = Counter()
    for r in rows:
        a = (r.get("answer") or "").strip()
        if a:
            c[a] += 1
    return c


def sources(rows):
    seen, out = set(), []
    for r in rows:
        key = (r.get("chat") or "", (r.get("date") or "")[:10])
        if not key[0] and not key[1]:
            continue
        if key in seen:
            continue
        seen.add(key)
        out.append("%s %s" % key)
    return out[:6]


def main():
    ap = argparse.ArgumentParser(description="合并问答对，生成 Markdown 问答库")
    ap.add_argument("--dir", default="qa_raw", help="多 agent 输出目录（*.jsonl）")
    ap.add_argument("--out", default=os.path.join("qa", "问答库.md"))
    ap.add_argument("--dropped", default=os.path.join("qa", "已过滤.md"))
    args = ap.parse_args()

    if not os.path.isdir(args.dir):
        print("ERROR: 目录不存在：%s" % args.dir, file=sys.stderr)
        return 2
    rows, bad = load(args.dir)
    if not rows:
        print("ERROR: %s 里没有有效问答对（坏行 %s）。检查 agent 输出是否为 JSONL。"
              % (args.dir, bad), file=sys.stderr)
        return 5

    kept = [r for r in rows if r.get("work_related") is not False]
    dropped = [r for r in rows if r.get("work_related") is False]
    clusters = cluster(kept)

    # 按主题分组
    by_topic = defaultdict(list)
    unanswered = []
    for c in clusters:
        answer = pick_answer(c["rows"])
        q = c["questions"].most_common(1)[0][0]
        item = {
            "question": q,
            "count": sum(c["questions"].values()),
            "answer": answer.most_common(1)[0][0] if answer else "",
            "alts": [a for a, _ in answer.most_common(4)[1:]],
            "topic": pick_topic(c["rows"]),
            "sources": sources(c["rows"]),
            "confidence": Counter((r.get("confidence") or "medium") for r in c["rows"]).most_common(1)[0][0],
            "asker": Counter((r.get("asker_role") or "未知") for r in c["rows"]).most_common(1)[0][0],
        }
        if item["answer"]:
            by_topic[item["topic"]].append(item)
        else:
            unanswered.append(item)

    topics = [t for t in TOPIC_ORDER if t in by_topic]
    topics += [t for t in by_topic if t not in topics]
    total_pairs = len(kept)
    total_q = len(clusters)

    os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)
    lines = [
        "# 业务 / 教师问答库",
        "",
        "> 来源：飞书聊天记录 ｜ 生成：%s ｜ 模型输出 %s 条 → 有效问答对 %s 条 → 合并为 %s 个问题"
        % (datetime.now().strftime("%Y-%m-%d %H:%M"), len(rows), total_pairs, total_q),
        "",
        "## 目录",
        "",
    ]
    for t in topics:
        lines.append("- [%s](#%s)（%d）" % (t, t, len(by_topic[t])))
    if unanswered:
        lines.append("- [未找到明确答复](#未找到明确答复)（%d）" % len(unanswered))
    lines.append("")

    for t in topics:
        lines += ["## %s" % t, ""]
        items = sorted(by_topic[t], key=lambda x: x["count"], reverse=True)
        for i, it in enumerate(items, 1):
            lines += ["### %d. %s" % (i, it["question"]), ""]
            lines.append("- **出现次数**：%d" % it["count"])
            lines.append("- **答复**：%s" % it["answer"])
            if it["alts"]:
                lines.append("- **其他说法**：")
                for a in it["alts"]:
                    lines.append("  - %s" % a)
            if it["sources"]:
                lines.append("- **来源**：%s" % "；".join(it["sources"]))
            lines.append("- **置信度**：%s" % it["confidence"])
            if it["asker"] and it["asker"] != "未知":
                lines.append("- **提问方**：%s" % it["asker"])
            lines.append("")

    if unanswered:
        lines += ["## 未找到明确答复", "",
                  "> 这些问题在聊天里被问过，但没有明确回复，供人工补答。", ""]
        for i, it in enumerate(sorted(unanswered, key=lambda x: x["count"], reverse=True), 1):
            lines += ["### %d. %s" % (i, it["question"]), "",
                      "- **出现次数**：%d" % it["count"],
                      "- **来源**：%s" % ("；".join(it["sources"]) or "—"), ""]

    with open(args.out, "w", encoding="utf-8") as f:
        f.write("\n".join(lines).rstrip() + "\n")
    print("已生成 %s：%s 个主题 / %s 个问题 / %s 条问答对"
          % (args.out, len(topics), total_q, total_pairs))
    if bad:
        print("WARN 跳过了 %s 行非 JSON 内容" % bad)

    if dropped:
        os.makedirs(os.path.dirname(args.dropped) or ".", exist_ok=True)
        d = ["# 已过滤（模型判定与工作无关）", "",
             "> 共 %d 条。如果发现误杀，把对应问题补回 qa_raw 或调整提示词。" % len(dropped), "",
             "| 问题 | 原因 | 会话 | 日期 |", "|---|---|---|---|"]
        for r in dropped[:500]:
            d.append("| %s | %s | %s | %s |" % (
                (r.get("question") or "").replace("|", "／")[:80],
                (r.get("relevance_reason") or "—").replace("|", "／")[:60],
                (r.get("chat") or "").replace("|", "／"),
                (r.get("date") or "")[:10]))
        with open(args.dropped, "w", encoding="utf-8") as f:
            f.write("\n".join(d) + "\n")
        print("另：%s 条被判无关，写入 %s 备查" % (len(dropped), args.dropped))
    return 0


if __name__ == "__main__":
    sys.exit(main())
