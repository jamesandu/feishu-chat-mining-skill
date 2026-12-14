# 飞书聊天 → 业务/教师问答库

从飞书群聊和一对一私聊里，抽出**"谁问了什么、当时怎么回的"**，合并重复问题，产出一份 Markdown 问答库，用来搭业务（销售/班主任）和教师侧的问答机器人。

输出长这样：

```markdown
## 退费续费转班

### 1. 未开课的学员能退费吗

- 出现次数：7
- 答复：可以，走教务审批，材料带身份证
- 来源：教务支持群 2026-09-12；教务支持群 2026-10-03
- 置信度：high
```

另外会生成 `qa/已过滤.md`（模型判为一次性协调 / 私人 / 非知识的问题，存档备查，不删除）和「未找到明确答复」章节。

## 它不绑定任何人

仓库里没有姓名、open_id、app_id 或 token。**挖谁的聊天取决于 lark-cli 当前登录的 user 身份**：谁登录就挖谁可见的聊天；换人用 = 让对方自己扫码登录一次，不用改代码。

## 依赖

1. **lark-cli**（飞书官方 CLI）。任选一种方式获得：
   - 装了 **Trae**：启用「飞书」插件
   - 装了 **WorkBuddy**：装「飞书」连接器
   - 都没有：`npx skills add larksuite/cli -g -y`（需要 Node）
   - 已装但不在 PATH：设 `LARK_CLI_BIN`
2. **Python 3.8+**（只用标准库）

## 跑起来

```powershell
cd feishu-chat-mining

# 0. 体检：CLI 在不在、当前登录的是谁、权限够不够
python scripts/ensure_env.py --check
python scripts/ensure_env.py --login     # 若提示未登录：出链接 + 二维码
python scripts/ensure_env.py --complete <device_code>

# 1. 拉数据
python scripts/fetch_groups.py --months 6 --outdir msgs
python scripts/fetch_p2p.py    --months 6 --outdir p2p6m

# 2. 合并 + 筛问题（自动配前后文，按会话切片）
python scripts/merge_all.py    --groups msgs --p2p p2p6m --out merged.jsonl
python scripts/qa_prefilter.py --in merged.jsonl --out qa_candidates.jsonl --slices qa_slices

# 3. 多 agent 读 qa_slices/*.txt → 输出 qa_raw/*.jsonl

# 4. 合并成问答库
python scripts/qa_merge.py --dir qa_raw --out qa/问答库.md --dropped qa/已过滤.md
```

问答对的字段和判断规则见 `AGENTS.md` 的 Step 4（给 agent 的执行契约）。

## 设计上的三个选择

| 选择 | 原因 |
|---|---|
| **不设白名单** | 业务问题列不全；改成"换个人、换一天还成立吗"的可复用性判定 + `已过滤.md` 兜底，误杀可捞回 |
| **不切高频/低频** | 低频问题也可能关键；次数只用于排序，不用于淘汰 |
| **答复必须可追原文** | 模型润色过的答案不能直接进知识库；没答复的单独列出人工补 |

## 退出码

| 退出码 | 含义 |
|---|---|
| 0 | 成功 |
| 2 | 参数或调用错误 |
| 3 | 需要登录 |
| 4 | 找不到 lark-cli |
| 5 | **一条数据都没拉到 / 没有问答对**（不是成功） |
| 6 | 已登录但权限不足 |

## 隐私

- 拉下来的数据（`msgs/`、`p2p6m/`、`qa_slices/`、`qa/`、`merged.jsonl`）都在 `.gitignore` 里
- 分享前清理真实姓名、chat_id/open_id、内网域名
- 登录态属于操作者本人，仓库不含任何凭据

## 目录

```
AGENTS.md               agent 通用入口（6 步流程 + 问答对契约 + 常见坑）
CHANGES.md              相对旧版的改动
feishu-chat-mining/
├── SKILL.md            skill 定义
└── scripts/
    ├── ensure_env.py   体检 / 登录 / 二维码
    ├── _env.py         共享：CLI 定位、身份判定、scope 校验
    ├── fetch_groups.py 群聊
    ├── fetch_p2p.py    私聊
    ├── merge_all.py    合并去重
    ├── qa_prefilter.py 筛问题 + 配上下文
    ├── qa_merge.py     聚类计数 → 问答库 md
    └── split_by_theme.py  可选：按主题手动分片
```

## License

脚本随仓库分发；lark-cli 为飞书官方工具（MIT），本仓库不重新分发其二进制。
