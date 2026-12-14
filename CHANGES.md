# CHANGES — 相对原版（7 个文件）的改动

原版能用，但只在一个前提下：**机器上已经装好 lark-cli，且它已经登录了"要挖的那个账号"**。这个前提没写进流程，也没有任何代码去验证。换一个人、换一台机器，表现是"跑完了、0 条数据、退出码 0"。

本次改动只做两件事：**把前置条件变成可执行的一步（Step 0）**，**把"静默空成功"改成显式失败**。

## 新增

| 文件 | 作用 |
|---|---|
| `feishu-chat-mining/scripts/ensure_env.py` | Step 0 入口：`--check` 体检 / `--login` 发起 device-flow / `--complete` 收尾 / `--qr` 生成二维码 |
| `feishu-chat-mining/scripts/_env.py` | 共享模块：定位 lark-cli（PATH / WorkBuddy / Trae / `LARK_CLI_BIN`）、解析 JSON 信封、判定 user 身份、scope 校验、device-flow 封装 |
| `.gitignore` | 把 `msgs/`、`p2p6m/`、`analysis/`、`merged.jsonl`、二维码等输出物挡在仓库外 |
| `CHANGES.md` | 本文件 |

## 修改

**`SKILL.md` / `AGENTS.md`**
- 前置条件从"已安装并已登录"改为可执行的 Step 0，附退出码 0/3/4/6 → 下一步动作对照表
- 新增"身份模型"一节：不绑定具体人，谁登录挖谁；读别人的聊天只能由对方授权
- 补充扫码登录的两轮流程（URL 原样发出、二维码、`--complete <device_code>`）
- 补充两个实测坑：受限沙箱里 `failed to acquire key storage lock`；`--as bot` 拉私聊是空成功
- 修正原 AGENTS.md 的仓库结构图（SKILL.md 实际在 `feishu-chat-mining/` 下，不在根目录）

**`fetch_groups.py` / `fetch_p2p.py`**
- 调用前先定位 CLI、检查 user 身份；未登录时给出可直接执行的下一步，而不是抛 `KeyError: 'data'`
- 所有 lark-cli 调用按 `ok == true` 判定（官方契约），不再看 `code == 0`
- 失败不再写 `{"ok":false,...,"messages":[]}` 冒充数据：单会话失败告警并继续，全部失败或 0 条 → 退出码 5
- `fetch_p2p.py` 新增 `--cores "张三,李四"` 与 `--all`；`--only-cores` 遇到占位姓名（同事A/B/C/D）直接报错，不再"匹配 0 个还成功退出"
- 两个脚本都支持 `--start/--end` 显式时间范围
- `--as bot` 用于拉私聊时直接拒绝（拿不到任何私聊，且不报错）

**`merge_all.py`**
- 跳过 `ok: false` 的坏文件并打印原因
- 合并结果 0 行 → 退出码 5

**`split_by_theme.py`**
- 输入 0 行 → 退出码 5；分片 0 命中逐个告警

## 问答模式（2026-12-14）

原来的产出目标是"SOP 未写的隐性知识"，挖出来是任务清单、灰色地带这类内容；现在改成**问答对**，因为真实用途是搭业务/教师问答 bot。

| 变化 | 说明 |
|---|---|
| 新增 `qa_prefilter.py` | 丢掉寒暄/确认/表情/链接；用宽松规则找问题；给每个问题带前 2 条 + 后 6 条上下文（遇到下一个问题截断）；按会话切 `qa_slices/*.txt`；大群可 `--max-blocks` 自动拆 |
| 新增 `qa_merge.py` | 相似问题聚类（相似度 ≥ 0.78）+ 次数累加；**不设高频阈值**，低频全保留；无答复单列「未找到明确答复」；判无关的写 `qa/已过滤.md` 而不是删除；产出 `qa/问答库.md` |
| 不设白名单 | 业务问题穷举不完；改成模型判断 + 已过滤文档兜底，误杀可捞回 |
| 重写 SKILL.md / AGENTS.md | 六类"隐性知识"产出 → 问答对契约（question/answer/topic/kind/confidence/来源），并明确"答复必须可追回原文，不得编造" |
| 可复用性过滤 | 新增 `kind`（knowledge / coordination / personal / notification）：把时间、人名、单号替换成【】后答复仍成立才算知识；`qa_merge.py` 另有兜底规则把"约时间、点名某人、催办、接龙"移出主表，进 `qa/已过滤.md` |
| `.gitignore` | 增加 `qa_slices/`、`qa_raw/`、`qa/`、`qa_candidates.jsonl` |

## 不变量

- 流程骨架（发现 → 拉取 → 合并 → 分片 → 多 agent 提炼 → 合并 KB）不变
- 脚本只用标准库，不引入第三方依赖
- 仍然不包含任何姓名、open_id、app_id、token
