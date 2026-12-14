# AGENTS.md — Feishu Chat Mining（问答版）

> **任何 agent 都能读这份文件并执行**。触发方式：用户说"用 feishu-chat-mining 流程"或"从飞书聊天里建问答库"时，先读这个文件。

## 这是什么

给一个飞书账号 + 时间范围 → 拉取**全部群聊 + 全部真实人私聊** → 筛出"提问"和它前后的回复 → 让多个 agent 抽成问答对 → 合并去重计数 → 产出一份 **Markdown 问答库**，用于搭建业务/教师问答机器人。

**不限业务、不限平台**——销售、班主任、教师、运营都能用；Trace、WorkBuddy、Claude Code、Codex、Cursor、DeepSeek Harness 都能读。

## 产出长什么样

```markdown
## 退费续费转班

### 1. 未开课的学员能退费吗

- 出现次数：7
- 答复：可以，走教务审批，材料带身份证
- 其他说法：也可以，但要看开课时间
- 来源：教务支持群 2026-09-12；教务支持群 2026-10-03
- 置信度：high
```

另外产出 `qa/已过滤.md`（模型判为一次性协调 / 私人 / 非知识的问题，供复核，不删除）和「未找到明确答复」章节（被问过但没人正面回答）。

## 身份模型（先确认，再动手）

仓库里没有姓名、open_id、app_id、token。**挖谁的聊天不由代码决定，而由 lark-cli 当前登录的 user 身份决定**：

- 谁登录，就挖谁可见的群聊和私聊；
- 换机器、换账号 → 用目标账号重新登录即可；
- 想挖别人的聊天 → 必须由那个人自己扫码登录，没有绕过路径。

第一步永远是：

```powershell
cd feishu-chat-mining
python scripts/ensure_env.py --check
```

| 退出码 | 含义 | 动作 |
|---|---|---|
| 0 | 就绪 | 继续 Step 1 |
| 3 | 需要登录 | 走扫码流程 |
| 4 | 没装 lark-cli | 按提示安装 |
| 6 | scope 不足 | `--login` 增量补 |

### 扫码登录（两轮，不要同轮阻塞）

```powershell
python scripts/ensure_env.py --login          # 拿链接 + 二维码，立刻返回
python scripts/ensure_env.py --complete <device_code>   # 用户确认后收尾
```

`verification_url` **原样**发给用户（不要改、不要编码），再发二维码 `qr-login.png`。

## 完整流程（6 步）

### Step 1 — 拉取消息

```powershell
python scripts/fetch_groups.py --months 6 --outdir msgs
python scripts/fetch_p2p.py --months 6 --outdir p2p6m
```

参数：`--months N`（默认 6）、`--start/--end`、`--outdir`、`--as user|bot`
只抓部分人：`--cores "张三,李四" --only-cores`（可选）

### Step 2 — 合并去重

```powershell
python scripts/merge_all.py --groups msgs --p2p p2p6m --out merged.jsonl
```

### Step 3 — 筛问题 + 配上下文

```powershell
python scripts/qa_prefilter.py --in merged.jsonl --out qa_candidates.jsonl --slices qa_slices
```

- 丢掉寒暄/确认/表情/链接/文件
- 找出像问题的消息（`?`、`怎么`、`能不能`、`多少`、`吗$` 等，宽松规则）
- 每个问题带前 2 条 + 后 6 条上下文，遇到下一个问题自动截断
- **不判可复用性**（交给模型判 `kind`，`qa_merge.py` 另有兜底规则）
- 大群自动拆：`--max-blocks 300`

### Step 4 — 多 agent 抽问答对

把 `qa_slices/*.txt` 分给多个 agent（并发 ≤ 5），每个读一个文件，输出 `qa_raw/<同名>.jsonl`。

每行一个 JSON：

```json
{"question":"","answer":"","topic":"","kind":"knowledge","reason":"","asker_role":"未知","answer_role":"未知","confidence":"high","chat":"","date":"YYYY-MM-DD"}
```

硬规则：

1. `answer` 必须是上下文原话或紧贴原话的压缩，**不得编造**；没有明确答复 → `answer:""`、`confidence:"missing"`
2. `topic` 固定枚举：课程 / 排课 / 学员学习 / 家长沟通 / 退费续费转班 / 教师授课 / 教师备课教研 / 系统操作 / 流程制度 / 其他
3. `kind` 判定标准：**把问题里的时间、人名、单号替换成【】，答复还成立吗？** 成立才算 `knowledge`；只剩"可以/不行/好的"，或必须知道具体是谁、哪天，就是 `coordination`（如"明天晚上九点可以吗""后台有徐晓文，她上不了吗"）
4. 非 knowledge 也要输出（`kind` + `reason`），脚本会归档，**不要自己删**
5. 同一问题多个答复 → 每个有效答复一行；完全相同的只输出一次
6. 不要合并相似问题，去重计数交给 `qa_merge.py`
7. 只输出 JSONL，不要解释文字、不要代码块

### Step 5 — 生成问答库

```powershell
python scripts/qa_merge.py --dir qa_raw --out qa/问答库.md --dropped qa/已过滤.md
```

