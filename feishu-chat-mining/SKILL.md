---
name: feishu-chat-mining
description: Mine all Feishu group chats and p2p private messages within a time window from a target account, extract operational tacit knowledge, and merge into a bot KB. Use when the user asks to scrape Feishu chats for an agent KB, refresh a task library after chat collection, or mine an account's full conversation history for real workflow knowledge. Self-bootstraps lark-cli: locates the binary, checks/establishes the logged-in identity via device-flow QR login, verifies scopes, and fails loudly when no data was pulled. Do not use for one-off chat reads or LLM-side summarization without first writing the message files.
---

# Feishu Chat Mining

**通用版**：给定一个目标飞书账号和时间范围，自动拉取该账号**全部群聊 + 全部真实人私聊**，按主题分片后让多 agent 提炼增量知识，最终合并进 bot 知识库或产出结构化的任务类型库。

适用场景（不限业务、不限平台）：
- 为某业务团队（教务、运营、销售、客服、产品）的飞书问答机器人补知识库
- 定期刷新"任务类型库 + 真实口径 + 灰色地带 + 话术模板"
- 从聊天里找出 SOP 没写的真实执行方式、临时绕过、三方博弈
- 把"群聊口径 vs 私聊真相"的差异系统化

## 身份模型（先读这段，它决定这个 skill 能不能跑）

这个 skill **不绑定任何具体的人**。仓库里没有姓名、open_id、app_id、token。

真正决定"挖谁的聊天"的是 **lark-cli 当前登录的 user 身份**：

- 谁登录，就挖谁的群聊和私聊；
- 换一台机器、换一个账号，只要在**新机器上用目标账号完成登录**，skill 就能跑；
- 想挖别人的聊天 = 让那个人授权（他自己扫码登录，或把他的 lark-cli 登录态给你）。**没有绕过路径**——`--as user` 读到的是 token 所属用户可见的消息，不是"任何人"的消息。

所以正确顺序永远是：**先确认身份 → 再拉数据**（Step 0）。

## 前置条件

硬条件只有两条：

1. 本机有 `lark-cli`（PATH / WorkBuddy / Trae 插件 / `LARK_CLI_BIN` 任一路径，脚本会自动找）
2. 该 `lark-cli` 能用 **user 身份**调通 `im` 域（登录态可能是别人的，Step 0 会告诉你到底是谁）

软条件：

3. 知道这个账号属于哪个团队（决定切片方式和"哪些群值得挖"）
4. （可选）想只抓少数人的私聊，准备 1~2 个姓名；不填默认抓全部真实人——通常不用填

## Step 0 — 环境自举（必须先跑）

```powershell
cd feishu-chat-mining
python scripts/ensure_env.py --check
```

退出码直接对应下一步动作：

| 退出码 | 含义 | 下一步 |
|---|---|---|
| 0 | CLI + user 身份 + scope 全就绪 | 直接进 Step 1 |
| 3 | 有 CLI，但 user 身份不可用 | 走下面的扫码登录 |
| 4 | 找不到 lark-cli | 按提示安装（WorkBuddy 飞书连接器 / Trae 飞书插件 / `npx skills add larksuite/cli -g -y`） |
| 6 | 已登录但 scope 不够 | 重新 `--login` 增量补 `im` scope |

### 扫码登录（device-flow，分两轮）

**第一轮**：发起授权，把链接和二维码发给用户。

```powershell
python scripts/ensure_env.py --login
# 机器可读版：python scripts/ensure_env.py --login --json
```

输出里包含 `verification_url`、二维码文件 `qr-login.png` 和 `device_code`。把 **URL 原样**（不要改动、不要重新编码）发给用户，再附图。数字 `expires_in` 是有效期（默认 600 秒）。

**第二轮**：用户确认已在飞书里点过"同意"后，收尾。

```powershell
python scripts/ensure_env.py --complete <device_code>
```

**所有脚本共用参数**：

```
--months N     往前 N 个月（默认 6）
--start/--end  显式指定起止时间（ISO 8601，覆盖 --months）
--outdir       输出目录
--as user|bot  身份（默认 user；bot 只能读 bot 已加入的群，读不到任何私聊）
```

## Step 1 — 发现会话

脚本内部会自动发现，无需手工跑；要手工看：

```powershell
lark-cli im +chat-list --types=p2p,group --as user --format json --page-all --page-limit 100
```

## Step 2 — 拉取消息

**群聊**（自动发现所有 group）：

```powershell
python scripts/fetch_groups.py --months 6 --outdir msgs
```

**全部真实人私聊**（自动过滤机器人/助手/通知）：

