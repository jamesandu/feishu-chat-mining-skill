# -*- coding: utf-8 -*-
"""把多 agent 抽出的问答对合并、聚类、计数，生成一份 Markdown 问答库。

输入：qa_raw/*.jsonl，每行一个问答对，字段：
  question, answer, topic, kind, reason, asker_role, answer_role,
  confidence, chat, date

kind 取值：
  knowledge      可复用知识（规则/流程/操作口径）→ 进问答库
  coordination   一次性协调（约时间、确认进度、点名某人）→ 不进库
  personal       私人聊天 → 不进库
  notification   单向通知/公告 → 不进库
  (兼容旧字段 work_related: false → 视为 personal)

两道过滤：
  1. 模型判的 kind != knowledge
  2. 兜底规则：即使模型说 knowledge，命中"时间约定/点名某人/催办/接龙"也移到「已过滤」，
     避免"明天晚上九点可以吗"这类一次性协调混进问答库

不做高频/低频切分：低频问题也保留，出现次数只用于排序。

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

# 兜底：即使模型判了 knowledge，这些也按一次性处理
TIME_WORDS = r"(明天|后天|今天|今晚|明晚|后天晚上|周[一二三四五六日天]|下周|这周|周末|上午|下午|晚上|\d{1,2}\s*[点:：]|\d{1,2}\s*号)"
SUSPECT_RULES = [
    (re.compile(TIME_WORDS + r"[^？?。]{0,16}(可以吗|行吗|方便吗|有没有空|有时间吗|都可以|都行)"),
     "一次性时间约定"),
    (re.compile(r"(后台|系统|群里|名单|表)?有[\u4e00-\u9fa5]{2,4}[，,][^？?。]{0,12}(吗|呢)"),
     "点名具体某人"),
    (re.compile(r"(好了吗|弄好了吗|弄完了吗|发了吗|到了吗|看到了吗|改好了吗|提交了吗|上不了吗)"),
     "催办/状态确认"),
    (re.compile(r"(接龙|报名接一下|统计一下人数|谁去|报名吗)"), "报名/活动协调"),
]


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


def kind_of(r):
    k = (r.get("kind") or "").strip().lower()
    if k in ("knowledge", "coordination", "personal", "notification"):
        return k
    if r.get("work_related") is False:
        return "personal"
    return "knowledge"


def suspect_reason(q):
    for rx, why in SUSPECT_RULES:
        if rx.search(q or ""):
            return why
    return None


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
    ap.add_argument("--keep-all", action="store_true",
                    help="关掉兜底规则，只按模型判的 kind 过滤（调试用）")
    args = ap.parse_args()

    if not os.path.isdir(args.dir):
        print("ERROR: 目录不存在：%s" % args.dir, file=sys.stderr)
        return 2
    rows, bad = load(args.dir)
    if not rows:
        print("ERROR: %s 里没有有效问答对（坏行 %s）。检查 agent 输出是否为 JSONL。"
              % (args.dir, bad), file=sys.stderr)
        return 5

    kept, dropped = [], []
    for r in rows:
        k = kind_of(r)
        q = (r.get("question") or "").strip()
        if k != "knowledge":
            dropped.append((q, "kind=%s %s" % (k, (r.get("reason") or "").strip()), r))
            continue
        why = None if args.keep_all else suspect_reason(q)
        if why:
            dropped.append((q, "疑似一次性：" + why, r))
            continue
        kept.append(r)

    clusters = cluster(kept)
    if not clusters:
        print("ERROR: 过滤后没有任何可复用的问答对（全部被判为一次性/私人）。"
              "看 %s 复核，或加 --keep-all 关闭兜底规则。" % args.dropped, file=sys.stderr)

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
        "> 来源：飞书聊天记录 ｜ 生成：%s ｜ 模型输出 %s 条 → 可用问答对 %s 条 → 合并为 %s 个问题 ｜ 过滤 %s 条"
        % (datetime.now().strftime("%Y-%m-%d %H:%M"), len(rows), total_pairs, total_q, len(dropped)),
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
    print("已生成 %s：%s 个主题 / %s 个问题 / %s 条可用问答对（过滤 %s 条）"
          % (args.out, len(topics), total_q, total_pairs, len(dropped)))
    if bad:
        print("WARN 跳过了 %s 行非 JSON 内容" % bad)

    if dropped:
        os.makedirs(os.path.dirname(args.dropped) or ".", exist_ok=True)
        d = ["# 已过滤（一次性协调 / 私人 / 非知识）", "",
             "> 共 %d 条。这些不是可复用知识，不进问答库；误杀了可以从这里捞回。"
             % len(dropped), "",
             "| 问题 | 原因 | 会话 | 日期 |", "|---|---|---|---|"]
        for q, why, r in dropped[:800]:
            d.append("| %s | %s | %s | %s |" % (
                q.replace("|", "／")[:90], why.replace("|", "／")[:70],
                (r.get("chat") or "").replace("|", "／"),
                (r.get("date") or "")[:10]))
        with open(args.dropped, "w", encoding="utf-8") as f:
            f.write("\n".join(d) + "\n")
        print("另有 %s 条被过滤，写入 %s 备查" % (len(dropped), args.dropped))
    return 0


if __name__ == "__main__":
    sys.exit(main())
