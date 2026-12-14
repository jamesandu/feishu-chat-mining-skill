# -*- coding: utf-8 -*-
"""lark-cli 环境自举入口（Step 0）。

用法：
  python scripts/ensure_env.py --check           # 体检：CLI / 身份 / scope / 下一步
  python scripts/ensure_env.py --json --check    # 机器可读
  python scripts/ensure_env.py --login           # 发起授权：输出链接 + 二维码（不阻塞）
  python scripts/ensure_env.py --complete CODE   # 用户确认授权后收尾
  python scripts/ensure_env.py --qr <url>        # 只生成二维码

退出码：
  0 就绪 / 3 需要登录 / 4 找不到 lark-cli / 6 已登录但 scope 不足 / 2 其他错误
"""
from __future__ import annotations

import argparse
import json
import sys

import _env


def _print_check(p, as_json):
    if as_json:
        print(json.dumps(p, ensure_ascii=False, indent=2))
        return
    u = p["user"]
    sc = p["scopes"]
    print("lark-cli : %s  (%s)" % (p["cli"], p["version"]))
    if p["as"] == "bot":
        print("身份     : bot / %s" % (p.get("bot") or "unknown"))
        print("说明     : bot 只能读 bot 已加入的群；读不到任何 p2p 私聊。")
        return
    print("身份     : user available=%s status=%s token=%s user=%s"
          % (u["available"], u["status"], u["token_status"], u["name"]))
    if sc.get("ok") is None:
        print("scope    : 未检查（先完成登录）")
    else:
        print("scope    : %s  missing=%s"
              % ("ok" if sc.get("ok") else "不足", sc.get("missing") or []))
    if not u["available"]:
        print("下一步   : python scripts/ensure_env.py --login")
    elif sc.get("ok") is False:
        print("下一步   : python scripts/ensure_env.py --login   # 增量补 scope")
    else:
        print("下一步   : 可以跑 fetch_groups.py / fetch_p2p.py")


def main():
    ap = argparse.ArgumentParser(description="lark-cli 环境自举 / 登录 / 二维码")
    ap.add_argument("--check", action="store_true", help="体检")
    ap.add_argument("--login", action="store_true", help="发起 device-flow 授权（不阻塞）")
    ap.add_argument("--complete", metavar="DEVICE_CODE", help="用户确认后完成授权")
    ap.add_argument("--qr", metavar="URL", help="为 URL 生成二维码")
    ap.add_argument("--domain", default=_env.DEFAULT_DOMAINS,
                    help="登录申请的业务域，默认 im,contact")
    ap.add_argument("--json", action="store_true", help="机器可读输出")
    args = ap.parse_args()

    try:
        cli = _env.find_cli()
    except _env.CliMissing as e:
        if args.json:
            print(json.dumps({"ok": False, "reason": "cli_missing", "hint": str(e)},
                             ensure_ascii=False, indent=2))
        else:
            print(e)
        return _env.EXIT_CLI_MISSING

    try:
        if args.qr:
            res = _env.run_cli(["auth", "qrcode", args.qr, "--output", _env.QR_NAME], cli=cli)
            path = _env.os.path.abspath(_env.QR_NAME) if _env.os.path.exists(_env.QR_NAME) else None
            out = {"ok": bool(res["ok"] and path), "qr": path, "error": None if res["ok"] else _env.describe_error(res)}
            if args.json:
                print(json.dumps(out, ensure_ascii=False, indent=2))
            elif out["ok"]:
                print("二维码已生成：%s" % path)
            else:
                print("生成二维码失败：%s" % out["error"])
            return _env.EXIT_OK if out["ok"] else 2

        if args.complete:
            _env.login_complete(cli, args.complete)
            p = _env.probe(cli)
            if args.json:
                print(json.dumps({"ok": True, "probe": p}, ensure_ascii=False, indent=2))
            else:
                print("授权完成。")
                _print_check(p, False)
            return _env.EXIT_OK

        if args.login:
            info = _env.login_start(cli, domains=args.domain)
            step = "python scripts/ensure_env.py --complete %s" % info["device_code"]
            if args.json:
                print(json.dumps({"ok": True, **info, "next": step}, ensure_ascii=False, indent=2))
            else:
                print("1) 把下面链接原样发给用户（不要改、不要编码）：")
                print(info["url"])
                if info.get("qr"):
                    print("2) 二维码（URL 在前、图在后）：%s" % info["qr"])
                print("3) 用户确认已授权后，运行：")
                print("   " + step)
                print("   有效期 %s 秒。" % info.get("expires_in"))
            return _env.EXIT_OK

        # 默认/--check
        p = _env.probe(cli)
        _print_check(p, args.json)
        if args.json:
            pass
        if not p["user"]["available"]:
            return _env.EXIT_NEEDS_LOGIN
        if p["scopes"].get("ok") is False:
            return _env.EXIT_SCOPE_MISSING
        return _env.EXIT_OK

    except _env.NeedsLogin as e:
        print(e, file=sys.stderr)
        return _env.EXIT_NEEDS_LOGIN
    except _env.CliError as e:
        print("ERROR: %s" % e, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
