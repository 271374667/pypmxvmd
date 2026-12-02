# PyPMXVMD · 架构总览

> 类型: 活文档（原地更新，不编号、不归档）  |  最后更新: 2026-12-02
> 基线 commit: `d066c2e`  |  适用版本: `2.11.0`（2026-12-02 已发布 GitHub Release 与 PyPI）
> 维护: AI 在四个关键节点更新（见 `.agents/rules/15_architecture_doc.md` §4）

## 1. 这个项目是干什么的

- **一句话**：为 Python 调用方读取、验证、编辑和写出 MikuMikuDance 的 PMX / VMD / VPD 文件，
  并提供可审计的模型诊断、候选选择与事务式修改能力。
- **背景与动因**：项目当前是三项目主线中的 Python AI 操作层，目标用户是需要以代码或 AI
  编排 MMD 模型/动作操作的开发者；逐步把 PMXEditor 常用操作转成可验证、可组合、可拒绝的 API。
- **明确不做**：不覆盖真实输入；不把推断候选当成格式事实；不把 canonical 重写宣称为源字节无损；
  不由 Saba 承担编辑职责；不在核心解析路径引入必需运行时依赖；不维护 Linux 发布包。

## 2. 外部形态

- **交付物**：Python 库、sdist 与 Windows CPython 3.11–3.15 64bit wheel；没有 CLI、GUI、服务或数据库。
- **调用入口**：`import pypmxvmd`；公开加载/保存、PMX 文档、编辑器、事务、换装和运动修复 API
  从 `pypmxvmd/__init__.py` 导出。
- **运行方式**：核心库零运行时依赖；`pip install "pypmxvmd[all]"` 才启用 numpy/scipy 数值能力；
  Cython 扩展是可选加速，纯 Python fallback 必须可用。
- **工程入口**：`uv sync`、`uv run pytest`、`uv run ruff format/check`、`uv run ty check`、
  `scripts/build_cython.py`、`scripts/build_wheels.py`、`uv build --out-dir outputs/01_dist`；
  文档与 todo 使用 `.agents/tools/`，代码检查钩子 `pre-commit` 位于 `.githooks/`（只装这一个）。

## 3. 模块地图

