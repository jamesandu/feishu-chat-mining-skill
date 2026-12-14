# -*- coding: utf-8 -*-
"""拉取目标账号所有真实人的 p2p 私聊，近 N 个月全部消息。

会自动过滤机器人/助手/通知类会话，只保留真实人。

用法：
  python scripts/fetch_p2p.py --months 6 --outdir p2p6m
  python scripts/fetch_p2p.py --months 6 --outdir p2p6m --cores 张三,李四 --only-cores
  python scripts/fetch_p2p.py --months 6 --outdir p2p6m --all

与旧版的区别：
  - 只想抓部分人时用 --cores 传姓名，不必改脚本顶部
  - 调用前先定位 lark-cli 并检查 user 身份
  - 错误立刻报出；0 条消息 → 退出码 5
"""
from __future__ import annotations

import argparse
import calendar
import json
import os
import sys
from datetime import datetime, timedelta

import _env

NOISE_KEYWORDS = ["助手", "团队", "中心", "工作通知", "安全", "智能纪要",
                  "日历助手", "邮箱助手", "机器人", "AI", "管理员",
                  "服务", "通知", "飞书文档", "妙搭", "审批", "工单"]

# 占位符：--only-cores 时会提示必须换成真实姓名
CORE_PEOPLE = ["同事A", "同事B", "对接人C", "业务负责人D"]
PLACEHOLDERS = set(CORE_PEOPLE)


def compute_date_range(months):
    end = datetime.now()
    end = datetime(end.year, end.month, calendar.monthrange(end.year, end.month)[1])
    start = end - timedelta(days=months * 30)
    start = datetime(start.year, start.month, 1)
    return (start.strftime("%Y-%m-%dT00:00:00+08:00"),
            end.strftime("%Y-%m-%dT23:59:59+08:00"))


def discover_p2p(cli, as_mode):
    args = ["im", "+chat-list", "--types=p2p", "--as", as_mode,
            "--format", "json", "--page-all", "--page-limit", "100"]
    res = _env.run_cli(args, cli=cli)
    if not res["ok"]:
        raise _env.CliError("拉 p2p 会话列表失败：" + _env.describe_error(res))
    chats = (res.get("data") or {}).get("chats") or []
    marked = [c for c in chats if c.get("chat_mode") == "p2p"]
    # 有的版本不返回 chat_mode，--types=p2p 已经限定过，直接全用
    return marked if marked else chats


def filter_human(p2p):
    out = []
    for c in p2p:
        name = (c.get("name") or "").strip()
        if not name:
            continue
        if any(k in name for k in NOISE_KEYWORDS):
            continue
        out.append(c)
    return out


def _cached_ok(path):
    if not os.path.exists(path) or os.path.getsize(path) < 30:
        return False
    try:
        d = json.load(open(path, encoding="utf-8-sig"))
    except Exception:
        return False
    return bool((d.get("data") or {}).get("messages"))


def fetch_one(cli, cid, outdir, start, end, as_mode, chat_name=""):
    out = os.path.join(outdir, cid + ".json")
    if _cached_ok(out):
        return "skip"
    args = ["im", "+chat-messages-list", "--chat-id", cid,
            "--start", start, "--end", end, "--order", "asc",
            "--page-size", "50", "--page-all", "--page-limit", "25",
            "--no-reactions", "--as", as_mode, "--format", "json"]
    res = _env.run_cli(args, cli=cli)
    if not res["ok"]:
        raise _env.CliError("拉取 %s 失败：%s" % (cid, _env.describe_error(res)))
    msgs = (res.get("data") or {}).get("messages") or []
    for m in msgs:
        if isinstance(m, dict) and not m.get("_chat_name"):
            m["_chat_name"] = chat_name
    payload = res.get("json") if isinstance(res.get("json"), dict) else {
        "ok": True, "data": {"messages": msgs}}
    with open(out, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False)
    return len(msgs)


