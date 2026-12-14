# AGENTS.md — Feishu Chat Mining Skill

> **任何 agent 都能读这份文件并执行**。触发方式：用户说"用 feishu-chat-mining 流程"或"挖飞书聊天知识"时，先读这个文件。

## 这是什么

给一个飞书账号 + 时间范围 → 自动拉取**全部群聊 + 全部真实人私聊** → 按主题分片 → 多 agent 提炼增量知识（任务类型库、真实口径、灰色地带、话术模板）→ 合并进 bot 知识库。

**不限业务、不限平台**——教务、运营、销售、客服、产品团队都能用；Claude Code、Codex、Cursor、DeepSeek Harness 都能读。

## 身份模型（先确认，再动手）

仓库里没有姓名、open_id、app_id、token。**挖谁的聊天不由代码决定，而由 lark-cli 当前登录的 user 身份决定**：

- 谁登录，就挖谁的群聊和私聊；
- 换机器、换账号 → 用目标账号重新登录即可，不需要改代码；
- 想挖别人的聊天 → 必须由那个人自己扫码登录（或把他的登录态给它），没有绕过路径。

所以任何情况下第一步都是：

```powershell
cd feishu-chat-mining
python scripts/ensure_env.py --check
```

| 退出码 | 含义 | 动作 |
|---|---|---|
| 0 | 就绪 | 继续 Step 1 |
| 3 | 需要登录 | 走下面的扫码流程 |
| 4 | 没装 lark-cli | 按提示安装 |
| 6 | scope 不足 | `--login` 增量补 |

### 扫码登录（两轮，不要同轮阻塞）

```powershell
# 第一轮：拿链接 + 二维码（立刻返回）
python scripts/ensure_env.py --login
```

把输出里的 `verification_url` **原样**发给用户（不要改、不要编码），再发二维码 `qr-login.png`。用户手机确认后：

```powershell
# 第二轮：收尾
python scripts/ensure_env.py --complete <device_code>
```

## 完整流程（7 步）

### Step 1 — 发现会话

```powershell
lark-cli im +chat-list --types=p2p,group --as user --format json --page-all --page-limit 100
```

### Step 2 — 拉取消息

```powershell
# 群聊（自动发现全部 group）
python scripts/fetch_groups.py --months 6 --outdir msgs

# 全部真实人私聊（自动过滤机器人/助手/通知）
python scripts/fetch_p2p.py --months 6 --outdir p2p6m

# 只抓核心拍板人（更快）——用 --cores 传姓名，不必改代码
python scripts/fetch_p2p.py --months 6 --outdir p2p6m --cores "张三,李四" --only-cores
```

参数：`--months N`（往前 N 个月，默认 6）、`--start/--end`（显式时间）、`--outdir`（输出目录）、`--as user|bot`（默认 user）

### Step 3 — 合并去重

```powershell
python scripts/merge_all.py --groups msgs --p2p p2p6m --out merged.jsonl
```

输出字段：`chat_id / chat_name / source(group|p2p) / create_time / sender_name / content / msg_type`

脚本会自动打印 TOP 20 chat——根据这个决定怎么分片。

### Step 4 — 按主题分片

**交互式**（推荐第一次用）：

```powershell
python scripts/split_by_theme.py merged.jsonl --interactive --outdir analysis
```

**配置文件**（复用已有经验）：写 `slices.json` 指定分片，然后 `python scripts/split_by_theme.py merged.jsonl --config slices.json --outdir analysis`

分片原则：
- 每个分片给一个 agent，**互不重叠**
- **核心拍板人单独一个分片**（一个人的私聊就能 2000+ 条）
- 群聊和同名私聊放一起，agent 自然会对比"公开口径 vs 真实做法"

### Step 5 — 多 agent 提炼

并发上限 5，超过分两批。**每个 agent 的 prompt 必须包含**：

> **输入文件绝对路径** + 行数估计
>
> 明确输出 5~6 个 section（任务类型库 / 真实口径 / 话术模板 / 已知 bug / 灰色地带 / 分工边界）
>
> **只写增量**——已有 SOP 里的不要重复；只写群聊没公开、只有私聊才说的内容
>
> 每条标注来源（日期 + 会话名）
>
> 重点：**显式对比群聊公开口径 vs 私聊实际做法的差异**

### Step 6 — 合并进知识库

patch 追加到对应 KB 文档末尾，同时更新 bot 的关键词路由。

### Step 7 — 验证

