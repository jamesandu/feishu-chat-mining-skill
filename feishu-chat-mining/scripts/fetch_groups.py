# -*- coding: utf-8 -*-
"""拉取目标账号所在的指定群聊，近 N 个月全部消息。

用法：python fetch_groups.py --chats <chat_ids.json> --months 6 --outdir msgs
chat_ids.json 格式：{"data":{"chats":[{"chat_id":"<sample_id>","name":"群名"},...]}}
也可以直接 python fetch_groups.py 不传 --chats，脚本会先调用 lark-cli im +chat-list --types=group 发现群聊
"""
import json, subprocess, os, time, argparse

START = "2026-06-10T00:00:00+08:00"   # 会被 --months 覆盖
END = "2026-12-10T23:59:59+08:00"     # 会被 --months 覆盖
PAGE_LIMIT = 25
PAGE_SIZE = 50
AS_USER = True

def compute_date_range(months):
    """给 relative months，返回 ISO 8601 +08:00 的 START/END"""
    from datetime import datetime, timedelta
    import calendar
    end = datetime.now()
    # 对齐到当月末尾
    end = datetime(end.year, end.month, calendar.monthrange(end.year, end.month)[1])
    start = end - timedelta(days=months * 30)
    start = datetime(start.year, start.month, 1)
    return (start.strftime("%Y-%m-%dT00:00:00+08:00"),
            end.strftime("%Y-%m-%dT23:59:59+08:00"))

def discover_chats():
    cmd = ["lark-cli", "im", "+chat-list", "--types=group", "--as", "user",
           "--format", "json", "--page-all", "--page-limit", "100"]
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", timeout=180)
    return json.loads(r.stdout)["data"]["chats"]

def fetch_one(cid, outdir, start, end):
    out = os.path.join(outdir, cid + ".json")
    if os.path.exists(out) and os.path.getsize(out) > 30:
        try:
            d = json.load(open(out, encoding="utf-8-sig"))
            if len(d.get("data", {}).get("messages", []) or []) > 0:
                return "skip"
        except Exception:
            pass
    cmd = ["lark-cli", "im", "+chat-messages-list", "--chat-id", cid,
           "--start", start, "--end", end, "--order", "asc",
           "--page-size", str(PAGE_SIZE), "--page-all", "--page-limit", str(PAGE_LIMIT),
           "--no-reactions", "--as", "user", "--format", "json"]
    txt = ""
    for _ in range(2):
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", timeout=180)
            txt = (r.stdout or "").strip()
            if txt.startswith("{"):
                break
        except Exception:
            time.sleep(2)
    if not txt.startswith("{"):
        txt = '{"ok":false,"data":{"messages":[]}}'
    with open(out, "w", encoding="utf-8") as f:
        f.write(txt)
    return len(json.loads(txt).get("data", {}).get("messages", []) or [])

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--chats", help="已有 chat_id json 文件，不传则自动发现")
    ap.add_argument("--months", type=int, default=6, help="往前 N 个月")
    ap.add_argument("--outdir", default="msgs", help="输出目录")
    ap.add_argument("--as", dest="as_mode", default="user", choices=["user", "bot"])
    args = ap.parse_args()

    start, end = compute_date_range(args.months)
    print(f"range={start} ~ {end}")

    if args.chats:
        chats = json.load(open(args.chats, encoding="utf-8-sig"))["data"]["chats"]
    else:
        chats = discover_chats()
    print(f"chats={len(chats)}")

    os.makedirs(args.outdir, exist_ok=True)
    total = 0
    for i, c in enumerate(chats, 1):
        cid = c["chat_id"]
        name = c.get("name", "")
        n = fetch_one(cid, args.outdir, start, end)
        if n == "skip":
            print(f"[{i}/{len(chats)}] skip {name[:20]}")
        else:
            total += n
            print(f"[{i}/{len(chats)}] {name[:20]} -> {n}")
    print(f"DONE total={total}")

if __name__ == "__main__":
    main()
