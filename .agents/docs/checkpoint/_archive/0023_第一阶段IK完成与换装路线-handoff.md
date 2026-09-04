> 归档时间: 2026-09-04  |  归档原因: 任务已完成  |  原路径: .agents/docs/checkpoint/0023_第一阶段IK完成与换装路线-handoff.md

# 0023_第一阶段IK完成与换装路线-handoff

> 关联任务: `.agents/docs/todo/0006_PyPMXVMD第一阶段AI操作层路线.md`  |  更新: 2026-09-04  |  进度: 路线第 1 项完成，第 2 项待接手
> 最近代码 commit: `51bc758`（PMXEditor 根链变形顺序修复）
> 最近文档 commit: `c0fd2a2`（实际为 checkpoint/todo 同步，oco 错误生成 server 标题）

## 已完成

- 第一阶段损坏 IK 已建立完整 `diagnose -> propose candidates -> caller edits/selects -> apply`
  Python 协议。诊断、候选和选择保持只读；apply 只接受 hash-guarded 路径并创建不存在的新 PMX。
- 根链候选、显式 VMD 名称重映射候选和左右脚 IK 限位候选保持独立；从未自动把
  `センター` 映射到 `全ての親`，现有 leg IK candidate 也始终只作部分差异样本。
- 首个 Botan 输出在 Saba 中正常，但因 `グルーブ(276) -> 腰(2)` 为同层前向父索引而被
  PMXEditor 否决。`51bc758` 把新增根骨和既有后代的 `deform_layer` 调整纳入不可省略的
  候选 diff、precondition、选择校验和 apply。
- 修正输出位于忽略的
  `temp/0003_第一阶段Botan模拟/data/ShishiroBotan_1.551_root_leg_ik_ordered_simulation.pmx`，
  SHA-256 为 `8cbfe847d47bc3e5e5aced325962871b09a1db35175928164337450b13291845`。
  `センター/グルーブ` 为 layer 0，`腰` 为 layer 1，源 PMX/VMD hash 未变化，非 Bone 字节和
  Morph 语义保持；Saba validate/run/inspect 和五点轨迹回归通过。
- 用户最终确认修正输出的 IK 正常。仍存在的物理异常按用户要求延后，已单独登记为
  `.agents/docs/todo/0007_Botan物理异常后续诊断.md`，不得回并到 IK 修复。
- 代码验证：`tests/test_pmx_motion_repair.py` 为 `29 passed`；运动修复、诊断、validator、
  model validation、transaction 与 API 定向组合为 `149 passed`（均 `pytest -n auto`）。
  Black、isort、局部 mypy、flake8、compileall、文档引用和 `git diff --check` 均通过。
- 上一份已完成的活动 checkpoint 已移入归档目录，不再作为接手入口。

## 进行中（下一步从这里继续）

1. 进入 `.agents/docs/todo/0006_PyPMXVMD第一阶段AI操作层路线.md` 的第 2 项：换头、换衣服
   与权重迁移。先完整阅读 `.agents/docs/todo/0003_换装API补齐实施计划.md` 和
   `.agents/docs/todo/0004_换装真实需求与验收标准.md`。
2. 不要重做 todo `0003` 已完成的 Phase 0.5–6。先对照当前代码、测试和忽略的
   `temp/换装研究/` 审计真实停点，确认现有 `inspect/find/dependency/preview/plan/apply/compare`
   能力与第一阶段“多候选、调用方修改/选择”要求之间还缺什么。
3. 第一节点只做只读差距报告和 dry-run 候选协议设计；在调用方明确选择前不生成新的 PMX，
   不覆盖已有 outfit 输出或任何真实 source/target。
4. 将真实换装人工验收与通用 API 缺口分开：已有 Phase 1–6 结构测试不能替代透明度、穿模、
   骨骼、纹理和物理的目标渲染器验收。

## 待办

- [ ] 完成换装/权重迁移现有能力与第一阶段 AI 候选协议的差距审计。
- [ ] 为缺口确定一个可独立验证的首个代码节点，更新本 checkpoint 后再实施。
- [ ] 完成第一阶段路线第 2 项后进入 PMXEditor 常用 API 覆盖。
- [ ] Botan 物理异常按 todo `0007` 的独立优先级处理，当前不启动。

## 关键决策与上下文（恢复任务必读）

- 三项目主线不变：PyPMXVMD 是 AI 操作层；Rebuilder 冻结；Saba 仅作独立验证器。
- 真实 PMX/VMD/VPD 原件只读；所有输出只能写新路径。`data/` 不提交，`temp/` 产物不提交。
- 不触碰来源不明的未跟踪
  `.agents/docs/checkpoint/0011_0047三项目后端迁移继续-handoff.md`。
- 换装底层 API 已有大量实现和真实副本输出，接手时必须以代码、测试和 todo `0003` 的完成项
  为准；路线第 2 项不是从零重写换装系统。
- 静态烘焙与保留控制面板继续作为独立候选；Bone 映射必须显式且可审计；无法闭合依赖时
  fail closed。物理资源策略不能隐式跟随 IK 或换装选择。
- `51bc758` 由 `oco -y` 生成与 diff 相关的提交；`c0fd2a2` 也由 `oco -y` 执行，但标题错误地
  写成 server/PORT，实际范围只有 `0001`、`0022`、todo `0006` 三份内部文档。未经用户明确
  许可不得 amend/reset/改写这些历史。
- 由于 `oco -y` 已再次产生与 staged diff 明显无关的标题，后续提交符合
  `.agents/rules/05_git_and_commits.md` §4 的失败降级条件，应手写中文 Conventional Commit，
  并在交付说明中记录原因。

## 验证方式

恢复时先执行：

```powershell
git status --short
git log -5 --oneline --decorate
uv run --python 3.11.12 --no-sync pytest -n auto -m "not benchmark" -q
python C:\Users\Administrator\.codex\skills\project-ai-normalize\scripts\newdoc.py --root G:\CodingSpace\Project\pypmxvmd check
```

本交接不要求重新生成或覆盖 Botan 输出。换装节点的定向测试范围应在差距审计后按实际影响面
确定，benchmark 仍须 `-n 0`。
