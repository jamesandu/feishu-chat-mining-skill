# -*- coding: utf-8 -*-
"""拉取目标账号所有真实人的 p2p 私聊，近 N 个月全部消息。

会自动过滤机器人/助手/通知类会话，只保留真实人。

用法：
  python fetch_p2p.py --months 6 --outdir p2p6m
  python fetch_p2p.py --months 6 --outdir p2p6m --only-cores  # 只抓 CORE_PEOPLE 列表里的人
"""
import json, subprocess, os, time, argparse

NOISE_KEYWORDS = ["助手", "团队", "中心", "工作通知", "安全", "智能纪要",
                  "日历助手", "邮箱助手", "机器人", "AI", "管理员",
                  "服务", "通知", "飞书文档", "妙搭", "审批", "工单"]

# 用户要抓的核心拍板人，替换成实际名单后再 --only-cores 跑
CORE_PEOPLE = ["拍板人A", "拍板人B", "技术对接人C", "业务负责人D"]

def compute_date_range(months):
    from datetime import datetime, timedelta
    import calendar
    end = datetime.now()
    end = datetime(end.year, end.month, calendar.monthrange(end.year, end.month)[1])
    start = end - timedelta(days=months * 30)
    start = datetime(start.year, start.month, 1)
    return (start.strftime("%Y-%m-%dT00:00:00+08:00"),
            end.strftime("%Y-%m-%dT23:59:59+08:00"))

def discover_p2p():
    cmd = ["lark-cli", "im", "+chat-list", "--types=p2p", "--as", "user",
           "--format", "json", "--page-all", "--page-limit", "100"]
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", timeout=180)
    d = json.loads(r.stdout)
    return [c for c in d["data"]["chats"] if c.get("chat_mode") == "p2p"]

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
           "--page-size", "50", "--page-all", "--page-limit", "25",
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
    try:
        return len(json.loads(txt).get("data", {}).get("messages", []) or [])
    except Exception:
        return -1

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--months", type=int, default=6)
    ap.add_argument("--outdir", default="p2p6m")
    ap.add_argument("--only-cores", action="store_true", help="只抓 CORE_PEOPLE 里的人")
    args = ap.parse_args()

    start, end = compute_date_range(args.months)
    print(f"range={start} ~ {end}")

    p2p = discover_p2p()
    human = filter_human(p2p)
    print(f"全部 p2p={len(p2p)}, 真实人={len(human)}")

    if args.only_cores:
        human = [c for c in human if any(k in (c.get("name") or "") for k in CORE_PEOPLE)]
        print(f"only-cores → {len(human)}")

    # 保存映射
    mapping = {c["chat_id"]: c.get("name", "") for c in human}
    os.makedirs(args.outdir, exist_ok=True)
    json.dump(mapping, open(os.path.join(args.outdir, "_names.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=2)

    total = 0
    for i, c in enumerate(human, 1):
        n = fetch_one(c["chat_id"], args.outdir, start, end)
        name = c.get("name", "")
        if n == "skip":
            print(f"[{i}/{len(human)}] skip {name[:20]}")
        else:
            total += n
            print(f"[{i}/{len(human)}] {name[:20]} -> {n}")
    print(f"DONE total={total}")

if __name__ == "__main__":
    main()
