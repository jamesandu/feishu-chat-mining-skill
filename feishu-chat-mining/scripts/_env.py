# -*- coding: utf-8 -*-
"""lark-cli 环境自举（共享模块）。

职责：
  1. 找到 lark-cli（PATH / WorkBuddy / Trae / LARK_CLI_BIN）
  2. 判断 user 身份是否可用（auth status）
  3. 发起 device-flow 登录（--no-wait）+ 生成二维码
  4. 校验 scope（auth check）
  5. 统一解析 lark-cli 的 JSON 信封

lark-cli 输出契约（来自官方 lark-shared skill）：
  成功 -> stdout {"ok": true, "identity": "user", "data": {...}, "meta": {...}}，退出码 0
  失败 -> stderr {"ok": false, "error": {"type","subtype","code","message","hint","missing_scopes"}}
判断成功只看 ok == true 或退出码 0；不要看 code == 0。
例外：`auth login --no-wait --json` 返回的是顶层对象（device_code / verification_url），无 ok 字段。
"""
from __future__ import annotations

import glob
import json
import os
import shutil
import subprocess

EXIT_OK = 0
EXIT_NEEDS_LOGIN = 3
EXIT_CLI_MISSING = 4
EXIT_NO_DATA = 5
EXIT_SCOPE_MISSING = 6

DEFAULT_DOMAINS = "im,contact"
CORE_SCOPES = (
    "im:message.p2p_msg:get_as_user",
    "im:message.group_msg:get_as_user",
    "im:chat:read",
    "im:message:readonly",
)
QR_NAME = "qr-login.png"

_NOISE_ENV = {
    "LARKSUITE_CLI_NO_UPDATE_NOTIFIER": "1",
    "LARKSUITE_CLI_NO_SKILLS_NOTIFIER": "1",
}

INSTALL_HINT = """找不到 lark-cli。按顺序任选其一：
  1) 已有 Trae：安装/启用「飞书」插件（@trae-plugins/lark）
  2) 已有 WorkBuddy：安装「飞书」连接器（官方市场）
  3) 官方公开安装（需要 Node）：npx skills add larksuite/cli -g -y
  4) 已安装但不在 PATH：设置环境变量 LARK_CLI_BIN 指向可执行文件

已探测位置：
  - PATH 中的 lark-cli / lark-cli.cmd / lark-cli.exe
  - %USERPROFILE%\\.workbuddy\\binaries\\node\\cli-connector-packages\\...
  - %USERPROFILE%\\.trae-cn\\plugins\\*\\lark\\*\\bin\\lark-cli.exe
"""


class CliMissing(RuntimeError):
    """本机找不到 lark-cli。"""


class NeedsLogin(RuntimeError):
    """user 身份不可用，需要走 device-flow 授权。"""

    def __init__(self, message, url=None, device_code=None, qr=None, expires_in=None):
        super().__init__(message)
        self.url = url
        self.device_code = device_code
        self.qr = qr
        self.expires_in = expires_in


class CliError(RuntimeError):
    """lark-cli 调用失败（业务错误 / 权限 / 网络）。"""


def _candidates():
    home = os.path.expanduser("~")
    out = []

    env_bin = os.environ.get("LARK_CLI_BIN")
    if env_bin:
        out.append(env_bin)

    for name in ("lark-cli", "lark-cli.cmd", "lark-cli.exe"):
        p = shutil.which(name)
        if p:
            out.append(p)

    wb = os.path.join(home, ".workbuddy", "binaries", "node", "cli-connector-packages")
    out += [
        os.path.join(wb, "node_modules", "@larksuite", "cli", "bin", "lark-cli.exe"),
        os.path.join(wb, "node_modules", "@larksuite", "cli", "bin", "lark-cli"),
        os.path.join(wb, "lark-cli.cmd"),
        os.path.join(wb, "lark-cli"),
    ]

    for pat in (
        ".trae-cn/plugins/*/lark/*/bin/lark-cli.exe",
        ".trae-cn/plugins/*/lark/*/bin/lark-cli",
        ".trae/plugins/*/lark/*/bin/lark-cli",
    ):
        found = glob.glob(os.path.join(home, pat))
        found.sort(key=lambda p: os.path.getmtime(p) if os.path.exists(p) else 0, reverse=True)
        out += found

    seen, uniq = set(), []
    for p in out:
        if not p or not os.path.isfile(p):
            continue
        key = os.path.normcase(os.path.abspath(p))
        if key in seen:
            continue
        seen.add(key)
        uniq.append(p)
    return uniq