| 模块 / 目录 | 职责（一句话） | 入口 | 对外提供 | 依赖谁 | 被谁依赖 |
| --- | --- | --- | --- | --- | --- |
| 2026-10-04 | c5fe668 后本节点 | 原 Bone Morph 项原子追加；合成 PMX 2.0/2.1 canonical 全结果、源隔离及完整恢复，不认证源字节无损、全格式或运行效果 |
| `pypmxvmd/__init__.py` | 稳定公开门面与便捷函数 | `load*` / `save*` | 全部公共 API、版本 | parsers、models、common/pmx | 外部调用方、API 测试 |
| `pypmxvmd/common/models/` | PMX/VMD/VPD 语义数据模型 | `PmxModel`、`VmdMotion`、`VpdPose` | 记录、枚举承载对象 | `base.py`、标准库 | parsers、PMX 能力层、调用方 |
| `pypmxvmd/common/io/` | 二进制/文本读写原语和可选 Cython I/O | `BinaryIOHandler`、`TextIOHandler` | 基础读写能力 | 标准库、可选扩展 | parsers |
| `pypmxvmd/common/io/vmd_layout.py` | 复用 VMD 文件结构和资源上限校验 | `VmdLayout` | 文档区间与语义路径前置验证 | vmd_codec、标准库 | VMD 文档、标准/fast/Cython 解析 |
| `pypmxvmd/common/parsers/` | PMX/VMD/VPD 标准、fast、Cython 解析选择 | `PmxParser`、`VmdParser`、`VpdParser` | 模型解析、VMD/VPD 写出 | models、io、PMX cursor/report | 顶层门面、document |
| `pypmxvmd/common/vmd/` | VMD 0002 来源快照、分段编辑、新路径发布 | `VmdDocument`、`VmdEditTransaction` | 段边界、原始骨骼与相机等记录、`VmdEditPlan`、`apply_vmd_edit` | models、io/vmd_codec、标准库 | 顶层 API、VMD 调用方 |
| `pypmxvmd/common/vmd/{vmd_track_operations,vmd_sampler}.py` | 轨道选择与时间轴变换、显式采样 | `VmdTrackOperations`、`VmdSampler` | 纯内存动作变换、分段曲线和离散采样 | VMD 语义模型、原始记录与文档 | 顶层 API、VMD 调用方 |
| `pypmxvmd/common/kinematics/` | 编译骨架依赖、按索引求值姿态、绑定 VMD 轨道 | `PmxSkeleton`、`PmxPoseEvaluator`、`VmdPoseBinding` | 只读骨架、FK、付与、Bone Morph、受限 CCD IK（可选 Cython 加速与 Python 回退）、绑定报告 | PMX 模型、VMD 文档和采样、可选 Cython 扩展 | 顶层 API |
| `pypmxvmd/common/kinematics/vmd_camera_sampler.py` | 将镜头关键帧映射为空间位姿 | `VmdCameraSampler`、`VmdCameraPose` | 相机位置、朝向、关注点和投影状态 | VMD 采样、刚性变换 | 顶层 API |
| `pypmxvmd/common/kinematics/pmx_eye_aim.py` | 使用已求值的眼骨和父级计算限幅视线 | `PmxEyeAim` | 可交给眼部控制器的动画旋转和角度 | 骨架与姿态结果 | 顶层 API、视线调用方 |
| `pypmxvmd/common/expressions/` | PMX 表情目录、Tda 内置目录、配置与表情绑定 | `ExpressionProfile`、`ExpressionResolution` | Unicode 预设、离散姿态组合、跨模型映射报告 | models、PMX 文档、VMD 名称编解码 | 顶层 API、表情调用方 |
| `pypmxvmd/common/morph/` | 将校准的眼球、眼皮、表情与口型合成一份动作编辑 | `MorphController` | 分部位控制、能力诊断、目标绑定及共享计划 | expressions、PMX 来源、VMD 编辑事务 | 顶层 API、应用层 |
| `pypmxvmd/common/pmx/{cursor,report,validator,writer,document}.py` | PMX 边界检查、完整性证据、校验、canonical/source-backed 写出 | `PmxCursor`、`PmxDocument`、`PmxValidator`、`PmxWriter` | 严格格式层契约 | models、标准库 | 编辑、事务、换装、修复、顶层 API |
| `pypmxvmd/common/pmx/editing.py` | 单 section 集合编辑与引用重映射 | `Pmx*Editor` | copy-on-write 编辑结果 | document、models、validator | 顶层 API、事务 |
| `pypmxvmd/common/pmx/transaction.py` | 跨 section 原子编辑、临时引用、物理组件验证与原 Bone Morph 项追加 | `PmxEditTransaction` / `append_bone_morph_items` | 事务结果和索引映射 | editing、document、validator | 顶层 API、AI 操作层 |
| `pypmxvmd/common/pmx/outfit.py` | 观察、依赖闭包、部件提取/绑定/权重迁移/目标清理/外部纹理预检/组装、工作区和换装计划 | `inspect_pmx`、`weighted_bone_rest_pose`、`PmxVariantBuilder`、`plan_pmx_operation`、`preflight_pmx_operation` | 换装资源规划、候选编辑/选择与共享内存预检；外部纹理路径审计与复制计划 | parsers、document、models、validator；可选 numpy/scipy | 顶层 API、换装调用方 |
| `pypmxvmd/common/pmx/motion_diagnostics.py` | PMX + VMD 的根链、IK、显示与名称映射只读诊断 | `diagnose_pmx_motion` | 结构化诊断报告 | models、parsers | motion_repair、顶层 API |
| `pypmxvmd/common/pmx/motion_repair.py` | 诊断后的候选、编辑、选择和受保护 apply | `propose_*` / `select_*` / `apply_*` | 可审计修复协议 | diagnostics、transaction、writer、validator | 顶层 API |
| `pypmxvmd/common/pmx/material_compatibility.py` | 检测并拆分超过游戏渲染器局部索引上限的 Material 批次 | `detect_material_vertex_limit_issues`、`repair_material_vertex_limits` | 不可变诊断与受保护新路径修复结果 | models、parser、writer | 顶层 API、Rebuilder |
| `scripts/` | Cython、wheel、分发验证、基准与版本号维护 | `build_cython.py`、`build_wheels.py`、`verify_wheel.py`、`benchmark_ik.py`、`test_wheels.py`、`change_version.py` | 可复现构建、基准报告、wheel 隔离验证与单一版本入口 | uv/setuptools | 开发者 |
| `.agents/tools/` | 编号/引用校验与 todo 任务调度 | `newdoc.py`、`taskmgr.py` | 文档检查、单一激活任务索引 | Python 标准库 | 项目协作流程 |
| `.githooks/` | Git 提交前代码检查 | `pre-commit` | 对暂存 `.py` 跑 ruff + ty（缺工具放行） | uv、ruff、ty | 本地 Git 配置 |
| `outputs/` | 分发物、构建中间物与正式运行输出 | `01_dist/`、`02_build/`、`03_运行输出/` | 被忽略的工程产物 | 构建/运行工具 | 开发者 |
| `tests/` | 合成契约、语料、parity、API、打包与性能验证 | `pytest` | 回归证据 | pypmxvmd、只读语料 | 开发流程 |

