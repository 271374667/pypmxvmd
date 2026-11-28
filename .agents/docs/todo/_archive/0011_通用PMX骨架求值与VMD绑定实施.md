> 归档时间: 2026-11-28  |  归档原因: 完成骨架求值与用户指定的 Saba MCP 验收  |  原路径: .agents/docs/todo/0011_通用PMX骨架求值与VMD绑定实施.md

# 0011_通用PMX骨架求值与VMD绑定实施

> 状态: 已完成  |  创建: 2026-11-28  |  完成: 2026-11-28
> 优先级: 高  |  关联 checkpoint: checkpoint/_archive/0035_通用PMX骨架求值与VMD绑定实施.md

## 背景
立项时已有 PMX 骨骼、Morph、IK 数据及 VMD 采样和编辑事务，需新增按索引求值与绑定闭环。
需求见 `.agents/docs/explore/_archive/0004_通用PMX骨架求值与VMD绑定设计.md`。

## 目标（验收标准）
- [x] 从 PMX 快照编译稳定索引和依赖，公开只读骨架查询；支持多根、自定义骨骼名、按索引闭包、静止姿态及模型/场景空间 FK。
- [x] 公开冻结姿态输入/结果值对象；手工姿态和 VMD 绑定姿态走同一求值入口，局部/全量查询及随机帧求值结果一致。
- [x] 绑定 VMD Bone、Morph、IK 轨道，报告未绑定、歧义、编码冲突、重复帧和过期来源；显式映射可消解可处理的名称歧义。
- [x] 按已验证语义实现变形层、旋转/平移付与、Bone/Group Morph 和受限 CCD。失去前置输入时报告影响范围。
- [x] 提供独立相机位姿、Morph 依赖和同帧视线计算。VMD 事务写出保护未选字段、轨道及尾缀。
- [x] 以无第三方运行依赖的合成用例验证所列核心行为，新增模块 ruff 和 ty 检查通过。
- [x] 更新公开 API、架构、设计验收记录和 checkpoint，明确外部对照范围。
- [x] 按用户收尾指令，以 Saba MCP 进行五骨、物理占位和真实腿足 IK 数值对照。相机比较使用已有的 Blender 采集。

## 阻塞 / 依赖
- Saba 与目标 MMD 的数值/视觉兼容核验属于独立证据层。没有可复现的目标播放器观测时，记录已验证的合成语义和未验证边界。
- 本次验收采用用户指定的 Saba MCP。原版 MMD 9.32 未采集，实模数值差异见设计验收表。
- 保持核心运行时零依赖，不新增三方库。

## 完成记录
- `e7aa6b3` 骨架求值与绑定。 `8c2258b` 相机位姿和绑定诊断。后续节点补充复杂限位、Local Axis、眼骨回读及实模证据。
- `uv run pytest -n 4 -m 'not benchmark' -ra` 含本地语料共 1036 通过。现有旧 VMD 名称截断告警 36 条。
  Tda、YYB、Sour 的 Saba 三帧结果及视线字节证据见 `temp/0007_骨架求值验收/outputs/`。
- 五骨 PMX 2.0、探针与静态 VMD、相机轨及手动 MMD 采集步骤都已生成。
  Saba 与 Blender/MMD Tools 使用相同输入实测，Blender 相机三个时刻与库结果一致至 `2e-6`。
  骨骼曲线及 IK 差异均单独登记。入口和外部观测边界见 checkpoint 0035。
- 修正五骨探针的重复曲线块。v5 的 Blender 右端与 Saba 左端平移均得到核对，
  已加物理占位回归，见 `5e6d6af`。
- Saba MCP `15eca149` 成功跑完两组五骨动作和 Tda、YYB、Sour。镜像坐标、
  帧号及索引在收据中对齐，五骨关键断言通过，实模误差分别记录，原件哈希未变。
- 最终 `uv run pytest -n 4 -m 'not benchmark' -ra --tb=short --disable-warnings` 为
  1038 passed、36 warnings。非语料筛选为 942 passed。Saba MCP 五骨预览及逐帧报告已留存。
