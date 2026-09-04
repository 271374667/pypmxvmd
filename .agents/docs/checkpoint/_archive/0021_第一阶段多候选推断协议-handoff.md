> 归档时间: 2026-09-04  |  归档原因: 任务已完成  |  原路径: .agents/docs/checkpoint/0021_第一阶段多候选推断协议-handoff.md

# 0021_第一阶段多候选推断协议-handoff

> 关联任务: `.agents/docs/todo/0006_PyPMXVMD第一阶段AI操作层路线.md`  |  更新: 2026-09-04  |  进度: 只读诊断完成，候选协议待设计
> 最近 commit: `d3c9e94`（规则 v2.1）；功能节点 `305e2fe`，状态同步 `7afb0e5`

## 已完成

- 五个指定输入的 strict 只读解析与诊断已经完成，原始证据保存在
  `.agents/docs/explore/0002_狮白牡丹IK与根位移只读诊断.md`。
- `305e2fe` 新增公开只读入口 `diagnose_pmx_motion()`、不可变报告类型、确定性 JSON 转换
  与顶层惰性导出；实现位于 `pypmxvmd/common/pmx/motion_diagnostics.py`。
- 报告已分离 `root_motion`、`name_mapping`、`ik_chains`、`display_state` 和 `findings`；
  路径输入记录大小、绝对路径与 SHA-256，不调用 writer。
- 合成/API 定向 `35 passed`；IK、VMD、Python/fast/Cython 相邻回归 `85 passed`；Black、
  isort、局部 mypy、flake8、compileall 和 `git diff --check` 通过。
- 真实只读 smoke 与冻结证据一致：Botan/现有候选因缺失活跃 `センター` 为
  `ready=False`；TDA/Fubuki 的 `センター` 连到身体根链，`ready=True`；全部输入哈希不变。
- 交接前已按规则归档被当前路线取代的 checkpoint `0002`–`0010`、`0012`–`0020`；
  来源不明且存在工作树名称冲突的未跟踪 `0011_*handoff.md` 保持不动。

## 进行中（下一步从这里继续）

1. 完整读取 `AGENTS.md`、`.agents/rules/01_session_workflow.md`、02、03、05、07、10、12，
   本文、动态页 0001、todo 0006、explore 0002；核对 `dev`、`git status` 和最近提交。
2. 先在 `pypmxvmd/common/pmx/` 设计只读候选层的数据结构和公开入口，再写实现；建议新模块
   `pypmxvmd/common/pmx/motion_repair.py`，测试放 `tests/test_pmx_motion_repair.py`，并同步
   `pypmxvmd/common/pmx/__init__.py` 与 `pypmxvmd/__init__.py` 的惰性公开导出。
3. 第一节点只实现 `diagnose -> propose candidates`：输出不可变、可 JSON 序列化的 dry-run
   计划，不调用 transaction/writer，不生成 PMX/VMD，不实现 apply。
4. 候选至少携带稳定 ID、类别、状态、置信度、source hash/precondition、字段路径、before/after、
   证据、依赖/冲突和 blocked/unrepairable 原因；所有值必须可由调用方检查和修改后再选择。
5. 用合成 fixture 锁定多候选与分离语义，再对四个真实 PMX + PV809 仅做本地只读 smoke；
   不把真实语料、输出或候选文件加入 Git。

## 待办

- [ ] 冻结候选/计划/状态数据结构及 JSON schema。
- [ ] 为根位移生成彼此独立的“标准 center/groove 根链”与“显式 VMD 名称重映射”候选。
- [ ] 为 Botan 的左右足 IK 大腿 link 限位生成独立候选；不得与根位移候选捆绑。
- [ ] 对歧义名称、缺少身体锚点、证据不足或无法安全编辑的情况返回 blocked/unrepairable。
- [ ] 补合成/API/边界测试、真实只读 smoke、checkpoint 更新与关键节点提交。
- [ ] 后续才设计 caller edits/selects 与 apply 的事务、strict reparse、源保护、rollback 和 diff。

## 关键决策与上下文（恢复任务必读）

- VMD 的 6,600 帧整角色根轨迹位于 `センター`；`全ての親`/`全ての親2` 只有 frame 0
  单位变换。Botan 和现有候选没有 `センター`，TDA/Fubuki 有且连接身体根链。
- 根位移与脚部 IK 是两个问题。Botan 足 IK 的 target/parent/link、Display Frame 和 VMD IK
  开关均能映射；现有候选只移除左右大腿 link 限位，未修复根位移，也不是黄金答案。
- 不得自动把 `センター` 映射到 `全ての親`：这可能同时移动足 IK parent，语义不同。
- Display Frame、PMX visible/enabled 是编辑器状态，不等于 VMD 运行时 IK 开关；诊断
  `ready` 也不等于 Saba/MMD 运行时或视觉批准。
- 所有推断均为候选，调用方明确选择前不得 apply。Rebuilder 与 Saba 继续冻结，不修改。
- 真实 PMX/VMD/VPD 原件只读；禁止覆盖、提交或把部分修复候选描述为最终答案。
- 工作树预期只保留用户的未跟踪 `data/` 与来源不明的 `0011_*handoff.md`；不要 reset、
  checkout、clean、移动、归档或提交它们。

## 验证方式

恢复基线：

```powershell
git status --short --branch
git log -6 --oneline --decorate
uv run --python 3.11.12 --no-sync pytest -n auto tests/test_pmx_motion_diagnostics.py tests/test_api_compatibility.py tests/test_api_integration.py -ra
```

候选层节点至少执行：

```powershell
uv run --python 3.11.12 --no-sync black --check <变更 Python 文件>
uv run --python 3.11.12 --no-sync isort --check-only <变更 Python 文件>
uv run --python 3.11.12 --no-sync mypy --follow-imports=skip <候选层模块>
uv run --python 3.11.12 --no-sync flake8 --max-line-length=88 <变更 Python 文件>
uv run --python 3.11.12 --no-sync pytest -n auto tests/test_pmx_motion_repair.py tests/test_pmx_motion_diagnostics.py tests/test_api_compatibility.py tests/test_api_integration.py -ra
python C:\Users\Administrator\.codex\skills\project-ai-normalize\scripts\newdoc.py --root G:\CodingSpace\Project\pypmxvmd check
git diff --check
```

本交接只整理内部文档，没有修改代码或重跑测试；以上 `35/85 passed` 为 `305e2fe` 节点的
最近验证结果。没有运行全量或 benchmark，因为交接阶段无代码变更。