## 4. 交互关系

```text
外部调用方
    -> pypmxvmd/__init__.py（公开兼容面）
       -> parsers -> models + io + PMX cursor/report
       -> PMX document/validator/writer
          -> editing/transaction
          -> outfit 与 motion_diagnostics/motion_repair
             -> 候选/选择/前置条件校验 -> 新输出路径
```

- **读取主流程**：顶层 `load*` 根据格式选择 parser；PMX strict 返回完整 `PmxModel`，partial 返回带
  完整性证据的 `PmxParseResult`，document 返回保留源字节和字段 span 的 `PmxDocument`。
- **写出主流程**：VMD/VPD 由对应 parser 写出；PMX 先集中校验，再按显式 `canonical` 或
  `lossless_patch` 模式写临时文件并原子发布到新目标。
- VMD 文档入口直接扫描 0002 的六段计数和字节区间，按需解码各段记录。兼容策略只允许在
  Morph 之后的完整段边界缺少尾段，或者在完整 IK 段之后保留不透明尾缀。
- VMD 三条语义解析路径通过同一结构前置校验。定宽名称恰在字段末尾留下半个 cp932 字符时，
  语义读取告警并保留可解码前缀；其他编码错误直接报告。文档始终保留原字节，按名操作严格解码。
  公开语义入口在原生扩展缺失时选择 fast Python。
- VMD 局部编辑在同一来源快照上检查编辑冲突，计划可在内存中渲染并重新扫描。发布先验证临时
  输出内容和源路径哈希，再通过同目录硬链接原子创建目标。
- Bone 精确变换可以只写位置或 xyzw。保留原记录其余字节，包括完整 64 字节插值与物理标志。
  Camera、Light、Shadow、IK 整段可以按类型重建或从供体文档原样复制。
- **骨架求值流程**：`PmxSkeleton.compile` 复制求值字段并验证依赖；`VmdPoseBinding.bind`
  按唯一可编码名映射轨道并记录冲突；`PmxPoseEvaluator` 按依赖闭包求值。结果只读，写回仍需
  显式 VMD 编辑事务。IK 优先使用可选 Cython 原生内核（CCD 主循环与全骨架 FK+IK 级联在 C 层，
  只物化被请求骨骼）；扩展不可用或求解失败时恢复本次 IK 状态并由 Python 求解器继续。
  `PmxMorphDependencies` 与 `PmxEyeAim` 复用同一骨架指纹，不写模型。
- 表情目录从严格 PMX 提取或按内置模型版本加载。写出使用唯一可编码的模型原名，显式映射绑定目录
  指纹，近似和可选省略由调用方决定。
- 面部门面按实际轨道、帧号和字段仲裁冲突并保护用户选定的旧轨道。校准视线时使用显式空间及继承
  信息。路径来源的 PMX 哈希作为发布前置条件写入计划。
- **材质兼容修复**：按每个 Material 连续面范围统计独立顶点；超过 16 位局部索引上限时，
  保持顶点和面顺序，拆分材质范围并同步 Material Morph/Soft Body 材质引用；调用方可传递
  不可变诊断作为前置条件，由修复所需的同一次 strict 源解析校验，写到受保护新路径后仍执行
  strict reparse 和复检。
- **AI 操作流**：只读诊断/观察 -> 生成不可变候选和证据 -> 调用方编辑/选择 -> 校验 source hash、
  precondition、依赖与冲突 -> 共享内存 preflight（可执行显式选择的加权静止姿态迁移、目标清理和
  外部纹理路径/内容冲突审计） -> 事务应用 -> strict reparse/差异证据；选择和 preflight 都不得
  写 PMX，外部纹理复制也必须由后续显式 apply 阶段执行。
- `common/pmx/__init__.py` 对事务和诊断类使用惰性导出以避开模型导入环；不要改成反向依赖。

## 5. 状态与外部边界