def main():
    ap = argparse.ArgumentParser(description="拉取 1v1 私聊")
    ap.add_argument("--months", type=int, default=6)
    ap.add_argument("--start", help="显式起始时间")
    ap.add_argument("--end", help="显式结束时间")
    ap.add_argument("--outdir", default="p2p6m")
    ap.add_argument("--as", dest="as_mode", default="user", choices=["user", "bot"])
    ap.add_argument("--only-cores", action="store_true", help="只抓 --cores 名单里的人（可选）")
    ap.add_argument("--cores", help="逗号分隔的姓名，覆盖脚本顶部 CORE_PEOPLE")
    ap.add_argument("--all", action="store_true", help="不做机器人过滤，全量拉")
    args = ap.parse_args()

    if args.as_mode == "bot":
        print("ERROR: p2p 私聊只有参与者本人（user 身份）能读，--as bot 拿不到任何私聊。",
              file=sys.stderr)
        return 2

    cores = [c.strip() for c in (args.cores or "").split(",") if c.strip()] or list(CORE_PEOPLE)
    if args.only_cores and all(c in PLACEHOLDERS for c in cores):
        print("ERROR: --only-cores 需要真实姓名。用 --cores 张三,李四 传入，"
              "或编辑脚本顶部 CORE_PEOPLE。", file=sys.stderr)
        return 2

    if args.start and args.end:
        start, end = args.start, args.end
    else:
        start, end = compute_date_range(args.months)
    print("range=%s ~ %s" % (start, end))

    try:
        cli = _env.find_cli()
    except _env.CliMissing as e:
        print(e)
        return _env.EXIT_CLI_MISSING
    print("lark-cli=%s" % cli)

    try:
        _env.ensure_user(cli)
    except _env.NeedsLogin as e:
        print(e)
        return _env.EXIT_NEEDS_LOGIN

    p2p = discover_p2p(cli, args.as_mode)
    human = p2p if args.all else filter_human(p2p)
    print("全部 p2p=%s, 保留=%s" % (len(p2p), len(human)))

    if args.only_cores:
        human = [c for c in human if any(k in (c.get("name") or "") for k in cores)]
        print("only-cores → %s（名单: %s）" % (len(human), ", ".join(cores)))
        if not human:
            print("ERROR: 名单在 p2p 会话里一个都没匹配到。--cores 传的是会话名，"
                  "不是群昵称；先跑一次不带 --only-cores 看看 _names.json。", file=sys.stderr)
            return 2

    os.makedirs(args.outdir, exist_ok=True)
    mapping = {c["chat_id"]: c.get("name", "") for c in human}
    json.dump(mapping, open(os.path.join(args.outdir, "_names.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=2)

    total, errors = 0, []
    for i, c in enumerate(human, 1):
        cid, name = c["chat_id"], c.get("name", "")
        try:
            n = fetch_one(cli, cid, args.outdir, start, end, args.as_mode, name)
        except _env.CliError as e:
            errors.append("%s: %s" % (name or cid, e))
            print("[%s/%s] ERROR %s" % (i, len(human), (name or cid)[:20]))
            continue
        if n == "skip":
            print("[%s/%s] skip %s" % (i, len(human), name[:20]))
        else:
            total += n
            print("[%s/%s] %s -> %s" % (i, len(human), name[:20], n))

    if errors:
        print("\n%d 个会话失败，前 5 条：" % len(errors))
        for e in errors[:5]:
            print("  - " + e)

    if total == 0:
        print("ERROR: 一条私聊都没拉到。别把空结果当成功——先跑 "
              "python scripts/ensure_env.py --check", file=sys.stderr)
        return _env.EXIT_NO_DATA

    print("DONE total=%s" % total)
    return _env.EXIT_OK


if __name__ == "__main__":
    try:
        sys.exit(main())
    except _env.CliError as e:
        print("ERROR: %s" % e, file=sys.stderr)
        sys.exit(2)