至少测两条端到端问题：命中新文档关键词 + 命中旧文档关键词，确认都能正常返回。

## 常见坑（必须知道）

| # | 坑 | 处理 |
|---|---|---|
| 1 | 私聊量 >> 群聊量 | 强依赖内部协作的团队，私聊是群聊的 2~3 倍，而且是真实口径 |
| 2 | 拉完 0 条却"成功" | 旧版会静默写空文件；新版 0 条 → 退出码 5，一定要看退出码 |
| 3 | 会话里有系统通知 | `fetch_p2p.py` 已自动过滤，NOISE_KEYWORDS 在脚本顶部 |
| 4 | page-limit 不够 | 6 个月至少 25；40 页以上才要 50+ |
| 5 | agent 把 SOP 抄一遍 | prompt 里必须说"只做增量，不要重复已知内容" |
| 6 | 受限 shell / 沙箱里跑 | 报 `failed to acquire key storage lock`，换普通桌面终端 |
| 7 | `--as bot` 拉私聊 | 空成功，不报错；私聊必须 user 身份 |

## 脱敏规则（上 GitHub / 分享前必清）

| 必须清理 | 原因 |
|---|---|
| 真实姓名（哪怕 1 人） | 内部团队结构泄露 |
| chat_id / open_id | 关联到具体人员/群 |
| IP / 内部域名 | 基础设施泄露 |
| dashboard id / 内部系统链接 | 内部入口泄露 |

**安全做法**：只传脚本 + SKILL.md + AGENTS.md；`msgs/`、`p2p6m/`、`analysis/`、`merged.jsonl` 已在 `.gitignore` 里，**绝对不传原始消息**。

## 仓库结构

```
feishu-chat-mining-skill/
├── AGENTS.md                    ← 所有 agent 的通用入口（你现在读的）
├── README.md                    ← 人类用户读的
├── CHANGES.md                   ← 与旧版的差异
├── .gitignore
└── feishu-chat-mining/
    ├── SKILL.md                 ← Trae / skill-creator 用的 skill 定义
    └── scripts/
        ├── ensure_env.py        ← Step 0：体检 / 登录 / 二维码
        ├── _env.py              ← 共享：定位 CLI、身份判定、权限校验
        ├── fetch_groups.py
        ├── fetch_p2p.py
        ├── merge_all.py
        └── split_by_theme.py
```

## 人类用户快速指南

如果你不是 agent，想手动跑（在 `feishu-chat-mining/` 目录下）：

```powershell
# 0. 体检（没登录会告诉你下一步）
python scripts/ensure_env.py --check

# 1. 拉群聊（6 个月）
python scripts/fetch_groups.py --months 6 --outdir msgs

# 2. 拉私聊（全部真实人；只要核心人加 --cores "张三,李四" --only-cores）
python scripts/fetch_p2p.py --months 6 --outdir p2p6m

# 3. 合并
python scripts/merge_all.py --groups msgs --p2p p2p6m --out merged.jsonl

# 4. 分片
python scripts/split_by_theme.py merged.jsonl --interactive --outdir analysis

# 5. 把 analysis/*.txt 分给多个 agent 读，每个输出 patch_*.md

# 6. 合并 patch 到 kb/ 目录
```

## 给 agent 的一句话版本

> 用 feishu-chat-mining 流程，从飞书【目标账号】的全部群聊和真实人私聊里，挖掘【时间范围】的真实业务口径。先跑 `ensure_env.py --check` 确认登录的就是目标账号；拍板人私聊必须抓：【姓名列表】。只做增量，不要重复已有 SOP。产出任务类型库、话术模板、灰色地带、已知 bug、三方分工边界。

## 跨平台触发方式

| 平台 | 用户怎么触发 | agent 怎么找到这份文件 |
|---|---|---|
| **Trae** | 说"用 feishu-chat-mining 流程" | 自动识别 `~/.trae-cn/skills/feishu-chat-mining/SKILL.md` |
| **Claude Code** | 说"读这个仓库的 AGENTS.md 然后帮我挖飞书聊天" | 自动发现仓库根目录的 `AGENTS.md` |
| **OpenAI Codex CLI** | 同上 | 自动读仓库根的 `AGENTS.md` 或 `README.md` |
| **Cursor** | 同上 | 读 `.cursorrules` 或 `AGENTS.md` |
| **DeepSeek Harness** | 同上 | 工作区根目录指令文件 |
| **任何其他 agent** | "读 `AGENTS.md` 然后照做" | 路径明确就行 |
