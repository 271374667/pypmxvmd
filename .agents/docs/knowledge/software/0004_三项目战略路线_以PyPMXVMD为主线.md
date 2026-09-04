# 0004_三项目战略路线：以 PyPMXVMD 为主线

> 分类: knowledge/software | 创建: 2026-09-04 | 适用范围: PyPMXVMD、PmxPhysicsRebuilder、Saba 协作边界
> 关键词: AI 操作层、PMXEditor、IK 修复、候选、验证器、Rebuilder 冻结

## 背景 / 结论

当前正确目标不是优先迁移 Rebuilder 后端，而是先让 PyPMXVMD 成为 Python-only 的 AI 模型
操作层，逐步覆盖 PMXEditor 的代码层能力。三项目的主线和职责固定为：

| 项目 | 当前职责 | 当前不做 |
| --- | --- | --- |
| PyPMXVMD | PMX/VMD/VPD 格式层 + 推断/候选层；事务、引用闭包、验证、写出和编辑 API | 不把推断猜测写成确定事实；不覆盖源文件 |
| PmxPhysicsRebuilder | 长期通用恢复工具的规划与历史实现 | 在 PyPMXVMD 成熟前不继续迁移或修改后端 |
| Saba | 独立结构/动作/物理运行时验证器 | 不承担 PMX 编辑、不继续增加优化选项、不写回生产模型 |

## 目标能力

最终 PyPMXVMD Python API 需要覆盖 PMX 2.0/2.1、Soft Body、Morph、Display Frame、VMD/VPD、
模型合并/拆分/删除/重排、纹理/Toon/Sphere/材质资源复制、换头换衣服、权重迁移、复杂权重
与布局修改、QDEF、可变长 IK link、任意物理组件，以及损坏模型的 IK 恢复和空物理模型的
物理生成。实现按难度分阶段，但四类能力都属于第一阶段路线，不再把它们拆给 Rebuilder 先做。

## 第一阶段执行顺序

1. 损坏 IK 自动恢复：狮白牡丹为损坏样本，TDA 与 Fubuki 都作为健康参考；候选修复文件只作差异样本。
   `PV809_ANU_P1_00_out.vmd` 是完整 IK 与根位移动作，整角色根位移不动要单独建模和诊断；
   根位移验收比较非零、方向和时序等相对轨迹，不要求跨模型绝对 PMX 单位完全相同。
2. 换头/换衣服与权重迁移：建立依赖闭包、显式映射、候选选择和静态/控制面板两种输出。
3. PMXEditor 常用编辑 API：格式版本、Soft Body、Morph、Display Frame、VMD/VPD 及集合级操作。
4. 空物理模型自动生成：候选化生成刚体、Joint、骨骼拓扑和权重，配合运行时验证。

## API 设计原则

- 推断层和格式层同在 PyPMXVMD，但禁止互相越界。
- 所有推断结果都是候选：支持 dry-run、计划 JSON 导出、调用方修改字段后应用、差异报告和
  多候选并列；无法证明安全时返回明确的 `unrepairable`/`blocked` 结果。
- 读取、分析、候选生成不写源文件；应用只写新路径，并保留 source hash、before/after、
  stable ID、索引映射、strict reparse 与 rollback 证据。
- 语义一致是主要目标；未修改区域字节保持不变是优先约束，但结构变化时不承诺全文件字节一致。

## 验证与发布边界

Saba 优先用于结构诊断、VMD 回放、IK/根位移和物理异常的独立验证；它的 trajectory、metrics
或 preview 不能单独证明“自然”或替代目标播放器。PMXEditor v0.2.2.2 及目标播放器是最终
兼容性确认方。任何生产 PMX、正式预设和发布物都必须另行得到用户授权。

## 迁移说明

旧的 0047 文档记录了当时“先迁移 Rebuilder、再由 Saba 验证”的阶段性方案，仍保留作历史证据，
但不再作为下一步指令。当前交接以 `.agents/docs/checkpoint/0001_当前进度与接手指南.md` 和
`.agents/docs/todo/0006_PyPMXVMD第一阶段AI操作层路线.md` 为准。