_CLI_CACHE = None


def find_cli(force=False):
    """返回 lark-cli 可执行文件路径；找不到抛 CliMissing（带安装指引）。"""
    global _CLI_CACHE
    if _CLI_CACHE and not force and os.path.isfile(_CLI_CACHE):
        return _CLI_CACHE
    cands = _candidates()
    if not cands:
        raise CliMissing(INSTALL_HINT)
    _CLI_CACHE = cands[0]
    return _CLI_CACHE


def _argv(cli, args):
    """Windows 下 .cmd/.bat 必须经 cmd.exe。

    直接传 ["cmd","/c", cli] 时，只要安装路径带空格（WorkBuddy/Trae 都可能），
    cmd 会把 "D:\\ReAct" 当成命令名。用 cmd /c ""prog" args" 的双引号形式，
    并且整行以字符串交给 subprocess（Windows 会原样传给 CreateProcess）。
    """
    if os.name == "nt" and cli.lower().endswith((".cmd", ".bat")):
        inner = " ".join('"' + str(a).replace('"', '""') + '"' for a in args)
        return 'cmd /c ""%s" %s"' % (cli, inner)
    return [cli] + list(args)


def _loads(text):
    if not text:
        return None
    t = text.strip()
    if not t:
        return None
    try:
        return json.loads(t)
    except Exception:
        pass
    i, j = t.find("{"), t.rfind("}")
    if i >= 0 and j > i:
        try:
            return json.loads(t[i:j + 1])
        except Exception:
            return None
    return None


def run_cli(args, cli=None, timeout=180, cwd=None, extra_env=None):
    """调用 lark-cli，返回统一结构。

    {"ok", "returncode", "identity", "data", "error", "json", "stdout", "stderr"}
    """
    cli = cli or find_cli()
    env = os.environ.copy()
    env.update(_NOISE_ENV)
    if extra_env:
        env.update(extra_env)
    argv = _argv(cli, args)
    try:
        p = subprocess.run(
            argv, capture_output=True, text=True, encoding="utf-8",
            errors="replace", timeout=timeout, env=env, cwd=cwd,
        )
    except FileNotFoundError as e:
        raise CliMissing(INSTALL_HINT) from e
    except subprocess.TimeoutExpired as e:
        raise CliError("lark-cli 超时（%ss）：%s" % (timeout, " ".join(map(str, args[:3])))) from e

    stdout, stderr = p.stdout or "", p.stderr or ""
    obj = _loads(stdout) or _loads(stderr)
    if isinstance(obj, dict) and "ok" in obj:
        ok = bool(obj.get("ok"))
    else:
        ok = (p.returncode == 0)

    return {
        "ok": ok,
        "returncode": p.returncode,
        "identity": obj.get("identity") if isinstance(obj, dict) else None,
        "data": obj.get("data") if isinstance(obj, dict) else None,
        "error": obj.get("error") if isinstance(obj, dict) else None,
        "json": obj,
        "stdout": stdout,
        "stderr": stderr,
    }


def snippet(res, n=400):
    txt = (res.get("stderr") or "").strip() or (res.get("stdout") or "").strip()
    txt = txt.replace("\r", "").replace("\n", " ")
    return txt[:n]


def describe_error(res):
    err = res.get("error") or {}
    parts = []
    if err.get("type") or err.get("subtype"):
        parts.append("[%s/%s]" % (err.get("type"), err.get("subtype")))
    if err.get("message"):
        parts.append(str(err["message"]).strip())
    if err.get("hint"):
        parts.append("hint: " + str(err["hint"]).strip())
    if err.get("missing_scopes"):
        parts.append("missing_scopes: " + ", ".join(map(str, err["missing_scopes"])))
    txt = " ".join(p for p in parts if p).strip()
    return txt or snippet(res) or ("exit=%s" % res.get("returncode"))


def version(cli=None):
    cli = cli or find_cli()
    res = run_cli(["--version"], cli=cli, timeout=30)
    txt = (res.get("stdout") or "").strip()
    return txt.split()[-1] if txt else "unknown"


def whoami(cli=None):
    cli = cli or find_cli()
    res = run_cli(["whoami"], cli=cli, timeout=60)
    return res.get("json") if isinstance(res.get("json"), dict) else {}


