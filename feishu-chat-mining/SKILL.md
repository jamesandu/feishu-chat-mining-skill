---
name: feishu-chat-mining
description: Mine all Feishu group chats and p2p private messages within a time window from a target account, extract operational tacit knowledge, and merge into a bot KB. Use when the user asks to scrape Feishu chats for an agent KB, refresh a task library after chat collection, or mine an account's full conversation history for real workflow knowledge. Do not use for one-off chat reads or LLM-side summarization without first writing the message files.
---

# Feishu Chat Mining

**通用版**：给定一个目标飞书账号和时间范围，自动拉取该账号**全部群聊 + 全部真实人私聊**，按主题分片后让多 agent 提炼增量知识，最终合并进 bot 知识库或产出结构化的任务类型库。

适用场景（不限业务）：
- 为某业务团队（教务、运营、销售、客服、产品）的飞书问答机器人补知识库
- 定期刷新"任务类型库 + 真实口径 + 灰色地带 + 话术模板"
- 从聊天里找出 SOP 没写的真实执行方式、临时绕过、三方博弈
- 把"群聊口径 vs 私聊真相"的差异系统化

**前置条件**：
- 已安装 lark-cli 并 `lark-cli im +chat-list` 能用 `--as user`
- 知道**要以哪个账号身份**拉取（通常是该团队的 bot 账号或核心成员）
- 有 1~2 个**拍板人**身份（这两个人的私聊增量价值最大）

## Step 1 — 发现会话

```powershell
lark-cli im +chat-list --types=p2p,group --as user --format json --page-all --page-limit 100 | Out-File -Encoding utf8 all_chats.json
```

脚本会在 Step 2 的 `fetch_p2p.py` 里自动过滤掉机器人/助手/通知类会话，只保留真实人。

## Step 2 — 拉取消息

**群聊**（自动发现所有 group）：
```powershell
python scripts/fetch_groups.py --months 6 --outdir msgs
```

**全部真实人私聊**（默认过滤掉机器人/助手）：
```powershell
python scripts/fetch_p2p.py --months 6 --outdir p2p6m
```

**只抓核心拍板人**（更快、噪音更少）：编辑 `scripts/fetch_p2p.py` 顶部的 `CORE_PEOPLE` 列表，填入真实姓名后：
```powershell
python scripts/fetch_p2p.py --months 6 --outdir p2p6m --only-cores
```

所有脚本共用：
```
--months N           往前 N 个月（默认 6）
--outdir             输出目录
--as user|bot        身份（默认 user）
```

输出格式：`msgs/<chat_id>.json` 和 `p2p6m/<chat_id>.json`，以及 `p2p6m/_names.json`（chat_id → 姓名映射）。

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
    {"name": "A_主题X", "chat_keywords": ["拍板人A [私聊]", "主题X群"]},
    {"name": "B_主题Y", "chat_keywords": ["拍板人B [私聊]", "主题Y群", "群聊关键词"]}
  ]
}
```
然后：
```powershell
python scripts/split_by_theme.py merged.jsonl --config slices.json --outdir analysis
```

输出格式：每行 `[时间] 会话名｜发言人: 内容片段（换行已压成 /）`，方便 agent 读。

**分片原则**：
- 每个分片给一个 agent 读，避免重叠导致各说各话
- **核心拍板人单独一个分片**——一个人的私聊就能有 2000 条消息
- 群聊和同名的私聊**放到同一个分片**，agent 自然会对比"群聊口径 vs 私聊真相"

## Step 5 — 多 agent 提炼（关键环节）

并发上限 5，超过 5 个分片分两批。每个 agent 的 prompt 必须包含：

1. **输入文件绝对路径** + 行数估计
2. **明确的输出结构**（5~6 个 section）
3. **只写增量**："已有 SOP 文档里已有的不要重复，只写这个分片独有的内容"
4. **每条标注来源**（日期 + 会话名）
5. **重点问题**："群聊公开口径 vs 私聊实际做法的差异必须显式列出来"

不要让 agent 读原始 jsonl——会在格式转换上浪费大量 token。给 `.txt` 行格式。

## Step 6 — 增量合并进知识库

patch 文件追加到对应 KB 文档末尾：
```powershell
Add-Content -Path "kb\对应文档.md" -Value "`n`n---`n`n## 附录：增量提炼`n`n$patch_text"
```

同时更新 bot/app.py 的关键词路由，让新文档能被检索到。

## Step 7 — 部署与验证

至少测两条端到端问题：
- 命中**新文档关键词**：验证 bot 返回了私聊独有的灰色地带答案
- 命中**旧文档关键词**：验证 bot 还能正常返回之前的公开 SOP

## 常见坑

| # | 问题 | 处理 |
|---|---|---|
| 1 | **私聊量 >> 群聊量** | 强依赖内部协作的团队，私聊是群聊的 2~3 倍，而且是真实口径 |
| 2 | lark-cli `--format ndjson` 在 Windows 中文路径下报 "unsafe output path" | 改用 `--format json --offset N` 分页 |
| 3 | p2p 会话名里有"助手/机器人/ABI"等系统通知 | 已在 `NOISE_KEYWORDS` 里自动过滤 |
| 4 | page-limit 不够 | 6 个月至少 `--page-limit 25`；40 页以上才要 50+ |
| 5 | agent 把公开 SOP 又抄一遍 | prompt 里必须说"只做增量，不要重复已知内容" |
| 6 | 拍板人私聊价值最高 | 单独分片，让 agent 专注读——这比混合分片信息密度大 5 倍 |

## 脱敏规则（上 GitHub 前必看）

上传前必须**扫描和清理**，否则泄露内部信息：

| 必须清理 | 原因 | 扫描关键词 |
|---|---|---|
| 真实姓名列表（哪怕 1 个人） | 内部团队结构泄露 | 任何非通用的中文人名 |
| chat_id / open_id | 关联到具体人员/群 | 系统生成的长串 ID（不以 `oc`/`ou` 等固定前缀判断，以长度 ≥ 20 为准） |
| IP 地址、内部域名 | 基础设施信息泄露 | 任何 IPv4 地址、公司自有域名、内网地址、localhost 以外的私有网段 |
| dashboard id、rid、内部系统链接 | 内部系统入口泄露 | 系统看板编号、审批链接、内部工具 URL |
| 完整对话消息 | **不上传原始消息** | 只传脚本和 SKILL.md |

**清理后的文件**：只有 4 个脚本 + 1 个 SKILL.md，不含任何内部信息。CORE_PEOPLE 列表是占位符，用户自己填。

## 脚本清单

| 文件 | 作用 |
|---|---|
| `scripts/fetch_groups.py` | 发现群聊 + 拉取消息 |
| `scripts/fetch_p2p.py` | 发现 p2p + 过滤机器人 + 拉取（支持 `--only-cores`） |
| `scripts/merge_all.py` | 合并群聊+私聊+去重 → jsonl |
| `scripts/split_by_theme.py` | 按分片配置或交互式切成 .txt |

所有脚本都是**参数驱动**的，不用改代码就能换时间范围、换目标账号、换拍板人列表。

## 典型输出

| 产出 | 说明 |
|---|---|
| `merged.jsonl` | 去重后的全量消息（15k+ 条级别） |
| `analysis/*.txt` | 按主题分片的 .txt 给 agent 读 |
| `analysis/patch_*.md` | 每个 agent 输出的增量提炼 |
| `kb/*.md` | 合并 patch 后的最终知识库 |
