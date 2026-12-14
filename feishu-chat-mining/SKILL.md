---
name: feishu-chat-mining
description: Mine Feishu group chats and p2p messages for question-answer pairs — what business/sales/class-advisor or teacher-side colleagues actually ask, and how it was actually answered — then merge duplicates and emit a Markdown Q&A library for building a business/teacher support bot. Self-bootstraps lark-cli (locate binary, device-flow login, scope check), filters greetings and non-questions, pairs each question with its surrounding replies, marks work-irrelevant items for review instead of deleting them, and keeps low-frequency questions. Use when the user asks to build or refresh a Q&A/FAQ knowledge base from Feishu chat history. Do not use for one-off chat reads or generic knowledge mining.
---

# Feishu Chat Mining（问答版）

从飞书聊天记录里抽出**"谁问了什么 → 实际怎么回的"**，合并重复问题，产出一份 Markdown 问答库，用来搭业务/教师问答机器人。

产出不是"文档总结"，是一条条可核对的问答对：

```
### 未开课的学员能退费吗
- 出现次数：7
- 答复：可以，走教务审批，材料带身份证
- 来源：教务支持群 2026-09-12
```

## 适用场景

- 给业务侧（销售 / 班主任）、教师侧搭问答 bot，需要真实问法和真实答复
- 运营 / 教师运营定期刷新问题库，看最近又在问什么
- 找出"被问过但没人正面回答"的问题（人工补答）

## 身份模型（先读这段）

这个 skill **不绑定任何具体的人**。仓库里没有姓名、open_id、app_id、token。

真正决定"挖谁的聊天"的是 **lark-cli 当前登录的 user 身份**：谁登录就挖谁可见的群和私聊；想读别人的聊天，只能由那个人自己扫码登录。没有绕过路径。

所以正确顺序：**先确认身份，再拉数据**（Step 0）。

## 前置条件

1. 本机有 `lark-cli`（PATH / WorkBuddy / Trae 插件 / `LARK_CLI_BIN`，脚本会自动找）
2. 该 `lark-cli` 能用 user 身份调通 `im` 域
3. Python 3.8+（只用标准库）

## Step 0 — 环境自举

```powershell
cd feishu-chat-mining
python scripts/ensure_env.py --check
```

| 退出码 | 含义 | 下一步 |
|---|---|---|
| 0 | 就绪 | 进 Step 1 |
| 3 | 需要登录 | 走下面扫码 |
| 4 | 找不到 lark-cli | 按提示安装 |
| 6 | scope 不足 | `--login` 增量补 |

### 扫码（两轮，不要同轮阻塞）

```powershell
python scripts/ensure_env.py --login          # 出链接 + 二维码，立刻返回
python scripts/ensure_env.py --complete <device_code>   # 用户确认后再跑
```

把 `verification_url` **原样**发给用户（不要改、不要编码），再发二维码 `qr-login.png`。

## Step 1 — 发现会话

脚本自动发现，手工查看：

```powershell
lark-cli im +chat-list --types=p2p,group --as user --format json --page-all --page-limit 100
```

## Step 2 — 拉取消息

```powershell
python scripts/fetch_groups.py --months 6 --outdir msgs
python scripts/fetch_p2p.py --months 6 --outdir p2p6m
```

参数：`--months N`（默认 6）、`--start/--end`（显式时间）、`--outdir`、`--as user|bot`（默认 user）
只想抓部分人的私聊：`--cores "张三,李四" --only-cores`（可选，省时间）。

## Step 3 — 合并去重

```powershell
python scripts/merge_all.py --groups msgs --p2p p2p6m --out merged.jsonl
```

字段：`chat_id / chat_name / source / create_time / sender_name / content / msg_type`

## Step 4 — 筛问题 + 配上下文

```powershell
python scripts/qa_prefilter.py --in merged.jsonl --out qa_candidates.jsonl --slices qa_slices
```

做三件事：
- 丢掉寒暄确认（"好的 / 收到 / 谢谢 / 在吗"）、纯表情、链接、文件
- 找出像问题的消息（含 `?` 或"怎么 / 能不能 / 多少 / 多久 / 什么时候 / 吗$"等，宽松规则）
- 给每个问题带上前后文：前 2 条（10 分钟内）+ 后 6 条（30 分钟内），遇到下一个问题就截断

**不做可复用性判断**——"这是知识还是临时协调"交给 Step 5 的模型判 `kind`；判非知识的单独存档而不是删除，`qa_merge.py` 还会对明显的一次性问法（约时间、点名某人）兜底。

产物：
- `qa_candidates.jsonl`：一条候选一行
- `qa_slices/<会话名>.txt`：按会话分组，给 agent 读

会话很大时自动拆：`--max-blocks 300`。

## Step 5 — 多 agent 抽问答对

把 `qa_slices/*.txt` 分给多个 agent，并发 ≤ 5。每个 agent 读一个文件，输出 `qa_raw/<同名>.jsonl`。

**输出契约**（每行一个 JSON，不要包代码块、不要解释文字）：

