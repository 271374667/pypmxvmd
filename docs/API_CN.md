# PyPMXVMD API 文档

PyPMXVMD 是一个用于解析和修改 MikuMikuDance (MMD) 文件的 Python 库。

**版本**: 2.12.0
**Python要求**: >= 3.11, < 3.16（CPython 3.11–3.15）
**加速**: 支持可选 Cython 解析、二进制 I/O 与 IK 求值；扩展不可用或 IK 求解失败时自动回退到 Python。

---

## 目录

- [快速开始](#快速开始)
- [顶层API](#顶层api)
  - [二进制文件操作](#二进制文件操作)
  - [VMD 文档与保真编辑](#vmd-文档与保真编辑)
  - [PMX 骨架求值与 VMD 绑定](#pmx-骨架求值与-vmd-绑定)
  - [VMD 轨道与采样](#vmd-轨道与采样)
  - [表情目录与面部控制](#表情目录与面部控制)
  - [文本文件操作](#文本文件操作)
- [数据模型](#数据模型)
  - [VMD模型](#vmd模型)
  - [PMX模型](#pmx模型)
  - [VPD模型](#vpd模型)
- [解析器](#解析器)
- [枚举类型](#枚举类型)
- [使用示例](#使用示例)
- [错误处理](#错误处理)
- [兼容性说明](#兼容性说明)
- [许可证](#许可证)

---

## 快速开始

### 安装

```bash
# 仅安装核心解析/写入功能
pip install pypmxvmd

# 使用表面拟合等高级数值功能
pip install "pypmxvmd[all]"

uv add pypmxvmd
```

### 基础用法

```python
import pypmxvmd

# 自动检测文件类型并加载
data = pypmxvmd.load("motion.vmd")

# 保存文件
pypmxvmd.save(data, "output.vmd")
```

---

## 顶层API

PyPMXVMD 提供了简洁的顶层函数，用于文件的加载和保存。

### 二进制文件操作

#### `pypmxvmd.load(file_path, more_info=False, *, mode=None, implementation="auto", strict_eof=None, track_spans=False)`

自动检测文件类型并加载。

**参数**:
- `file_path` (str | Path): 文件路径
- `more_info` (bool): 是否显示详细解析信息
- `mode`、`implementation`、`strict_eof`、`track_spans`: 仅用于 PMX

**返回**: `VmdMotion` | `PmxModel` | `PmxParseResult` | `VpdPose`

**异常**: `ValueError` - 不支持的文件类型

```python
data = pypmxvmd.load("model.pmx")
```

---

#### `pypmxvmd.save(data, file_path, *, mode=None)`

自动检测数据类型并保存。

**参数**:
- `data`: `VmdMotion` | `PmxModel` | `VpdPose` 对象
- `file_path` (str | Path): 输出文件路径
- `mode`: 仅用于 PMX，默认 `canonical`

```python
pypmxvmd.save(model, "output.pmx")
```

---

#### `pypmxvmd.load_vmd(file_path, more_info=False) -> VmdMotion`

加载VMD动作文件。

**参数**:
- `file_path` (str | Path): VMD文件路径
- `more_info` (bool): 是否显示详细解析信息

**返回**: `VmdMotion` 对象

```python
motion = pypmxvmd.load_vmd("dance.vmd")
print(f"骨骼帧数: {len(motion.bone_frames)}")
```

---

#### `pypmxvmd.save_vmd(motion, file_path)`

保存VMD动作文件。

**参数**:
- `motion` (VmdMotion): VMD动作对象
- `file_path` (str | Path): 输出文件路径

```python
pypmxvmd.save_vmd(motion, "output.vmd")
```

---

### VMD 文档与保真编辑

`load_vmd_document(source, *, options=None)` 与 `parse_vmd_document(data, *, options=None)`
扫描 VMD 0002 并保留源字节、SHA-256、原始模型名字段、诊断和区间。用
`document.section(VmdSection.MORPH)` 查询包含计数的半开区间。
`document.read_section_bytes(kind)` 在段缺失时返回 `None`。`read_*_frames()` 按需解码指定段。
Bone 原始记录提供局部 xyzw 与 64 字节插值，相机原始记录保留弧度、24 字节插值和透视标志。

`VmdReadOptions` 可显式允许 Morph 之后在完整段边界缺少后续段，或保留完整 IK 段后的不透明尾缀。
语义入口 `load_vmd()` 和 `save_vmd()` 支持 VMD 1 与 VMD 0002。二进制名称采用 cp932。
旧文件的定宽名称若在字段末尾截断了双字节字符，语义读取会告警并返回可解码前缀，文档保留整个原始字段。
写入时拒绝嵌入 NUL、不可编码和超过字段宽度的名称。

```python
from pypmxvmd import apply_vmd_edit, load_vmd_document
from pypmxvmd.common.models.vmd import VmdMorphFrame

document = load_vmd_document("dance.vmd")
plan = document.edit().set_morph_keys(
    [VmdMorphFrame("あ", 60, 0.8)], mode="upsert"
).plan()
preview = plan.to_bytes()
result = apply_vmd_edit(plan, "dance-edited.vmd")
```

用 `rename_model()` 改模型名，用 `replace_morph_frames()` 或 `replace_morph_tracks()`
替换整段或指定轨道。删除时使用 `delete_morph_keys()`，选择器可由
`MorphKeySelection.from_keys(...)` 或 `MorphKeySelection.from_tracks(names, start_frame, end_frame)`
构建。精确选择拒绝重复来源键，半开窗删除命中的全部记录。
`set_bone_transforms()` 只写入显式指定的位置或旋转，保留其他字段与插值块中的物理标志。
其他段可按类型替换，或用 `replace_sections_from(donor, sections)` 原样复制。发布校验来源哈希，
目标必须是支持硬链接的文件系统上的新路径。便捷入口 `replace_vmd_morphs()` 替换整个 Morph 段。

### VMD 轨道与采样

`VmdSelection` 指定段、轨道原名与半开帧窗。`index_vmd_tracks()`、`select_vmd_frames()`、
`shift_vmd_frames()` 和 `clip_vmd(motion, start_frame, end_frame, rebase=True)` 操作语义动作，
`remap_vmd_tracks()` 可选择 Bone、Morph 或 IK 名称域。`merge_vmd_tracks()` 支持逐键合入和整轨替换。
`retime_vmd()` 接收显式的帧映射与取整策略。`VmdSampler(document).sample(source_frame, output_frame=...)`
按各段的规则计算姿态。`resample({输出帧号: 来源时间, ...})` 将明确选定的采样点烘焙到新文档。

### PMX 骨架求值与 VMD 绑定

2.9.0 起提供只读骨架求值 API，实现在 `pypmxvmd/common/kinematics/`。骨架与动作各编译或绑定
一次，之后可以按任意顺序查询整数帧和子帧。

```python
from pypmxvmd import (
    PmxPoseEvaluator, PmxPoseInput, PmxSkeleton, PmxTransform,
    VmdCameraSampler, VmdPoseBinding, load_pmx, load_vmd_document,
)

skeleton = PmxSkeleton.compile(load_pmx("model.pmx"))
motion = load_vmd_document("motion.vmd")
binding = VmdPoseBinding.bind(skeleton, motion)
evaluator = PmxPoseEvaluator(skeleton)
frame = evaluator.evaluate(binding.sample(12.5), bone_indices=(0, 4))
root = frame.bone(0).model_transform
manual = evaluator.evaluate(PmxPoseInput(bone_deltas={0: PmxTransform((1, 0, 0))}))
camera = VmdCameraSampler(motion).sample(12.5)
```

- `PmxSkeleton.compile` 保留原始 PMX 骨骼和 Morph 索引。重新编辑模型后需要重新编译并重新绑定。
- `dependencies(indices)` 给出前置节点、受影响节点、IK 控制骨和 Morph。`name_indices(name)` 与
  `morph_name_indices(name)` 按原始名称查询索引。姿态使用 PMX 原生坐标和 xyzw 四元数。省略
  `bone_indices` 返回整骨架，提供 `scene_root` 才返回场景空间变换。
- `PmxPoseInput` 按索引接受 Bone 增量、Morph 权重和 IK 开关。手工输入默认关闭 IK。VMD 默认
  启用无开关轨的链，首键前使用同一默认值。用 `VmdPoseBindingOptions(ik_before_first="first_key",
  bone_curve="left")` 可选择首个开关键向前持值和左端曲线。显示标志独立于 IK。
- 绑定按唯一可编码的日文原名匹配，也可以按段提供显式映射。`binding.report` 记录重名、编码
  冲突和重复键等诊断。绑定结果只能用于生成它的那份骨架快照。
- 求值覆盖 FK、付与、固定轴扭转、Bone/Group Morph 和受限 CCD。普通付与取来源骨的有效局部
  增量；AppendLocal 把来源骨的模型变换表达在接收骨父级坐标中。IK 结果记录开关来源、迭代数、
  残差和停机原因。多条链按阶段、变形层和索引依次执行。
- 2.11.0 起, 编译版把 CCD 主循环与全骨架 FK+IK 级联下沉到 C 层, 只把被请求的骨骼物化成
  Python 对象。扩展不可用或求解失败时会恢复当前链状态并由纯 Python 求解器重试。
  项目自带基准在单台 Windows 机器上实测端到端约 18–26 倍、IK 内核约 30 倍; 这些是
  本机趋势数据, 不构成跨平台性能承诺。
- 2.12.0 起, 原生常驻 FK 按本次依赖闭包判断: 闭包不含外部父级、物理后变形或无效固定轴
  骨骼时启用原生路径, 包含时继续回退 Python 并保留诊断。VMD 骨骼帧与名称在首次解码后缓存,
  PMX 顶点/Morph 读取合并定宽字段, `PmxEyeAim` 复用静态约束与视线基底缓存。均为内部优化,
  公开 API 不变。
- `PmxPoseOptions` 选择求值阶段（`before_physics` / `after_physics`），提供按外部父级键编号的变换，
  以及按骨骼索引的物理后模型变换。缺少必要输入或遇到未支持的依赖时，受影响骨骼的变换为
  `None`，并附上依赖路径。物理由调用方求解，库只接收结果。
- `PmxMorphDependencies(skeleton).query(indices)` 展开 Group 路径、累计权重和跨树重叠。
  Flip 与 Impulse 通过诊断字段报告。
- `VmdCameraSampler` 从内嵌或独立相机轨读取位置、关注点、前向、上向、投影模式和视野。
  默认在相邻键之间保持前一镜头。时间映射和场景根变换可以显式提供，空轨返回 `None`。
- `PmxEyeAim(skeleton).calculate(pose, eye_index, target)` 使用同帧眼骨和父级变换，返回带偏航、
  俯仰上限的局部旋转，可直接交给 `MorphController.eyes.set_rotation`。
- `skeleton.bone(index).local_basis()` 提供正交的 Local Axis 基底。手工输入和 VMD 输入都使用
  PMX 原生坐标，编辑器轴坐标由调用方显式转换。

`PmxMorphDependencies` 与 `PmxEyeAim` 复用同一份骨架快照，查询和校准都不写回模型：

```python
from pypmxvmd import PmxEyeAim, PmxMorphDependencies

full = evaluator.evaluate(binding.sample(12.5))
morph_report = PmxMorphDependencies(skeleton).query([3])
gaze = PmxEyeAim(skeleton).calculate(full, 12, camera.position)
```

详细的播放器对照范围见开发验收记录。编辑动作继续通过 VMD 编辑事务精确指定轨道、关键帧和字段。

### 表情目录与面部控制

`get_expression_profile("tda_miku_v4x@1.00")` 可直接取得 69 个内置控制项。
`expression_profile_from_pmx(source)` 提取完整目录、原名、显示枠与引用。
用 `ExpressionPreset` 命名 `MorphPose`，用 `compose_morph_poses()` 组合姿态，
再用 `morph_pose_keys()` 写入目标键及零权重释放键。`save_expression_profile()` 与
`load_expression_profile()` 保存和重载版本化配置。`resolve_expression_pose()`
报告直接匹配、映射、近似和省略，由 `ExpressionFallbackPolicy` 显式允许近似与可选省略。

```python
from pypmxvmd import BlinkTiming, MorphController, apply_vmd_edit, load_vmd_document

face = MorphController.from_pmx("Tda式初音ミクV4X_Ver1.00.pmx")
face.look_at((0.8, 0.1, -4.0), frame=30)
face.blink(40, timing=BlinkTiming(2, 1, 3))
face.set_expression("笑い", frame=45, strength=0.8)
face.set_mouth_open(0.4, frame=46).close_mouth(frame=51)
plan = face.plan(load_vmd_document("dance.vmd"))
apply_vmd_edit(plan.require_edit_plan(), "dance-face.vmd")
```

其他模型可传入显式的 `MorphRigProfile` 校准可用部位。`eyes`、`expressions` 和
`mouth` 与高层调用共用同一份计划。`MorphControlPolicy` 可保护旧轨道或允许部分发布。
模型或世界空间的视线需要匹配帧号的 `GazeReferencePose`。发布时再次校验路径绑定的 PMX。

#### `MorphController`

`MorphController` 把一个已严格解析的 PMX 绑定为统一的编辑请求集合：视线、眼皮、表情和口型都在同一实例上编排，最后汇总成一份可审阅的 `MorphControlPlan`。

```python
MorphController.from_pmx(
    source: PmxModel | PmxDocument | str | Path,
    *,
    rig: MorphRigProfile | None = None,
    expressions: ExpressionProfile | None = None,
) -> MorphController
```

- 传入路径时会保留来源路径与 SHA-256，发布前再次校验该 PMX 未被替换。
- `rig` 省略时，若源 PMX 摘要与内置 Tda V4X Ver1.00 一致则使用 `MorphRigProfile.tda_v4x()`，否则使用空配置（只公开 PMX 自身能绑定的能力）。
- `expressions` 省略时，Tda 命中后使用内置 69 项目录，否则用 `PmxExpressionProfile.from_pmx()` 从目标 PMX 提取目录。

高层方法全部返回 `self`，可以链式调用：

| 方法 | 关键参数 | 写入内容 |
| --- | --- | --- |
| `look_at(target, *, frame, space="head_local", reference_pose=None)` | 目标点与坐标系 | 已校准眼球骨骼的旋转键 |
| `blink(start_frame, *, timing, side="both")` | `BlinkTiming`、`left`/`right`/`both` | 逐帧眼皮 morph 权重（闭合、保持、睁开） |
| `set_expression(name, *, frame, strength=1.0)` | 目录原名、唯一检索名或预设名 | 一条或多条表情 morph 轨道 |
| `set_mouth_open(amount, *, frame)` | `0..1` 张口度 | 绑定的张口 morph |
| `close_mouth(*, frame)` | — | 张口轨零权重，加可选的闭唇姿态 |
| `set_pose(pose, *, frame)` | `MorphControlPose` | 按字段分派到上面各类 |
| `plan(source=None, *, model_name=None, policy=None)` | 基础 VMD、模型名、策略 | `MorphControlPlan` |

#### `EyeController`

通过 `morph.eyes` 获取，与高层方法共享同一份请求集合。

| 方法 | 说明 |
| --- | --- |
| `set_lid_closure(*, frame, left=None, right=None)` | 左右独立 `0..1` 闭合度，`None` 表示该侧不改；左右相同且存在双眼绑定时优先使用双眼 morph |
| `blink(start_frame, *, timing, side="both")` | 与高层 `blink` 等价 |
| `set_rotation(bone_name, rotation_xyzw, *, frame)` | 对已校准眼骨写入精确局部四元数；骨骼不可旋转时登记 `rotation_unbound` |
| `set_offset(bone_name, offset, *, frame)` | 仅在绑定允许平移时写入局部位移，否则登记 `translation_unbound` |
| `look_at(...)` | 与高层 `look_at` 等价 |

`look_at` 的坐标系约束：

- `head_local`（默认）直接在头部局部空间求解；
- `model` / `world` 必须提供同帧、同坐标系的 `GazeReferencePose`，否则登记 `gaze_reference` 能力缺口；
- 同时绑定双眼控制骨与单眼骨时，一次共同转向会被拒绝并登记 `gaze_inheritance`，避免重复施加同一旋转。

#### `ExpressionController`

通过 `morph.expressions` 获取。

| 方法 | 说明 |
| --- | --- |
| `set_named(name, *, frame, strength=1.0)` | 先匹配目录中的预设名，再按原名或唯一检索名取姿态 |
| `set_pose(pose, *, frame)` | 直接请求一个多轨 `MorphPose` |
| `set_morph_key(name, weight, *, frame)` | 只写一个原名的单条轨道 |
| `delete_keys(selection)` | 请求删除来源 VMD 中由 `MorphKeySelection` 选中的键 |

名称无法绑定时登记 `expression_unavailable`，不会静默跳过。

#### `MouthController`

通过 `morph.mouth` 获取。

| 方法 | 说明 |
| --- | --- |
| `set_open(amount, *, frame)` | `0..1` 张口度，按绑定姿态缩放 |
| `close(*, frame)` | 对张口轨写 `0.0`，模型有闭唇控制时一并写入 |
| `set_viseme(viseme, *, frame, strength=1.0)` | 按应用提供的标识取已绑定口形 |
| `set_morph_key(name, weight, *, frame)` | 写指定口部 morph 键 |

未绑定时分别登记 `mouth_open_unbound`、`mouth_close_unbound`、`viseme_unbound`。

#### `MorphControlPose`

`set_pose()` 的输入，用于在同一帧提交多个部位的意图；字段为 `None` 表示该部位不改动。

| 字段 | 类型 | 默认值 | 含义 |
| --- | --- | --- | --- |
| `gaze_target` | `Vec3 \| None` | `None` | 视线目标点 |
| `gaze_space` | `GazeSpace` | `"head_local"` | 目标点坐标系 |
| `reference_pose` | `GazeReferencePose \| None` | `None` | 非头部局部空间所需的参考姿态 |
| `left_lid` / `right_lid` | `float \| None` | `None` | 左右眼皮闭合度 |
| `expression` | `str \| MorphPose \| None` | `None` | 表情名或姿态 |
| `expression_strength` | `float` | `1.0` | 表情缩放 |
| `mouth_open` | `float \| None` | `None` | 张口度 |
| `viseme` | `str \| None` | `None` | 口形标识 |
| `viseme_strength` | `float` | `1.0` | 口形缩放 |

#### `MorphControlPlan` 与 `MorphControlPolicy`

`plan()` 返回不可变计划：

| 字段 | 类型 | 含义 |
| --- | --- | --- |
| `capabilities` | `MorphControlCapabilities` | 可写 morph 名、可旋转/可平移眼骨、骨骼候选、继承关系与问题列表 |
| `bindings` | `tuple[MorphControlBinding, ...]` | 每条请求对应的 `(段, 名称, 帧, 字段, 来源)` |
| `diagnostics` | `tuple[MorphControlDiagnostic, ...]` | `code` / `detail` / `required`；必选缺口会让计划无法发布 |
| `edit_plan` | `VmdEditPlan \| None` | 通过校验后生成的 VMD 编辑计划 |

- `publishable` 表示 `edit_plan` 是否存在；
- `require_edit_plan()` 在不可发布时抛 `ExpressionError`，并汇总所有必选诊断；
- `diagnostics` 里的常见码包括 `pmx_stale`、`gaze_unbound`、`gaze_calibration`、`lid_unbound` 等，可按码分类展示。

`MorphControlPolicy` 控制冲突与保护范围：

| 字段 | 类型 | 默认值 | 含义 |
| --- | --- | --- | --- |
| `expression` | `ExpressionFallbackPolicy` | 默认严格 | 表情解析的近似与省略策略 |
| `bone_conflict` | `"error" \| "replace"` | `"error"` | 同帧同骨冲突的处理方式 |
| `protected_morph_tracks` | `frozenset[str]` | 空集 | 不允许覆盖的 morph 轨道 |
| `protected_bone_tracks` | `frozenset[str]` | 空集 | 不允许覆盖的骨骼轨道 |
| `allow_partial` | `bool` | `False` | 必选能力缺失时是否允许发布部分结果 |

#### 绑定配置

```python
MorphRigProfile(
    head_bone=None, eye_bones=(), gaze_bones=(),
    left_lid=None, right_lid=None, both_lids=None,
    mouth_open=None, mouth_closed=None, visemes=(), source_sha256=None,
)
MorphRigProfile.tda_v4x()
EyeBoneBinding(bone_name, side, forward=(0, 0, -1), center=None,
               basis_xyzw=(0, 0, 0, 1), max_angle_degrees=60.0, allow_translation=False)
GazeReferencePose(frame, space, head_position=(0, 0, 0),
                  head_rotation_xyzw=(0, 0, 0, 1), inherited_rotations=())
BlinkTiming(close_frames, hold_frames, open_frames)
```

- `GazeSpace` 取 `head_local` / `model` / `world`；`EyeSide` 取 `left` / `right` / `both`。
- `BlinkTiming` 要求闭合与睁开各至少 1 帧、保持为非负整数。
- `source_sha256` 把配置绑定到具体模型版本，摘要不匹配时不会自动套用。
- `EyeBoneBinding.max_angle_degrees` 必须在 `(0, 180]` 度内，`forward` 与 `basis_xyzw` 会被归一化。

**发布前校验**：`plan()` 会重新读取来源 PMX 的目录指纹与骨骼绑定，模型被替换或目录变化时登记 `pmx_stale` 并令计划不可发布。发布仍走既有的 `apply_vmd_edit(plan.require_edit_plan(), 新路径)`，不覆盖输入文件。

#### `pypmxvmd.load_pmx(file_path, more_info=False, *, mode="strict", implementation="auto", strict_eof=None, track_spans=False)`

`mode="strict"` 返回完整 `PmxModel` 并固定要求精确 EOF；`mode="partial"` 返回
`PmxParseResult`，调用方可再设置 `strict_eof=True` 要求结果必须完整。`implementation`
可选 `auto`、`python`、`fast`、`cython`。`mode="document"` 或 `track_spans=True`
返回带源字节和字段 span 的 `PmxDocument`；partial 模式会填充
`PmxParseResult.field_spans`。

PMX 2.0 会完整解析到 Spring 6DOF Joint；PMX 2.1 进一步支持 QDEF、Flip/Impulse Morph、
六种 Joint 和包含 Anchor/Pin 集合的完整 Soft Body record。未知枚举、非法计数/引用、
截断和尾部字节均 fail closed。

**参数**:
- `file_path` (str | Path): PMX文件路径
- `more_info` (bool): 是否显示详细解析信息

**返回**: `PmxModel` 对象

```python
try:
    model = pypmxvmd.load_pmx("character.pmx")
except pypmxvmd.IncompletePmxError as error:
    print(error.report.missing_sections)

result = pypmxvmd.load_pmx("character.pmx", mode="partial")
document = pypmxvmd.load_pmx("character.pmx", mode="document")
```

---

#### `detect_material_vertex_limit_issues()` / `repair_material_vertex_limits()`

`detect_material_vertex_limit_issues(model_or_path, vertex_limit=65535)` 按 PMX Material
连续面范围统计独立顶点数，返回不可变 `MaterialVertexLimitReport`。这用于检测只支持
16 位局部子网格索引的游戏渲染器中，单个材质引用超过 65,535 个独立顶点的问题。

`repair_material_vertex_limits(source_path, output_path, vertex_limit=65535,
batch_target=60000)` 按原三角形顺序贪心拆分超限材质。它保留顶点、面顺序、UV、权重、
骨骼和纹理，复制原材质参数，并同步 Material Morph 与 Soft Body 的材质索引。源文件
受 SHA-256 保护，输出必须是一个尚不存在的 `.pmx` 路径；canonical 写出后会 strict
reparse 并再次确认所有材质低于限制。

```python
report = pypmxvmd.detect_material_vertex_limit_issues("character.pmx")
for issue in report.issues:
    print(issue.name_jp, issue.unique_vertex_count, issue.overflow_count)

if report.has_issues:
    result = pypmxvmd.repair_material_vertex_limits(
        "character.pmx",
        "character_game_compatible.pmx",
    )
    assert not result.after.has_issues
```

---

#### `pypmxvmd.load_pmx_partial(file_path, more_info=False, implementation="auto", *, track_spans=False) -> PmxParseResult`

显式调用 `python`、`fast` 或 `cython` 读取能力。返回对象包含 `model` 和
不可变的 `report`；报告记录已加载/缺失 section、各 section 字节范围、最终偏移、文件
总长度和尾部未消费字节数。受支持的 PMX 2.0/2.1 均可返回 `is_complete=True`。`auto`
使用带边界与资源上限检查的 Python Cursor。原生 ABI 补全前，显式 `cython` 返回 Cursor
的 canonical 语义模型；PMX 2.1 不进入尚未完整的原生 parser。该兼容入口等价于
`load_pmx(..., mode="partial")`。
传入 `track_spans=True` 时，`field_spans` 保存已登记的定长字段，`record_spans`
保存现有 Vertex、Face、Material、Bone、Morph、Display Frame、Rigid Body 和 Joint
record 的精确字节范围。

---

#### `pypmxvmd.load_pmx_document(file_path, more_info=False, *, implementation="auto", track_spans=True) -> PmxDocument`

严格读取一次不可变源字节快照，并返回 canonical model、完整性报告、section 证据、字段
span 和现有 Vertex/Face/Material/Bone/Morph/Display Frame/Rigid Body/Joint record 的精确
span。Material、Bone、Rigid Body、Joint
record 中
可直接映射的部分定长数值、枚举、flags、索引和向量字段已登记；四类 record span
另用于下文 W11a-W11d 事务，新增的四类 span 作为 W12 源证据。Soft Body record
仍未登记高层编辑。

`document.field_span(section, index, field)` 是跨项目迁移使用的语义定位接口，返回
`PmxFieldSpan`，其中包含字节偏移、长度、section、记录索引、字段名、源文件 SHA-256
和精确小端编码。未知字段或变长字段会抛出 `PmxPatchError`，不会猜测 offset。

`semantic_patch(before_model, after_model, operation_id=None)` 会为每个变化的模型字段返回
JSON 可记录的 `SemanticPatch`。当 `before_model` 是 `PmxDocument` 时，只有已登记且与源字节
一致的定长 span 才标记为可 lossless patch；仅有模型或集合变化会明确标记为 canonical-only。
`old_value`、`new_value`、`canonical_reason` 和可选的 operation ID 可直接用于跨项目迁移报告。

```python
document = pypmxvmd.load_pmx_document("model.pmx")
span = document.span_for("bones[0].deform_layer")
document.model.bones[0].deform_layer = 2
pypmxvmd.save_pmx(document, "patched.pmx", mode="lossless_patch")
```

lossless 写入会在落盘前验证模型、`before` 字节、边界、等长、不重叠和字段类型；随后严格
重读 patch 结果并比较整个语义模型。no-op 原样返回源字节。任何未登记修改均抛出
`PmxPatchError`，不会创建或替换目标文件。

#### W10 legacy 定长补丁适配层

`LegacyPatchRecord` 是旧 PMX 工具输出的定长补丁结构，可直接序列化为 JSON。适配层也接受
带 `to_dict()` 方法且不需要安装时依赖的对象，包括当前 PmxPhysicsRebuilder 的 `PatchRecord`。
`adapt_legacy_patches()` 只把记录映射到 `PmxDocument` 已登记且完全匹配的字段；默认白名单为
PMX 2.0 的 `bones[*].parent_index`，用于首批腕 IK parent 兼容迁移。适配层不导入旧工具运行时，
会拒绝未知偏移、`before` 不匹配、变长/重叠补丁、白名单外字段和 PMX 2.1 输入。

迁移时先修改 document 模型，再执行双写比较：

```python
document = pypmxvmd.load_pmx_document("model.pmx")
document.model.bones[12].parent_index = 6
legacy = pypmxvmd.make_legacy_bone_parent_patch(document, 12, 6)
audit = pypmxvmd.dual_write_legacy_patches(document, [legacy])
assert audit.outputs_match
```

`dual_write_legacy_patches()` 返回补丁元数据及 source/output SHA-256。旧式原始补丁结果与
`PmxDocument.encode_lossless()` 不一致时抛出 `PmxPatchError`；该内存比较函数不会创建目标文件。

如果上层工具仍维护独立语义模型，可用 `verify_legacy_patch_engines()` 比较旧式原始算法与
已登记的 document patch engine，无需先同步修改 `document.model`。随后用
`write_legacy_patches()` 进行分阶段切换：

```python
document = pypmxvmd.load_pmx_document("model.pmx")
result = pypmxvmd.write_legacy_patches(
    document,
    rebuilder_patch_records,  # mapping 或提供 PatchRecord.to_dict() 的对象
    "model-repaired.pmx",
    mode="dual",              # legacy -> dual -> document
)
```

- `legacy`：在全部适配校验后执行旧定长算法，并严格重读输出。
- `dual`（默认）：要求旧算法和 document engine 逐字节一致，再原子写出 document 结果。
- `document`：单写切换，只调用新 engine，不再运行旧算法。

所有模式都拒绝覆盖 source；已有输出默认也拒绝覆盖，只有显式 `overwrite=True` 才允许原子
替换。消费方至少保留一个版本的 `legacy` 回滚设置。首批发布仍只开放 PMX 2.0 Bone parent；
顶点权重、变长 record、PMX 2.1 和其他 Rebuilder 补丁族在各自 span 与语义比较获批前继续
fail closed。

---

#### `PmxDocument.edit_bones() -> PmxBoneEditor` / `pypmxvmd.edit_pmx_bones(document)`

创建一个隔离的 PMX 2.0 现有 Bone record 编辑事务。已支持日/英变长名称、
位置、亲骨骼、变形阶层（PMXEditor“表示先”）、旋转/移动/显示/操作/物理后 flags、
骨骼/相对两种尾端模式、旋转/移动/本地付与、固定轴、Local 轴、外部亲，以及
IK target/loop/angle/link/limit 全部条件字段。

```python
document = pypmxvmd.load_pmx_document("model.pmx")
editor = document.edit_bones()
editor.set_names(0, name_en="center")
editor.set_deform_layer(0, 2)
editor.set_tail_bone(0, 1)  # 或 set_tail_offset(0, [0.0, 1.0, 0.0])
editor.set_ik(
    0,
    target_index=1,
    loop_count=40,
    angle_limit=0.5,  # 弧度
    links=[pypmxvmd.ik_link(1)],
)
result = editor.write_file("bone-edited.pmx")
print(result.changed_record_count)
```

条件 flags 及其 payload 必须通过配对的 `set_*`/`clear_*` 方法修改。`encode()`
只返回已验证的 `PmxBoneEditResult`；`write_file()` 验证后原子替换目标。每个
事务从未修改的 `PmxDocument` 开始，使用源文件编码和 Bone index 宽度仅重建
变更记录，然后验证全模型、strict reparse 并比较全部语义。骨骼增删、对象替换/
重排和全局 index 重编号不在 W11a 范围，会抛出 `PmxBoneEditError`。

---

#### `PmxDocument.edit_rigid_bodies() -> PmxRigidBodyEditor` / `pypmxvmd.edit_pmx_rigid_bodies(document)`

创建一个隔离的 PMX 2.0 现有 Rigid Body record 编辑事务。已支持日/英变长名称、
关联 Bone（含合法 `-1` sentinel）、sphere/box/capsule 三形状、三种物理模式、原始
collision group/mask、size/position/rotation（旋转保持弧度），以及质量、移动阻尼、
旋转阻尼、反弹力和摩擦力。

```python
from pypmxvmd.common.pmx import RigidBodyShape

document = pypmxvmd.load_pmx_document("model.pmx")
editor = document.edit_rigid_bodies()
editor.set_names(0, name_en="body")
editor.set_bone(0, -1)
editor.set_shape(0, RigidBodyShape.CAPSULE)
editor.set_collision(0, collision_group=3, collision_mask=0xFFF7)
editor.set_rotation(0, [0.0, 0.25, 0.0])  # 弧度
editor.set_physical_parameters(0, mass=1.5, friction=0.6)
result = editor.write_file("rigid-body-edited.pmx")
print(result.changed_record_count)
```

`encode()` 只返回已验证的 `PmxRigidBodyEditResult`；`write_file()` 验证后原子替换
目标。事务使用源文件编码和 Bone index 宽度，仅重建变更的 Rigid Body record，随后
strict reparse 完整输出并比较全部模型语义。刚体增删、对象替换/重排和全局 index
重编号不在 W11b 范围，会抛出 `PmxRigidBodyEditError`，因此现有 Joint 刚体索引语义
保持不变。

---

#### `PmxDocument.edit_joints() -> PmxJointEditor` / `pypmxvmd.edit_pmx_joints(document)`

创建一个隔离的 PMX 2.0 Spring 6DOF Joint 现有记录编辑事务。已支持日/英变长名称、
Joint 类型、A/B 刚体引用（含合法 `-1` sentinel）、position/rotation、移动/旋转 min/max
和移动/旋转 spring。旋转与旋转弹簧始终保持 PMX 原始弧度表示。

```python
from pypmxvmd.common.pmx import JointType

document = pypmxvmd.load_pmx_document("model.pmx")
editor = document.edit_joints()
editor.set_names(0, name_en="spring joint")
editor.set_joint_type(0, JointType.SPRING6DOF)
editor.set_rigid_body_references(0, -1, 1)
editor.set_position_limits(0, [-1.0, -2.0, -3.0], [1.0, 2.0, 3.0])
editor.set_rotation_limits(0, [-0.5, -0.25, -0.1], [0.5, 0.25, 0.1])
editor.set_rotation_spring(0, [0.2, 0.3, 0.4])
result = editor.write_file("joint-edited.pmx")
print(result.changed_record_count)
```

`encode()` 返回已验证的 `PmxJointEditResult`；`write_file()` 验证后原子替换目标。
事务使用源文件编码和 Rigid Body index 宽度，只重建变更 Joint record，随后 strict
reparse 完整输出并比较全部模型语义。限位 setter 要求逐轴 `minimum <= maximum`；直接
修改 transaction model 也会检查新引入的倒置轴，但会保留源文件中未改动的历史倒置轴，
因此名称等无关编辑不会破坏既有模型。Joint 增删、对象替换/重排及 PMX 2.1 Joint 类型
不在 W11c 范围，会抛出 `PmxJointEditError` 或既有的未支持特性异常。

---

#### `PmxDocument.edit_materials() -> PmxMaterialEditor` / `pypmxvmd.edit_pmx_materials(document)`

创建一个隔离的 PMX 2.0 现有 Material record 编辑事务。已支持日/英变长名称与备注、
diffuse RGBA、specular RGB/strength、ambient RGB、八个描绘 flags、edge RGBA/size、
Texture 引用、Sphere 引用及四种模式、separate/shared Toon 条件布局和原始面索引数。

```python
from pypmxvmd.common.pmx import SphMode

document = pypmxvmd.load_pmx_document("model.pmx")
editor = document.edit_materials()
editor.set_names(0, name_en="skin")
editor.set_diffuse_color(0, [0.8, 0.6, 0.5, 1.0])
editor.sync_ambient_from_diffuse(0)  # 显式 S3 命令
editor.set_draw_flags(0, double_sided=True, edge_drawing=True)
editor.set_sphere_texture(0, -1, SphMode.DISABLED)
editor.set_shared_toon(0, 0)  # 内置 toon01.bmp
result = editor.write_file("material-edited.pmx")
print(result.changed_record_count)
```

`set_texture()`、`set_sphere_texture()`、`set_separate_toon()` 和
`set_shared_toon()` 会让显示路径与序列化索引同步，并检查 `-1` sentinel 和引用范围。
`set_face_counts()` 接收完整 Material count 序列，保证每项非负且为 3 的倍数、总和仍
等于模型面索引数。ambient 绝不隐式同步；只有 `sync_ambient_from_diffuse()` 会改变它。

`encode()` 返回已验证的 `PmxMaterialEditResult`；`write_file()` 验证后原子替换目标。
事务使用源文件编码和 Texture index 宽度，只重建变更的 Material record，再 strict
reparse 完整输出并比较全部模型语义。Material/纹理表增删、对象替换/重排和全局重编号
不在 W11d 范围，会抛出 `PmxMaterialEditError` 或验证异常。

---

#### W12 集合编辑：Vertex、Face、Morph、Display Frame

以下入口创建隔离的集合级事务：

- `PmxDocument.edit_vertices()` / `pypmxvmd.edit_pmx_vertices(document)`
- `PmxDocument.edit_faces()` / `pypmxvmd.edit_pmx_faces(document)`
- `PmxDocument.edit_morphs()` / `pypmxvmd.edit_pmx_morphs(document)`
- `PmxDocument.edit_frames()` / `pypmxvmd.edit_pmx_frames(document)`

`PmxVertexEditor` 支持几何、Additional UV、BDEF1/BDEF2/BDEF4/SDEF/QDEF、SDEF
三向量、edge scale 和权重 Bone index。Vertex 增删/重排会同步更新 Face、Vertex/UV
Morph、Soft Body Anchor/Pin 引用；删除还会移除依赖记录并同步 Material face count。

`PmxFaceEditor` 支持三角形修改、增删与重排。增删会维持连续 Material 面范围和
`face_count`；`remap_vertex_indices()` 可应用显式 Vertex 映射。会让 Material 范围
交错的重排会明确拒绝。

`PmxMorphEditor` 支持名称、panel 和全部 PMX 2.0 item 集合，以及 PMX 2.1
Flip/Impulse。Morph 增删/重排会更新 Group/Flip 和 Display Frame 引用；显式删除
Morph 时同时移除指向它的 item。

`PmxFrameEditor` 支持名称、item 集合和 frame 集合编辑。事务后统一验证 Bone/Morph
引用；不允许在前两个位置以外新建 special frame。

```python
document = pypmxvmd.load_pmx_document("model.pmx")

vertices = document.edit_vertices()
vertices.set_edge_scale(0, 1.5)
vertices.write_file("vertex-edited.pmx")

faces = document.edit_faces()
faces.append_face([0, 2, 3], material_index=0)
faces.write_file("face-edited.pmx")
```

`encode()` 返回对应的 `Pmx*EditResult`；`write_file()` 会集中验证、strict reparse、
比较全模型语义并原子替换目标。no-op 精确返回源字节；发生变更时 W12 使用 canonical
全模型编码，以便索引宽度安全增长，因此保证声明范围外的语义不变，但不承诺源字节或
源布局相等。非法字段、范围、引用或顺序分别抛出 `PmxVertexEditError`、
`PmxFaceEditError`、`PmxMorphEditError` 或 `PmxFrameEditError`。Soft Body record
高层编辑仍未支持。

#### `pypmxvmd.edit_pmx(source, *, output_path=None) -> PmxEditTransaction`

创建一个可组合的模型级 PMX 事务。`source` 可以是 `PmxModel`、`PmxDocument` 或
PMX 路径。事务进入时深拷贝模型；`with` 正常退出会集中验证、canonical 编码、strict
重解析并原子写入 `output_path`，块内异常会回滚且不创建或替换目标。路径输入禁止写回
同一个源文件。

```python
from pypmxvmd.common.pmx import MorphPanel

with pypmxvmd.edit_pmx("body.pmx", output_path="skirt.pmx") as tx:
    skirt_bone = tx.add_bone(name_jp="裙骨", parent_index=0)
    tx.paint_weights([120, 121, 122], skirt_bone, 0.8)
    tx.add_vertex_morph(
        name_jp="裙摆",
        offsets={120: [0.0, 0.15, 0.0]},
        panel=MorphPanel.OTHER,
        display_frame_index=1,
    )
    tx.merge_part("clothes.pmx")
```

PMX 2.0 物理组装新增 `add_rigid_body()`、`add_spring6dof_joint()` 和
`add_physics_component()`。低层追加入口接受既有索引、事务临时引用或 stable ID，返回
`AddedRigidBodyRef` / `AddedJointRef`；提交前 `final_index` 为 `None`，提交后填入最终 PMX
索引。组件使用 `PhysicsComponentSpec` 描述锚刚体、动态刚体、Spring 6DOF Joint，以及
可选的骨骼请求和顶点权重操作：

```python
from pypmxvmd.common.pmx import RigidBodyPhysMode

component = pypmxvmd.PhysicsComponentSpec(
    anchor_bodies=(
        pypmxvmd.PhysicsBodySpec(
            name_jp="左脚アンカー", bone=12,
            physics_mode=RigidBodyPhysMode.BONE,
            stable_id="leg:left:anchor",
        ),
    ),
    dynamic_bodies=(
        pypmxvmd.PhysicsBodySpec(
            name_jp="左脚", bone=13, stable_id="leg:left:dynamic"
        ),
    ),
    joints=(
        pypmxvmd.PhysicsJointSpec(
            rigid_body_a="leg:left:anchor",
            rigid_body_b="leg:left:dynamic",
            stable_id="leg:left:joint",
        ),
    ),
)

with pypmxvmd.edit_pmx("input.pmx", output_path="candidate.pmx") as tx:
    physics = tx.add_physics_component(
        component,
        stable_id="component:leg:left",
        region="leg",
        side="left",
        confidence="confirmed",
    )

assert tx.result.index_map.index_for("leg:left:dynamic") == 1
assert pypmxvmd.validate_physics_component(tx.result.model, physics) == ()
```

组件追加在打开的事务内原子执行：非有限值、越界字段、非正形状尺寸、无法解析或重复的
stable ID、倒置限位、碰撞策略冲突和组件孤立记录都会恢复事务副本；即使调用方捕获异常，
也不会残留半成品。首版正式边界为 PMX 2.0 + Spring 6DOF，不会把 PMX 2.1 其他 Joint
类型静默降级。`PmxTransactionResult.index_map` 对追加场景保留既有记录恒等映射，并提供
新增 stable ID 到最终索引的反查；canonical 写出会重新计算全部 header 索引宽度后再
strict reparse。

跨项目适配需要明确表达既有索引时可使用 `ExistingIndex(index)`；为保持兼容，原始整数仍然接受。

统一修改入口 `update_rigid_body()`、`update_joint()`、`update_bone()`、
`set_vertex_weight()` 和 `update_material_texture()` 复用事务的 finite/range/reference
校验。`update_bone()` 可显式更新已有骨骼的 `ik_target_index`、`ik_loop_count`、
`ik_angle_limit` 和完整 `ik_links`；IK target/link 必须是现有且非自身骨骼，空/重复 link
和 parent+IK 依赖环会失败关闭。库只执行调用方提供的 IK 意图，不从 Rigid Body 或模型拓扑
推断任意模型修复。`validate_physics_component()` 只检查结构与数值，不代表 Bullet 或目标播放器中的
运行时物理已经通过。

`add_bone()`/`append_bone()` 追加骨骼并返回新索引；`bone(index)` 返回事务副本中的
既有骨骼，可在同一个 `with` 块内修改其字段，或用 `update_bone(index, position=...)`
安全更新坐标；`clear_self_inherit_batch(indices)` 只对显式列出的骨骼原子清除自引用
旋转/位移追加标志和父索引；`atomic_batch()` 可将多项既有记录修改合并到一次统一
校验与回滚边界内；最终提交会统一验证条件字段与引用。
`set_weight()` 支持显式的
BDEF1/BDEF2/BDEF4/SDEF/QDEF 布局，QDEF 仅可用于 PMX 2.1；`paint_weights()` 和
`set_vertex_weights()` 面向顶点集合刷写骨骼权重，默认把原最强影响保留为 BDEF2 的
互补权重。`add_morph()` 接受类型化 `PmxMorph`，`add_vertex_morph()` 用顶点偏移便捷
创建表情，并可将 Morph item 加入 Display Frame，使其在 PMXEditor T 面板可见。

`set_weight_batch([PmxWeightEdit(...)])` 原子替换一批完整顶点权重，按顶点索引排序，
拒绝重复索引、非法骨骼、非有限值及未归一化权重。SDEF 须显式提供 C/R0/R1；
任何一条失败都会恢复本批次涉及的顶点，不影响同一事务中此前的有效修改。
最终文件仍由事务统一严格回读并原子写出。

`merge_part()` 在打开的事务内也是原子的；即使调用方捕获异常，被拒绝的部件也不会
污染事务副本。它会维护 Vertex、Texture、Material、Bone、Morph、Rigid Body、Joint、
Soft Body、Morph item 和 Display Frame 的索引映射；骨骼按日文/英文名匹配，其余记录追加，
并返回核心索引映射。Display Frame 默认合并；只有确认部件没有 frame 时才应传
`include_frames=False`。版本不兼容、非法引用或无法安全合并的结构会抛出
`PmxTransactionError`，不会静默丢弃数据。

`remove_part()`/`remove_materials()` 删除按材质定义的一个或多个部件，
`replace_part()`/`replace()` 则先删除再原子执行 `merge_part()`：

```python
with pypmxvmd.edit_pmx("body.pmx", output_path="result.pmx") as tx:
    tx.replace_part(
        "new_clothes.pmx",
        material_names=["旧衣"],
        compact_vertices=True,
    )
```

PMX 没有显式的 Part 记录，因此边界采用每个 Material 连续的 face 范围。默认保留
孤立顶点、骨骼和纹理；指定 `compact_vertices=True` 时，只删除完全由被删 face 使用的
顶点并重编号受影响引用。如果 Morph 或 Soft Body 仍引用这些资源，会抛出
`PmxTransactionError`，不会静默丢失数据。这些操作使用 canonical 全模型事务，不保证源字节或布局无损。

---

#### 换装观察、提取与批量变体 API

`analyze_part(model, selection=..., dependency_policy="closed")` 只读生成跨
Material/Face/Vertex/Bone/Morph/Display Frame/Rigid Body/Joint/Soft Body 的依赖闭包。
`PmxDependencyGraph.report` 可直接 JSON 序列化；非法引用、循环、歧义和深度截断会进入
`unresolved`，不会被静默裁剪。`project` 会把被裁剪引用记录为 warning，`explicit` 要求
调用方显式提供每一条依赖。

`extract_part()` 会按 Material 连续范围重排 face，返回所有 section 的 source-to-part
索引映射，并在返回前执行 canonical writer 与 strict reparse。`bind_part_to_target()`
支持显式/日文名/英文名/alias 绑定和 `PmxCoordinateTransform`；未匹配源骨骼默认追加，
缺失的显式目标按 `missing` 策略 fail-closed。

静止姿态服装需要覆盖目标身体表面时，可在 Morph 求值/烘焙后调用
`fit_part_to_surface(part, target, config=...)`。该函数从指定的目标皮肤 Material
顶点和三角面重心建立带法线的点云，用局部有符号距离只把服装向外推出到
`clearance` 余量；已经在身体外的宽松轮廓不会被拉回。`PmxSurfaceFitConfig` 还可设置
邻域数、平滑迭代、最大推移，以及按名称前缀同步服装刚体和 Joint。函数始终复制服装
Part，不修改 target。使用此功能前请安装可选的 `all` extra：
`pip install "pypmxvmd[all]"`，其中包含 `numpy` 和 `scipy`。

```python
fitted = pypmxvmd.fit_part_to_surface(
    baked.model,
    target,
    config=pypmxvmd.PmxSurfaceFitConfig(
        target_material_names=("Body", "足1", "足2"),
        clearance=0.035,
        rigid_body_name_prefixes=("Shirt_", "P3-Tag"),
    ),
)
```

报告中的 `inside_surface_before/after` 是实际点云表面内的顶点数量，
`below_clearance_before/after` 则包含小于服装余量但不一定穿透的顶点；两者不要混用。

批量输出使用 `PmxVariantBuilder`：

```python
builder = pypmxvmd.PmxVariantBuilder(
    target="body_target.pmx",
    source="clothing_source.pmx",
    selection=pypmxvmd.PmxPartSelection(material_names=("上衣",)),
    surface_fit=pypmxvmd.PmxSurfaceFitConfig(
        target_material_names=("Body", "足1", "足2"),
        clearance=0.035,
    ),
)
builder.add_variant("p1", morph_state={"上着P2": 0.0}, output_path="p1.pmx")
result = builder.build()
```

每个变体从同一个 target 快照开始，所有输出先预检、编码后再原子替换；输出路径不能覆盖
输入文件，默认也不能覆盖已有输出。PMX 2.1 的 Flip/Impulse Morph 和 Soft Body 高层
提取/烘焙语义尚未实现，相关请求会明确失败。传入 `surface_fit` 时，每个变体在 Morph
状态烘焙后执行静止姿态表面包络，拟合诊断会写入变体报告。

---

#### `PmxModel.validate()` / `validate_pmx_model(model, *, limits=..., strict_eof=True)`

集中验证 PMX 语义且不依赖 `assert`。当前覆盖 PMX 2.0 权重布局、条件字段、跨 section
引用、Bone parent/inherit cycle、有限数值、资源上限以及 parse report 的 count/EOF
一致性。失败时抛出 `PmxValidationError`，并提供稳定的 `field`、`expected`、`actual`。

```python
from pypmxvmd.common.pmx import PmxLimits, validate_pmx_model

model.validate()  # 有 parse_report 时默认要求 strict EOF
validate_pmx_model(
    model,
    limits=PmxLimits(max_count=2_000_000),
    strict_eof=False,  # 仅诊断 partial 模型，报告和尾部字节仍保留
)
```

`strict_eof=False` 不会把 partial 结果标成完整，也不会丢弃 trailing bytes。PMX 2.1
QDEF、Flip/Impulse Morph、全部 Joint 和 Soft Body 已纳入集中语义验证契约。

---

#### `pypmxvmd.save_pmx(model_or_document, file_path, *, mode="canonical")`

验证并原子保存 canonical PMX 2.0/2.1 文件。writer 覆盖各版本要求的全部 section 至
Joint/Soft Body，自动选择可容纳模型的最小索引宽度，并保持纹理列表和索引顺序。无效、
不完整、未知 feature 或跨引用非法的输入会在替换目标文件前明确失败。

canonical 输出保证语义 round-trip 稳定，不承诺与源文件逐字节或原布局相同。
`PmxParser.write_file_partial()` 仍只是显式、有损的 fixture 工具，并拒绝它无法编码的集合。
`write_pmx()` 是等价的显式 writer 名称。传入 `PmxDocument` 并指定
`mode="lossless_patch"` 可执行经过审计的定长字段更新。`preserve_layout` 仍未支持；没有
document 却请求 lossless mode 时抛出 `UnsupportedPmxFeatureError`。未知模式名抛出
`ValueError`。所有失败均发生在替换目标文件之前。

**参数**:
- `model` (PmxModel): PMX模型对象
- `file_path` (str | Path): 输出文件路径

```python
pypmxvmd.save_pmx(model, "output.pmx")
```

| 操作 | 当前可用 | 结果 |
|---|---|---|
| 读取 `strict` | 是 | 完整 PMX 2.0 `PmxModel`，否则 fail closed |
| 读取 `partial` | 是 | 带完整性报告的 `PmxParseResult` |
| 读取 `document` / span | 是（PMX 2.0/2.1） | `PmxDocument`、定长字段和八类 record span |
| 写入 `canonical` | 是 | 原子生成语义稳定的 PMX 2.0/2.1 |
| 写入定长字段 `lossless_patch` | 是 | 经审计的原子源字节 patch |
| 编辑现有 Bone record | 是（PMX 2.0） | 事务化变长 record 替换 |
| 编辑现有 Rigid Body record | 是（PMX 2.0） | 事务化变长 record 替换 |
| 编辑现有 Joint record | 是（PMX 2.0 Spring 6DOF） | 事务化变长 record 替换 |
| 编辑现有 Material record | 是（PMX 2.0） | 事务化变长 record 替换 |
| 编辑 Vertex/Face/Morph/Display Frame 集合 | 是 | canonical W12 事务与引用重编号 |
| 组合部件/骨骼/权重/Morph 编辑 | 是 | 模型级 `with` 事务与原子 canonical 提交 |
| 删除/替换按材质定义的部件 | 是 | 按 face 范围删除，可选压缩独占顶点 |
| 写入 `preserve_layout` | 否 | fail closed |

---

#### `pypmxvmd.load_vpd(file_path, more_info=False) -> VpdPose`

加载VPD姿势文件。

**参数**:
- `file_path` (str | Path): VPD文件路径
- `more_info` (bool): 是否显示详细解析信息

**返回**: `VpdPose` 对象

```python
pose = pypmxvmd.load_vpd("pose.vpd")
print(f"骨骼姿势数: {len(pose.bone_poses)}")
```

---

#### `pypmxvmd.save_vpd(pose, file_path)`

保存VPD姿势文件。

**参数**:
- `pose` (VpdPose): VPD姿势对象
- `file_path` (str | Path): 输出文件路径

```python
pypmxvmd.save_vpd(pose, "output.vpd")
```

---

### 文本文件操作

PyPMXVMD 还支持文本格式的读写，便于人工编辑和查看。

#### `pypmxvmd.load_vmd_text(file_path, more_info=False) -> VmdMotion`

从文本格式加载VMD动作。

#### `pypmxvmd.save_vmd_text(motion, file_path)`

将VMD动作保存为文本格式。

#### `pypmxvmd.load_pmx_text(file_path, more_info=False) -> PmxModel`

从文本格式加载PMX模型。

#### `pypmxvmd.save_pmx_text(model, file_path)`

将PMX模型保存为文本格式。

#### `pypmxvmd.load_vpd_text(file_path, more_info=False) -> VpdPose`

从文本格式加载VPD姿势。

#### `pypmxvmd.save_vpd_text(pose, file_path)`

将VPD姿势保存为文本格式。

---

#### `pypmxvmd.load_text(file_path, more_info=False) -> VmdMotion | PmxModel | VpdPose`

自动检测文本文件格式并加载。

**参数**:
- `file_path` (str | Path): 文本文件路径
- `more_info` (bool): 是否显示详细解析信息

**返回**: `VmdMotion` | `PmxModel` | `VpdPose`

---

#### `pypmxvmd.save_text(data, file_path)`

自动检测数据类型并保存为对应文本格式。

**参数**:
- `data`: `VmdMotion` | `PmxModel` | `VpdPose` 对象
- `file_path` (str | Path): 输出文本文件路径

---

## 数据模型

### VMD模型

VMD (Vocaloid Motion Data) 用于存储动作和相机数据。

#### `VmdMotion`

VMD动作主类，包含所有动作数据。

**属性**:

| 属性 | 类型 | 说明 |
|------|------|------|
| `header` | `VmdHeader` | 文件头信息 |
| `bone_frames` | `List[VmdBoneFrame]` | 骨骼关键帧列表 |
| `morph_frames` | `List[VmdMorphFrame]` | 变形关键帧列表 |
| `camera_frames` | `List[VmdCameraFrame]` | 相机关键帧列表 |
| `light_frames` | `List[VmdLightFrame]` | 光照关键帧列表 |
| `shadow_frames` | `List[VmdShadowFrame]` | 阴影关键帧列表 |
| `ik_frames` | `List[VmdIkFrame]` | IK显示关键帧列表 |

**方法**:

```python
motion.get_bone_frame_count() -> int      # 获取骨骼帧数
motion.get_morph_frame_count() -> int     # 获取变形帧数
motion.get_total_frame_count() -> int     # 获取总帧数
motion.is_camera_motion() -> bool         # 是否为相机动作
motion.validate()                         # 验证数据有效性
```

---

#### `VmdHeader`

VMD文件头信息。

**属性**:

| 属性 | 类型 | 说明 |
|------|------|------|
| `version` | `int` | VMD版本 (1=旧版, 2=新版) |
| `model_name` | `str` | 模型名称 (日文) |

```python
header = VmdHeader(version=2, model_name="TestModel")
```

---

#### `VmdBoneFrame`

骨骼关键帧。

**属性**:

| 属性 | 类型 | 说明 |
|------|------|------|
| `bone_name` | `str` | 骨骼名称 (日文，最大15字节) |
| `frame_number` | `int` | 帧号 (≥0) |
| `position` | `List[float]` | 位置 [x, y, z] |
| `rotation` | `List[float]` | 旋转欧拉角 [x, y, z] (度) |
| `interpolation` | `List[int]` | 插值曲线数据 (16个值) |
| `physics_disabled` | `bool` | 是否禁用物理 |

```python
frame = VmdBoneFrame(
    bone_name="センター",
    frame_number=0,
    position=[0.0, 10.0, 0.0],
    rotation=[0.0, 0.0, 0.0]
)
```

---

#### `VmdMorphFrame`

变形关键帧。

**属性**:

| 属性 | 类型 | 说明 |
|------|------|------|
| `morph_name` | `str` | 变形名称 (日文，最大15字节) |
| `frame_number` | `int` | 帧号 (≥0) |
| `weight` | `float` | 权重值 (0.0-1.0) |

```python
frame = VmdMorphFrame(
    morph_name="まばたき",
    frame_number=30,
    weight=1.0
)
```

---

#### `VmdCameraFrame`

相机关键帧。

**属性**:

| 属性 | 类型 | 说明 |
|------|------|------|
| `frame_number` | `int` | 帧号 |
| `distance` | `float` | 到目标的距离 |
| `position` | `List[float]` | 目标位置 [x, y, z] |
| `rotation` | `List[float]` | 相机旋转 [x, y, z] (度数，读取时由弧度转换) |
| `interpolation` | `List[int]` | 插值曲线数据 (24个值) |
| `fov` | `int` | 视野角度 (1-180) |
| `perspective` | `bool` | 是否透视投影 |

---

#### `VmdLightFrame`

光照关键帧。

**属性**:

| 属性 | 类型 | 说明 |
|------|------|------|
| `frame_number` | `int` | 帧号 |
| `color` | `List[float]` | 光照颜色 [r, g, b] (0.0-1.0) |
| `position` | `List[float]` | 光照位置 [x, y, z] |

---

#### `VmdShadowFrame`

阴影关键帧。

**属性**:

| 属性 | 类型 | 说明 |
|------|------|------|
| `frame_number` | `int` | 帧号 |
| `shadow_mode` | `ShadowMode` | 阴影模式 |
| `distance` | `float` | 阴影距离 |

---

#### `VmdIkFrame`

IK显示关键帧。

**属性**:

| 属性 | 类型 | 说明 |
|------|------|------|
| `frame_number` | `int` | 帧号 |
| `display` | `bool` | 是否显示模型 |
| `ik_bones` | `List[VmdIkBone]` | IK骨骼列表 |

---

#### `VmdIkBone`

IK骨骼信息。

**属性**:

| 属性 | 类型 | 说明 |
|------|------|------|
| `bone_name` | `str` | IK骨骼名称 (最大20字节) |
| `ik_enabled` | `bool` | 是否启用IK |

---

### PMX模型

PMX (Polygon Model eXtended) 用于存储3D模型数据。

#### `PmxModel`

PMX模型主类。

公共 reader 已填充 PMX 2.0 至 Joint、PMX 2.1 至 Soft Body 的全部 section。必须通过
`parse_report`/`is_complete` 区分完整读取和显式 partial 诊断结果。

**属性**:

| 属性 | 类型 | 说明 |
|------|------|------|
| `header` | `PmxHeader` | 文件头信息 |
| `vertices` | `List[PmxVertex]` | 顶点列表 |
| `faces` | `List[List[int]]` | 面索引列表 (每面3个顶点索引) |
| `textures` | `List[str]` | 纹理路径列表 |
| `materials` | `List[PmxMaterial]` | 材质列表 |
| `bones` | `List[PmxBone]` | 骨骼列表 |
| `morphs` | `List[PmxMorph]` | 变形列表 |
| `frames` | `List[PmxFrame]` | 显示框架列表 |
| `rigidbodies` | `List[PmxRigidBody]` | 刚体列表 |
| `joints` | `List[PmxJoint]` | 关节列表 |
| `softbodies` | `List[PmxSoftBody]` | 软体列表 (PMX 2.1) |
| `parse_report` | `PmxParseReport | None` | 解析完整性证据 |
| `is_complete` | `bool` | 是否加载全部必需 section 并到达 EOF |
| `loaded_sections` | `frozenset[str]` | 实际已加载 section |

**方法**:

```python
model.get_vertex_count() -> int      # 获取顶点数
model.get_face_count() -> int        # 获取面数
model.get_material_count() -> int    # 获取材质数
model.validate()                     # 验证数据有效性
```

---

#### `PmxHeader`

PMX文件头信息。

**属性**:

| 属性 | 类型 | 说明 |
|------|------|------|
| `version` | `float` | PMX版本号 (2.0 或 2.1) |
| `name_jp` | `str` | 日文名称 |
| `name_en` | `str` | 英文名称 |
| `comment_jp` | `str` | 日文注释 |
| `comment_en` | `str` | 英文注释 |
| `encoding` | `PmxTextEncoding` | UTF-16LE/UTF-8 布局标志 |
| `additional_uv_count` | `int` | 附加 UV 数量 (0–4) |
| `*_index_size` | `int` | 六类 PMX 索引宽度 (1、2、4) |
| `global_flags` | `bytes` | 当前规范化 8 字节布局 |
| `raw_global_flags` | `bytes` | 原始 8 字节审计值 |

```python
header = PmxHeader(
    version=2.0,
    name_jp="テストモデル",
    name_en="TestModel",
    comment_jp="テスト用",
    comment_en="For testing"
)
```

---

#### `PmxVertex`

PMX顶点数据。

**属性**:

| 属性 | 类型 | 说明 |
|------|------|------|
| `position` | `List[float]` | 位置 [x, y, z] |
| `normal` | `List[float]` | 法线 [x, y, z] |
| `uv` | `List[float]` | UV坐标 [u, v] |
| `additional_uvs` | `List[List[float]]` | 额外UV列表 |
| `weight_mode` | `WeightMode` | 权重模式 |
| `weight` | `List[List]` | 权重数据 [[bone_idx, weight], ...] |
| `sdef_c` | `List[float] \| None` | 原始 SDEF C 向量 |
| `sdef_r0` | `List[float] \| None` | 原始 SDEF R0 向量 |
| `sdef_r1` | `List[float] \| None` | 原始 SDEF R1 向量 |
| `edge_scale` | `float` | 边缘缩放 |

```python
vertex = PmxVertex(
    position=[0.0, 1.0, 0.0],
    normal=[0.0, 1.0, 0.0],
    uv=[0.5, 0.5]
)
```

---

#### `PmxMaterial`

PMX材质数据。

**属性**:

| 属性 | 类型 | 说明 |
|------|------|------|
| `name_jp` | `str` | 日文名称 |
| `name_en` | `str` | 英文名称 |
| `diffuse_color` | `List[float]` | 漫反射色 [r, g, b, a] |
| `specular_color` | `List[float]` | 镜面反射色 [r, g, b] |
| `specular_strength` | `float` | 镜面反射强度 |
| `ambient_color` | `List[float]` | 环境光色 [r, g, b] |
| `flags` | `MaterialFlags` | 材质标志位 |
| `edge_color` | `List[float]` | 边缘颜色 [r, g, b, a] |
| `edge_size` | `float` | 边缘大小 |
| `texture_path` | `str` | 纹理路径 |
| `texture_index` | `int` | 原始纹理表索引 |
| `sphere_path` | `str` | 球面纹理路径 |
| `sphere_texture_index` | `int` | 原始球面纹理索引 |
| `sphere_mode` | `SphMode` | 球面纹理模式 |
| `toon_path` | `str` | 卡通渲染纹理路径 |
| `toon_sharing` | `ToonSharing` | 独立/共享 Toon 布局 |
| `toon_texture_index` | `int` | 原始纹理或共享 Toon 索引 |
| `comment` | `str` | 注释 |
| `face_count` | `int` | 面顶点数 |

```python
material = PmxMaterial(
    name_jp="材質",
    name_en="Material",
    diffuse_color=[0.8, 0.8, 0.8, 1.0],
    specular_color=[0.3, 0.3, 0.3],
    specular_strength=5.0,
    ambient_color=[0.2, 0.2, 0.2],
    face_count=3
)
```

---

#### `MaterialFlags`

材质标志位类。

**属性**:

| 属性 | 类型 | 说明 |
|------|------|------|
| `double_sided` | `bool` | 双面显示 |
| `ground_shadow` | `bool` | 地面阴影 |
| `self_shadow_map` | `bool` | 自阴影贴图 |
| `self_shadow` | `bool` | 自阴影 |
| `edge_drawing` | `bool` | 边缘绘制 |
| `vertex_color` | `bool` | 顶点色 |
| `point_drawing` | `bool` | 点绘制 |
| `line_drawing` | `bool` | 线绘制 |

```python
flags = MaterialFlags()
flags.double_sided = True
flags.edge_drawing = True
```

---

#### `PmxBone`

PMX骨骼数据。

**属性**:

| 属性 | 类型 | 说明 |
|------|------|------|
| `name_jp` | `str` | 日文名称 |
| `name_en` | `str` | 英文名称 |
| `position` | `List[float]` | 位置 [x, y, z] |
| `parent_index` | `int` | 父骨骼索引 (-1表示无父骨骼) |
| `deform_layer` | `int` | 变形层级 |
| `bone_flags` | `BoneFlags` | 骨骼标志位 |
| `tail` | `int \| List[float]` | 尾端 (骨骼索引或偏移量) |
| `tail_bone_index` | `int \| None` | “表示先：骨骼”的类型化视图 |
| `tail_offset` | `List[float] \| None` | “表示先：相对”的类型化视图 |
| `inherit_parent_index` | `int` | 继承父索引 |
| `inherit_ratio` | `float` | 继承比率 |
| `fixed_axis` | `List[float]` | 固定轴 |
| `local_axis_x` | `List[float]` | 本地X轴 |
| `local_axis_z` | `List[float]` | 本地Z轴 |
| `external_parent_index` | `int` | 外部父索引 |
| `ik_target_index` | `int` | IK目标索引 |
| `ik_loop_count` | `int` | IK循环次数 |
| `ik_angle_limit` | `float` | IK角度限制 |
| `ik_links` | `List[PmxBoneIkLink]` | IK链接列表 |

`BoneFlags` 暴露全部已定义的 PMX 2.x 位。其中 `inherit_local` 对应 `0x0080`
“本地付与”，`local_append` 是兼容别名；未定义位继续保留在原始 `value` 中。

---

#### `PmxMorph`

PMX变形数据。

**属性**:

| 属性 | 类型 | 说明 |
|------|------|------|
| `name_jp` | `str` | 日文名称 |
| `name_en` | `str` | 英文名称 |
| `panel` | `MorphPanel` | 面板位置 |
| `morph_type` | `MorphType` | 变形类型 |
| `items` | `List` | Group/Vertex/Bone/UV/Material/Flip/Impulse 类型化项目 |

Bone Morph 旋转以原始 `[x, y, z, w]` 四元数保存；Material Morph 保留乘算/加算操作以及
扩散、反射、环境、边缘和三类纹理系数。Flip 保留 Morph 索引/权重；Impulse 保留刚体
索引、local 标志、速度和扭矩。

---

#### `PmxRigidBody`

PMX刚体数据。

**属性**:

| 属性 | 类型 | 说明 |
|------|------|------|
| `name_jp` | `str` | 日文名称 |
| `name_en` | `str` | 英文名称 |
| `bone_index` | `int` | 关联骨骼索引 |
| `group` | `int` | 碰撞组 |
| `nocollide_groups` | `List[int]` | 非碰撞组列表 |
| `collision_group` | `int` | PMX 原始 group (0–15) |
| `collision_mask` | `int` | PMX 原始 uint16 碰撞 mask |
| `shape` | `RigidBodyShape` | 形状类型 |
| `size` | `List[float]` | 尺寸 [x, y, z] |
| `position` | `List[float]` | 位置 [x, y, z] |
| `rotation` | `List[float]` | 旋转 [x, y, z] |
| `physics_mode` | `RigidBodyPhysMode` | 物理模式 |
| `mass` | `float` | 质量 |
| `move_damping` | `float` | 移动衰减 |
| `rotation_damping` | `float` | 旋转衰减 |
| `repulsion` | `float` | 反弹力 |
| `friction` | `float` | 摩擦力 |

---

#### `PmxJoint`

PMX关节数据。

**属性**:

| 属性 | 类型 | 说明 |
|------|------|------|
| `name_jp` | `str` | 日文名称 |
| `name_en` | `str` | 英文名称 |
| `joint_type` | `JointType` | 关节类型 |
| `rigidbody1_index` | `int` | 刚体1索引 |
| `rigidbody2_index` | `int` | 刚体2索引 |
| `rigid_body_a_index` | `int` | 刚体 A 清晰别名 |
| `rigid_body_b_index` | `int` | 刚体 B 清晰别名 |
| `position` | `List[float]` | 位置 |
| `rotation` | `List[float]` | 旋转 |
| `position_min` | `List[float]` | 位置最小值 |
| `position_max` | `List[float]` | 位置最大值 |
| `rotation_min` | `List[float]` | 旋转最小值 |
| `rotation_max` | `List[float]` | 旋转最大值 |
| `position_spring` | `List[float]` | 位置弹簧 |
| `rotation_spring` | `List[float]` | 旋转弹簧 |

---

#### `PmxSoftBody`

PMX 2.1 Soft Body 暴露名称、`shape`、材质引用、碰撞 group/mask、`flags`、B-link 距离、
cluster 数、质量、碰撞 margin、空气动力模型，以及类型化 `config`、`cluster`、`iteration`、
`material` 系数记录。`anchors` 保存 `PmxSoftBodyAnchor`，`pin_vertex_indices` 保存无符号
顶点引用。所有嵌套计数、枚举/flags、有限 float32 和材质/刚体/顶点引用均集中验证。

---

### VPD模型

VPD (Vocaloid Pose Data) 用于存储单帧姿势数据。

#### `VpdPose`

VPD姿势主类。

**属性**:

| 属性 | 类型 | 说明 |
|------|------|------|
| `model_name` | `str` | 模型名称 |
| `bone_poses` | `List[VpdBonePose]` | 骨骼姿势列表 |
| `morph_poses` | `List[VpdMorphPose]` | 变形姿势列表 |

**方法**:

```python
pose.get_bone_count() -> int     # 获取骨骼姿势数
pose.get_morph_count() -> int    # 获取变形姿势数
pose.validate()                  # 验证数据有效性
```

---

#### `VpdBonePose`

VPD骨骼姿势。

**属性**:

| 属性 | 类型 | 说明 |
|------|------|------|
| `bone_name` | `str` | 骨骼名称 |
| `position` | `List[float]` | 位置 [x, y, z] |
| `rotation` | `List[float]` | 旋转四元数 [x, y, z, w] |

```python
bone_pose = VpdBonePose(
    bone_name="センター",
    position=[0.0, 10.0, 0.0],
    rotation=[0.0, 0.0, 0.0, 1.0]
)
```

---

#### `VpdMorphPose`

VPD变形姿势。

**属性**:

| 属性 | 类型 | 说明 |
|------|------|------|
| `morph_name` | `str` | 变形名称 |
| `weight` | `float` | 权重值 (0.0-1.0) |

```python
morph_pose = VpdMorphPose(
    morph_name="笑顔",
    weight=0.8
)
```

---

## 解析器

如果需要更精细的控制，可以直接使用解析器类。

解析器会在可用时自动使用 Cython 快速路径，否则回退到纯 Python 实现。

### `VmdParser`

VMD文件解析器。

```python
from pypmxvmd.common.parsers.vmd_parser import VmdParser

parser = VmdParser(progress_callback=lambda p: print(f"{p*100:.1f}%"))
motion = parser.parse_file("motion.vmd", more_info=True)
parser.write_file(motion, "output.vmd")
```

### `PmxParser`

PMX文件解析器。

```python
from pypmxvmd.common.parsers.pmx_parser import PmxParser

parser = PmxParser(progress_callback=lambda p: print(f"{p*100:.1f}%"))
model = parser.parse_file("model.pmx", more_info=True)
parser.write_file(model, "output.pmx")
```

### `VpdParser`

VPD文件解析器。

```python
from pypmxvmd.common.parsers.vpd_parser import VpdParser

parser = VpdParser(progress_callback=lambda p: print(f"{p*100:.1f}%"))
pose = parser.parse_file("pose.vpd", more_info=True)
parser.write_file(pose, "output.vpd")
```

---

## 枚举类型

### VMD枚举

#### `ShadowMode`

阴影模式。

| 值 | 说明 |
|----|------|
| `OFF` (0) | 关闭 |
| `MODE1` (1) | 模式1 |
| `MODE2` (2) | 模式2 |

---

### PMX枚举

#### `WeightMode`

顶点权重模式。

| 值 | 说明 |
|----|------|
| `BDEF1` (0) | 单骨骼变形 |
| `BDEF2` (1) | 双骨骼变形 |
| `BDEF4` (2) | 四骨骼变形 |
| `SDEF` (3) | 球面变形 |
| `QDEF` (4) | 四元数变形 |

---

#### `SphMode`

球面纹理模式。

| 值 | 说明 |
|----|------|
| `DISABLED` (0) | 禁用 |
| `MULTIPLY` (1) | 乘算 |
| `ADDITIVE` (2) | 加算 |
| `SUBTEX` (3) | 子纹理 |

---

#### `MorphType`

变形类型。

| 值 | 说明 |
|----|------|
| `GROUP` (0) | 组变形 |
| `VERTEX` (1) | 顶点变形 |
| `BONE` (2) | 骨骼变形 |
| `UV` (3) | UV变形 |
| `EXTENDED_UV1` (4) | 扩展UV1变形 |
| `EXTENDED_UV2` (5) | 扩展UV2变形 |
| `EXTENDED_UV3` (6) | 扩展UV3变形 |
| `EXTENDED_UV4` (7) | 扩展UV4变形 |
| `MATERIAL` (8) | 材质变形 |
| `FLIP` (9) | 翻转变形 |
| `IMPULSE` (10) | 冲击变形 |

---

#### `MorphPanel`

变形面板位置。

| 值 | 说明 |
|----|------|
| `HIDDEN` (0) | 隐藏 |
| `EYEBROW` (1) | 眉毛 (左下) |
| `EYE` (2) | 眼睛 (左上) |
| `MOUTH` (3) | 嘴巴 (右上) |
| `OTHER` (4) | 其他 (右下) |

---

#### `RigidBodyShape`

刚体形状。

| 值 | 说明 |
|----|------|
| `SPHERE` (0) | 球体 |
| `BOX` (1) | 盒子 |
| `CAPSULE` (2) | 胶囊 |

---

#### `RigidBodyPhysMode`

刚体物理模式。

| 值 | 说明 |
|----|------|
| `BONE` (0) | 骨骼跟随 |
| `PHYSICS` (1) | 物理演算 |
| `PHYSICS_BONE` (2) | 物理演算+骨骼追随 |

---

#### `JointType`

关节类型。

| 值 | 说明 |
|----|------|
| `SPRING6DOF` (0) | 6DOF弹簧关节 |
| `SIX_DOF` (1) | 6DOF |
| `POINT_TO_POINT` (2) | 点连接 |
| `CONE_TWIST` (3) | 圆锥扭转 |
| `SLIDER` (4) | 轴移动 |
| `HINGE` (5) | 铰链 |

---

#### `SoftBodyShape`、`SoftBodyFlags`、`SoftBodyAeroModel`

- 形状：`TRI_MESH` (0)、`ROPE` (1)。
- Flags：`B_LINK` (1)、`CLUSTER` (2)、`LINK_CROSS` (4)，其他位拒绝。
- 空气动力模型：`V_POINT` (0)、`V_TWO_SIDED` (1)、`V_ONE_SIDED` (2)、
  `F_TWO_SIDED` (3)、`F_ONE_SIDED` (4)。

---

## 使用示例

### 示例1: 读取VMD动作并获取信息

```python
import pypmxvmd

# 加载VMD文件
motion = pypmxvmd.load_vmd("dance.vmd", more_info=True)

# 获取基本信息
print(f"版本: {motion.header.version}")
print(f"模型名: {motion.header.model_name}")
print(f"骨骼帧数: {motion.get_bone_frame_count()}")
print(f"变形帧数: {motion.get_morph_frame_count()}")

# 遍历骨骼帧
for frame in motion.bone_frames[:5]:
    print(f"骨骼: {frame.bone_name}, 帧: {frame.frame_number}, 位置: {frame.position}")
```

### 示例2: 创建并验证内存中的简单 PMX 模型

```python
import pypmxvmd
from pypmxvmd.common.models.pmx import PmxModel, PmxHeader, PmxVertex, PmxMaterial

# 创建模型
model = PmxModel()

# 设置头信息
model.header = PmxHeader(
    version=2.0,
    name_jp="三角形",
    name_en="Triangle"
)

# 添加顶点
model.vertices = [
    PmxVertex(position=[0.0, 0.0, 0.0], normal=[0.0, 0.0, 1.0], uv=[0.0, 0.0]),
    PmxVertex(position=[1.0, 0.0, 0.0], normal=[0.0, 0.0, 1.0], uv=[1.0, 0.0]),
    PmxVertex(position=[0.5, 1.0, 0.0], normal=[0.0, 0.0, 1.0], uv=[0.5, 1.0]),
]

# 添加面
model.faces = [[0, 1, 2]]

# 添加材质
model.materials = [
    PmxMaterial(
        name_jp="材質",
        name_en="Material",
        diffuse_color=[0.8, 0.8, 0.8, 1.0],
        face_count=3
    )
]

# 当前可验证内存模型；canonical writer 完成前不会输出完整 PMX
model.validate()
```

### 示例3: 修改VMD动作

```python
import pypmxvmd

# 加载动作
motion = pypmxvmd.load_vmd("original.vmd")

# 修改所有骨骼帧的位置 - 整体抬高10个单位
for frame in motion.bone_frames:
    frame.position[1] += 10.0

# 缩放所有变形权重为原来的50%
for frame in motion.morph_frames:
    frame.weight *= 0.5

# 保存修改后的动作
pypmxvmd.save_vmd(motion, "modified.vmd")
```

### 示例4: VPD姿势转VMD动作

```python
import pypmxvmd
from pypmxvmd.common.models.vmd import VmdMotion, VmdHeader, VmdBoneFrame, VmdMorphFrame

# 加载VPD姿势
pose = pypmxvmd.load_vpd("pose.vpd")

# 创建VMD动作
motion = VmdMotion()
motion.header = VmdHeader(version=2, model_name=pose.model_name)

# 转换骨骼姿势为骨骼帧
for bone_pose in pose.bone_poses:
    # 四元数转欧拉角 (简化处理)
    frame = VmdBoneFrame(
        bone_name=bone_pose.bone_name,
        frame_number=0,
        position=bone_pose.position,
        rotation=[0.0, 0.0, 0.0]  # 需要实际转换
    )
    motion.bone_frames.append(frame)

# 转换变形姿势为变形帧
for morph_pose in pose.morph_poses:
    frame = VmdMorphFrame(
        morph_name=morph_pose.morph_name,
        frame_number=0,
        weight=morph_pose.weight
    )
    motion.morph_frames.append(frame)

# 保存
pypmxvmd.save_vmd(motion, "pose_as_motion.vmd")
```

### 示例5: 数据验证

```python
import pypmxvmd

# 显式加载当前支持的 section
model = pypmxvmd.load_pmx_partial("model.pmx").model

# 验证数据完整性
try:
    model.validate()
    print("模型数据验证通过")
except pypmxvmd.PmxValidationError as e:
    print(f"模型数据验证失败: {e}")
```

---

## 错误处理

PyPMXVMD 使用标准Python异常进行错误处理：

| 异常类型 | 说明 |
|----------|------|
| `FileNotFoundError` | 文件不存在 |
| `ValueError` | 文件格式无效或数据错误 |
| `IOError` | 文件读写错误 |
| `IncompletePmxError` | 完整 PMX 读取尚未到达全部 section/EOF |
| `IncompletePmxWriterError` | 显式 legacy partial writer 会丢弃未支持 section，因而拒绝写入 |
| `PmxValidationError` | 字段验证失败，包含 `field`、`expected`、`actual` |
| `PmxPatchError` | lossless patch 的路径/类型/范围/before/重读/语义检查失败 |
| `PmxBoneEditError` | 骨骼编辑事务违反字段、布局、引用或集合安全契约 |
| `PmxVertexEditError` | Vertex 事务违反字段、引用重编号或编辑范围契约 |
| `PmxFaceEditError` | Face 事务违反拓扑或 Material 连续范围约束 |
| `PmxMorphEditError` | Morph 事务违反 item、类型、引用或编辑范围约束 |
| `PmxFrameEditError` | Display Frame 事务违反 item 引用或 special frame 约束 |
| `PmxTransactionError` | 组合模型事务在验证、重映射、strict 重解析或原子提交时失败 |
| `UnsupportedPmxFeatureError` | 已识别的 PMX 版本/模式尚未实现，包含 `feature`、`available` |

```python
import pypmxvmd

try:
    model = pypmxvmd.load_pmx("nonexistent.pmx")
except FileNotFoundError:
    print("文件不存在")
except ValueError as e:
    print(f"文件格式错误: {e}")
```

---

## 兼容性说明

- **VMD**: 支持旧版(v1)和新版(v2)格式
- **PMX**: 支持2.0和2.1版本
- **VPD**: 支持标准VPD文本格式
- **编码**: VMD使用Shift-JIS，PMX支持UTF-16LE和UTF-8，VPD使用Shift-JIS

---

## 许可证

MIT License