- 相似问题聚类（相似度 ≥ 0.78），次数累加
- **不切高频/低频**：低频也保留，次数只用于排序
- 无答复问题单列「未找到明确答复」
- 非知识项（含兜底规则剔掉的一次性协调）进 `qa/已过滤.md` 备查

### Step 6 — 验证

抽 5~10 条问题，回到 `qa_slices` 或原始 json 里核对答复是否真的是原文；重点看 `confidence: high` 的条目有没有编造。

## 常见坑

| # | 坑 | 处理 |
|---|---|---|
| 1 | 白名单穷举不了 | 不设白名单；按"换个人、换一天还成立吗"判 `kind`，非知识的进已过滤文档 |
| 2 | 低频问题被丢 | 不设阈值，全保留 |
| 3 | 群太大，一个文件读不完 | `--max-blocks` 拆文件 |
| 4 | 上下文混别的话题 | 以"下一个问题"为断点；prompt 要求只取直接回答 |
| 5 | 答复被模型润色/编造 | 要求可追回原文；missing 不进正表 |
| 6 | 拉完 0 条却"成功" | 0 条 → 退出码 5，看退出码 |
| 7 | 受限沙箱里跑 | `failed to acquire key storage lock` → 换普通终端 |
| 8 | `--as bot` 拉私聊 | 空成功；私聊必须 user 身份 |
| 9 | 约时间/点名某人混进问答库 | `kind` + 兜底规则双道过滤；这类进 `qa/已过滤.md` |

## 脱敏规则（上 GitHub / 分享前必清）

| 必须清理 | 原因 |
|---|---|
| 真实姓名（哪怕 1 人） | 内部团队结构泄露 |
| chat_id / open_id | 关联到具体人员/群 |
| IP / 内部域名 | 基础设施泄露 |
| dashboard id / 内部系统链接 | 内部入口泄露 |

**安全做法**：只传脚本 + 文档；`msgs/`、`p2p6m/`、`qa_slices/`、`qa/`、`merged.jsonl` 已在 `.gitignore`，**绝对不传原始消息和问答库**。

## 仓库结构

```
feishu-chat-mining-skill/
├── AGENTS.md                    ← 通用入口（本文件）
├── README.md
├── CHANGES.md
├── .gitignore
└── feishu-chat-mining/
    ├── SKILL.md
    └── scripts/
        ├── ensure_env.py        ← Step 0：体检 / 登录 / 二维码
        ├── _env.py              ← 共享：CLI 定位、身份判定、权限校验
        ├── fetch_groups.py
        ├── fetch_p2p.py
        ├── merge_all.py
        ├── qa_prefilter.py      ← 筛问题 + 配上下文
        ├── qa_merge.py          ← 聚类计数 → 问答库 md
        └── split_by_theme.py    ← 可选：按主题手动分片
```

## 人类用户快速指南

在 `feishu-chat-mining/` 目录下：

```powershell
python scripts/ensure_env.py --check
python scripts/fetch_groups.py --months 6 --outdir msgs
python scripts/fetch_p2p.py --months 6 --outdir p2p6m
python scripts/merge_all.py --groups msgs --p2p p2p6m --out merged.jsonl
python scripts/qa_prefilter.py --in merged.jsonl --out qa_candidates.jsonl --slices qa_slices
# 把 qa_slices/*.txt 分给 agent（或自己读），产出 qa_raw/*.jsonl
python scripts/qa_merge.py --dir qa_raw --out qa/问答库.md --dropped qa/已过滤.md
```

## 给 agent 的任务描述（复制即用）

> 用 feishu-chat-mining 流程，把飞书【目标账号】在【时间范围】内的群聊和一对一私聊拉下来，做成一份"业务/教师问答库" Markdown。
>
> 开始前先跑 `ensure_env.py --check`，确认当前登录的是目标账号。
>
> 只抽"提问 + 它当时得到的回答"：回答必须是聊天原话，不能编；没回答的单独标出来。
> 判断是不是知识：把问题里的时间、人名、单号替换成【】，答复还成立吗？成立才算知识；约时间、点名某人、催进度这类一次性协调单独标出来，不要删。
> 低频问题同样保留，不要因为只出现一次就丢掉。
>
> 产出：`qa/问答库.md`（按主题分节，每题含出现次数、答复、来源、置信度）+ `qa/已过滤.md`（一次性协调/私人问题备查）。

## 跨平台触发方式

| 平台 | 用户怎么触发 | agent 怎么找到这份文件 |
|---|---|---|
| **Trae** | 说"用 feishu-chat-mining 流程" | 自动识别 `~/.trae-cn/skills/feishu-chat-mining/SKILL.md` |
| **Claude Code** | "读这个仓库的 AGENTS.md 然后帮我建问答库" | 仓库根目录 `AGENTS.md` |
| **OpenAI Codex CLI** | 同上 | 根目录 `AGENTS.md` 或 `README.md` |
| **Cursor** | 同上 | `.cursorrules` 或 `AGENTS.md` |
| **DeepSeek Harness** | 同上 | 工作区根目录指令文件 |
| **WorkBuddy / 任何其他 agent** | "读 `AGENTS.md` 然后照做" | 路径明确就行 |