```powershell
python scripts/fetch_p2p.py --months 6 --outdir p2p6m
```

**只抓指定的人**（可选，省时间）：

```powershell
python scripts/fetch_p2p.py --months 6 --outdir p2p6m --cores "张三,李四" --only-cores
```

## Step 3 — 合并与去重

```powershell
python scripts/merge_all.py --groups msgs --p2p p2p6m --out merged.jsonl
```

输出字段：`chat_id / chat_name / source(group|p2p) / create_time / sender_name / content / msg_type`

脚本会自动打印 TOP 20 chat，方便判断应该怎么分片。

## Step 4 — 按主题/角色分片

**交互式**（给 agent 看 TOP 30 chat 后直接输入分片关键词）：

```powershell
python scripts/split_by_theme.py merged.jsonl --interactive --outdir analysis
```

**配置文件**（下次复用）：写一个 `slices.json`：

```json
{
  "slices": [
    {"name": "A_主题X", "chat_keywords": ["张三 [私聊]", "主题X群"]},
    {"name": "B_主题Y", "chat_keywords": ["李四 [私聊]", "主题Y群"]}
  ]
}
```

然后：

```powershell
python scripts/split_by_theme.py merged.jsonl --config slices.json --outdir analysis
```

**分片原则**：
- 每个分片给一个 agent 读，避免重叠导致各说各话
- **私聊量大的一个人单独一个分片**——有人一个人就有 2000 条消息，按量拆，不按职级拆
- 群聊和同名的私聊**放到同一个分片**，agent 自然会对比"群聊口径 vs 私聊真相"

## Step 5 — 多 agent 提炼

并发上限 5，超过 5 个分片分两批。每个 agent 的 prompt 必须包含：

1. **输入文件绝对路径** + 行数估计
2. **明确的输出结构**，固定六块：任务清单（会遇到哪些事+怎么判定）/ 实际话术（原话）/ 规则空白（SOP 没写或打架的地方实际怎么办）/ 已知坑（会出错要绕开的地方）/ 分工边界（几方各管到哪）/ 来源（日期+会话名）
3. **只写增量**："已有 SOP 文档里已有的不要重复，只写这个分片独有的内容"
4. **每条标注来源**（日期 + 会话名）
5. **重点问题**："群聊公开口径 vs 私聊实际做法的差异必须显式列出来"

## Step 6 — 增量合并进知识库

patch 文件追加到对应 KB 文档末尾，同时更新 bot 的关键词路由。

## 常见坑

| # | 问题 | 处理 |
|---|---|---|
| 1 | **私聊量 >> 群聊量** | 强依赖内部协作的团队，私聊是群聊的 2~3 倍，而且是真实口径 |
| 2 | 拉完 0 条却显示成功 | 新版已杜绝：0 条 → 退出码 5；一切以 `ok == true` 判定，不看 `code == 0` |
| 3 | p2p 会话名里有"助手/机器人"等系统通知 | 已在 `NOISE_KEYWORDS` 里自动过滤，`--all` 可关闭过滤 |
| 4 | page-limit 不够 | 6 个月至少 `--page-limit 25` |
| 5 | agent 把公开 SOP 又抄一遍 | prompt 里必须说"只做增量，不要重复已知内容" |
| 6 | 在受限沙箱 / 无桌面会话里跑 | 会报 `failed to acquire key storage lock`：lark-cli 需要正常桌面会话的 keystore，换普通终端跑 |
| 7 | 用 `--as bot` 拉私聊 | 拿不到任何私聊（空成功，不报错），私聊必须 `--as user` |

## 脚本清单

| 文件 | 作用 |
|---|---|
| `scripts/ensure_env.py` | 环境自举：体检 / 发起登录 / 收尾 / 生成二维码 |
| `scripts/_env.py` | 共享：定位 CLI、判定身份、device-flow、scope 校验、信封解析 |
| `scripts/fetch_groups.py` | 发现群聊 + 拉取消息 |
| `scripts/fetch_p2p.py` | 发现 p2p + 过滤机器人 + 拉取（支持 `--only-cores`） |
| `scripts/merge_all.py` | 合并群聊+私聊+去重 → jsonl |
| `scripts/split_by_theme.py` | 按分片配置或交互式切成 .txt |

## 隐私边界

- 拉下来的 `msgs/`、`p2p6m/`、`analysis/`、`merged.jsonl` 全部在 `.gitignore` 里，**不要提交**
- 上 GitHub / 分享前清理：真实姓名、chat_id / open_id、IP / 内网域名、内部系统链接
- 登录态属于操作者本人：别人拿到这个 skill 也只能读**他自己**可见的聊天
