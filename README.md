# feishu-chat-mining-skill

把飞书里一个账号的**群聊 + 真实人私聊**按时间窗口拉下来，分片、提炼成可复用的业务知识（任务类型库、真实口径、话术模板、灰色地带），最后合并进 bot 知识库。

适用于：给团队问答机器人补知识、定期刷新"真实做法"、找出 SOP 里没写的执行细节。

## 它不绑定任何人

仓库里没有姓名、open_id、app_id 或 token。**挖谁的聊天取决于 lark-cli 当前登录的 user 身份**：

- 谁登录，就挖谁；
- 换人用 = 让那个人自己扫码登录一次，不用改代码；
- 想读别人的聊天，只能由那个人授权（他自己的登录态）。`--as user` 读到的是 token 持有者可见的消息，不存在"任意人"模式。

## 依赖

1. **lark-cli**（飞书官方 CLI，MIT）。任选一种方式获得：
   - 装了 **Trae**：启用「飞书」插件
   - 装了 **WorkBuddy**：装「飞书」连接器
   - 都没有：`npx skills add larksuite/cli -g -y`（需要 Node）
   - 已装但不在 PATH：设 `LARK_CLI_BIN` 指向可执行文件
2. **Python 3.9+**（只用标准库）
3. 一个**能登录飞书**的账号（要在手机/浏览器里确认授权）

## 三步跑起来

```powershell
cd feishu-chat-mining

# 1. 体检：CLI 在不在、当前登录的是谁、权限够不够
python scripts/ensure_env.py --check

# 2. 若提示未登录：发起授权，把链接/二维码发给操作人，对方确认后收尾
python scripts/ensure_env.py --login
python scripts/ensure_env.py --complete <device_code>

# 3. 拉数据 → 合并 → 分片
python scripts/fetch_groups.py --months 6 --outdir msgs
python scripts/fetch_p2p.py    --months 6 --outdir p2p6m
python scripts/merge_all.py    --groups msgs --p2p p2p6m --out merged.jsonl
python scripts/split_by_theme.py merged.jsonl --interactive --outdir analysis
```

然后把 `analysis/*.txt` 分给多个 agent 读，每个产出 `patch_*.md`，再合并进知识库。

## 退出码（判断是否真的成功）

| 退出码 | 含义 |
|---|---|
| 0 | 成功 |
| 2 | 参数或调用错误 |
| 3 | 需要登录 |
| 4 | 找不到 lark-cli |
| 5 | **一条数据都没拉到**（不是成功！） |
| 6 | 已登录但权限不足 |

旧版最危险的坑是"空成功"：lark-cli 报错时脚本写了个空 JSON 还返回 0，下游全静默。新版所有调用都按 `ok == true` 判定，0 条数据直接以退出码 5 结束。

## 隐私

- 拉下来的数据落在 `msgs/`、`p2p6m/`、`analysis/`、`merged.jsonl`，已在 `.gitignore`
- 分享或上传前请清理真实姓名、chat_id/open_id、内网域名等信息
- 登录态属于操作者本人，这个仓库不含任何凭据

## 目录

```
AGENTS.md                     agent 通用入口（7 步流程 + 常见坑）
CHANGES.md                    相对旧版的改动
feishu-chat-mining/
├── SKILL.md                  skill 定义（Step 0 环境自举 + 6 步流程）
└── scripts/
    ├── ensure_env.py         体检 / 登录 / 二维码
    ├── _env.py               共享：CLI 定位、身份判定、scope 校验
    ├── fetch_groups.py       群聊
    ├── fetch_p2p.py          私聊
    ├── merge_all.py          合并去重
    └── split_by_theme.py     分片
```

## License

脚本随仓库分发；lark-cli 为飞书官方工具（MIT），本仓库不重新分发其二进制。