- **持久化**：PMX/VMD/VPD、文本导出、计划/报告 JSON 与构建产物；本地真实语料存放在忽略的 `data/`，没有数据库或网络服务。
- **文件边界**：真实语料位于本地 `data/`、`tests/data/` 或 `temp/NNNN_*/`，原件只读；测试写入
  `tmp_path`，正式分发物进入 `outputs/01_dist/`，正式运行输出进入 `outputs/` 子目录。
- **外部 IO**：核心库不联网、不隐式启动外部程序；构建脚本可调用 setuptools/uv 子进程。
- **配置**：包与工具链由 `pyproject.toml` / `uv.lock` 控制；人维护的配置模板放在 `config/`，
  本机 `.env` 与路径配置保持忽略；Cython 构建和本地 corpus 可受显式环境变量控制。外部验证器和
  PMXEditor/MMD 不属于库运行时依赖。

## 6. 关键不变量（最容易改错的地方）

- 骨架编译复制求值字段，VMD 绑定以骨架指纹和源哈希标识来源。求值使用 PMX 原生坐标及 xyzw，按索引查询与全骨架求值应一致。生效范围为 `common/kinematics/`。
- IK 的 Cython 与 Python 路径必须产生相同姿态和 `PmxIkResult` 类型；扩展加载或运行失败时必须恢复本次求解已变更的旋转与骨骼状态，再切换 Python 路径 —— **违反**：优化路径改变姿态语义或将部分结果泄漏到回退路径 —— **生效范围**：`common/kinematics/`。
- Saba MCP 是独立验收工具。骨架编译、姿态求值、默认测试和 wheel 安装使用本库实现，无需启动 Saba。

- update_joint只在显式allow_free_axes=True时保留有限lower>upper的Bullet自由轴；默认/IK/新增Joint仍校验有序限位，不交换或清零 —— 违反：误锁定源物理或放宽无关API —— 生效范围：common/pmx/transaction.py。

- `append_bone_morph_items` 仅向既有 Bone Morph 追加深拷贝的有序原始局部 vec3/xyzw 项；旧控制器、旧项、Group/Flip/显示枠引用保持，逐项校验后同一 atomic_batch 提交或恢复；不做坐标迁移和动作等价认证。

- 标准 Python、fast Python、Cython 三条解析路径必须同输入、同模型、同拒绝条件 —— **违反**：
  安装形态会改变格式语义 —— **生效范围**：`common/parsers/`、`common/io/`。
- Header 决定文本编码、额外 UV 数和各类索引宽度，不能统一按固定宽度读取 —— **违反**：
  后续 section 偏移连锁错位并可能静默损坏 —— **生效范围**：PMX cursor/parser/writer。
- 未读到规定 EOF 或遇到未知/非法记录时必须显式 incomplete/报错，不能伪装完整 —— **违反**：
  不完整模型可能被继续编辑写回 —— **生效范围**：parser、report、validator、writer。
- canonical 语义往返与 source-backed 定长 patch 是两种能力；只有后者在受支持字段上承诺未修改字节不变
  —— **违反**：对用户作出不存在的源字节无损承诺 —— **生效范围**：document、writer、legacy_patch。
- 公开导出名、签名、返回类型和异常类型属于兼容性契约 —— **违反**：下游和类型检查无迁移路径地破坏
  —— **生效范围**：`pypmxvmd/__init__.py`、`common/pmx/__init__.py`。
- VMD 局部编辑直接复用未选中的源区间，按键更新只改选中的字段 —— **违反**：规范化编码可能
  重写未授权字段和记录 —— **生效范围**：`common/vmd/`。
- 诊断与推断只产生带证据的候选；apply 必须绑定 source hash、前置条件和显式选择且只写新路径
  —— **违反**：猜测会被静默写成事实或覆盖原件 —— **生效范围**：outfit、motion_diagnostics、motion_repair。
- Material 顶点上限修复只能改变材质范围及其直接引用，必须保持顶点、面顺序、UV、权重、骨骼和
  纹理并在 strict reparse 后复检 —— **违反**：游戏兼容修复会改变模型几何或仍产生 16 位索引溢出
  —— **生效范围**：`common/pmx/material_compatibility.py`。
- 换装的 control mode、Bone binding、weight transfer、target cleanup、physics、resource assets
  与 geometry fit 必须保持独立选择；策略不得隐式修改其他组负责的 section。target cleanup
  只能通过自己的 choice group 删除显式目标 Material 及依赖闭合资源 —— **违反**：单一选择会携带
  未经批准的几何、物理或资源副作用 —— **生效范围**：`common/pmx/outfit.py`。
