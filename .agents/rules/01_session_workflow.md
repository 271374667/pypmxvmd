# 01 · 会话工作流（每次会话必读）

本文件是**唯一无条件必读**的规则文件。

## 1. 启动三步（动代码前必须完成）

1. **读 `AGENTS.md`**（已读过才继续）。
2. **读 `.agents/docs/checkpoint/0001_当前进度与接手指南.md`** —— 它是本项目
   **唯一的动态状态来源**，记录当前阶段、已完成项、下一项和验证证据。
3. **按 `AGENTS.md` 第 2 节的索引表加载本次任务需要的规则**（通常 1–3 份），
   再查 `.agents/docs/todo/` 里相关待办及其关联的 checkpoint。

> 状态表述冲突时：**代码、测试、最近的 Git 提交 > 交接页**；核实后修正交接页。

## 2. 五分钟恢复流程

在新会话中按顺序执行（详细命令以 checkpoint/0001 为准）：

```bash
git status --short            # 有哪些改动属于用户，不要动它们
git log --oneline -5          # 当前基线
uv sync                       # 同步锁定环境
uv run pytest -q -m "not slow" # 冒烟，确认基线是绿的
```

然后读交接页确认"下一步"是什么，再动手。

## 3. 按任务类型选规则

| 任务 | 必读 |
| --- | --- |
| 修一个解析/写入 bug | 02、10、12 |
| 加新 API / 新导出 | 02、03、10 |
| 改数据模型字段 | 02、03、12 |
| 重构、换目录结构 | 03、05、07 |
| 动 Cython / 构建 / CI | 03、06、09 |
| 打包、发布、处理构建产物、二进制依赖 | 13 |
| 加依赖 | 09、06 |
| 写测试、用语料 | 10、11 |
| 写文档、归档、编号 | 04 |
| 长任务中断恢复 | 07 + 对应 checkpoint |
| 提交 / 交付 | 05 |

**不要一次性读整个 rules 目录** —— 那正是拆分的反面。

## 4. 收尾清单（任务结束前）

- [ ] 更新 `.agents/docs/checkpoint/0001_当前进度与接手指南.md`
      （完成项、当前项、下一项、验证结果、已知限制）
- [ ] 长任务：更新或新增 checkpoint 文档（见 `07_task_tracking.md`）
- [ ] 新知识点 → `.agents/docs/knowledge/`；修掉的坑 → `.agents/docs/questions/`
- [ ] 任务完成时检查 `.agents/docs/checkpoint/`，将已完成、已取消或已被取代的快照归档
      （动态交接页 `0001_当前进度与接手指南.md` 只更新、不归档；见 `07_task_tracking.md` §5）
- [ ] 关键节点 git 提交：精确暂存后优先执行 `oco -y`；仅当它失败时手写中文
      Conventional Commits（见 `05_git_and_commits.md` §3、§4）
- [ ] 交付说明按 `05_git_and_commits.md` §9 的模板写

## 5. 红线速记

- 真实 PMX/VMD/VPD 原件**只读**，writer 测试只能写临时路径。
- 不静默丢弃未知字段、未支持 section 或解析异常。
- 不清理、不覆盖来源不明的工作树修改。
- 不用破坏性 git 命令；不自行 push 或发布。
- 不把 canonical 读写描述成源字节无损编辑或 PMX 2.1 完整支持。
- 不在没有测试证据时写"完整支持""无损""全部通过"。

完整约束见 `AGENTS.md` §3 与 `12_format_safety.md`。

## 6. 会话交接（上下文将尽时立即执行）

当用户表达「上下文过长 / 快满了 / 要开始新的对话 / 开新会话 / 保存进度准备重开」
或类似意思时，**立刻停下手上的任务**——不要把手头的修改做完再交接，
除非用户当场明确说"做完这个再停"。然后按顺序执行：

1. **冻结工作**：停止写代码；未完成的修改留在工作树，不做半途提交、不回滚。
2. **清理过时 checkpoint**：扫描 `.agents/docs/checkpoint/`，将已完成、已取消或已被更新
   快照取代的 checkpoint 归档并清理引用。动态交接页 `0001_当前进度与接手指南.md`
   只更新、不归档。先清理，再写本次交接快照（见 `07_task_tracking.md` §5）。
3. **写交接 checkpoint**（自动编号）：

   ```bash
   python ~/.workbuddy/skills/project-ai-normalize/scripts/newdoc.py \
     --root . new checkpoint "<任务名>-handoff"
   ```

   按 `07_task_tracking.md` 模板填全：任务背景与目标（关联 todo）/
   已完成（**含最近 commit 哈希**）/ 进行中与下一步（**精确到文件路径和具体操作**）/
   关键决策与上下文 / 未验证事项与风险。

4. **同步动态交接页**：更新 `.agents/docs/checkpoint/0001_当前进度与接手指南.md`
   的"当前阶段 / 当前任务"。
5. **输出新对话启动提示词**（代码块包裹，让用户一键复制）：

```text
请接手 PyPMXVMD 的一个进行中任务，上下文交接如下：

- 项目根目录：G:\CodingSpace\Project\pypmxvmd
- 启动步骤：先读 AGENTS.md → 按其索引读 .agents/rules/01_session_workflow.md
  → 读交接 checkpoint：.agents/docs/checkpoint/000X_<名称>.md
  → 读动态交接页：.agents/docs/checkpoint/0001_当前进度与接手指南.md
  → 读关联任务：.agents/docs/todo/000Y_<名称>.md（如有）
- 任务一句话：<当前任务是什么、为什么做>
- 下一步：从 checkpoint 的「进行中 / 下一步」继续，不要重做已完成的部分
- 注意：遵守 AGENTS.md 的全部硬约束；有疑问先问我，不要凭猜测改代码
```

**要点**：提示词里引用的文件必须真实存在（输出前确认）；checkpoint 写完才算交接完成。
