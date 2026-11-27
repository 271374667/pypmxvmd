> 归档时间: 2026-11-28  |  归档原因: 方案已实施，验收任务 0010 已完成  |  原路径: .agents/docs/explore/0003_VMD通用文档与编辑API设计.md

# 0003_VMD通用文档与编辑API设计

> 分类 · explore　日期 · 2026-11-27　适用基线 · PyPMXVMD 2.7.1 / `dev@3277572`　状态 · 设计待审查

## 1. 背景与目标

PyPMXVMD 已有 `load_vmd()`、`save_vmd()`、`VmdMotion` 和骨骼、变形、相机、灯光、自阴影、IK 帧类型。这套 API 支持把文件转换成 Python 动作对象，供读取、分析和生成。通用编辑还需要一种可靠的局部更新方式。给动作换口型、给模型改名、替换独立的相机或灯光轨道，都应当能指定编辑范围并保留其余源字节。裁剪、平移、重映射和多段合成则需要明确的时间轴语义，可以在内存中先完成再决定如何导出。

MMDAutoMorph 目前自带 VMD 读写和 morph 段替换。它提供了一个具体的下游验收场景。另两个能验证通用性的场景是合入一份相机轨道时保留模型动作，以及从已有动作提取一段并把时间轴从第 0 帧开始。动画生成、零权重释放键、PMX 骨骼映射推断、MMD 编辑器界面和 Blender 操作遵循各调用方自己的策略。库接收显式的帧、名称、映射和时间范围。

### 已核实的现状

| 证据 | 影响 |
| --- | --- |
| 使用本地 `dev@3277572` 和 MMDAutoMorph 已安装的 2.7.2 对照临时合成数据。普通名称的纯 morph 文件读写字节相同。 | 可以复用现有构造类型与 morph 帧的已有语义。 |
| 对带标准 IK 布局的样本，标准 Python、fast Python 和启用 Cython 的公开入口均读出了 IK 条目。去掉自阴影后，重存的一个骨骼帧有 4 字节四元数变化和 46 字节插值变化。`vmd_parser.py` 把原始四元数转成欧拉角，保存时再转换，64 字节插值只保留 16 个语义值。 | 当前语义对象无法支撑任意非编辑区间逐字节一致。原字节文档可以直接复制骨骼段。 |
| 合法自阴影模式 `1` 在三个路径里读成 `int`，保存时因模型要求 `ShadowMode` 枚举而失败。 | 整文件语义读写需要同步 reader、writer 和模型的枚举契约。 |
| 纯 morph 样本中 cp932 扩展字「髙」被现有读取路径忽略成空名。`BinaryIOHandler.write_string()` 直接截字节，也会切开双字节字符。 | 新代码需要统一 VMD 名称编解码与错误策略。对公共 I/O 的修改须先查 VPD/文本消费者。 |
| MMDAutoMorph 现有 IK 读取与夹具把显示标志当作 4 字节。只读测试对合法的 1 字节布局报 IK 截断。它的 10 个现有 VMD 测试仍通过。 | 跨库对照先换成独立构造的合法夹具。历史夹具的崩溃注释没有重新验证。 |

关联源码为 `pypmxvmd/common/parsers/vmd_parser.py`、`pypmxvmd/common/parsers/_fast_vmd.pyx`、`pypmxvmd/common/models/vmd.py`、`pypmxvmd/common/io/binary_io.py`。调研验证只用了临时合成文件。真实语料覆盖是后续验收项。

## 2. 三种能力与各自的保证

| 能力 | 调用者拿到什么 | 验收保证 |
| --- | --- | --- |
| 语义读写 | `VmdMotion`，以及现有 `load_vmd()` / `save_vmd()` 路径 | 已声明的字段可读取和另存，结果按字段比较。重新编码可以规范化名称填充、旋转表示和插值布局。 |
| 保留源字节的局部编辑 | 原文件快照、结构边界、可验证的编辑计划和输出报告 | 仅修改计划明确授权的字段或记录，其他字节保持原样。空计划输出与输入完全一致。 |
| 动作变换 | 可组合的纯内存操作或新的 `VmdMotion` | 可验证的帧选择、位移、名称映射与冲突策略。若调用者只改已开放的源文件范围，可以用局部编辑接口发布。 |

方案比较：

- **扩充现有 `VmdMotion` 并统一重存**。扩展四元数和完整插值是通用骨骼编辑所需，但语义模型仍会丢失文件填充、原始名称编码、记录顺序和扩展字节，需要额外保存来源才能保证局部原样。
- **公开通用字节 patch**。可覆盖任意位置，但调用者得自行计算长度、section 计数和偏移，难以校验修改意图。适合受控的内部实现。
- **建议采用源文档和有类型的编辑操作**。参考 `PmxDocument` 在 `pypmxvmd/common/pmx/document.py` 中的来源快照、区间和校验思路。VMD 的计数与变长段独立建模，编辑语义由类型明确表达。新动作继续使用 `VmdMotion`。

建议的边界是 `pypmxvmd/__init__.py` 导出公开接口。现有结构化模型继续在 `common/models/vmd.py`，普通解析在 `common/parsers/`。`common/vmd/` 内承载文档、编辑计划和发布。格式常量、定长名称与帧编码由相应 VMD 编解码模块维护，供扫描器、编辑器和现有 reader/writer 复用。优先复用已有二进制原语和错误习惯，按验证需要提取实现。模型和普通 parser 无需依赖文档或事务，核心能力只依赖标准库。

## 3. 文档读取与格式契约

### 拟议公开入口与只读对象

下列签名是接口草案。发布前按现有 API 风格确定最终名称和类型。

```python
load_vmd_document(source: str | Path, *, options: VmdReadOptions | None = None) -> VmdDocument
parse_vmd_document(data: bytes, *, options: VmdReadOptions | None = None) -> VmdDocument

VmdDocument.section(kind: VmdSection) -> VmdSectionInfo
VmdDocument.read_morph_frames() -> tuple[VmdMorphFrame, ...]
VmdDocument.edit() -> VmdEditTransaction
```

- `VmdDocument` 持有不可变 `source_bytes`、SHA-256、可选规范化源路径、识别出的版本、模型名及原始名称字段、各段边界、尾部范围和解析诊断。`VmdSectionInfo` 提供有无该段、源偏移、长度、计数。区分段缺失和存在且计数为零。字节区间采用半开区间，明确是否含计数字段。
- 路径与字节入口共用扫描器。`read_morph_frames()` 按源记录顺序返回独立对象，保留重复记录。调用者修改返回值后，文档和已有计划继续引用原快照。第一阶段通过结构扫描跳过骨骼和其他完整记录，避免为只编辑 morph 的调用构建整份动作。
- 建议为无法完整解码名称的记录保留原始字段并记录原因。请求语义读取时清楚报告失败的位置。结构完整的文件仍可执行不依赖该名称的修改，例如只改模型名或整体换掉 morph 段。完整名称选择需要能可靠解析相关记录。
- 后续各段的语义读取可加 `read_bone_frames()`、`read_camera_frames()`、`read_light_frames()`、`read_shadow_frames()` 和 `read_ik_frames()`。先保证可按区间读取原数据，公开类型随每段支持落地。

### 扫描结构与兼容政策