```json
{"question":"未开课的学员能退费吗","answer":"可以，走教务审批，材料带身份证","topic":"退费续费转班","kind":"knowledge","reason":"","asker_role":"未知","answer_role":"未知","confidence":"high","chat":"教务支持群","date":"2026-09-12"}
```

字段规则：

| 字段 | 取值 |
|---|---|
| `question` | 提问原话（去掉"请问"这类前缀可，但不要改写意思） |
| `answer` | **上下文里的原话或紧贴原话的压缩**，不得编造；没有明确答复就留空 |
| `topic` | 固定枚举：课程 / 排课 / 学员学习 / 家长沟通 / 退费续费转班 / 教师授课 / 教师备课教研 / 系统操作 / 流程制度 / 其他 |
| `kind` | `knowledge`（可复用知识）/ `coordination`（一次性协调）/ `personal`（私人）/ `notification`（单向通知）；非 knowledge 必须写 `reason` |
| `confidence` | high / medium / missing（没有答复就是 missing） |
| `chat` / `date` | 块头的会话名、问题日期 `YYYY-MM-DD` |

**判断"这是不是知识"**（唯一标准）：把问题里的时间、人名、单号替换成【】，答复还成立吗？

- 成立 → `knowledge`（"未开课的学员能退费吗"换成任何学员都成立）
- 只剩"可以 / 不行 / 好的"，或必须知道具体是谁、哪天 → `coordination`（"明天晚上九点可以吗"、"后台有徐晓文，她上不了吗"）
- 私人 → `personal`；公告 / 单向通知 → `notification`

不要按关键词命中判，也不要因为出现在工作群里就判 knowledge。

**其它硬要求**：
1. 一个问题被多人回答 → 每个有效答复各输出一行；完全相同答复只输出一次
2. 上下文里没有正面回答 → `answer:""`、`confidence:"missing"`，不要推测
3. 非 knowledge 的也要输出（`kind: coordination/personal/notification` + `reason`），由脚本归档，**不要自己删**
4. 不要合并相似问题——去重、计数交给 `qa_merge.py`
5. 人工润色禁止：答复要能追回聊天原文

## Step 6 — 生成问答库

```powershell
python scripts/qa_merge.py --dir qa_raw --out qa/问答库.md --dropped qa/已过滤.md
```

做的事：
- 两道过滤：`kind != knowledge`；以及兜底规则（时间约定 / 点名某人 / 催办 / 接龙）→ 都写进 `qa/已过滤.md` 备查，不直接删（`--keep-all` 可关兜底）
- 相似问题聚类合并（文本相似度 ≥ 0.78，或一个包含另一个），出现次数累加
- **不设高频阈值**：所有问题都保留，`出现次数` 只用于排序和判断轻重
- 没有答复的问题单独列到「未找到明确答复」，供人工补答
- 输出一份 Markdown：按主题分节，每题含出现次数、答复、其他说法、来源、置信度

## 常见坑

| # | 问题 | 处理 |
|---|---|---|
| 1 | 白名单穷举不了 | 不设白名单；按"换个人、换一天还成立吗"判 `kind`，非知识的进 `qa/已过滤.md` |
| 2 | 低频问题被过滤 | 不设阈值，全部保留，只标次数 |
| 3 | 一个群候选太多 | `qa_prefilter.py --max-blocks 300` 自动拆文件 |
| 4 | 上下文混入无关消息 | 以"下一个问题"为断点截断；prompt 里要求只取直接回答 |
| 5 | 答复是模型编的 | 要求可追回原文；`confidence` 标 missing 的不进正表 |
| 6 | 拉完 0 条却"成功" | 0 条 → 退出码 5；一切按 `ok == true` 判定 |
| 7 | 受限沙箱里跑 | 报 `failed to acquire key storage lock`，换普通桌面终端 |
| 8 | `--as bot` 拉私聊 | 空成功不报错；私聊必须 user 身份 |
| 9 | 约时间/点名某人被抽成问答 | `kind` 判定 + 兜底规则双道过滤；这类进 `qa/已过滤.md`，不进主表 |

## 脚本清单

| 文件 | 作用 |
|---|---|
| `scripts/ensure_env.py` | Step 0：体检 / 登录 / 二维码 |
| `scripts/_env.py` | 共享：定位 CLI、身份判定、scope 校验、信封解析 |
| `scripts/fetch_groups.py` | 群聊 |
| `scripts/fetch_p2p.py` | 私聊（自动过滤机器人会话） |
| `scripts/merge_all.py` | 合并去重 |
| `scripts/qa_prefilter.py` | 筛问题 + 配上下文 + 按会话切片 |
| `scripts/qa_merge.py` | 聚类计数 + 生成 Markdown 问答库 |
| `scripts/split_by_theme.py` | 可选：按主题手动分片（大项目才用） |

## 隐私边界

- `msgs/`、`p2p6m/`、`qa_slices/`、`qa/`、`merged.jsonl` 都在 `.gitignore` 里，不要提交
- 分享前清理：真实姓名、chat_id / open_id、内网域名、内部系统链接
- 登录态属于操作者本人，仓库不含任何凭据