- 外部纹理路径必须在显式 source/target asset roots 内解析；复制策略需审计缺失、同路径不同内容、
  目标文件/目录冲突、符号链接越界和输出目录覆盖输入，并在无法证明安全时 fail-closed —— **违反**：
  预检可能把错误或越界资产写入新模型，且报告无法追溯来源 —— **生效范围**：`common/pmx/outfit.py`
  的 resource-assets preflight/apply 边界。
- 核心解析保持零运行时依赖，numpy/scipy 必须惰性加载且能力缺失时明确失败 —— **违反**：
  基础导入被重型可选依赖绑死 —— **生效范围**：`pypmxvmd/`，尤其 `outfit.py`。
- 标准实现是解析与骨架求值优化路径的语义基准，性能证据与正确性证据分开 —— **违反**：优化掩盖字段丢失、拒绝条件或姿态语义漂移
  —— **生效范围**：parsers、kinematics、Cython 扩展、benchmark。

## 7. 深潜入口

| 想深入 | 读什么 |
| --- | --- |
| 模块边界与三解析路径 | `.agents/rules/03_architecture.md` |
| 格式安全与能力表述 | `.agents/rules/12_format_safety.md` |
| 测试层级与 parity | `.agents/rules/10_testing_spec.md` |
| 测试语料治理 | `.agents/rules/11_test_data_governance.md` |
| 打包与输出 | `.agents/rules/13_packaging_and_outputs.md` |
| 文档编号与 todo 调度 | `.agents/tools/newdoc.py`、`.agents/tools/taskmgr.py`、`.agents/docs/todo/README.md` |
| wheel 输出目录 | `scripts/build_wheels.py`、`outputs/01_dist/` |
| 三项目战略与边界 | `.agents/docs/knowledge/software/0004_三项目战略路线_以PyPMXVMD为主线.md` |
| 当前阶段与下一步 | `.agents/docs/checkpoint/0001_当前进度与接手指南.md` |
| 公开 API 实际收敛面 | `pypmxvmd/__init__.py`、`pypmxvmd/common/pmx/__init__.py` |

## 8. 变更日志（倒序，每次更新在顶部加一行）