| 结构 | VMD 0002 扫描规则 |
| --- | --- |
| Header | 30 字节签名字段和 20 字节模型名。保留字段原字节，识别版本后再选布局。既有 VMD 1 API 的 10 字节模型名另用专门夹具确认，文档编辑暂只承诺 0002。 |
| Bone、Morph | 先读 little-endian `uint32` 计数，逐段校验 `111`、`23` 字节记录。Morph 记录为 15 字节名称、`uint32` 帧号和 float32 权重。 |
| Camera、Light、Shadow | 分别按 61、28、9 字节定位记录。读取区间无需解释 Euler、透视、灯光颜色或阴影枚举。 |
| IK/display | 每条帧头由 `uint32` 帧号、1 字节显示标志和 `uint32` 项数构成，共 9 字节。每项为 20 字节名称字段加 1 字节开关。扫描时逐帧验证变长长度。 |
| 尾部 | 已知段按固定顺序。对确有兼容证据的旧文件，仅在完整段边界的 EOF 允许省略未出现的末尾段，报告哪些段缺失。已读取到计数或部分记录时视为截断。识别完已知段后可有显式保留不透明尾缀的模式，完整复制并记录范围。 |

- 使用显式 little-endian 定宽布局，检查 count 与剩余长度，再访问字段或分配记录。给文件、段计数和 IK 项数可解释的资源上限。非法格式报告段、偏移和失败原因；不把失败回退为可编辑的完整文件。
- 第一版由纯 Python 扫描器定义文档格式边界。不新增 native 入口，等有性能数据再考虑优化。已存在的标准、fast 和 Cython 语义解析在各自承诺的模式下仍需检查同输入、同模型和拒绝条件。
- 名称编解码以 cp932 作为 VMD 明确策略，按第一个 NUL 界定有效名称。对新写入字段先验证无嵌入 NUL、字符可编码和字节宽度。建议新编辑 API 默认拒绝越界，可单独提供显式的字符边界截断。原文件中未被编辑的名称和填充直接保存。碰到编码后名称碰撞或两个不同原始名称被解码为同一选择名，按冲突处理，保留用于定位的原字段。
- 项目对 VMD 0002 识别的证据来源包括现有 parser 与独立生态读写器。IK 字节宽度与相机、骨骼记录可对照 [Blender MMD Tools 的 VMD 实现](https://github.com/MMD-Blender/blender_mmd_tools/blob/main/mmd_tools/core/vmd/__init__.py#L200-L221)。未知尾缀仅在能定位起点时按所选政策保留，文件头和插值原样保留也可避免规范化时误改特殊数据。

## 4. 局部编辑 API

### 操作与发布

```python
VmdEditTransaction.rename_model(name: str) -> Self
VmdEditTransaction.replace_morph_frames(frames: Iterable[VmdMorphFrame]) -> Self
VmdEditTransaction.replace_morph_tracks(
    tracks: Mapping[str, Iterable[VmdMorphFrame]],
) -> Self
VmdEditTransaction.set_morph_keys(
    frames: Iterable[VmdMorphFrame],
    *,
    mode: Literal["insert", "update", "upsert"],
) -> Self
VmdEditTransaction.delete_morph_keys(
    selection: MorphKeySelection,
    *,
    missing: Literal["error", "ignore"] = "error",
) -> Self
VmdEditTransaction.plan() -> VmdEditPlan

VmdEditPlan.to_bytes() -> bytes
apply_vmd_edit(plan: VmdEditPlan, output: str | Path) -> VmdEditResult
replace_vmd_morphs(
    source: str | Path,
    frames: Iterable[VmdMorphFrame],
    output: str | Path,
    *,
    model_name: str | None = None,
) -> VmdEditResult
```

| 函数或类型 | 输入、输出与语义 |
| --- | --- |
| `rename_model(name)` | 只修改当前版本的模型名称字段。保留 30 字节签名和所有段。显式空字符串清空名称。便捷函数中 `None` 表示沿用原字段。 |
| `replace_morph_frames(frames)` | 整体替换 morph 计数与记录。空序列清空该段，写入零计数。只读取输入迭代器一次，对新帧做校验并快照化。保留调用方指定的记录顺序。 |
| `replace_morph_tracks(tracks)` | 只替换映射中明确列出的名称。每个键对应的帧须使用相同的名称。空映射无修改，单个名称的空序列删除该轨，名称尚不存在且有帧时新增。未选中记录连同原始名称字段、浮点字节及原相对顺序保留。替换记录按输入映射与帧迭代顺序集中追加。 |
| `set_morph_keys(frames, mode=...)` | 以精确的 `(name, frame_number)` 新增、更新或 upsert 单个或批量关键帧。重复和源选择歧义按第 9 节处理，只重编码新增或改动的记录。 |
| `delete_morph_keys(selection)` | 按显式键集合或指定轨道的半开帧窗删除。未选中的同名和异名记录原样保留。整轨移除复用 `replace_morph_tracks({name: ()})`。 |
| `plan()` | 验证操作组合、输入和预期版本，生成绑定源 SHA-256 与快照的不可变计划。报告待修改的字段、段、轨道、增删帧数、长度及警告，可在写出前查看。重叠写入，例如整段替换后又指定其中一个轨道，默认拒绝。互不重叠的轨道变更归并为一次 morph 段写入。 |
| `to_bytes()` | 在内存中完成渲染和验证，可重复调用。任何编辑失败都以异常返回。除明确允许的区间外，验证原始片段与输出相同，随后重新扫描候选结构。空计划直接得到与原始文件相同的字节。 |
| `apply_vmd_edit(plan, output)` | 从同一计划发布到独立新路径。校验计划的来源和输出条件，生成结果对象，包含输出路径、源与输出哈希、改动摘要与诊断。所有失败都应保持源文件不变并避免留下看似有效的半成品。 |
| `replace_vmd_morphs(...)` | 便利函数，使用同一文档、事务、计划和发布逻辑。以整段替换为明确契约。只需要覆盖口型轨时使用名称选择的操作。 |

新帧验证必须区分格式约束与应用策略。帧号写入范围为 `0..2**32-1`，权重需要能以有限 float32 写出。第一版新记录可沿用当前 `VmdMorphFrame` 的 `0..1` 权重契约，建立单独兼容性证据后再讨论放宽。原有未选中记录允许逐字节透传。新输入中的 `(name, frame_number)` 冲突默认报错。既有源记录即使重复也继续按来源保存。需要合并、排序或取后值时由调用者显式调用语义操作。不得隐式裁剪权重、重新排序既有记录、删除显式零权重帧，或按应用经验猜测何为口型轨。

编辑器先收集来自同一个源快照的变更，再从源区间一次重建候选。变长段后的偏移可以移动，保真测试按区间内容比较。名称替换之类的定长操作校验自身字段范围。对于部分 morph 轨道编辑，还应比较未选中 record 的原字节序列。内部可将一次计划表达为排序、无重叠的若干原区间替换，但业务调用只操作有类型的段、轨道或字段。

**从零生成动作**继续用现有 `VmdMotion()`，按需设置 `header.model_name` 和各类帧，再调用 `save_vmd(motion, output)`。纯 morph 仅需填 `morph_frames`，其余段以零计数写出。语义 writer 与局部编辑器把 morph 帧交给同一个定宽编码器。验证了直接使用构造类型的调用方式后，再决定是否需要额外的工厂函数。

### 写出前后要求

- 路径形式载入的计划绑定原字节和源哈希。执行时检查源路径内容是否变化。字节形式载入时，以传入的不可变快照为准。并发期间也只从该快照生成候选。若需要对调用方提供更强的源文件同步保证，再设计显式版本控制或锁接口。
- 拒绝目标与源是同一路径或同一文件的情形，包含能识别的软链接与硬链接。默认仅发布到尚不存在的目标路径。先完整生成、验证临时输出，再使用不会取代已有目标的发布动作处理竞争；同目录临时文件与最终目标位于同一文件系统。I/O 出错后清除库自己的临时文件并保留异常上下文。
- 报错应区分 VMD 解析、输入编码、编辑冲突、来源过期和目标冲突。公开异常类型遵循现有库风格，I/O 错误保留原始原因。正常库调用无终端输出要求，诊断作为报告返回。
- 首先支持可清楚验收的头部改名、整段与按名替换、关键帧级增删改。未来可以沿用计划机制加入 `replace_camera_frames`、`replace_light_frames`、`replace_shadow_frames`、`replace_ik_frames`、`replace_bone_frames`，每项以对应编解码及字段测试为前提。

拟议调用示例。口型之外也可保留原来的眉、眼和表情轨道。

```python
document = load_vmd_document("dance.vmd")
plan = (
    document.edit()
    .replace_morph_tracks({"あ": new_a_keys, "い": new_i_keys})
    .rename_model("Singer")
    .plan()
)
result = apply_vmd_edit(plan, "dance-edited.vmd")
```

脚本只校验、比较或审阅时，可以读取源段信息与编辑计划，在内存中使用 `to_bytes()`，或将摘要交给调用方界面处理。

## 5. 语义读写的独立修复

1. **名称**。在 VMD 各 reader/writer 对齐 cp932 和定宽编解码。覆盖模型、骨骼、morph、IK 名称中实际使用的长度。对旧路径的兼容模式先查调用方和格式证据，避免一处切换同时改变文本 VMD、VPD 或 PMX 的约定。静默忽略导致空名或碰撞的场景须可诊断。
2. **自阴影**。统一二进制和文本解析对 `ShadowMode.OFF/MODE1/MODE2` 的转换。writer 接收与 reader 一致的公开表示。测试所有合法模式，明确非法值是拒绝还是原始文档中透传，未知值不能变成默认模式。
3. **骨骼旋转与插值**。新增或内部保留 `rotation_xyzw` 及完整 64 字节插值块，保留物理标志的来源字节。旧 `rotation` 欧拉角和 16 个控制点的读取、写入优先级需明确。优先考虑向独立的原始记录类型加载完整数据，再提供语义投影。若同时接受两种字段的写入，必须规定冲突时以何为准，避免无提示覆盖已有曲线。
4. **其他帧**。对相机保留旋转单位、24 字节插值和透视标志，对灯光保留颜色与方向，对自阴影保留模式/距离，对 IK 保留显示标志、条目顺序及每个开关。测试 raw → 字段、字段 → canonical 写出各自的行为。局部保真依赖源区间，语义稳定性用字段往返检验。
5. **多解析路径与包形态**。标准实现先落测试。fast Python、Cython 及实际启用的 Nuthouse fallback 使用相同格式和错误契约。保留现有 `load_vmd()`、`save_vmd()` 的签名和老版本承诺，新增严格模式需显式采用。可选扩展缺失时仍能用纯 Python 读写，编译版须验证确实加载新扩展后再报告 parity。

## 6. 通用轨道操作

动作变换建议作为纯内存 API，可组合用于预览、生成、批处理。先在 `VmdMotion` 与已定义的帧类型上实现。修改某些受支持的源区间时，可把操作结果交给第 4 节的编辑计划。

| 候选功能 | 建议接口与契约 |
| --- | --- |
| 轨道索引与选择 | `index_vmd_tracks(motion)` 按段与精确名称索引可命名轨道，公开帧范围、关键帧数和记录顺序。相机、灯光、自阴影按段形成各自时间线。IK 的显示帧与其中的命名开关需要各自可访问。`select_vmd_frames(motion, selection)` 按显式段、名称与半开帧窗提取，保留源相对顺序。先共用选择数据类型，等多个调用方有同一需求再暴露更多查询函数。 |
| 平移和截取 | `shift_vmd_frames(motion, delta_frames, *, selection=None)` 平移选中的事件，包括 IK 显示帧及其附属条目。拒绝负帧和上溢。`clip_vmd(motion, start_frame, end_frame, *, rebase=False)` 保留半开区间内已有帧，`rebase` 时减去起始帧。保留片段边缘姿态需要独立、各轨道可验证的插值采样，作为显式模式。 |
| 名称映射 | `remap_vmd_tracks(motion, mapping, *, section, on_conflict="error")` 使用精确原名和显式目标名。Bone、Morph 和 IK 条目的名称域分开，IK 联动由调用者指定。先检查编码、名称碰撞和目标轨道是否已有同帧键。 |
| 合成和叠加 | `merge_vmd_tracks(base, overlay, *, selection, on_conflict="error")` 显式指定合入的段、名称或帧范围。区分整轨替换与逐帧键叠加，冲突时由策略选择报错、保留原键或取叠加键。相机、灯光和自阴影也有清楚的帧冲突策略。模型名由调用者选择。 |
| 时间缩放和插值 | `retime_vmd(motion, *, frame_map, rounding, on_conflict="error")` 用显式的帧映射与取整策略，重复帧默认报冲突。时间或 FPS 换算由调用者给出原、目标时基。需连续采样时分骨骼、morph、相机、离散 IK 分别定义插值，再考虑裁剪边界补键和采样入口。 |

先做选择、平移和重映射的实际需求，待这些操作的边界能稳定组合，再扩展合成和重采样。每个变换返回独立结果或明确的受影响轨道集合，避免原地修改调用者传入的运动对象。保真计划只有在操作全落于可编辑区间时才能保证源字节，覆盖全轨道的变换可以单独使用语义写出。

## 7. 验证计划与发布门槛

| 测试面 | 必须断言的结果 |
| --- | --- |
| 独立手工夹具 | 分别用明确的 little-endian 字段构造 VMD 0002。包含非空的六类段、9 字节 IK 帧头、有与无 IK 条目、仅 morph、全空段和允许缺省的尾部边界。用另一实现或独立布局检查结果，避免以库自己的 writer 生产唯一的 reader 夹具。 |
| 保真和预期修改 | 空计划全文件等字节。扩长、缩短、清空 morph 段后，骨骼及每个后续段重新定位且源字节相同。仅改名只改变版本规定的名称字段。按名替换保留未选中记录及相对顺序，包含显式零键、重复源记录、名称字段填充和尾缀。组合操作验证传入生成器一次消费和输入快照隔离。 |
| 名称与字段边界 | 验证 cp932 扩展字、15/20 字节恰好写满、双字节字符正好跨边界、无法编码、原字段填充、名称碰撞、空名称策略。帧号检查 0、最大 `uint32`、负数与溢出。权重检查端点、不可表示值和非有限值。自阴影三种合法枚举做二进制和文本往返。 |
| 结构与错误一致性 | 检查签名、显式版本、非法计数、计数超出剩余、已开始但截断的记录、IK 项截断、合法空段、允许缺省尾部和尾缀政策。解析失败时没有可交给 writer 的假完整结果。受支持的语义路径对相同文件深度比较，包括旋转、插值、相机、灯光、阴影、IK。 |
| 安全发布 | 独立临时输出，用哈希证明源不变。覆盖源路径变化、同文件别名、输出已存在、两个写出竞争、中途 I/O 错误及清理。检查失败时最终路径和已存在文件的状态符合约定。 |
| 通用变换 | 半开区间、首尾帧、重定位、多帧重映射冲突、不同轨道同帧合法、同轨同帧冲突、输出顺序、IK 关联和输入对象未被修改。时间缩放覆盖取整冲突。声明保留边界姿态时再增加各段采样断言。 |
| 真实语料和安装 | 用获准只读语料逐例核对，不改原件。至少涵盖骨骼舞蹈、有模型显示/IK、相机/灯光轨，以及含非默认插值或阴影的动作。另验纯 Python 环境与支持的编译 wheel。发布前核对从干净安装环境的顶层导入与实际选中实现。 |

在同一份输入上区分三类证据。结构能定位各段是扫描正确性，重存后字段相等是语义正确性，未编辑区域逐字节相等才是局部编辑保真。真实动作可按段存 SHA-256 和预期字段，保留完整保护范围并避免保存或提交用户资产。

下游接入可作为两个可重复用例。用生成的帧写独立纯 morph VMD，再在带骨骼、合理 IK 和有意保留的相机/灯光段的舞蹈文件中换整段或按名称换轨。核对模型名可选覆盖、输入不变和非目标段原字节。用同一套上游接口做相机轨替换的验收时，再证明骨骼和全部 morph 不受影响。

## 8. 建议实施顺序与交接起点

| 阶段 | 交付与完成条件 |
| --- | --- |
| 0 · 固定基线 | 在 `tests/` 补独立合成夹具和现状证据，覆盖合法 IK、自阴影、cp932 和骨骼插值差异。列出目前公开的函数、参数、异常和模型形状。把规范性失败与已知有损重存分开记录。 |
| 1 · VMD 文档与格式编解码 | 落地 0002 结构扫描、来源快照、段/尾部范围、诊断和名称编码。验证读取与纯 morph 新建均可用。先保持单一规范扫描实现。 |
| 2 · 局部编辑与安全发布 | 加模型头改名、整段和指定 morph 轨替换、关键帧级增删改、计划预览和安全写出。逐段通过保真、零值、空段、确定性输出和失败回滚测试。在同一机制上验证表情轨道的局部编辑。 |
| 3 · 语义读写及真实语料 | 补自阴影和名字的语义路径一致性及真实动作、发行包验证。这一批可以与阶段 1–2 独立推进。通用骨骼编辑时再接入完整旋转与插值表示。最小下游替换可以在保真路径和纯 morph 写入已验收时接入。 |
| 3b · 内置表情目录与组合 | 按第 9 节完整内置 Tda V4X Ver1.00 的 69 个控制项，提供目录查询、校验和按权重组合。验证无模型安装环境可直接取用。用已核对模型跑完整覆盖测试。 |
| 3c · 模型派生目录和表情兼容 | 先按第 10 节用目标 PMX 的精确原名完成提取、命名、绑定与 VMD 插入，再处理跨模型映射和显式降级。兼容报告包含映射、近似、省略、未解析项和可发布状态。 |
| 3d · 表情门面和 morph 控制 | 按第 11 节实现统一 `MorphController`、三个分部位控制器与共用计划。先验收眨眼、表情组合及口型微调，报告尚未可写出的骨骼能力。 |
| 4 · 更多段与轨道操作 | 按真实调用需求逐段开放 Camera、Light、Shadow、IK、Bone 编辑，逐项验收。通用轨道变换从索引、选帧、平移和重映射开始，之后再做混合、重采样和插值。 |
| 4b · 视线发布与眼部骨骼微调 | 具备原始四元数、完整插值和保真 Bone key 编辑能力后，开放视线导出和眼球骨骼微调。验证头部坐标、左右眼、双目控制继承和现有动作逐记录保真。 |

新会话接到实施请求时，先读 `AGENTS.md`、`.agents/ARCHITECTURE.md` 的必读区、任务索引以及 `.agents/rules/12_format_safety.md`。填实阶段 0 后，优先评审三个决策。其一是允许哪些历史尾段布局，其二是编码错误和超长名称的默认策略，其三是发布的目标路径契约。明确实施范围后再建立或激活任务。公开签名在落地的提交中同步到 `docs/API.md`、`docs/API_CN.md`，架构地图描述当时已验证的模块和能力。

参考入口：

- `pypmxvmd/__init__.py` 的 `load_vmd`、`save_vmd` 与 PMX 文档入口。
- `pypmxvmd/common/parsers/vmd_parser.py`、`vmd_parser_nuthouse.py`、`_fast_vmd.pyx`。
- `pypmxvmd/common/models/vmd.py` 的 `VmdMotion`、`VmdBoneFrame`、`VmdMorphFrame` 与 `ShadowMode`。
- `pypmxvmd/common/pmx/document.py`、`pypmxvmd/common/pmx/transaction.py`，用于对照既有文档与事务风格。
- `tests/test_vmd_comprehensive.py`、`tests/test_vmd_header.py`、`tests/test_vmd_parser.py` 和 `tests/test_cython_parsers.py`。

## 9. 自由编辑表情与内置 Tda 表情

补充基线为 `dev@8a88d05`。表情编辑涉及设置动作中的 morph 权重、定义可复用的多轨姿态，以及改变模型本身的 PMX morph。PyPMXVMD 对这三层分别提供明确操作。呼吸、情绪、手势或高音触发条件由上游应用决定，库负责应用调用者给定的关键帧、组合和冲突策略。

### 9.1 VMD 中的表情关键帧

| 操作 | 建议契约 |
| --- | --- |
| 新增、更新和 upsert | `set_morph_keys(frames, mode=...)` 使用严格匹配的 `(morph_name, frame_number)`。`insert` 拒绝已有键，`update` 要求每个键已有一条匹配记录，`upsert` 在匹配唯一时更新、缺少时新增。新输入键重复、源中同一目标键有多条记录均明确报冲突。允许创建此前不存在于 VMD 的轨道。 |
| 删除指定键、区间或整轨 | `MorphKeySelection` 通过明确键集合，或明确的轨道名集合与半开区间 `[start_frame, end_frame)` 构造。默认对未命中的选择报告错误，可显式忽略。区间选择逐记录删除命中的重复项，精确键遇到多条源记录则报告歧义。空选择无修改。整轨清空复用 `replace_morph_tracks({name: ()})`。 |
| 改时序、复制或重命名 | 复用第 6 节的纯轨道操作计算目标键。移动一段时在同一编辑计划中删除旧键、写入新键。先解析相互依赖或重叠的变换，形成唯一的最终写入集合。轨道改名先校验目标名称可以进入 VMD 名称字段，以及与现有轨道的同帧冲突。 |
| 组合 | 不同名称可以在同一帧并存。同名同帧由调用方明确选择报错、覆盖、取最大值或叠加。区间叠加还要显式决定作用范围与过渡，早期提供组合姿态和离散关键帧，连续曲线合成按第 6 节单独验证。 |
| 保真 | 编辑计划只重编码新增与修改记录，保留其余 morph 记录的字节和相对顺序。没有冲突的操作可以在一次事务组合。输出验证骨骼、相机、灯光、自阴影、IK 和未编辑头部的字节一致。 |

VMD 在两个 morph 键之间插值，末键权重会继续保持。删除一个键可能改变前后过渡，删除区间也可能让两端重新连起来。清零要写入权重为 `0` 的关键帧，设计时由调用方明确放置起止锚点。新增自定义名称可以生成文件。希望目标模型实际出现该形变时，须检查目标 PMX 上有匹配的 morph。

### 9.2 Tda V4X 的内置覆盖范围

以两个仓库现有的 **Tda式初音ミクV4X Ver1.00** 为第一个完整配置，建议配置 ID 为 `tda_miku_v4x@1.00`。用本地 PyPMXVMD 的 Python 严格解析读过 PMX，三个本地副本的 SHA-256 一致，为 `a3876a152b456d4d4e99b2b8fbb7d87c5308c0ad0c624b3163a7dc84dcbaca77`。该版本的「表情」显示枠引用了全部 **69** 项，含 **63 个顶点 morph、6 个材质 morph**。69 个原名均可按 cp932 无损编码和解码，最长 14 字节。这里的完整覆盖以具体模型版本为准，其他 Tda 版本可以按同一结构增加独立配置。 [Tda V4X Ver1.00 模型发布页](https://bowlroll.net/file/146088)

| PMX 面板 | 数量 | 原始日文名称（保留大小写、全角和半角） |
| --- | --- | --- |
| 眉 | 9 | `真面目`、`困る`、`にこり`、`怒り`、`上`、`下`、`前`、`眉頭左`、`眉頭右` |
| 眼 | 22 | `まばたき`、`笑い`、`ウィンク`、`ウィンク右`、`ウィンク２`、`ｳｨﾝｸ２右`、`なごみ`、`はぅ`、`びっくり`、`じと目`、`ｷﾘｯ`、`はちゅ目`、`はちゅ目縦潰れ`、`はちゅ目横潰れ`、`星目`、`はぁと`、`瞳小`、`瞳縦潰れ`、`光下`、`恐ろしい子！`、`ハイライト消`、`映り込み消` |
| 口 | 25 | `あ`、`い`、`う`、`え`、`お`、`あ２`、`ん`、`▲`、`∧`、`□`、`ワ`、`ω`、`ω□`、`にやり`、`にやり２`、`にっこり`、`ぺろっ`、`てへぺろ`、`てへぺろ２`、`口角上げ`、`口角下げ`、`口横広げ`、`歯無し上`、`歯無し下`、`ハンサム` |
| 其他 | 13 | `涙`、`輪郭`、`照れ`、`がーん`、`メガネ`、`LightUp`、`LightOff`、`LightBlink`、`LightBS`、`青ざめる`、`髪影消`、`照れ消`、`AL未使用` |

材质项为 `ハイライト消`、`映り込み消`、`青ざめる`、`髪影消`、`照れ消`、`AL未使用`。保留完整目录，并让调用者按 PMX 面板、morph 类型和标签查询。眼部几何、表情外观和多轨组合的效果需要模型实测。中文、英文说明是检索元数据，VMD 中写模型原名。对于 `笑い`、`にこり`、`にっこり` 等容易混淆的名称，给出各自实际原名和面板。名称匹配不自动做 Unicode 兼容归一化，也不把 `ウィンク２` 和 `ｳｨﾝｸ２右` 当作同一项。

内置的是可查询的名称、类别、类型、显示枠顺序与来源元数据。作为包内只读数据随 wheel 交付，导入和取用时无需本地 PMX 或联网。复用配置时可在用户已经打开的目标 PMX 上验证名称与类别，只有形变定义本身由 PMX 模型提供。

### 9.3 目录、姿态和组合接口

建议用同一套数据类型支持库内置和用户自定义配置。`ExpressionProfile` 带版本 ID、来源和完整 `MorphCatalogEntry` 列表。每条记录包括精确日文原名、已有英文原名、面板、类型、显示枠及顺序。`MorphPose` 是某一时点的 `名称 → 权重`，与时间独立。`ExpressionPreset` 给一个姿态起名字，既支持单 morph 姿态，也支持多个 morph 的可编辑配方。

```python
list_expression_profiles() -> tuple[str, ...]
get_expression_profile(profile_id: str) -> ExpressionProfile
validate_expression_profile(profile: ExpressionProfile, model: PmxModel) -> ExpressionProfileReport

ExpressionProfile.list_morphs(*, panel: MorphPanel | None = None) -> tuple[MorphCatalogEntry, ...]
ExpressionProfile.pose(name: str, *, strength: float = 1.0) -> MorphPose
ExpressionProfile.with_preset(
    preset: ExpressionPreset,
    *,
    if_exists: Literal["error", "replace"] = "error",
) -> ExpressionProfile
ExpressionProfile.without_preset(name: str) -> ExpressionProfile

compose_morph_poses(
    layers: Iterable[MorphPose],
    *,
    on_conflict: Literal["error", "replace", "max", "add"] = "error",
    overflow: Literal["error", "clamp"] = "error",
) -> MorphPose
morph_pose_keys(pose: MorphPose, frame_number: int, *, strength: float = 1.0) -> tuple[VmdMorphFrame, ...]
```

- `pose(name)` 可取用目录中任一原始 morph 或明确注册的配方。配方名与模型原名冲突时报告错误。`with_preset()` 可新增配方，或显式覆盖已有配方。`without_preset()` 按名删除配方。两者都返回独立配置，调用者可在自己的项目保存。包内配置由库提供稳定版本。持久化需求明确后再补版本化配置的加载和保存接口。
- `compose_morph_poses()` 按明确顺序消费输入。`replace` 由后项覆盖同名项，`max` 取最大值，`add` 求和。默认在组合超出当前契约的权重范围时报告错误，显式选择 `clamp` 才限制输出权重。不同名称的轨道同时存在。无指定的轨道保持缺席，显式零权重也保留。
- 语义预设可让用户按眨眼、笑、怒、困、惊、害羞等常用名称检索单项或多轨配方，例如眼、眉、嘴同时参与的一种笑容。内置目录的 69 项覆盖不依赖配方验收。随包发布的多轨情绪配方需标注各成分来源和实测模型，未经验证的组合可由用户自定义。
- 校验报告给出模型中缺失、重复、类型不匹配或写入编码后冲突的名称。VMD 字段使用精确名称，库不凭同义词或相似度自动替换。不同 Tda 版和其他模型可由调用者显式绑定配置或映射。MMDAutoMorph 的互斥组、姿态优先级与视线驱动分别保留在应用层。

拟议用法是在第 60 帧添加一组姿态，第 70 帧显式归零。

```python
profile = get_expression_profile("tda_miku_v4x@1.00")
pose = compose_morph_poses((
    profile.pose("笑い", strength=0.9),
    profile.pose("にこり", strength=0.4),
    profile.pose("にっこり", strength=0.6),
))
keys = (*morph_pose_keys(pose, 60), *morph_pose_keys(pose, 70, strength=0.0))
plan = load_vmd_document("dance.vmd").edit().set_morph_keys(keys, mode="upsert").plan()
apply_vmd_edit(plan, "dance-expressions.vmd")
```

### 9.4 在 PMX 上增删改形变定义

已有的 `load_pmx_document(...).edit_morphs()` 可复用 `PmxMorphEditor.append_morph()`、`set_names()`、`set_panel()`、`replace_items()` 和 `delete_morph()`。调用者可提供顶点差量、骨骼、材质等对应类型的条目来新增形变。把现有形变做成一个可单独打键的控制项时，可构造由显式 morph 索引和权重组成的 `PmxMorphItemGroup`，再通过现有编辑机制追加。与在 VMD 中同时打多条轨道相比，这会产出新的 PMX 控制项。可见性由模型显示枠决定，需要时组合已有显示枠编辑能力。

为常用操作补若干可组合的高层函数前，先为现有编辑器覆盖以下行为。创建 Group 时验证目标引用和循环。删除前读取 Group、Flip 和显示枠的受影响项，给调用者查看，确认后再执行现有 `delete_morph()` 的移除与重映射。改名时提示已存在的独立 VMD 需要显式迁移，使用 `remap_vmd_tracks()` 完成。PMX 写出采用已有编辑器的校验与 canonical 契约，VMD 的段保真保证用于独立的动作文件编辑。入口见 `pypmxvmd/common/pmx/editing.py` 的 `PmxMorphEditor`。

### 9.5 完成标准

1. 在干净安装环境取得完整配置，69 个原名逐项与严格读取的参考 PMX 一致。校验 9/22/25/13 面板分布、63/6 类型分布、显示枠顺序、全角半角和 15 字节编码边界。每个内置项可独立生成 VMD 键并读回。
2. 对同一个源文件新增一个全新轨道、改一个已有键、删除同一轨道中的一个键或范围、清空一条轨道、写入显式零键。验证目标变化和其他轨道、非 morph 段的原字节。重复键、空选择、超出帧范围和错误名称都有可断言的结果。
3. 合成多轨表情并覆盖同轨道的报错、覆盖、取最大、叠加和超范围策略。用目标 PMX 验证缺失项诊断。选取至少一个眼眉口组合及一个材质项做实际动作验收。
4. 在合成 PMX 上验证新增 Group、替换形变条目和显式删除后的依赖重映射，另存后用严格读回比对。展示一个新形变控制项可以从 VMD 按原名驱动它。

## 10. 从任意 PMX 读取表情、自定义命名和跨模型降级

补充基线为 `dev@c1629a7`。运行时用目标 PMX 自己声明的 morph 作为能力清单。内置 Tda 配置仍可用于便捷选取和迁移，任意 PMX 可以用同一套接口建立自己的目录。目录读取、命名与组合、目标绑定、VMD 写出分步进行，调用者可以在写出前检查每一步。

### 10.1 从 PMX 读取可用表情

```python
expression_profile_from_pmx(
    source: PmxModel | PmxDocument | str | Path,
    *,
    profile_id: str | None = None,
) -> ExpressionProfile
```

- 路径入口走既有严格 PMX 读取。已解析的 `PmxModel` 或 `PmxDocument` 直接复用，提取为独立只读目录。记录模型身份、每个 morph 的源索引、日文和英文原名、面板、类型、显示枠位置、是否可编码，以及可选的 Group/Flip 引用。显示枠用来呈现常用表情，全目录仍应保留未出现在显示枠的可用项。
- 保留原名的逐字符拼写、全角和半角。PMX 允许的名称比 VMD 固定字段宽，读取目录时完整显示，绑定 VMD 目标时校验 cp932 和 15 字节上限。名称重复、转换后歧义、编码不支持、名称过长都应有可定位的诊断。PMX 源索引可用于消解目录选择，VMD 仍需要唯一可编码的目标名称。英文名或中文别名可用于检索，最终写入所绑定的目标轨道名。
- 复用库内已有的 `PmxMorphState.from_names()` 名称解析和 `evaluate_morph_state()` 预览入口所用的数据与验证规则，按需提取可共享索引。`inspect_pmx()` 的报告有条数上限，完整目录从实际 `model.morphs` 构建，并读取显示枠的 morph 引用。代码入口为 `pypmxvmd/common/pmx/outfit.py`。
- 从 PMX 读取可确认 morph 存在与声明类型，Group/Flip 目标引用需显式校验。眼睛闭合方向、嘴角形状或材质外观需要模型验证。可预览的姿态用 `evaluate_morph_state()` 核对，支持范围外的形变可按原名输出 VMD 控制项并标注渲染验证缺口。原生 Group 可以作为独立轨道绑定，预览时对直接施加子项与 Group 的复用给出重复作用提示。跨模型转换也要避免同时写入父组和已展开的相同子项。Flip/Impulse 等类型依各自运行语义验证，不用简单加权展开代替。

### 10.2 自定义名字和形变的关系

| 想做的事 | 可组合的操作 |
| --- | --- |
| 给现有表情起中文名、英文名或更好记的名字 | 用 `ExpressionPreset` 为单个 `MorphPose` 设置别名。别名可以是任意有效 Unicode 文本。调用者按别名查找，VMD 写出的控制项仍由目标模型绑定决定。 |
| 将多个表情命名为可复用预设 | 读取目标目录 → 选取各 morph 及权重 → `compose_morph_poses()` → 用 `with_preset()` 取到包含自定义名字的独立配置。同一个配方可在任意帧用 `morph_pose_keys()` 生成轨道，随后用事务追加到已有 VMD。 |
| 在模型面板上新增一个同名控制项，并直接给它打键 | 用现有 PMX 编辑器添加 Group Morph 或自定义形变，配置显示枠。校验名称不会与现有可写目标冲突，另存并重新解析目标 PMX 后按新名字绑定。 |
| 重命名模型中已经存在的控制项 | 用 `PmxMorphEditor.set_names()` 更新 PMX，再显式用 `remap_vmd_tracks()` 或局部编辑迁移关联动作。保存前检查两个产物的名称绑定，给出演示用新 PMX、新 VMD。 |

组合配方建议随 `ExpressionProfile` 的版本化数据保存。可增 `load_expression_profile(path)`、`save_expression_profile(profile, path)`，保存配置 ID、源模型身份、各原名和别名、可选/必选成分及权重。模型原始几何仍随用户的 PMX。配置重读时校验重复 ID、重名、引用循环和非法权重，可在目标 PMX 变化后重新绑定并生成报告。

同一模型的拟议用法。下面的两个原名来自 Tda V4X，其他模型从自己的目录取名。

```python
profile = expression_profile_from_pmx("target.pmx")
smile = compose_morph_poses((
    profile.pose("笑い", strength=0.85),
    profile.pose("にっこり", strength=0.55),
))
profile = profile.with_preset(ExpressionPreset(name="转身微笑", pose=smile))
resolved = resolve_expression_pose(profile.pose("转身微笑"), target=profile)
keys = morph_pose_keys(resolved.require_pose(), 60)
plan = load_vmd_document("dance.vmd").edit().set_morph_keys(keys, mode="upsert").plan()
apply_vmd_edit(plan, "dance-with-expressions.vmd")
```

### 10.3 兼容与可控降级

```python
resolve_expression_pose(
    pose: MorphPose | ExpressionPreset,
    *,
    target: ExpressionProfile,
    source: ExpressionProfile | None = None,
    mapping: ExpressionMapping | None = None,
    policy: ExpressionFallbackPolicy | None = None,
) -> ExpressionResolution
```

建议逐项解析，把输出限制在目标目录能唯一绑定、可编码且通过所选能力校验的轨道里。`ExpressionPreset` 可指定哪些成分允许省略。直接传 `MorphPose` 时默认所有成分必选。`ExpressionMapping` 绑定源、目标配置的身份与版本，每个条目记录目标原名、可选权重比例和核验依据。

| 优先级 | 绑定结果 | 允许条件 |
| --- | --- | --- |
| 1 · 精确或明确映射 | 使用目标已有的唯一原名，或用用户明确指定的源 → 目标映射。 | 显式映射优先。存在多个候选、名字相同但已知语义或类型冲突时报告。对相同拼写的自动绑定只确认名称可用，语义等效需要模型证据。 |
| 2 · 已核验别名 | 应用源、目标配置中的明确别名，例如为不同模型的同类嘴角控制做映射。 | 别名声明须绑定对应模型及版本，确保指向唯一的原名。通用的拼写相似、语言翻译、全半角变化可提供候选，由调用者确认。 |
| 3 · 功能近似 | 从一个源控制近似到目标的一个或多个 morph，可配置权重缩放。 | 显式允许近似并使用可审查的配置。例如确认目标有嘴角上扬控制后，用它近似某个缺失的口部微笑，报告会标注表现差异。单侧 wink 不自动降成另一侧或双眼眨眼。 |
| 4 · 部分保留 | 仍输出能映射的成分，按策略丢弃配方中标记为可选的成分。 | 例如目标缺少脸红材质控制时保留眼部和口部的笑，只省略可选脸红。必选成分仍缺失则返回无法完整解析的结果，等待显式映射或另选配方。 |
| 5 · 保持当前或回到中性 | 调用者可以跳过该次表情，或者在明确的帧对已绑定轨道写零权重键。 | 仅跳过不会释放上一次动作。归零须由调用者确认作用轨道和时间点，其他轨道权重按原文件与编辑计划保留。 |

默认直接绑定或报错。允许近似和省略是调用方的选择。`ExpressionResolution` 应返回源名称、实际目标名称和权重、采用的规则及其来源、未解析项、被省略项、多个源汇到同一目标的冲突、是否可生成安全的输出姿态。报告标注直接匹配、人工映射、近似和省略，调用者可展示结果、确认或通过 `require_pose()` 取得按所选策略可发布的姿态。基于模型快照的解析结果应随目标版本一起校验。不按缺失权重重新放大其余轨道。同名叠加、取最大值、覆盖或拒绝继续用第 9 节的组合规则。

例如一个复合笑容包含眼部、嘴部和可选脸红。假设另一个模型保留 `笑い`、缺少 `にっこり` 和 `照れ`，且已确认其 `口角上げ` 可作近似。严格策略报告缺失，允许近似和可选省略时，眼部保持原权重，嘴部按确认的比例映射到 `口角上げ`，脸红在报告中明确列为省略。

跨模型适配已有动作时，批量解析同一轨道名一次，再沿用原帧号应用到整条曲线。输出比对 1→N 映射的关键帧、终止零键与多个源 → 同一目标的边界。只有逐帧姿态或已有采样契约时，才把重叠的连续曲线按规定重采样。库同时保留只给单帧加姿态、只预览绑定报告、以及更换整条动作轨道的用法。VMD 消费者按模型目标名称绑定曲线的行为可对照 [Blender MMD Tools 导入实现](https://github.com/MMD-Blender/blender_mmd_tools/blob/main/mmd_tools/core/vmd/importer.py#L531-L570)。

### 10.4 补充验收

- 同一 PMX 的路径、内存模型、文档方式返回一致目录。测试隐藏项、空目录、重复日文名、重名英文别名、超过 15 字节的原名和不能写入 cp932 的原名。源 PMX 不变。
- `转身微笑` 等别名可随配置另存、重载和修改。VMD 只出现实际模型控制名，不出现未经绑定的配方名。把原始 Group 作为目标时保留原始语义，展开组合时防止叠加重复。
- 用合成的源、目标模型验证精确匹配、冲突、已核验别名、近似一对多、多个源汇入单轨及必选缺失。可选材质项缺失时其余姿态原权重保持。比较跳过和显式归零的结果。分别检查报告和实际写入的键，确认保真编辑的其他段原样。
- 在一份本地实际 PMX 上验证从目录选取、给组合命名、插入已有动作的完整链路。另用至少两个确有能力差异的模型验证近似方案，并输出可检查的差异报告。

## 11. Morph 动画门面与分部位控制

补充基线为 `dev@35c45c7`。面向脚本、编辑器和上层应用，提供一个 `MorphController`，统一操作视线、眼皮、表情姿态和口型。同一个实例同时暴露三个分部位控制器。高层调用用于表达意图，分部位调用可以指定单眼、实际名称、旋转、形变权重和帧号。两种调用共同产生一份可检查、可发布的 VMD 编辑计划。

门面命名沿用 MMD 的 Morph（モーフ）术语。眼皮、口型与表情按模型绑定写入 VMD morph 轨道，眼球转向按绑定写入骨骼轨道，两种轨道都由门面编排。 [Blender MMD Tools 的 morph 实现](https://github.com/MMD-Blender/blender_mmd_tools/blob/main/mmd_tools/core/morph.py)

### 11.1 公开入口与对象关系

| 入口 | 负责什么 | 精确控制 |
| --- | --- | --- |
| `MorphController` | 从 PMX 构建能力与绑定，提供常见动作入口，合并本次编辑，生成计划和报告。 | `eyes`、`expressions`、`mouth` 属性返回当前实例的控制器。高层方法也使用这三个对象。 |
| `morph.eyes: EyeController` | 视线、眼球姿态、左右眼皮开合、眨眼、wink。 | 分别设置左右眼皮闭合度。可写指定眼部骨骼的局部四元数及明确允许的位移。 |
| `morph.expressions: ExpressionController` | 按名字用表情配方，组合眼形、眉、口角、脸颊和其他 morph。 | 直接写入任意已绑定的 morph 键，调用第 9 节的选择与删除接口。 |
| `morph.mouth: MouthController` | 张口、闭唇和口形。 | 写入模型原始口部 morph 及权重，支持对口角和张口分别绑定。 |

建议在 `pypmxvmd/common/morph/` 放门面、三个控制器和面部 rig 配置，复用 `common/expressions/` 的目录与配方，以及 `common/vmd/` 的轨道编解码、冲突规则与安全发布。用组合持有控制器。各控制器调用共用的编辑状态，不各自保存文件，也不相互调用。低层格式调用者仍可直接使用 `VmdEditTransaction`。依赖方向为 `MorphController → 分部位控制器 → 目标绑定与轨道编辑`。

拟议接口：

```python
MorphController.from_pmx(
    source: PmxModel | PmxDocument | str | Path,
    *,
    rig: MorphRigProfile | None = None,
    expressions: ExpressionProfile | None = None,
) -> MorphController

MorphController.look_at(
    target: Vec3,
    *,
    frame: int,
    space: GazeSpace = "head_local",
    reference_pose: GazeReferencePose | None = None,
) -> Self
MorphController.blink(start_frame: int, *, timing: BlinkTiming, side: EyeSide = "both") -> Self
MorphController.set_expression(name: str, *, frame: int, strength: float = 1.0) -> Self
MorphController.set_mouth_open(amount: float, *, frame: int) -> Self
MorphController.close_mouth(*, frame: int) -> Self
MorphController.set_pose(pose: MorphControlPose, *, frame: int) -> Self
MorphController.plan(
    source: VmdDocument | None = None,
    *,
    model_name: str | None = None,
    policy: MorphControlPolicy | None = None,
) -> MorphControlPlan

EyeController.set_lid_closure(*, frame: int, left: float | None, right: float | None) -> Self
EyeController.set_rotation(bone_name: str, rotation_xyzw: Quaternion, *, frame: int) -> Self
EyeController.set_offset(bone_name: str, offset: Vec3, *, frame: int) -> Self
ExpressionController.set_pose(pose: MorphPose, *, frame: int) -> Self
ExpressionController.set_morph_key(name: str, weight: float, *, frame: int) -> Self
ExpressionController.delete_keys(selection: MorphKeySelection) -> Self
MouthController.set_viseme(viseme: str, *, frame: int, strength: float = 1.0) -> Self
MouthController.set_morph_key(name: str, weight: float, *, frame: int) -> Self
```

`EyeSide` 支持 `left`、`right`、`both`。`GazeSpace` 支持 `head_local`、`model`、`world`。非局部空间使用 `GazeReferencePose`，其坐标基准与帧号随数值一起校验。`MorphControlPose` 可同时给出视线目标、左右眼皮、表情和嘴部输入，省略的字段保持原轨道。`BlinkTiming` 用离散帧数描述闭合、保持、睁开，要求时序有效且按端点产生释放键。`MorphControlPlan` 提供能力诊断、语义到实际轨道的对应、冲突和修改摘要。计划通过验证后生成同一个 `VmdEditPlan`，交给现有的 `apply_vmd_edit()`。省略 `source` 时从空动作生成，仍走同一组目标键和编解码器。`model_name` 只在明确指定时覆盖名称。

### 11.2 眼球、眼皮与嘴巴的语义

- **视线**。`look_at` 接收坐标系明确的目标点。默认头部局部空间，按已校准的眼球初始轴与每只眼的中心求朝向，使用模型绑定允许的轴和转角限制。请求模型空间或世界空间目标时，调用方须提供该帧必要的姿态变换，或使用以后已验证的姿态求值接口。检验零长度方向、超出允许范围、模型缺少对应骨骼以及骨骼继承。`set_rotation` 精确写指定绑定骨骼的局部 `xyzw`，`set_offset` 只应用于允许平移的绑定骨骼。眼球瞄向与平移位置分别控制。
- **眼皮**。`set_lid_closure` 接收左右独立的 `0..1` 闭合量，`None` 表示该侧由已有轨道保持。`blink` 和 `wink`（可由 `blink(side=...)` 表达）沿同一闭合绑定烘焙逐帧权重。优先使用经校准的双眼或单眼 morph，退化按第 10 节由调用者选定。当前没绑定双眼时先报告能力缺口。视线骨骼和眼皮 morph 可以同帧生效。眼形表情如果占用同一眼皮 morph，按冲突策略处理。
- **嘴巴**。`set_mouth_open(0..1)` 描述开合程度，经模型校准映射到一个或多个 morph。`close_mouth` 对本次明确控制的张口轨写释放键，模型有唇闭合专用控制时可由配置选择它。`set_viseme` 接收调用方给定的口形标识，映射到模型的已绑定姿态。口角表情与音素口型可并存，命中同一实际轨道时按编辑计划仲裁。音频识别、音素时序与什么时候闭嘴由调用方提供。
- **PMX 绑定**。`MorphRigProfile` 记录头部、眼球骨骼与坐标轴、左右侧、眼皮开合、嘴巴开度、闭唇和口形。原始名称从目标 PMX 读取。已验证模型可使用内置版本配置，其他模型可以先读原名目录并显式补充绑定。`expressions` 可接收第 10 节带自定义配方的目录，按目标 PMX 校验后参与同一计划。未知模型的自动搜索只给候选，几何方向和视觉语义须有明确绑定。脸部能力可独立使用，只有 morph 的模型也能操作已绑定的表情和嘴部。

本地 Tda V4X Ver1.00 PMX 实测有 `頭`、`両目`、`左目`、`右目`。双目控制和单眼骨骼可旋转，眼部骨骼均未启用平移，左右眼各自继承 `両目` 的旋转，比例为 1.0。写入同一次共同转向时只通过一个绑定策略计算，不能同时给双眼控制骨和两只单眼追加同一旋转。需要双眼分别瞄准或微调时，要以显式保留或补偿继承的方式计算。此处核对了 PMX 结构，实际视线效果和轴映射仍要用动作回放验收。

### 11.3 混合、发布与微调

- 三个控制器共享本次请求的键集合。报告以 `(段类型, 目标名称, 帧号, 字段范围)` 标注每项来源。高层操作和低层微调实际碰撞时，默认报告冲突。调用者可以指定对某个已选轨道覆盖、混合权重或保护原轨。对于时间区间重叠，沿用第 6、9 节的帧与连续曲线语义。低层微调可覆盖自己指定的键，优先级由显式策略决定。
- 面部门面可以接受调用者定义的轨道保护。例如 MMDAutoMorph 的上层规则可以保护输入中已由 LipSync 生成的口型轨，并允许口角表情。具体优先级、强度缩放、自动眨眼时机、手势识别和眼神规则属于上层应用。通用库接受确定的目标、时间和权重。
- **导出视线的前置能力**是保真的指定骨骼帧编辑。应复用第 4 节的计划，补精确的 Bone key 选择、更新和插入。只改已有记录的旋转时保留该记录的位置、64 字节插值和其他字段，也保留未选中的头部、身体和眼部关键帧。新记录用已验证的格式编码，插值和同轨冲突依明确的调用契约处理。旧 `VmdBoneFrame` 只暴露欧拉角和 16 个插值语义值，设计实装时要接上原始四元数与完整记录。保真骨骼编辑可用之前，视线的发布能力应在计划里明确报告；只含 morph 的编辑仍可通过其已验收路径写出。混合计划缺少必选的骨骼写出能力时应整体报错，只有调用方显式取消该请求或接受降级时才允许发布部分结果。
- 导出前验证 PMX 绑定仍适用于目标模型，VMD 模型名只用作提示。可把 `MorphControlPlan` 先交给预览或代码审查。与第 10 节一致，必选能力缺失时需要补绑定、换操作或应用调用者明确接受的降级。视线规划失败时，不会悄悄改写头骨或改用双眼眨眼来代替。

拟议调用展示高层语义和下一级微调使用同一计划。示例假设目标模型已绑定预设、眼球骨骼和指定口部 morph。

```python
morph = MorphController.from_pmx("character.pmx", rig=rig, expressions=profile)
morph.look_at((0.8, 0.1, -4.0), frame=30)
morph.blink(40, timing=BlinkTiming(close_frames=2, hold_frames=1, open_frames=3))
morph.set_expression("转身微笑", frame=45, strength=0.8)
morph.set_mouth_open(0.4, frame=46)
morph.close_mouth(frame=51)

morph.eyes.set_rotation("左目", eye_correction_xyzw, frame=54)
morph.expressions.set_morph_key("照れ", 0.25, frame=60)
morph.mouth.set_morph_key("∧", 0.2, frame=62)

plan = morph.plan(load_vmd_document("dance.vmd"))
apply_vmd_edit(plan.require_edit_plan(), "dance-morphs.vmd")
```

### 11.4 实施与验收

1. 先让门面与三个控制器共用一个编辑计划。用合成模型和有旧表情轨的 VMD 验证配方、指定键、双侧开合、闭唇、显式释放与冲突保护。高层入口与等价的低层调用应得到同一组目标键。
2. 在合成骨架上验证头部局部视线、单眼选择、双目共同旋转、局部轴与继承。测试仅旋转骨骼拒绝位移，名为左右眼却绑定相反时能按显式校准纠正，已继承双目旋转时不会被重复施加。
3. 补 Bone 的精确 patch 并验证保真。对原有舞蹈加入眼球旋转、眨眼和嘴型，逐记录核对目标眼部字段。其他骨骼、插值块、物理标志与未编辑段与源一致。再在许可的本地 Tda 上回放一次共同转向、一次单眼微调和一次同时眨眼，核对实际朝向、曲线和释放帧。
4. 用只带 morph 的模型验证能力报告和降级，保证已可用的表情控制、嘴巴控制以及原格式调用方式均可独立使用。验收时检验一个应用保护既有口型轨而仍可加眉眼表情的场景。
