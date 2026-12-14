# -*- coding: utf-8 -*-
"""拉取目标账号所在的群聊，近 N 个月全部消息。

用法：
  python scripts/fetch_groups.py --months 6 --outdir msgs
  python scripts/fetch_groups.py --chats all_chats.json --months 6 --outdir msgs
  python scripts/fetch_groups.py --as bot --months 6 --outdir msgs   # 只能读 bot 已加入的群

与旧版的区别：
  - 调用前先定位 lark-cli（PATH / WorkBuddy / Trae），并检查 user 身份
  - 每次调用都按 ok == true 判断，错误立刻抛出（不再静默写空文件）
  - 一条消息都没拉到 → 退出码 5，不把空结果当成功
"""
from __future__ import annotations

import argparse
import calendar
import json
import os
import sys
from datetime import datetime, timedelta

import _env


def compute_date_range(months):
    """给 relative months，返回 ISO 8601 +08:00 的 START/END。"""
    end = datetime.now()
    end = datetime(end.year, end.month, calendar.monthrange(end.year, end.month)[1])
    start = end - timedelta(days=months * 30)
    start = datetime(start.year, start.month, 1)
    return (start.strftime("%Y-%m-%dT00:00:00+08:00"),
            end.strftime("%Y-%m-%dT23:59:59+08:00"))


def discover_chats(cli, as_mode):
    args = ["im", "+chat-list", "--types=group", "--as", as_mode,
            "--format", "json", "--page-all", "--page-limit", "100"]
    res = _env.run_cli(args, cli=cli)
    if not res["ok"]:
        raise _env.CliError("拉群列表失败：" + _env.describe_error(res))
    chats = (res.get("data") or {}).get("chats")
    if chats is None:
        raise _env.CliError("返回里没有 data.chats：" + _env.snippet(res))
    return chats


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
        # 消息对象里不一定带群名，补上，merge 才有 chat_name 可分片
        if isinstance(m, dict) and not m.get("_chat_name"):
            m["_chat_name"] = chat_name
    payload = res.get("json") if isinstance(res.get("json"), dict) else {
        "ok": True, "data": {"messages": msgs}}
    with open(out, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False)
    return len(msgs)


def main():
    ap = argparse.ArgumentParser(description="拉取群聊消息")
    ap.add_argument("--chats", help="已有 chat_id json 文件，不传则自动发现")
    ap.add_argument("--months", type=int, default=6, help="往前 N 个月（默认 6）")
    ap.add_argument("--start", help="显式起始时间，如 2026-06-01T00:00:00+08:00")
    ap.add_argument("--end", help="显式结束时间")
    ap.add_argument("--outdir", default="msgs", help="输出目录")
    ap.add_argument("--as", dest="as_mode", default="user", choices=["user", "bot"])
    args = ap.parse_args()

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

    if args.as_mode == "user":
        try:
            _env.ensure_user(cli)
        except _env.NeedsLogin as e:
            print(e)
            return _env.EXIT_NEEDS_LOGIN
    else:
        print("注意：bot 身份只能读 bot 已加入的群，读不到任何 p2p 私聊。")

    if args.chats:
        chats = json.load(open(args.chats, encoding="utf-8-sig"))["data"]["chats"]
    else:
        chats = discover_chats(cli, args.as_mode)
    print("chats=%s" % len(chats))

    os.makedirs(args.outdir, exist_ok=True)
    total, errors = 0, []
    for i, c in enumerate(chats, 1):
        cid = c["chat_id"]
        name = c.get("name", "")
        try:
            n = fetch_one(cli, cid, args.outdir, start, end, args.as_mode, name)
        except _env.CliError as e:
            errors.append("%s: %s" % (name or cid, e))
            print("[%s/%s] ERROR %s" % (i, len(chats), (name or cid)[:20]))
            continue
        if n == "skip":
            print("[%s/%s] skip %s" % (i, len(chats), name[:20]))
        else:
            total += n
            print("[%s/%s] %s -> %s" % (i, len(chats), name[:20], n))

    if errors:
        print("\n%d 个会话失败，前 5 条：" % len(errors))
        for e in errors[:5]:
            print("  - " + e)

    if total == 0:
        print("ERROR: 一条消息都没拉到。别把空结果当成功——先跑 "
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
