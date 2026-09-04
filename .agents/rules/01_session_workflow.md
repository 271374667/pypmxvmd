# 01 · 会话工作流（每次会话必读）

本文件是唯一无条件必读的规则文件；`.agents/ARCHITECTURE.md` 是与入口平级的无条件必读架构文档。

## 1. 会话启动（五件事，缺一不可）

1. 完整读项目根目录 `AGENTS.md`。
2. 完整读 `.agents/ARCHITECTURE.md`，先取得项目目标、模块职责、依赖方向和关键不变量。
3. 读 `.agents/docs/checkpoint/0001_当前进度与接手指南.md`，确认当前阶段和动态状态。
4. 按 `AGENTS.md` 第 2 节索引，只读本次任务需要的规则文件（通常 1–3 份）。
5. 扫一眼 `.agents/docs/todo/` 与任务关联的 checkpoint，确认是否已有在途任务。

禁止跳过任何一步直接写代码。`ARCHITECTURE.md` 用来避免每个会话重新翻目录和猜职责，
当前进度仍以 checkpoint/todo 为准，不写进架构总览。

> 状态表述冲突时：代码、测试、最近的 Git 提交 > 架构总览 > 动态交接页；核实后修正文档。

## 2. 动手前检查

```bash
git branch --show-current     # 必须是 dev
git status --short            # 识别并保留用户改动
git log --oneline -5          # 核对 checkpoint 中的基线
uv sync                       # 依赖或锁文件相关任务才需要同步
```

- 判断任务规模，决定是否需要 todo/checkpoint。
- 涉及第三方依赖，先按 `09_dependencies_and_platform.md` 说明收益和代价并取得许可。
- 涉及临时目录、大文件或正式输出，先读 `08_layout_and_temp.md` / `13_packaging_and_outputs.md`。
- 真实 PMX/VMD/VPD 与 `tests/data/` 原件只读；写入目标必须是临时路径或新路径。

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
| 更新架构总览 | 15 |
| 长任务中断恢复 | 07 + 对应 checkpoint |
| 提交 / 交付 | 05 |

不要一次性读取整个 rules 目录。

## 4. 执行纪律

- 小步推进：一个可验证子目标完成后就跑定向验证；全量测试只在大阶段收尾、底层契约变更或发布前运行。
- 不扩大范围，不格式化、覆盖或提交来源不明的工作树修改。
- 不假装完成；命令失败要保留原始错误、说明已尝试措施与剩余风险。
- 架构或形态变化时先读规则 15；普通 bug 修复、小功能和职责不变的重构不更新架构总览。

## 5. 收尾清单

- [ ] 跑本次变更直接影响的测试；按 `10_testing_spec.md` 判断是否需要扩大范围。
- [ ] Python 代码格式化、import 排序和 lint 只用
      `uv run ruff format . && uv run ruff check . --fix && uv run ruff check .`。
- [ ] 类型检查只用 `uv run ty check pypmxvmd`；禁用 black / isort / flake8 / mypy / pyright。
- [ ] 更新 `.agents/docs/checkpoint/0001_当前进度与接手指南.md` 的完成项、下一项和验证证据。
- [ ] 长任务更新关联 checkpoint；任务完成时归档失效 checkpoint。
- [ ] 本次是否改变模块职责、依赖、接口、运行或交付形态？是则按规则 15 更新架构总览。
- [ ] `git diff --check` 和 `git status --short`；精确暂存后优先 `oco -y`，失败才手写中文提交信息。

## 6. 会话交接（上下文将尽时立即执行）

用户表示上下文过长、要开始新对话或保存进度时，立即停止写代码，按顺序执行：

1. 冻结工作：未完成修改留在工作树，不半途提交、不回滚。
2. 检查架构总览：本次若改变模块职责、依赖、接口、运行或交付形态，先更新
   `.agents/ARCHITECTURE.md` 正文、文首基线与第 8 节变更日志。
3. 扫描 `.agents/docs/checkpoint/`，先归档已完成、已取消或被取代的快照并清理引用；
   `0001_当前进度与接手指南.md` 只更新、不归档。
4. 用 `newdoc.py new checkpoint "<任务名>-handoff"` 创建交接快照，写清最近 commit、
   已完成、精确下一步、关键决策和未验证风险。
5. 同步动态交接页的当前阶段与当前任务。
6. 输出可复制的新对话启动提示词，引用的文件必须真实存在：

```text
请接手 PyPMXVMD 的一个进行中任务，上下文交接如下：

- 项目根目录：G:\CodingSpace\Project\pypmxvmd
- 启动步骤：先读 AGENTS.md → 读 .agents/ARCHITECTURE.md（无条件必读）
  → 读 .agents/rules/01_session_workflow.md
  → 读 .agents/docs/checkpoint/0001_当前进度与接手指南.md
  → 读交接 checkpoint：.agents/docs/checkpoint/000X_<名称>.md
  → 读关联任务：.agents/docs/todo/000Y_<名称>.md（如有）
- 任务一句话：<当前任务是什么、为什么做>
- 下一步：从 checkpoint 的「进行中 / 下一步」继续，不要重做已完成部分
- 注意：遵守 AGENTS.md 的全部硬约束；有疑问先问，不凭猜测改代码
```
