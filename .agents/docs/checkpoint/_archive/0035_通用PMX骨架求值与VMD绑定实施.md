> 归档时间: 2026-11-28  |  归档原因: 0011 已完成  |  原路径: .agents/docs/checkpoint/0035_通用PMX骨架求值与VMD绑定实施.md

# 0035_通用PMX骨架求值与VMD绑定实施

> 关联任务: todo/_archive/0011_通用PMX骨架求值与VMD绑定实施.md  |  更新: 2026-11-28
> 核心求值 commit: `e7aa6b3`、`8c2258b`、`dc85ccb`。采样回归基线 `5e6d6af`。

## 已完成
- 读取并核对 0004 设计、项目架构与代码/测试约束；创建 todo 0011，激活后原 todo 0003 自动回队。
- 方案实现范围包括骨架索引/FK、VMD 绑定、变形与付与、受限 IK、相机/Morph 依赖及编辑保护。
- 已实现骨架快照、依赖查询和 FK。VMD Bone/Morph/IK 绑定、付与、Bone/Group Morph、外部变换、受限 CCD 与残差诊断已接入公开 API。
- 20 项定向测试通过。新增源码和测试的 ruff、ty 通过。顶层门面 ruff 122 项与父提交计数及规则分布一致，ty 通过。
- 相机位姿支持时间与场景变换，相邻帧切镜和投影状态独立返回。支持显式左端曲线和 IK 首键前持值。重复 Bone 轨道的冲突会阻断相关姿态。
- 五骨合成轨迹覆盖四通道 Bézier、VMD 开关、绑定输入与手工输入等价；自定义骨骼的字段级修改和插键覆盖源哈希、未选字段、各段和未知尾缀。
- 对本机独立备份 Tda、YYB、Sour 的 676 根骨骼逐帧对拍 Saba `f259252`（Bullet 3.25、30 fps、0–2 帧、物理关闭）。第 2 帧 IK 开启时最大位置差分别为 0.03355、0.006721、0.002800 个模型单位。原件哈希通过。报告在 `temp/0007_骨架求值验收/outputs/pose-audit.json`。
- `uv run pytest -n 4 -m 'not benchmark and not corpus' -k 'not real_corpus' -ra` 933 passed。纯 Python wheel 隔离安装后的 FK/IK 和空相机查询通过，安装未引入额外依赖。
- `8c2258b` 后增加重叠 Morph 路径、共线两节折叠、双活动轴加非零锁定角、Local Axis 正交基底、
  原始定宽名称证据及重复 IK 隔离。新增核心测试 29 项。全量非 benchmark 1036 passed，
  36 条旧 VMD 定宽名称告警，10 个本地语料哈希匹配独立备份。非语料筛选为 940 passed。
- 最新纯 Python wheel 在隔离 Python 3.11 环境用 `--no-deps` 安装，IK、FK、空相机采样与视线计算通过。
- `PmxEyeAim` 用同帧眼骨中心、父级及付与计算动画旋转。Tda 和 YYB 实模闭环仅插入
  `左目`，视线单位方向向量误差分别 5.64e-9 和 7.79e-9。骨架和视线报告分别为
  `temp/0007_骨架求值验收/outputs/pose-audit.json` 和 `gaze-audit.json`。
- 目标播放器的五骨探针、静态曲线和 IK 对照、相机动作与输入哈希已备齐，
  位于 `temp/0007_骨架求值验收/data/mmd-probe-v4/`。VPVP 官方 MMD 9.32 x64
  已解压到同一实验目录的 `reference/mmd-vpvp-x64/`。
- 同一 PMX 2.0 在 Saba `f259252` 采集 11 帧，在 Blender 4.5.11 /
  MMD Tools 4.5.13 采集 5 帧姿态和 3 张预览。Blender 第 5 帧 Root 约
  `(1, 3, 5)`，第 8 帧 Tip 仍在 `(1, 5, 0)`。两项差异留作目标 MMD 区分。
  相机 0、0.5、1 帧的原生位置与朝向误差均低于 `2e-6`，投影一致。
- 本节点相关 pytest `-n 0` 31 passed。报告、渲染与手动采集步骤见
  `temp/0007_骨架求值验收/outputs/` 和 `docs/MMD对拍.md`。
- 后续对照确认 v4 的 64 字节区曲线副本并未同步。新主探针
  `temp/0007_骨架求值验收/data/mmd-probe-v5/` 保持副本一致，并增加单独的物理占位输入。
  Blender v5 第 5 帧 Root 为 `(1, 5.25, 5)`，与右端解析平移一致。
  Arm 旋转差接近归一化线性插值的预测，第 8 帧 Tip 差异保留。Saba 第 5 帧与左端平移一致。
  原始 v4 和 v5 收据均保留。新增两种物理占位回归，定向 pytest `-n 0` 33 passed。
- 用户指定 Saba MCP 完成外部对照。后端 `15eca1492c72007474ce94a288992535fa50fcfb`
  与 Bullet 3.25。五骨组核对 11 帧，另跑只改两个物理占位字节的输入，关闭物理时
  55 个骨骼变换完全相同。实模 Tda、YYB、Sour 均核对 0–2 帧、模型 SHA-256 和完整索引。
- Saba MCP 五骨第 5 帧小于 `1e-6` 位置与 `1e-4°` 角度容差，IK 开关后的末端关键帧位置符合解析值。
  开启 IK 的实模第 2 帧位置差见 `outputs/saba-mcp-audit.json`；Sour 腰取消骨旋转差约 7.82°。
  同一实验目录的 `outputs/saba-mcp-five-preview/` 有第 0、5、8 帧预览。
- Blender 补采集确认第 8、10 帧已读到 IK 打开，但有效 IK 约束仍是零权重，
  不能用此 Blender 差异判断求解器精度。相机仍采用 Blender 对照。
- 本轮未改库代码。最新回归为 1038 passed、36 warnings，非语料筛选为 942 passed。

## 进行中（下一步从这里继续）
- 库内全部交付和本次指定的 Saba MCP 验收已覆盖。留存原版 MMD 9.32 复测夹具和说明。

## 待办
- 若后续需要原版 MMD 9.32 认证，需独立采集 `temp/0007_骨架求值验收/docs/MMD对拍.md`
  所列的窗口证据。当前实现与验收不声称原版 MMD 等价。

## 关键决策与上下文（恢复任务必读）
- 运行时保持标准库；复用 `VmdRotation` 与 `VmdSampler`，不改动现有采样器默认兼容行为，除非独立测试证明其现行为错误且变更有明确策略。
- 坐标为 PMX 原生模型空间，四元数为 xyzw；父级和依赖输入以源索引识别。未实现/缺输入能力须诊断，不返回伪造的有效姿态。
- 手工输入与绑定输入共用求值 API；编译/绑定快照必须独立于后续模型修改。
- 探索原文已确认实施，将归档到 `.agents/docs/explore/_archive/` 并由本 todo 追踪。

## 验证方式
- 每节点执行定向 pytest、修改文件的 ruff/ty 检查和 `git diff --check`；阶段收尾执行全量非 benchmark 测试与 `uv run ty check pypmxvmd`。
- 公开测试仅使用内存合成模型和 `tmp_path`；真实模型语料只读且不作必要依赖。