| 日期 | commit | 改了什么 |
| --- | --- | --- |
| 2026-12-02 | `efd4c8e` 后 | 版本提升至 2.11.0；IK 内核与全骨架 FK/IK 级联下沉 C 层并按需物化，新增基准报告与 wheel 隔离验证脚本 |
| 2026-12-02 | `b6d9962` 后 | 版本提升至 2.10.0；加入 IK Cython 加速与失败回退，扩展 Windows CPython 支持至 3.11–3.15，并将 wheel 构建矩阵对齐 `requires-python` |
| 2026-12-02 | `e831b18` 后 | IK 求值增加可选 Cython 数值内核与失败回退 |
| 2026-11-29 | `ac0f714` 后 | 移除 GitHub Actions CI 工作流；构建、测试与发布继续由本地脚本和人工流程执行 |
| 2026-11-28 | `7d46fea` 后 | 公开文档补全骨架求值的依赖查询、Morph 路径与视线用法；README 与文档首页同步特性入口；AGENTS 增加能力索引与 2.9.0 交付状态 |
| 2026-11-28 | `86db59c` 后 | 版本号提升到 2.9.0；公开文档补齐骨架求值章节、目录层级与 README 快速上手及变更日志 |
| 2026-11-28 | `5e6d6af` 后 | 完成通用 PMX 骨架与 VMD 绑定的 Saba MCP 对照，记录镜头和原版 MMD 兼容边界 |
| 2026-11-28 | `8c2258b` 后 | 补齐限幅视线、共线折叠、Local Axis 基底和定宽名称证据 |
| 2026-11-28 | `e7aa6b3` 后 | 增加独立相机位姿、骨骼曲线端点与 IK 首键策略，绑定冲突沿骨骼依赖报告 |
| 2026-11-28 | `397f3d0` 后 | 新增只读骨架编译、FK、付与、Bone Morph、受限 CCD IK 和 VMD 绑定公开入口 |
| 2026-11-28 | `3929d7e` 后 | 版本号提升到 2.8.2；构建脚本改用 `uv build` 按 3.11/3.12/3.13 逐个构建，构建前清理 `outputs/01_dist/` 旧产物；Release 规则明确低于最低支持版本的构建未经测试不得发布 |
| 2026-11-28 | `587ec95` 后 | GitHub Release 要求英文说明与全矩阵 wheel；cibuildwheel 构建矩阵扩到 cp311/cp312/cp313 |
| 2026-11-28 | `f63cd89` 后 | 版本号提升到 2.8.1；公开文档补全表情门面与分部位控制器 |
| 2026-11-28 | `36ad6cb` 后 | 版本号提升到 2.8.0，同步 `pyproject.toml`、运行时 `__version__`、AGENTS 速览与公开文档 |
| 2026-11-28 | `77867ec` 后 | 新增 `scripts/change_version.py` 统一维护 8 处版本号声明，禁止手工逐处替换 |
| 2026-11-28 | `1a877b1` 后 | 兼容旧式定宽 cp932 截断并保持相机透视语义及原始插值顺序 |
| 2026-11-28 | `414a774` 后 | 新增 Morph 门面、三个分部位控制器及校准视线和共享写出 |
| 2026-11-28 | `1756fb3` 后 | 新增轨道索引、选择、时间变换、重映射、合成和分段采样 |
| 2026-11-28 | `ae1e5fa` 后 | 新增 Bone 局部变换及相机、灯光、阴影、IK 的原始记录读取与编辑 |
| 2026-11-28 | `69e9461` 后 | 新增完整 Tda 表情目录、PMX 目录提取、姿态组合与显式跨模型绑定 |
| 2026-11-28 | `47545f0` 后 | 统一 VMD 三条语义路径的结构边界、cp932 和阴影枚举 |
| 2026-11-28 | `0876d85` 后 | 新增模型名与 Morph 局部编辑、来源绑定计划及原子另存 |
| 2026-11-28 | `df1214d` 后 | 新增 VMD 0002 来源文档、结构扫描、段边界和严格 cp932 Morph 读取 |
| 2026-11-27 | `f098551`后 | 规范升级到 v5（对齐 project-ai-normalize v1.0.0）：钩子由 `commit-msg` 换成 `pre-commit`；提交信息不再带 AI trailer；注释与 docstring 统一中文；新增模块强制 OOP（存量公开 API 例外）；temp 新目录五类归位 + 四件套 |
| 2026-10-07 | `7123af8`父节点 | update_joint新增显式自由轴保留，不改变默认限位校验/原子恢复；恢复0033 |
| 2026-09-26 | `ba36d8b` | 按最新版规范加入本地文档/todo 工具与提交信息钩子；归档过时计划、压缩动态 checkpoint，并将本地 wheel 与 CI 分发物统一到 `outputs/01_dist/` |
| 2026-09-06 | `adc58e2` / `8bef823` / `19217aa` | 优化 Cursor/索引与 Face 批量解析；材质修复用不可变诊断前置条件消除重复源解析，并以局部 copy-on-write 和 canonical section 指纹替代全模型 deepcopy/逐对象比较；保留输出 strict reparse 与最终复检 |
| 2026-09-05 | `7a762a6` | 新增单材质独立顶点上限检测、确定性批次拆分、Material Morph/Soft Body 引用重映射和受保护 canonical 输出 |
| 2026-09-04 | `4be18de` | 将外部纹理处理提升为独立 `resource_assets` 候选；共享 preflight 支持显式 source/target asset roots、路径/符号链接边界、缺失与来源冲突、目标文件/目录冲突策略、流式 SHA-256 报告和哈希后缀重命名；不创建目录、不复制纹理、不写 PMX |
| 2026-09-04 | `e6f72bf` | 将 target Material/Face/Vertex/Morph 与依赖闭合的 Bone/Rigid Body/Joint 清理提升为独立 `target_cleanup` 候选，接入共享内存 preflight；修复 Material 删除后的 Soft Body 材质索引重映射 |
| 2026-09-04 | `269a224` | 公开 translation-only `weighted_bone_rest_pose`，覆盖五种权重布局、SDEF 与失败边界，并由独立 weight-transfer choice group 接入共享内存 preflight；不改物理 section |
| 2026-09-04 | `24acc5b` | 将换装 selection 接入共享 analyze/extract/bind/bake/fit/assemble 内存预检，返回实际计数、动作、诊断与稳定指纹；write 路径暂不变 |
| 2026-09-04 | `76ac541` | 为换装计划增加独立候选、受限编辑、显式选择和输入过期校验；apply 路径暂不变 |
| 2026-09-04 | `a67079a` | 按规范 v3.0 建立首版架构总览，并登记 ruff/ty 工具链、模块调用流和格式安全不变量 |