def auth_status(cli=None, verify=True):
    """auth status --json --verify；--verify 失败时退回不带 verify 的版本。"""
    cli = cli or find_cli()
    args = ["auth", "status", "--json"] + (["--verify"] if verify else [])
    res = run_cli(args, cli=cli, timeout=90)
    if not res["ok"] and verify:
        res = run_cli(["auth", "status", "--json"], cli=cli, timeout=60)
    obj = res.get("json")
    return obj if isinstance(obj, dict) else {"_error": describe_error(res)}


def user_identity(status):
    ident = {}
    if isinstance(status, dict):
        ident = ((status.get("identities") or {}).get("user") or {})
    st = str(ident.get("status") or "").lower()
    ready = bool(ident.get("available")) or st in ("ready", "valid", "ok", "active")
    return ident, ready


def check_scopes(cli=None, scopes=CORE_SCOPES):
    cli = cli or find_cli()
    res = run_cli(["auth", "check", "--scope", " ".join(scopes), "--json"], cli=cli, timeout=60)
    obj = res.get("json") if isinstance(res.get("json"), dict) else {}
    if "missing" in obj:
        missing = obj.get("missing") or []
        return {"checked": True, "missing": missing, "granted": obj.get("granted") or [],
                "ok": not missing}
    st = auth_status(cli, verify=False)
    ident, _ = user_identity(st)
    scope_txt = " " + str(ident.get("scope") or "") + " "
    missing = [s for s in scopes if s not in scope_txt]
    return {"checked": False, "missing": missing, "granted": [], "ok": not missing}


def login_start(cli=None, domains=DEFAULT_DOMAINS):
    """发起 device-flow，立即返回（不阻塞）。返回 url / device_code / qr / expires_in。"""
    cli = cli or find_cli()
    res = run_cli(["auth", "login", "--domain", domains, "--no-wait", "--json"],
                  cli=cli, timeout=120)
    obj = res.get("json") if isinstance(res.get("json"), dict) else {}
    url = obj.get("verification_url") or obj.get("verification_uri_complete")
    code = obj.get("device_code")
    if not url or not code:
        raise CliError("发起 device-flow 授权失败：" + describe_error(res))
    qr_path = None
    q = run_cli(["auth", "qrcode", url, "--output", QR_NAME], cli=cli, timeout=60)
    if q["ok"] and os.path.exists(QR_NAME):
        qr_path = os.path.abspath(QR_NAME)
    return {"url": url, "device_code": code, "qr": qr_path,
            "expires_in": obj.get("expires_in")}


def login_complete(cli=None, device_code=None):
    if not device_code:
        raise CliError("缺少 device_code")
    cli = cli or find_cli()
    res = run_cli(["auth", "login", "--device-code", device_code], cli=cli, timeout=180)
    if not res["ok"]:
        raise CliError("完成授权失败：" + describe_error(res))
    return res


def ensure_user(cli=None, auto_login=False, domains=DEFAULT_DOMAINS):
    """确认 user 身份可用；不可用时抛 NeedsLogin（auto_login=True 会顺便发起授权）。"""
    cli = cli or find_cli()
    st = auth_status(cli)
    ident, ready = user_identity(st)
    if ready:
        return st
    detail = "user 身份不可用：status=%s token=%s user=%s" % (
        ident.get("status"), ident.get("tokenStatus"), ident.get("userName") or "?")
    if auto_login:
        info = login_start(cli, domains=domains)
        raise NeedsLogin(detail + "\n已发起授权，请把链接/二维码发给用户。", **info)
    raise NeedsLogin(detail + "\n先运行：python scripts/ensure_env.py --login")


def probe(cli=None, as_mode="user"):
    """完整体检，给 ensure_env.py 用。"""
    cli = cli or find_cli()
    st = auth_status(cli)
    ident, ready = user_identity(st)
    sc = check_scopes(cli) if ready else {"checked": False, "missing": [], "granted": [],
                                          "ok": None}
    bot = {}
    if isinstance(st, dict):
        bot = (st.get("identities") or {}).get("bot") or {}
    return {
        "cli": cli,
        "version": version(cli),
        "as": as_mode,
        "user": {
            "name": ident.get("userName"),
            "open_id": ident.get("openId"),
            "status": ident.get("status"),
            "token_status": ident.get("tokenStatus"),
            "available": ready,
        },
        "bot": bot.get("status"),
        "scopes": sc,
        "ready": bool(ready and sc.get("ok") is not False),
    }
