# 0002_canonical刚体形状尺寸校验误拒球形原件

> 分类: questions  |  发现: 2026-09-01  |  状态: 已修复  |  严重级别: 中

## 现象

Rebuilder 的已识别胸部物理 canonical 计划在真实只读 PMX 临时写出时失败：
`rigid_body.size must have positive dimensions`。参考模型中的 Sphere 刚体尺寸形如
`(radius, 0, 0)`，属于 PMX 形状语义允许的未使用轴为零，并非损坏数据。

## 排查过程

1. `build_recognized_breast_physics_plan()` 生成的刚体字段、before 值和源哈希均正确。
2. canonical 后端在 `PmxEditTransaction.update_rigid_body()` 更新质量/阻尼时触发了尺寸校验。
3. 事务校验原先无视 `RigidBodyShape`，对 Sphere、Capsule、Box 统一要求三轴大于零。
4. PMX 规格与现有 Rebuilder 读取器均按形状解释尺寸：Sphere 只消费半径，Capsule 消费半径/高度，
   Box 消费三轴半尺寸。

## 根本原因

事务层把“尺寸向量长度为 3”误当成“三个分量都必须为正”，没有区分 PMX 形状实际消费的尺寸轴。
这会让 canonical 编辑无法修改包含合法球形或胶囊形刚体的真实模型。

## 修复方案

- 在 `pypmxvmd/common/pmx/transaction.py` 增加按 `RigidBodyShape` 解释的尺寸校验：
  Sphere 检查 X，Capsule 检查 X/Y，Box 检查 X/Y/Z；所有分量仍必须有限且为 3 项。
- `add_rigid_body()` 与 `update_rigid_body()` 共用该校验；组件预检同步使用相同语义。
- 新增 `tests/test_pmx_physics_components.py` 的 Sphere/Capsule/Box 合法尺寸与 Capsule 非法尺寸回归。
- Rebuilder 真实胸部 canonical 计划在临时目录写出、strict 重解析并保持源文件不变。

## 如何避免再犯

- PMX 几何/物理向量校验必须先按枚举确定字段语义，再检查有效范围；不能把未使用轴的零值当成损坏。
- canonical 事务修改已有记录时，必须对真实私有语料写入临时路径并验证源哈希不变。
- 形状枚举、各合法尺寸分支和非法边界必须保留单元回归。
