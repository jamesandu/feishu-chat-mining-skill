# -*- coding: utf-8 -*-
"""把本地 skill 目录同步到 GitHub（Git Data API，一次 commit，原子提交）。

为什么不用 git：
  本机没有安装 git，但这个环境里 Python 能直连 api.github.com。
  走 Git Data API：blob → tree(base_tree) → commit → 更新 ref，一步到位。

用法：
  python tools/sync_to_github.py --check                      # 只验证 token 是否可用
  python tools/sync_to_github.py --dry-run                    # 只打印将要提交的文件
  python tools/sync_to_github.py                              # 真正推送

凭据：
  默认从 D:\\ReAct Agent\\.gh_token 读取（单行纯文本，脚本不会打印它）。
  也可用环境变量 GH_TOKEN。

退出码：0 成功 / 2 参数或网络错误 / 3 token 无效 / 4 远端冲突
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import sys
import urllib.error
import urllib.request

API = "https://api.github.com"
DEFAULT_TOKEN_FILE = r"D:\ReAct Agent\.gh_token"
SKIP_DIRS = {".git", ".tmp_orig", "__pycache__", "msgs", "p2p6m", "analysis",
             "node_modules", ".venv", "venv", ".idea", ".vscode"}
SKIP_NAMES = {"merged.jsonl", "_names.json", "qr-login.png", "slices.json"}
SKIP_SUFFIX = (".jsonl", ".pyc", ".log")


class ApiError(RuntimeError):
    def __init__(self, status, body):
        self.status = status
        msg = body
        try:
            obj = json.loads(body)
            msg = obj.get("message", body)
        except Exception:
            pass
        super().__init__("HTTP %s: %s" % (status, msg))


def read_token(path):
    tok = os.environ.get("GH_TOKEN", "").strip()
    if tok:
        return tok
    if not os.path.isfile(path):
        raise SystemExit("找不到 token 文件：%s\n"
                         "把 GitHub PAT 单行写进这个文件（不要加引号），或设 GH_TOKEN。" % path)
    with open(path, encoding="utf-8-sig") as f:
        tok = f.read().strip()
    if not tok:
        raise SystemExit("token 文件是空的：%s" % path)
    return tok


class GH:
    def __init__(self, token):
        self.token = token

    def _req(self, method, path, payload=None):
        url = API + path if path.startswith("/") else path
        data = None
        headers = {
            "Authorization": "Bearer " + self.token,
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "dsh-feishu-skill-sync",
        }
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                raw = r.read()
                return r.status, (json.loads(raw) if raw else {})
        except urllib.error.HTTPError as e:
            raise ApiError(e.code, e.read().decode("utf-8", "replace")) from e
        except urllib.error.URLError as e:
            raise SystemExit("网络错误：%s（检查是否被代理/防火墙挡住）" % e) from e

    def get(self, path):
        return self._req("GET", path)[1]

    def post(self, path, payload):
        return self._req("POST", path, payload)[1]

    def patch(self, path, payload):
        return self._req("PATCH", path, payload)[1]


def collect_files(src):
    out = []
    for root, dirs, files in os.walk(src):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
        for name in sorted(files):
            if name in SKIP_NAMES or name.endswith(SKIP_SUFFIX):
                continue
            full = os.path.join(root, name)
            rel = os.path.relpath(full, src).replace("\\", "/")
            out.append((rel, full))
    return sorted(out)


def check_token(gh):
    user = gh.get("/user")
    print("token 属于：%s (id=%s)" % (user.get("login"), user.get("id")))
    return user


def main():
    ap = argparse.ArgumentParser(description="同步 skill 到 GitHub")
    ap.add_argument("--repo", default="jamesandu/feishu-chat-mining-skill")
    ap.add_argument("--branch", default="main")
    ap.add_argument("--src", default=os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
    ap.add_argument("--token-file", default=DEFAULT_TOKEN_FILE)
    ap.add_argument("--message",
                    default="rewrite: add Step 0 env bootstrap + fail loudly on empty data\n\n"
                            "- new: ensure_env.py / _env.py (locate lark-cli, device-flow login, scope check)\n"
                            "- fix: empty success -> exit code 5; judge by ok==true\n"
                            "- docs: identity model, sandbox/bot caveats, .gitignore")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--check", action="store_true", help="只验证 token")
    args = ap.parse_args()

    if args.dry_run:
        files = collect_files(args.src)
        if not files:
            raise SystemExit("没有找到要上传的文件：%s" % args.src)
        total = sum(os.path.getsize(f) for _, f in files)
        print("待上传 %s 个文件，共 %.1f KB：" % (len(files), total / 1024))
        for rel, full in files:
            print("  %7d  %s" % (os.path.getsize(full), rel))
        print("\n[dry-run] 未推送。")
        return 0

    gh = GH(read_token(args.token_file))
    user = check_token(gh)
    if args.check:
        repo = gh.get("/repos/" + args.repo)
        print("仓库可访问：%s  default_branch=%s  private=%s"
              % (repo["full_name"], repo["default_branch"], repo["private"]))
        print("dry-run 可用；加 --dry-run 看文件清单，去掉则真正推送。")
        return 0

    files = collect_files(args.src)
    if not files:
        raise SystemExit("没有找到要上传的文件：%s" % args.src)
    total = sum(os.path.getsize(f) for _, f in files)
    print("待上传 %s 个文件，共 %.1f KB：" % (len(files), total / 1024))
    for rel, full in files:
        print("  %7d  %s" % (os.path.getsize(full), rel))

    # 1) 远端当前状态
    ref = gh.get("/repos/%s/git/ref/heads/%s" % (args.repo, args.branch))
    base_commit = ref["object"]["sha"]
    commit = gh.get("/repos/%s/git/commits/%s" % (args.repo, base_commit))
    print("base commit %s (tree %s)" % (base_commit[:10], commit["tree"]["sha"][:10]))

    # 2) 逐个建 blob
    entries = []
    for rel, full in files:
        with open(full, "rb") as f:
            content = base64.b64encode(f.read()).decode("ascii")
        blob = gh.post("/repos/%s/git/blobs" % args.repo,
                       {"content": content, "encoding": "base64"})
        entries.append({"path": rel, "mode": "100644", "type": "blob", "sha": blob["sha"]})
        print("  blob %s  %s" % (blob["sha"][:10], rel))

    # 3) 新 tree（base_tree 保留我们没覆盖的文件）
    tree = gh.post("/repos/%s/git/trees" % args.repo,
                   {"base_tree": commit["tree"]["sha"], "tree": entries})
    print("new tree %s" % tree["sha"][:10])

    # 4) commit
    author = {"name": user.get("name") or user.get("login"),
              "email": "%s+%s@users.noreply.github.com" % (user.get("id"), user.get("login"))}
    new_commit = gh.post("/repos/%s/git/commits" % args.repo,
                         {"message": args.message, "tree": tree["sha"],
                          "parents": [base_commit], "author": author})
    print("new commit %s" % new_commit["sha"])

    # 5) 更新分支（非 force，冲突就报错）
    try:
        gh.patch("/repos/%s/git/refs/heads/%s" % (args.repo, args.branch),
                 {"sha": new_commit["sha"], "force": False})
    except ApiError as e:
        if e.status in (409, 422):
            print("冲突：远端分支已前进，未推送。%s" % e, file=sys.stderr)
            return 4
        raise

    print("\n已推送：https://github.com/%s/commit/%s" % (args.repo, new_commit["sha"]))
    print("仓库：https://github.com/%s/tree/%s" % (args.repo, args.branch))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except ApiError as e:
        if e.status in (401, 403):
            print("token 无权执行该操作：%s\n"
                  "确认 token 的 Repository access 包含 %s，权限 Contents=Read and write。"
                  % (e, "jamesandu/feishu-chat-mining-skill"), file=sys.stderr)
            sys.exit(3)
        print("ERROR: %s" % e, file=sys.stderr)
        sys.exit(2)
