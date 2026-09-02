# 0001_canonical材质纹理事务派生路径未同步

> 分类: questions  |  发现: 2026-09-01  |  状态: 已修复  |  严重级别: 中

## 现象

Rebuilder canonical 后端执行 `SetMaterialTexture` 时，事务 strict reparse
报告 `model.materials[0].texture_path` 与重读值不一致，输出没有提交。

## 复现步骤

1. 加载包含两张纹理的 PMX 2.0 文档。
2. 在 `PmxEditTransaction` 中同时更新 `texture_index` 或
   `sphere_texture_index` 与球面模式。
3. 提交事务并执行 strict reparse。

## 排查过程

Rebuilder 的 canonical 字段回归稳定触发失败；对比事务候选模型和 writer
重读模型后，索引值相同但候选模型仍保留旧的派生路径。

## 根本原因

`update_material_texture()` 只写入两个索引字段，没有同步
`PmxMaterial.texture_path` / `sphere_path`。writer 依据索引序列化，重读时会
生成新路径，因此事务语义比较拒绝提交。

## 修复方案

在 `pypmxvmd/common/pmx/transaction.py` 中，索引通过引用校验后立即从当前
纹理表派生对应路径；`-1` 哨兵映射为空字符串。新增事务回归覆盖主纹理切换、
球面纹理清除和路径值，并由 Rebuilder canonical Joint/Material 回归复核。

## 如何避免再犯

- 任何修改 PMX 引用索引的事务 API 都必须同步维护模型中的派生显示字段。
- canonical 事务测试要覆盖“索引、派生路径、strict reparse”三者，而不只检查
  统一视图中的索引。
