
---
name: feishu-chat-mining
description: Mine all Feishu group chats and p2p private messages within a time window from a target account, extract operational tacit knowledge, and merge into a bot KB. Use when the user asks to scrape Feishu chats for an agent KB, refresh a task library after chat collection, or mine an account's full conversation history for real workflow knowledge. Do not use for one-off chat reads or LLM-side summarization without first writing the message files.
---

# Feishu Chat Mining

**通用版**：给定一个目标飞书账号和时间范围，自动拉取该账号**全部群聊 + 全部真实人私聊**，按主题分片后让多 agent 提炼增量知识，最终合并进 bot 知识库或产出结构化的任务类型库。

适用场景（不限业务、不限平台）：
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

**分片原则**：
- 每个分片给一个 agent 读，避免重叠导致各说各话
- **核心拍板人单独一个分片**——一个人的私聊就能有 2000 条消息
- 群聊和同名的私聊**放到同一个分片**，agent 自然会对比"群聊口径 vs 私聊真相"

## Step 5 — 多 agent 提炼

并发上限 5，超过 5 个分片分两批。每个 agent 的 prompt 必须包含：

1. **输入文件绝对路径** + 行数估计
2. **明确的输出结构**（5~6 个 section）
3. **只写增量**："已有 SOP 文档里已有的不要重复，只写这个分片独有的内容"
4. **每条标注来源**（日期 + 会话名）
5. **重点问题**："群聊公开口径 vs 私聊实际做法的差异必须显式列出来"

## Step 6 — 增量合并进知识库

patch 文件追加到对应 KB 文档末尾，同时更新 bot 的关键词路由。

## 常见坑

| # | 问题 | 处理 |
|---|---|---|
| 1 | **私聊量 >> 群聊量** | 强依赖内部协作的团队，私聊是群聊的 2~3 倍，而且是真实口径 |
| 2 | lark-cli 在 Windows 中文路径下报 unsafe path | 改用 `--format json` + Out-File -Encoding utf8 |
| 3 | p2p 会话名里有"助手/机器人/ABI"等系统通知 | 已在 `NOISE_KEYWORDS` 里自动过滤 |
| 4 | page-limit 不够 | 6 个月至少 `--page-limit 25` |
| 5 | agent 把公开 SOP 又抄一遍 | prompt 里必须说"只做增量，不要重复已知内容" |

## 脚本清单

| 文件 | 作用 |
|---|---|
| `scripts/fetch_groups.py` | 发现群聊 + 拉取消息 |
| `scripts/fetch_p2p.py` | 发现 p2p + 过滤机器人 + 拉取（支持 `--only-cores`） |
| `scripts/merge_all.py` | 合并群聊+私聊+去重 → jsonl |
| `scripts/split_by_theme.py` | 按分片配置或交互式切成 .txt |
