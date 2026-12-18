# IMU Analyzer 正式产品需求记录（MAEF）

本文件是 IMU Analyzer **唯一正式需求记录**。稳定编号使用 `REQ-IMU-NNN`；需求来源保存在 `docs/REQUIREMENT_SOURCES.md`，该文件是历史输入而非第二份需求库。需求/设计背景还参照 `docs/ARCHITECTURE.md`、`docs/ROADMAP.md`、`docs/SIGNAL_ANALYSIS.md`、`docs/MVP_ACCEPTANCE.md`、代码、测试、PR 和现有验收记录。

## 记录和状态规则

- 按 MAEF 默认状态：`PROPOSED`=候选、未批准；`APPROVED`=需求基线已确认，不代表实施授权；`IMPLEMENTED`=有可定位的实现交付；`VERIFIED`=需求适用标准已按项目验收主体核对。此项目不另设状态映射。
- 每项分别记录需求批准、实施授权、实现、集成、测试与验收。测试通过、PR 合并、阶段局部验收或 `maef requirement check` 返回 0，均不能自动升级其他需求。
- 2026-12-05 M2 REQ-IMU-014–018 软件验收通过，013 真实设备验收延期；M3 REQ-IMU-023 正式验收通过，其余 M3 保持 IMPLEMENTED 与原验收标准。用户允许 REQ-IMU-024 来源分类、构建版本及事件追溯缺口与 M4 同批完善，并批准、独立授权 M4 全阶段软件研发（REQ-IMU-025–028）。沿用 MAEF 需求管理及普通 PR 质量门禁后自动合并。真实硬件与实车操作按实际环境另行授权；M5/M6、额外候选及不在现有 M4 软件范围内的低功耗硬件实验不自动授权。详见 HANDOVER.md。
- 新增或改变需求前先在本文件查编号与语义重复；同一需求更新原 ID 并留下变更依据。编号不随措辞或状态变化而变化。状态升级、验收范围变化须补可检查来源和证据。
- 本次为第一次正式编号登记（2026-12-05），不是新增第二套数据。校验器仅检查标题、状态及若干证据字段是否存在，不验证证据内容/真实性、语义重复或批准人，不代替验收。

## M1：已授权的 Linux 阶段


## REQ-IMU-001 独立六轴 IMU 分析软件及解释边界

- 需求状态：APPROVED
- 来源：用户关于 ASM330/轻微碰撞与振动分析、独立软件及 MAEF 实际研发验证的原始要求；`docs/REQUIREMENT_SOURCES.md`「用户明确提出的目标与授权」「信号分析和算法」。
- 目标与范围：交付无需 MAEF 运行的 IMU 桌面分析软件，以 ACC/GYRO 六轴信号分析振动。模拟信号与实测数据分开标识；振动强度不等同碰撞严重性；波形类型与行为推断分开；不能识别时允许 unknown。产品整体愿景跨越多个阶段，本状态只确认产品方向，不表示所有阶段已实现。
- 验收标准：软件核心数据与分析功能可独立运行；结果说明原始测量、算法输出和行为推断的边界；未知类别不被强行归类。
- 批准依据：用户 2026-12-04 明确要求开发该产品并授权 M1；2026-12-05 确认 M1 Linux 阶段验收、Windows/macOS 延期。
- 实施授权：M1 已授权；2026-12-05 M2、M3 与 M4 软件范围分别获自动持续研发及普通 PR 质量门禁合并授权；真实硬件/实车操作及 M5/M6 另行授权。
- 实现证据：M1 已有 `src/imu_analyzer/` 数据、模拟、CSV、统计、CLI 与 UI 实现；该实现不覆盖后续分析/识别阶段。
- 集成证据：M1 核心由 PR #1 集成（merge `0e1ca8966eec1bb93cc04e98f9636fe74645a4fa`）；选区与短时长缺陷修复由 PR #3 集成（merge `ab5e55aede9d4501e85e97de51105851f440e832`）。
- 测试证据：`docs/MVP_ACCEPTANCE.md` 中 M1 回归记录、`tests/test_data_core.py`、对应 PR CI 以及 main CI；这些只覆盖 M1 Linux 软件阶段。
- 验收证据：用户 2026-12-05 确认 Linux 阶段；范围见 `docs/MVP_ACCEPTANCE.md`「当前阶段验收决定」。此需求的多阶段整体愿景未验收。
- 状态依据：方向获确认，整体产品不是 VERIFIED；当前实施授权覆盖既有 M1–M3 范围及 M4 软件研发，不代表整体愿景验收。


## REQ-IMU-002 六轴模型保留真实时间轴

- 需求状态：VERIFIED
- 来源：`docs/PRODUCT_REQUIREMENTS.md` 原基线、`docs/ARCHITECTURE.md` M1 vertical slice、`docs/REQUIREMENT_SOURCES.md`「数据来源、采集、存储」。
- 目标与范围：ACC 与 GYRO 各持三轴有限原始值、单位和严格递增时间戳；两个传感器时间轴及样本数独立，不默认对齐或伪造通道。
- 验收标准：拒绝无效时间轴/数值；往返保留两组时间戳；绘图与统计使用源时间戳。
- 批准依据：用户批准的 M1 数据/波形基线及 2026-12-05 Linux 阶段确认。
- 实施授权：M1 自动研发授权。
- 实现证据：`src/imu_analyzer/models.py` 的 `SensorAxis`、`ImuRecording`。
- 集成证据：PR #1；后续 PR #3 保留独立时间轴。
- 测试证据：`test_sensor_axis_rejects_bad_time_axis_and_keeps_samples_immutable`、`test_simulator_is_seeded_and_preserves_independent_clocks`、CSV 往返测试；PR #3 CI run `47474938046` 及 main CI run `47476690007`。
- 验收证据：用户确认 M1 Linux 阶段已验收，`docs/MVP_ACCEPTANCE.md` 首个 M1 切片记录与当前阶段验收决定。跨平台桌面不在此项 VERIFIED 之外推定。
- 状态依据：代码、往返测试、CI 与 Linux 阶段验收对应本项标准。


## REQ-IMU-003 CSV 导入及数据质量诊断

- 需求状态：VERIFIED
- 来源：原 `docs/PRODUCT_REQUIREMENTS.md`「数据源/数据与质量」、`docs/MVP_ACCEPTANCE.md`「导入」、`docs/REQUIREMENT_SOURCES.md`「数据来源、采集、存储」。
- 目标与范围：读取定义好的六轴 CSV；对缺列/缺通道、非法或非有限数值、单位/元数据、重复或逆序时间戳等给出诊断；不补造缺失通道。
- 验收标准：有效 CSV 可读；无效输入返回明确错误；不改变原始值和独立时钟。
- 批准依据：用户批准的 M1 文件导入与质量基线及 Linux 阶段验收确认。
- 实施授权：M1 自动研发授权。
- 实现证据：`src/imu_analyzer/csv_io.py` 的 `load_csv` 与 `CsvFormatError`。
- 集成证据：PR #1（CSV/JSON 导入），PR #3 未改变其契约；PR #5 记录 Linux 阶段验收决定。
- 测试证据：`test_csv_reports_invalid_inputs`、`test_csv_rejects_duplicate_header_and_bad_metadata_sidecar`、`test_csv_rejects_non_object_metadata_sidecars`；PR #3/#5 双版本 CI。
- 验收证据：M1 Linux 阶段接受，见 `docs/MVP_ACCEPTANCE.md`。该结论不代表 Windows/macOS 文件对话框通过。
- 状态依据：当前 CSV 契约、异常输入回归和用户阶段确认覆盖本项。


## REQ-IMU-004 TXT 与不支持格式的明确处理

- 需求状态：IMPLEMENTED
- 来源：`docs/MVP_ACCEPTANCE.md`「导入」（TXT 格式需定义或明确拒绝）、`docs/REQUIREMENT_SOURCES.md`「数据来源、采集、存储」。
- 目标与范围：M1 支持已定义的 CSV schema；不支持的文本布局不得静默解析成伪数据，应提供格式诊断。独立 TXT schema 不在当前 M1 实现内。
- 验收标准：对缺少 CSV 必需列或格式不合规的内容返回清楚错误；若未来接受 TXT，须先定义独立格式及样例。
- 批准依据：M1 导入验收基线；2026-12-05 用户确认 M1 Linux 阶段已验收。
- 实施授权：M1 自动研发授权。
- 实现证据：`load_csv` 校验规范表头并对缺失必需列、非法字段等抛出 `CsvFormatError`。
- 集成证据：PR #1 导入流程；PR #20 `ffa8146f20e165fca1f763df762b034ba9680fdc` 增加明确拒绝 `.txt`/`.TXT`。
- 测试证据：`test_csv_reports_invalid_inputs` 覆盖缺少 CSV 必需字段；`test_csv_reports_unsupported_text_layout_for_txt_path` 覆盖 `.txt`、大小写扩展名和 CLI 用户可见诊断。本地 21 项针对性与 89 项全量测试通过；PR #20 merge `ffa8146f20e165fca1f763df762b034ba9680fdc`，最终 head `09ba2e5d589329c23128ff7898e5b5bbc21ed19a` 的 CI run `47497508889` 双版本通过并获独立评审，证据见 `quality/evidence/m1-txt-diagnostic-local.md`。
- 验收证据：实现明确拒绝未定义 TXT schema 并说明只支持文档化 CSV schema；尚无独立正式需求级验收。
- 状态依据：明确扩展名处理、专项回归、CI 和独立评审均已完成；状态仍为 IMPLEMENTED，尚无独立正式需求级验收。


## REQ-IMU-005 可重复模拟 M1 信号场景

- 需求状态：VERIFIED
- 来源：原 `docs/PRODUCT_REQUIREMENTS.md`「模拟」、`docs/MVP_ACCEPTANCE.md`「模拟」、`docs/REQUIREMENT_SOURCES.md`「模拟覆盖」。
- 目标与范围：固定种子生成背景、轻微振动、瞬态冲击、周期、持续随机及低频场景；模拟标签只描述生成场景，不声称识别真实行为。连续不规则剐蹭示意与强烈冲击是后续候选，不并入已验收的六类 M1 范围。
- 验收标准：种子可复现；输出六轴和正确时间戳；极短时长不能产生零样本崩溃。
- 批准依据：M1 模拟基线及 Linux 阶段确认。
- 实施授权：M1 自动研发授权。
- 实现证据：`src/imu_analyzer/simulator.py` 的 `Scenario` 与 `simulate_recording`。
- 集成证据：PR #1 实现基础模拟；PR #3 修复短时长零样本边界，merge `ab5e55a...`。
- 测试证据：`test_simulator_is_seeded_and_preserves_independent_clocks`、`test_simulator_rejects_duration_that_cannot_produce_samples`、`test_cli_reports_short_simulation_as_input_error`；PR #3 CI `47474938046`、main CI `47476690007`。
- 验收证据：`docs/MVP_ACCEPTANCE.md` 记录 M1 六类固定种子模拟及用户 Linux 阶段接受。
- 状态依据：六类范围和边界与 M1 验收记录一致；候选场景未混入 VERIFIED。


## REQ-IMU-006 原始值、单位、来源和元数据往返

- 需求状态：VERIFIED
- 来源：原 `docs/PRODUCT_REQUIREMENTS.md`「数据与质量」、`docs/ARCHITECTURE.md` M1 CSV 侧车、`docs/REQUIREMENT_SOURCES.md`「数据来源、采集、存储」。
- 目标与范围：分析不得覆盖输入样本；CSV 保存/重载保留原始六轴值、独立时间戳、单位、来源和调用方提供的字符串元数据。未被采集/提供的量程或标定信息不得捏造。
- 验收标准：保存重载数值与元数据按格式精度一致；源/单位明确；元数据不能被分析结果覆盖。
- 批准依据：M1 原始数据及保存基线；用户确认 Linux 阶段验收。
- 实施授权：M1 自动研发授权。
- 实现证据：`src/imu_analyzer/csv_io.py` 保存 CSV 与 `.csv.json` sidecar；`ImuRecording` 保存 source/metadata。
- 集成证据：PR #1；PR #1 期间发现并修复 sidecar source 往返问题，见 `docs/MAEF_VALIDATION.md`。
- 测试证据：`test_csv_round_trip_keeps_units_metadata_and_independent_timestamps`、`test_gui_open_save_and_reload_preserves_recording_data_and_metadata`。
- 验收证据：上述文件/GUI 往返与用户 Linux 阶段验收；缺少的量程/标定值保持未知。
- 状态依据：仅 VERIFIED 记录格式实际承载且经往返核对的数据。


## REQ-IMU-007 六轴波形浏览与时间交互

- 需求状态：VERIFIED
- 来源：原 `docs/PRODUCT_REQUIREMENTS.md`「数据展示/使用流程」、`docs/ARCHITECTURE.md` M1 slice、`docs/REQUIREMENT_SOURCES.md`「界面与操作」。
- 目标与范围：GUI 显示 ACC/GYRO 三轴并切换，显示单位/来源，支持波形缩放、拖动、区间选择和按真实时间戳定位；三轴统一选择范围。
- 验收标准：所见样本及时间与源数据相符；三轴区间同步；播放游标可定位到数据时间。
- 批准依据：M1 波形基线和用户 Linux 阶段验收确认。
- 实施授权：M1 自动研发授权。
- 实现证据：`src/imu_analyzer/ui.py`；任一轴选区更新其余两轴是 PR #3 修复。
- 集成证据：PR #1 GUI 实现；PR #3 修复非首图选区/统计不一致。
- 测试证据：`test_main_window_plots_source_timestamps_and_updates_selection_statistics`；Linux 桌面生成样本记录见 `docs/MAEF_VALIDATION.md`；main CI `47476690007`。
- 验收证据：用户确认 Linux 阶段已验收；Windows/macOS 与系统原生文件对话框单列在 REQ-IMU-011。
- 状态依据：以 Linux 阶段验收为适用范围，不把 Linux 冒烟扩展到其他平台。


## REQ-IMU-008 区间原始统计

- 需求状态：VERIFIED
- 来源：`docs/SIGNAL_ANALYSIS.md`「M1」、`docs/ARCHITECTURE.md` M1 slice、`docs/MVP_ACCEPTANCE.md`「统计」。
- 目标与范围：按选中时间段、逐轴计算原始 Peak=max(abs(x))、RMS=sqrt(mean(x²))、样本数及有效时长；上下界包含；明确静态重力/偏置仍在原始结果内。
- 验收标准：结果与独立数学参考一致；无样本区间有诊断；不将原始 RMS 伪称动态 RMS。
- 批准依据：M1 统计基线和 Linux 阶段确认。
- 实施授权：M1 自动研发授权。
- 实现证据：`src/imu_analyzer/analysis.py` 的 `calculate_statistics`。
- 集成证据：PR #1；PR #3 修复选区同步。
- 测试证据：`test_statistics_use_exact_raw_samples_and_inclusive_bounds` 与 `test_main_window_plots_source_timestamps_and_updates_selection_statistics`。
- 验收证据：用户确认 Linux 阶段；`docs/MVP_ACCEPTANCE.md` 统计标准及 M1 CI。
- 状态依据：原始计算公式、样本边界、界面选区都有代码/测试/阶段验收依据。


## REQ-IMU-009 文件保存及离线回放

- 需求状态：VERIFIED
- 来源：原 `docs/PRODUCT_REQUIREMENTS.md`「记录回放/保存回放」、`docs/REQUIREMENT_SOURCES.md`「数据来源、采集、存储」「界面与操作」。
- 目标与范围：保存导入或模拟记录后能重新加载；GUI 支持播放、暂停、定位，游标使用真实时间轴；保存不破坏独立 ACC/GYRO 时间戳。
- 验收标准：重载数据与元数据一致；播放结束、暂停和 seek 更新界面状态正确。
- 批准依据：M1 保存/回放基线及用户 Linux 阶段验收确认。
- 实施授权：M1 自动研发授权。
- 实现证据：`src/imu_analyzer/csv_io.py`、`src/imu_analyzer/ui.py`。
- 集成证据：PR #1；main 当前包含播放、暂停、定位和 GUI 往返。
- 测试证据：`test_gui_open_save_and_reload_preserves_recording_data_and_metadata` 及 `test_main_window_plots_source_timestamps_and_updates_selection_statistics`；PR #1/#3 双版本 CI。
- 验收证据：用户确认 Linux 阶段与 `docs/MVP_ACCEPTANCE.md` M1 slice 记录。
- 状态依据：现有离线记录工作流已实际交付并被 Linux 阶段接受。


## REQ-IMU-010 无 GUI 的可解析分析 CLI

- 需求状态：VERIFIED
- 来源：原 `docs/PRODUCT_REQUIREMENTS.md`「CLI」、`docs/REQUIREMENT_SOURCES.md`「数据来源、采集、存储」。
- 目标与范围：无桌面环境可模拟/导入记录、计算基础统计并输出可解析结果；输入错误返回非零退出码和诊断。
- 验收标准：CLI 不依赖 GUI 操作；输出可被脚本解析；非法输入不产生空记录或 traceback。
- 批准依据：M1 CLI 基线与用户 Linux 阶段确认。
- 实施授权：M1 自动研发授权。
- 实现证据：`src/imu_analyzer/cli.py` 的 `simulate`、`analyze`。
- 集成证据：PR #1；PR #3 加入短时长输入错误回归。
- 测试证据：`test_cli_reports_short_simulation_as_input_error`、核心/CLI CI run `47474938046`、main CI `47476690007`。
- 验收证据：用户 M1 Linux 阶段确认及 `docs/MVP_ACCEPTANCE.md` CLI 标准。
- 状态依据：CLI 的分析和输入错误边界均有测试及 Linux 阶段接受证据。


## REQ-IMU-011 Windows/macOS 桌面与原生文件对话框

- 需求状态：APPROVED
- 来源：`docs/PRODUCT_REQUIREMENTS.md`「数据与质量」、`docs/MVP_ACCEPTANCE.md`「平台」、用户关于 Windows/macOS 验收延期的 2026-12-05 决定。
- 目标与范围：Windows 与 macOS 安装启动、波形主要操作及系统原生打开/保存对话框真实可用；CI/offscreen 或 Linux 桌面不能替代目标平台实测。
- 验收标准：在两个目标 OS 各自记录安装/启动、导入/保存对话框、ACC/GYRO 切换、选区/统计与回放结果。
- 批准依据：现有 M1 跨平台需求基线；用户确认延期而非删除该要求。
- 实施授权：仍属 M1 验收范围；当前用户决定是延期平台验收，不表示已执行。
- 实现证据：现有 PySide6 UI/打包入口是通用实现；没有 Windows/macOS 专属构建或实机证据，平台兼容性未知。
- 集成证据：PR #1/#3 集成通用 GUI；无目标 OS 原生对话框集成记录。
- 测试证据：当前 CI 为 Linux Qt offscreen；GUI 文件对话框测试 mock 返回路径，不能验证系统原生对话框。
- 验收证据：无；`docs/MVP_ACCEPTANCE.md` 与用户决定明确记为延期。
- 状态依据：需求已批准，但目标平台实施/适配和验收未完成，保留 APPROVED。


## REQ-IMU-012 高频长记录性能与资源基线

- 需求状态：PROPOSED
- 来源：`docs/MVP_ACCEPTANCE.md`「建议初始负载验证」、`docs/ARCHITECTURE.md`「约束」、`docs/REQUIREMENT_SOURCES.md`「非功能、架构和验证约束」。
- 目标与范围：建立长时高频导入、交互响应、内存、取消和 UI 阻塞实测基线。历史建议样本为 60 秒、1667 Hz ACC 与独立 GYRO；没有正式耗时/内存上限。
- 验收标准：先确认统计口径、目标硬件和可接受门槛，再分别记录导入、交互、内存及取消结果；不得把单次测量编造成目标。
- 批准依据：尚无；当前为建议验证任务，不是已批准性能门槛。
- 实施授权：允许按 M1 遗留事项授权完成范围内测量及不扩大范围的缺陷修复；额外性能目标或优化扩展仍需批准。
- 实现证据：历史测量见 `docs/MVP_ACCEPTANCE.md`；本次新增 Linux offscreen 导入、统计、GUI初始化、选区响应及 RSS 单次观测，结果见 `quality/evidence/m1-performance-baseline.md`。
- 集成证据：PR #21 性能基线测量及复现脚本已集成，merge `b9bee250a04b199bb3bd54e946a6fc425cdb2c47`；PR #20 更新 TXT 诊断，merge `ffa8146f20e165fca1f763df762b034ba9680fdc`。
- 测试证据：本次 Linux Cloud 单次观测：CSV 导入 1.258s、完整 ACC 统计 0.0014s、GUI 建图 0.199s；10 次 10 秒选区更新 median 0.058s、p95 0.106s、max 0.143s；进程峰值 RSS 229,232,640 bytes。历史导出 0.72s 与本次条件不同，不作直接性能比较。
- 验收证据：无统一门槛或需求级性能验收。
- 状态依据：已有复现实验观测，但仅单一云端 offscreen 环境，未测取消或目标桌面，也无批准门槛；继续保持 PROPOSED。

## M2：专业信号分析（软件验收通过，真实设备验收延期）


## REQ-IMU-013 传感器标定与坐标/动态分量处理

- 需求状态：IMPLEMENTED
- 来源：`docs/REQUIREMENT_SOURCES.md`「信号分析和算法」、`docs/SIGNAL_ANALYSIS.md`「M2」。
- 目标与范围：研究零偏、温度补偿、安装坐标变换、量程/标定信息和重力/静态分量分离；保留低频姿态/运动，不盲目高通去掉所有低频。
- 验收标准：用可复现的标定样本/方法报告坐标、偏置和静态/动态分量误差；真实量程未知时显式标未知。
- 批准依据：用户 2026-12-05 当前 IMU 分析软件会话明确确认 M2 全阶段自动持续研发，批准本需求的既有 M2 范围。
- 实施授权：用户 2026-12-05 独立授权 M2 自动持续研发，普通功能 PR 满足质量门禁后可自动合并；授权边界见 `HANDOVER.md`。
- 实现证据：PR #12 的 `src/imu_analyzer/calibration.py` 支持显式三轴偏置、可逆坐标变换及调用方提供的静态参考扣除；PR #17 支持从明确 JSON 加载标定并在 GUI/CLI 特征分析中应用，保留原始输入值。PR #18 新增 `fit_calibration` 与 `imu-analyzer fit-calibration`，可从至少四组非共面已知姿态向量拟合零偏与 3×3 变换，并输出可加载标定包及姿态残差、RMS、最大误差和条件数。PR #19 实现显式温度偏置拟合及常量记录温度应用；新增切片加入 `src/imu_analyzer/temperature.py`，接受严格 `time_s,temperature_c` CSV，以线性插值将显式温度序列分别对齐到 ACC/GYRO 原始时间轴并应用每样本偏置温度系数；不进行外推，要求序列覆盖完整传感器时间轴。CLI `--temperature-csv` 与 GUI 温度序列加载器记录源路径、SHA-256、样本数和覆盖区间；标量温度和序列互斥。详细规则与实现证据随 PR 集成补全。
- 集成证据：基础显式校准 PR #12，merge `c31b67eaeccca5c8d85d9a7af58e37bfaa6e21eb`；拟合 CLI/单位约束/诊断完整性已集成于 PR #18，merge `c7a1d567c001d05f2931d2236386824cd7b1b5ac`，最终 head `e8c521288149eac6517890cf5bb133529bb7037f` 的 CI run `47495921091` 双版本成功并获独立评审。显式温度偏置扩展已随 PR #19 集成，merge `975786f3a88b8609c84447239f75aca83579d9a0`；时间戳温度序列已由 PR #22 集成，main merge `dc86960e43195a6f090b910e95952c955300ed87`，PR feature head `8449616657e5d9dcf373aedae622a9ee731a488a` 的 CI run `47500050701` 双版本成功且有独立技术评审。相关记录见 `quality/evidence/m2-pr19-integration-02466bb.md` 与 PR #22 集成记录。
- 测试证据：`tests/test_calibration.py` 覆盖多姿态拟合恢复已知偏置/矩阵、残差、不可辨识姿态拒绝及逐样本温度补偿；`tests/test_temperature.py` 覆盖严格 CSV、有限值、单调时间、插值、不可变数组与无外推；`tests/test_calibration_fit_cli.py` 和 `tests/test_analysis_workflow.py` 覆盖 CLI/GUI 温度序列报告追溯、结果、覆盖保护与超界拒绝。PR #18 本地证据见 `quality/evidence/m2-calibration-fit-local.md`（针对性 21 项、全量 87 项通过）；最终 PR head 的双版本 CI 与评审见 `quality/evidence/m2-pr18-integration-e8c5212.md`。常量温度回归与 PR #19 证据见 `quality/evidence/m2-temperature-compensation-local.md`、`quality/evidence/m2-pr19-integration-02466bb.md`；本切片本地证据见 `quality/evidence/m2-temperature-series-local.md`，PR 集成证据按本次最终 PR head 补记。
- 验收证据：2026-12-05 用户（项目验收主体）在当前 IMU 分析软件 ChatGPT 项目会话明确确认：软件实现及合成参考证据齐备，真实设备标定与温度补偿验收延期，不阻塞后续软件研发。真实量程、标定姿态、温度轨迹、留出实测误差与批准容差仍缺；见 `docs/M2_SOFTWARE_ACCEPTANCE.md` 的原报告及正式决定。
- 状态依据：保持 IMPLEMENTED；真实设备验收尚未完成，不能因延期或软件测试通过晋级 VERIFIED。


## REQ-IMU-014 可配置数字滤波及原始/滤波对照

- 需求状态：VERIFIED
- 来源：`docs/REQUIREMENT_SOURCES.md`「信号分析和算法」「界面与操作」、`docs/SIGNAL_ANALYSIS.md`「M2」。
- 目标与范围：按需求实现高通、低通、带通；保留原始波形与滤波波形对照，明确参数/相位/边界影响；低频振动不可被默认抹除。
- 验收标准：已知输入验证幅频响应和边界；参数、采样率和原始数据可追溯；未经选择不覆盖 raw。
- 批准依据：用户 2026-12-05 当前 IMU 分析软件会话明确确认 M2 全阶段自动持续研发，批准本需求的既有 M2 范围。
- 实施授权：用户 2026-12-05 独立授权 M2 自动持续研发，普通功能 PR 满足质量门禁后可自动合并；授权边界见 `HANDOVER.md`。
- 实现证据：PR #14 的 `src/imu_analyzer/filtering.py` 提供 Butterworth 低通/高通/带通独立结果；仅处理明确规则的采样轴，参数、采样率、相位方式和启动稳定估算可追溯。
- 集成证据：PR #14，merge commit `43cf34783cdffc1de6dfdab474c22ca7480f6f77`；最终 feature head `bda5809d38e70ff374e062f8f40f8ed68d60ad8b` CI run `47488902585` 双版本通过。
- 测试证据：`tests/test_filtering.py` 共 7 个 pytest 收集用例（5 个测试函数，其中非法截止频率参数化为 3 项），覆盖滤波频率响应、原始数据保留、非均匀时间轴拒绝、非法截止频率、截止频率与启动稳定估算关系，以及低通冲激响应尾部 0.1% 阈值。PR #14 实现 head `8176199da571da356e39c43ece37b2561200043b` 的本地全量 42 项测试与 CI run `47487873546` 双版本均通过；最终 docs/progress head `bda5809d38e70ff374e062f8f40f8ed68d60ad8b` 的 run `47488902585` 双版本通过并获独立技术复审，证据见 `quality/evidence/m2-pr14-review-8176199.md` 与 PR 评审评论。
- 验收证据：2026-12-05 用户（项目验收主体）在当前 IMU 分析软件 ChatGPT 项目会话明确确认正式验收通过本项软件需求；依据 PR #23 合并 `f6e258f3a03ea7a86a4d72ded5b1823e6e8a6136` 的独立核对报告 `docs/M2_SOFTWARE_ACCEPTANCE.md#req-imu-014`，并保留报告范围限制：已知输入幅频响应、边界、参数追溯及 raw 保留；不包括零相位、设备级性能或未经实测的平台承诺。
- 状态依据：既有实现、集成、独立参考测试和验收报告已核对，项目验收主体明确确认上述软件范围，故为 VERIFIED；不扩展至未验证场景。


## REQ-IMU-015 时域振动特征

- 需求状态：VERIFIED
- 来源：`docs/REQUIREMENT_SOURCES.md`「信号分析和算法」。
- 目标与范围：按真实时间间隔计算 Jerk、峰值因子、峭度、持续时间、峰数、衰减时间、三轴能量比例、合成动态加速度及陀螺仪峰值/姿态变化。
- 验收标准：以手工构造信号和独立数学参考核对公式、单位、边界；不把单个特征直接解释成碰撞行为。
- 批准依据：用户 2026-12-05 当前 IMU 分析软件会话明确确认 M2 全阶段自动持续研发，批准本需求的既有 M2 范围。
- 实施授权：用户 2026-12-05 独立授权 M2 自动持续研发，普通功能 PR 满足质量门禁后可自动合并；授权边界见 `HANDOVER.md`。
- 实现证据：功能分支 `feat/m2-time-domain-features` 提交 `a4bc4d502c2437c4f8d8ff004d0217d8aa665ae9` 在 `src/imu_analyzer/analysis.py` 实现真实时间轴上的多轴 Peak/RMS、crest factor、Pearson kurtosis、jerk、峰数、持续衰减时间、积分能量比、三轴合成幅值、可选显式对齐 dynamic acceleration 及陀螺仪相对姿态角积分；定义见 `docs/SIGNAL_ANALYSIS.md`。算法不自动去重力/偏置或推断碰撞。
- 集成证据：PR #15，merge commit `45f9d7ca6266951e59a32d8a73e99ab087b835fe`。
- 测试证据：`tests/test_time_domain.py` 10 项参考测试通过；全量 52 项通过，Ruff 与 `git diff --check` 通过，记录于 `quality/evidence/m2-time-domain-local-a4bc4d5.md`。PR #15 实现 head `0c0419455a3e898fbf64b64622d4d5d4e2c18ca7` 的 CI run `47489970282`（Python 3.11/3.12）通过并获独立审查，证据见 `quality/evidence/m2-pr15-integration-0c04194.md`。
- 验收证据：2026-12-05 用户（项目验收主体）在当前 IMU 分析软件 ChatGPT 项目会话明确确认正式验收通过本项软件需求；依据 PR #23 合并 `f6e258f3a03ea7a86a4d72ded5b1823e6e8a6136` 的独立核对报告 `docs/M2_SOFTWARE_ACCEPTANCE.md#req-imu-015`，并保留报告范围限制：独立数学参考、公式、单位和边界；描述性特征不等于碰撞或行为分类。
- 状态依据：既有实现、集成、独立参考测试和验收报告已核对，项目验收主体明确确认上述软件范围，故为 VERIFIED；不扩展至未验证场景。


## REQ-IMU-016 频谱及时频分析

- 需求状态：VERIFIED
- 来源：`docs/REQUIREMENT_SOURCES.md`「信号分析和算法」、`docs/SIGNAL_ANALYSIS.md`「M2」。
- 目标与范围：FFT 主频/谐波、窗函数与幅值归一化、Welch PSD、STFT/Spectrogram、三轴关联及频带能量。历史候选频带为 0–5、5–20、20–50、50–100、100–200、200–400 Hz，并按 Nyquist/有效带宽裁剪。
- 验收标准：用已知正弦/多频信号核对频率与幅值；频率上限不超过采样可支持范围；展示参数和频率分辨率。
- 批准依据：用户 2026-12-05 当前 IMU 分析软件会话明确确认 M2 全阶段自动持续研发，批准本需求的既有 M2 范围。
- 实施授权：用户 2026-12-05 独立授权 M2 自动持续研发，普通功能 PR 满足质量门禁后可自动合并；授权边界见 `HANDOVER.md`。
- 实现证据：功能分支 `feat/m2-frequency-analysis` 提交 `dc44a5c482b9acbec3f0409ae001f49854b965bb` 的 `src/imu_analyzer/spectral.py` 实现一侧幅值归一化 FFT、Welch PSD、PSD scaling STFT、候选频带能量、三轴相关及相干度；拒绝未显式重采样的非均匀时间轴，并返回 Nyquist、FFT/分段频率分辨率及分析参数。PSD 总功率/频带能量按完整单边频谱 bin 宽积分；不足两个 Welch 分段时 coherence 明确未定义。公式和限制见 `docs/SIGNAL_ANALYSIS.md`。
- 集成证据：PR #16，merge commit `e8719e7f7123a3c731289f223483357bcdf505e4`；合并 head `11c724d4a7d7c1eef6d4eadcfa3c61c312842ed2` 的双版本 Actions run `47491225726` 通过，独立评审评论归档于 `quality/evidence/m2-pr16-integration-11c724d.md`。
- 测试证据：`tests/test_spectral.py` 合成参考测试，包括 Nyquist-only 全功率和短记录 coherence 未定义回归；本地证据见 `quality/evidence/m2-frequency-local-d911964.md`，最终集成 head 的 CI/评审证据见 `quality/evidence/m2-pr16-integration-11c724d.md`。
- 验收证据：2026-12-05 用户（项目验收主体）在当前 IMU 分析软件 ChatGPT 项目会话明确确认正式验收通过本项软件需求；依据 PR #23 合并 `f6e258f3a03ea7a86a4d72ded5b1823e6e8a6136` 的独立核对报告 `docs/M2_SOFTWARE_ACCEPTANCE.md#req-imu-016`，并保留报告范围限制：已知信号频率/幅值、Nyquist/源带宽与分辨率；不承诺超出来源带宽的性能。
- 状态依据：既有实现、集成、独立参考测试和验收报告已核对，项目验收主体明确确认上述软件范围，故为 VERIFIED；不扩展至未验证场景。


## REQ-IMU-017 非均匀采样分析策略

- 需求状态：VERIFIED
- 来源：`docs/ARCHITECTURE.md`、`docs/REQUIREMENT_SOURCES.md`「信号分析和算法」。
- 目标与范围：对非均匀采样数据明确诊断、时间间隔处理、重采样/插值和抗混叠策略；原始时间轴始终保留，重采样结果与来源区分。
- 验收标准：使用不均匀已知信号比较策略前后误差；不静默当作均匀采样执行频域分析。
- 批准依据：用户 2026-12-05 当前 IMU 分析软件会话明确确认 M2 全阶段自动持续研发，批准本需求的既有 M2 范围。
- 实施授权：用户 2026-12-05 独立授权 M2 自动持续研发，普通功能 PR 满足质量门禁后可自动合并；授权边界见 `HANDOVER.md`。
- 实现证据：M2 `src/imu_analyzer/sampling.py` 提供中位采样率/抖动诊断、显式均匀网格输出、空隙拒绝和降采样抗混叠滤波；原始数组保持独立。PR #10 已集成初始功能；PR #14 携带复核发现的完整规则栅格抗混叠修正，累计时钟漂移回归测试和评审证据见 `quality/evidence/m2-sampling-validation-8176199.md`。
- 集成证据：PR #10，merge `7a967d6dab4ac23bc0d094cd863f9ab992ca909f`；PR #14 完整规则栅格抗混叠修正确认集成于 merge commit `43cf34783cdffc1de6dfdab474c22ca7480f6f77`。
- 测试证据：`tests/test_sampling.py` 八项用例覆盖速率/抖动、原始时间轴保留、源速率及升采样、规则/非规则信号抗混叠、累计时钟漂移与大间隙拒绝。PR #14 实现 head `8176199da571da356e39c43ece37b2561200043b` 的采样/滤波目标测试共15项通过，全量42项测试和CI run `47487873546`（Python 3.11/3.12）通过；最终 head `bda5809d38e70ff374e062f8f40f8ed68d60ad8b` 的 CI run `47488902585` 双版本成功并通过独立评审。详细证据见 `quality/evidence/m2-sampling-validation-8176199.md`。初始 PR #10 CI run `47484411335` 仅适用于初始集成提交。
- 验收证据：2026-12-05 用户（项目验收主体）在当前 IMU 分析软件 ChatGPT 项目会话明确确认正式验收通过本项软件需求；依据 PR #23 合并 `f6e258f3a03ea7a86a4d72ded5b1823e6e8a6136` 的独立核对报告 `docs/M2_SOFTWARE_ACCEPTANCE.md#req-imu-017`，并保留报告范围限制：已知不规则信号误差、抗混叠、原始时间轴保留与显式重采样；插值不恢复原采集缺失的信息。
- 状态依据：既有实现、集成、独立参考测试和验收报告已核对，项目验收主体明确确认上述软件范围，故为 VERIFIED；不扩展至未验证场景。


## REQ-IMU-018 分析工作流、参数与结果导出

- 需求状态：VERIFIED
- 来源：`docs/REQUIREMENT_SOURCES.md`「界面与操作」、`docs/ARCHITECTURE.md`「分层」。
- 目标与范围：后续可配置滤波/窗口/频带/参数，显示原始与处理后波形、频谱/时频结果并导出波形、统计和参数报告；事件检测、分类及相关事件报告仍属 M3/M5 后续范围；CLI 继续复用核心算法。
- 验收标准：参数和算法版本可追溯；GUI/CLI 结果一致；导出报告可复算且注明 raw/derived。
- 批准依据：用户 2026-12-05 当前 IMU 分析软件会话明确确认 M2 全阶段自动持续研发，批准本需求的既有 M2 范围；原历史候选中的事件结果展示不在本次实施范围。
- 实施授权：用户 2026-12-05 独立授权 M2 自动持续研发，普通功能 PR 满足质量门禁后可自动合并；授权边界见 `HANDOVER.md`。
- 实现证据：当前 M2 工作流实现见 `src/imu_analyzer/cli.py`、`src/imu_analyzer/ui.py`、`src/imu_analyzer/serialization.py` 和 `src/imu_analyzer/calibration.py`。GUI/CLI 共享分析核心；支持校准 JSON、明确重采样、滤波、时域/频域/时频分析、Raw/处理后波形、统计和版本化 JSON 报告；GUI 绘制三轴 Welch PSD 及 X 轴 STFT。
- 集成证据：PR #17，merge `3b0b5a7f13b85a54087409bd8bfcb229b3448999`；最终 head `a17d996c1dc0c5c0803ad629a0f6692a7e1441f0` 的 CI run `47494545842` 双版本通过并获独立评审，详细见 `quality/evidence/m2-pr17-integration-a17d996.md`。
- 测试证据：`tests/test_analysis_workflow.py` 覆盖 CLI/GUI 报告、校准/重采样/滤波/自定义频带组合、非均匀轴显式重采样、上采样带宽裁剪、输入/校准/输出覆盖保护、非法 JSON 参数拒绝、raw/filtered PSD/STFT 可见及相同 ACC 处理下 CLI/GUI 数值一致；`tests/test_spectral.py` 覆盖所有频谱向量源 Nyquist 裁剪，`tests/test_data_core.py` 覆盖传感器切换时所有选区边界更新。PR #17 本地全量 72 项测试、Ruff 和差异检查通过；最终 PR head 双版本 CI 与独立评审均通过，见 `quality/evidence/m2-pr17-integration-a17d996.md`。
- 验收证据：2026-12-05 用户（项目验收主体）在当前 IMU 分析软件 ChatGPT 项目会话明确确认正式验收通过本项软件需求；依据 PR #23 合并 `f6e258f3a03ea7a86a4d72ded5b1823e6e8a6136` 的独立核对报告 `docs/M2_SOFTWARE_ACCEPTANCE.md#req-imu-018`，并保留报告范围限制：参数与算法版本、raw/derived 报告、GUI/CLI 代表性数值一致（ACC RMS、主频、频带能量、滤后 RMS）；不宣称所有报告字段、所有序列及 ACC/GYRO 输出逐项等价。
- 状态依据：既有实现、集成、独立参考测试和验收报告已核对，项目验收主体明确确认上述软件范围，故为 VERIFIED；不扩展至未验证场景。

## M3：振动检测、事件切分与规则分类（软件已交付，023 已验收，其余保留缺口）


## REQ-IMU-019 环境噪声基线

- 需求状态：IMPLEMENTED
- 来源：`docs/REQUIREMENT_SOURCES.md`「振动检测、强度及分类」、`docs/SIGNAL_ANALYSIS.md`「M3」。
- 目标与范围：静止背景基线采用稳健统计（候选 median + k×1.4826×MAD）、噪声底限；事件期间冻结更新，避免基线吞掉事件。
- 验收标准：跨不同背景噪声/温漂样本核对误触发与基线稳定性；参数必须可见可调。
- 批准依据：2026-12-05 用户（项目验收主体）在当前 IMU 分析软件 ChatGPT 项目会话明确确认批准 M3 全阶段既有产品需求范围；具体实验阈值、分档、候选字段及真实设备性能目标不因阶段批准自动定案。
- 实施授权：用户 2026-12-05 独立授权 M3 自动持续研发；允许范围内设计、实现、测试、评审、修复与质量门禁后集成，详见 HANDOVER.md；该历史 M3 授权不自动扩展；本次 M4 软件范围由最新独立授权决定，真实硬件/实车操作仍另行授权。
- 实现证据：`src/imu_analyzer/events.py` 以初始静止窗口三轴中位数估计中心、对偏差幅值用 median + k×1.4826×MAD 估计门限，并以按真实经过时间梯形加权的实际时间窗短时 RMS 做触发/释放滞回。静止段缓慢更新中心，事件活动和释放确认期间冻结。CLI/GUI 提供基线窗口、MAD 系数、最低门限、RMS 窗口、释放比例/时长、最短事件时长和基线更新率参数；首窗口假定安静且不参与检测，阈值未按硬件校准。
- 集成证据：API、CLI 与 GUI 参数化工作流进入 IMU Analyzer PR #25；实时 head、CI 及合并状态以 GitHub 查询为准。
- 测试证据：`tests/test_events.py` 独立核对中位数、MAD 和阈值公式，覆盖多噪声水平、漂移、基线冻结、孤立尖峰抑制、相邻事件、不均匀时间轴及边界；CLI/GUI 见 `tests/test_events_cli.py`、`tests/test_events_gui.py`。 详见 `quality/evidence/m3-event-workflow-local.md`。
- 验收证据：无。
- 状态依据：可调 API/CLI/GUI 与合成参考测试已具备；真实环境噪声、温漂和误触发率未验收，不作设备通用或实测性能结论。 用户本次确认保持 IMPLEMENTED，原验收标准和实测缺口不变；独立核对见 `docs/M3_SOFTWARE_ACCEPTANCE.md`。

## REQ-IMU-020 有效振动触发与事件起止分割

- 需求状态：IMPLEMENTED
- 来源：`docs/REQUIREMENT_SOURCES.md`「振动检测、强度及分类」。
- 目标与范围：识别是否存在有效振动并自动确定事件起止，使用短时 RMS/峰值、滞回、持续时间及事件冻结基线。
- 验收标准：跨噪声、边界事件和相邻事件样本核对分割延迟、漏检、重复切分；不能用固定通用门限覆盖所有车辆/安装环境。
- 批准依据：2026-12-05 用户（项目验收主体）在当前 IMU 分析软件 ChatGPT 项目会话明确确认批准 M3 全阶段既有产品需求范围；具体实验阈值、分档、候选字段及真实设备性能目标不因阶段批准自动定案。
- 实施授权：用户 2026-12-05 独立授权 M3 自动持续研发；允许范围内设计、实现、测试、评审、修复与质量门禁后集成，详见 HANDOVER.md；该历史 M3 授权不自动扩展；本次 M4 软件范围由最新独立授权决定，真实硬件/实车操作仍另行授权。
- 实现证据：`detect_vibration_events` 对三轴偏差用实际时间戳短时 RMS，采用起始/释放门限和释放保持时间分割，在事件活动与确认期间冻结基线；首个静止窗口不参与搜索，录制末端事件有结束标记。CLI 与 GUI 按可选标定、动态分量、重采样及滤波后的分析链处理，同时保留 raw 起止波形。GUI 事件表显示特征、起止标记并可定位选区/游标。
- 集成证据：事件分割 API、CLI 与 GUI 已在 PR #25 同批提交；最终集成状态以 GitHub 实时记录为准。
- 测试证据：`tests/test_events.py` 覆盖多噪声、孤立尖峰、相邻事件合并/分离、不均匀时间轴和录制末端；CLI/GUI 见 `tests/test_events_cli.py`、`tests/test_events_gui.py`。 详见 `quality/evidence/m3-event-workflow-local.md`。
- 验收证据：无。
- 状态依据：可调实验检测器通过合成/参考测试；真实环境误报率、漏检率、分割延迟和适用范围未验证，不据模拟推导通用门限。 用户本次确认保持 IMPLEMENTED，原验收标准和实测缺口不变；独立核对见 `docs/M3_SOFTWARE_ACCEPTANCE.md`。

## REQ-IMU-021 动态振动强度分级

- 需求状态：IMPLEMENTED
- 来源：`docs/REQUIREMENT_SOURCES.md`「振动检测、强度及分类」「实验建议」。
- 目标与范围：定义相对动态振动强度，并与碰撞严重性/行为类别分开。历史实验候选峰值分档 mg：`[0,5)`、`[5,20)`、`[20,50)`、`[50,200)`、`[200,500)`、`>=500`；候选触发门限 10/20/50/100/200 mg。
- 验收标准：经传感器量程、安装位置和受控数据校准；标签含不确定度与数据范围，不把候选数值作为量产阈值。
- 批准依据：2026-12-05 用户（项目验收主体）在当前 IMU 分析软件 ChatGPT 项目会话明确确认批准 M3 全阶段既有产品需求范围；具体实验阈值、分档、候选字段及真实设备性能目标不因阶段批准自动定案。
- 实施授权：用户 2026-12-05 独立授权 M3 自动持续研发；允许范围内设计、实现、测试、评审、修复与质量门禁后集成，详见 HANDOVER.md；该历史 M3 授权不自动扩展；本次 M4 软件范围由最新独立授权决定，真实硬件/实车操作仍另行授权。
- 实现证据：API 接受调用方显式提供有序、连续的单位阈值区间；CLI `--event-intensity-bins` 与 GUI 可填写同一配置。报告分开记录峰值、等级、区间及不确定度。无分档时为 `unclassified`，不以历史 mg 候选值作默认；不确定度明确标为未估计。
- 集成证据：强度字段与事件 API/CLI/GUI 工作流同批提交到 PR #25；最终集成状态以 GitHub 实时记录为准。
- 测试证据：`tests/test_events_cli.py` 覆盖显式分档、未配置时未知、非法区间拒绝；GUI/API/CLI 分离强度与严重性/行为。 详见 `quality/evidence/m3-event-workflow-local.md`。
- 验收证据：未验收传感器量程、安装点或真实数据校准；强度等级仅在调用方显式配置分档时产生。
- 状态依据：实验软件能力和合成测试已交付；真实标定、不确定度估计及正式产品等级仍待实测。 用户本次确认保持 IMPLEMENTED，原验收标准和实测缺口不变；独立核对见 `docs/M3_SOFTWARE_ACCEPTANCE.md`。

## REQ-IMU-022 波形类型及规则分类

- 需求状态：IMPLEMENTED
- 来源：`docs/REQUIREMENT_SOURCES.md`「信号与分类」「振动检测、强度及分类」。
- 目标与范围：规则优先区分背景随机、轻微短时/持续振动、瞬态冲击、连续不规则冲击/疑似剐蹭、周期振动、持续随机振动、强烈冲击、低频晃动、未知/混合。
- 验收标准：用带标签的真实样本按时域/频域/时频/三轴/陀螺仪特征验证；未知类可返回 unknown；模拟器场景名称不当成真实类别准确率。
- 批准依据：2026-12-05 用户（项目验收主体）在当前 IMU 分析软件 ChatGPT 项目会话明确确认批准 M3 全阶段既有产品需求范围；具体实验阈值、分档、候选字段及真实设备性能目标不因阶段批准自动定案。
- 实施授权：用户 2026-12-05 独立授权 M3 自动持续研发；允许范围内设计、实现、测试、评审、修复与质量门禁后集成，详见 HANDOVER.md；该历史 M3 授权不自动扩展；本次 M4 软件范围由最新独立授权决定，真实硬件/实车操作仍另行授权。
- 实现证据：事件 API 对短时高峰因子波形（`short_transient_high_crest`）、长时主频集中的周期振动及持续非周期波形采用实验规则标签；歧义或不满足规则的事件返回 `unknown`。形态分类与行为推断分开，行为保持 unknown。
- 集成证据：形态规则结果随事件 API、CLI 与 GUI 工作流进入 PR #25；最终集成状态以 GitHub 实时记录为准。
- 测试证据：`tests/test_events.py` 以确定性合成周期信号验证周期规则；CLI/GUI 测试核对未知标签路径。 详见 `quality/evidence/m3-event-workflow-local.md`。
- 验收证据：无真实标签数据集；不以模拟信号声称真实分类准确率，规则不识别车辆碰撞。
- 状态依据：实验规则分类已实现并用合成信号验证；真实标注精度与场景适用性仍待实测。 用户本次确认保持 IMPLEMENTED，原验收标准和实测缺口不变；独立核对见 `docs/M3_SOFTWARE_ACCEPTANCE.md`。

## REQ-IMU-023 输出分离检测、强度、形态与行为

- 需求状态：VERIFIED
- 来源：`docs/SIGNAL_ANALYSIS.md`「信号与分类」、`docs/REQUIREMENT_SOURCES.md`「振动检测、强度及分类」。
- 目标与范围：分开输出事件有无、动态强度、波形类型、行为推断；轻微碰撞和正常关门可能相似；行为推断可为 unknown，不强制互斥标签。
- 验收标准：UI/CLI/API 不把一类输出冒充另一类；对未知/混合样本保留不确定性。
- 批准依据：2026-12-05 用户（项目验收主体）在当前 IMU 分析软件 ChatGPT 项目会话明确确认批准 M3 全阶段既有产品需求范围；具体实验阈值、分档、候选字段及真实设备性能目标不因阶段批准自动定案。
- 实施授权：用户 2026-12-05 独立授权 M3 自动持续研发；允许范围内设计、实现、测试、评审、修复与质量门禁后集成，详见 HANDOVER.md；该历史 M3 授权不自动扩展；本次 M4 软件范围由最新独立授权决定，真实硬件/实车操作仍另行授权。
- 实现证据：独立输出 detection、dynamic_intensity、waveform_type 和 behavior_inference；行为当前明确为 unknown/not_inferred，瞬态检测不会推导碰撞。CLI、GUI、API 保持字段分离。
- 集成证据：语义字段与事件报告随功能提交进入 PR #25；最终集成状态以 GitHub 实时记录为准。
- 测试证据：`tests/test_events_cli.py` 与 `tests/test_events_gui.py` 核对字段分离和未知值保留。 详见 `quality/evidence/m3-event-workflow-local.md`。
- 验收证据：2026-12-05 用户（项目验收主体）在当前 IMU 分析软件 ChatGPT 项目会话明确确认正式验收通过本项软件语义分离标准；依据 PR #26 合入的 `docs/M3_SOFTWARE_ACCEPTANCE.md#req-imu-023-完整标准判断`、PR #25 实现与现有 API/CLI/GUI 测试。四类字段独立、空事件列表语义及 unknown/not_inferred 保留；不代表行为模型已实现或真实混合/未知标注样本覆盖及识别准确率获验证。
- 状态依据：项目验收主体确认既有软件语义标准，故 VERIFIED；真实行为识别及实测样本边界仍保留。

## REQ-IMU-024 事件记录结构与模拟/实测验证集

- 需求状态：IMPLEMENTED
- 来源：`docs/REQUIREMENT_SOURCES.md`「振动检测、强度及分类」「事件结果候选字段」。
- 目标与范围：候选事件包含 ID、起止/持续时间、波形类型、强度、疑似行为、Peak/RMS、峰值因子、主频/主轴、可空置信度、原始波形和参数。新增的连续不规则剐蹭示意及强烈冲击模拟只能作为实验条件，须与 M1 已验收六类区分。
- 验收标准：事件能回溯原始信号和算法版本；模拟和实测分层存储；数据缺失或未知分类可见。
- 批准依据：2026-12-05 用户（项目验收主体）在当前 IMU 分析软件 ChatGPT 项目会话明确确认批准 M3 全阶段既有产品需求范围；具体实验阈值、分档、候选字段及真实设备性能目标不因阶段批准自动定案。
- 实施授权：原 M3 授权继续有效；2026-12-05 用户（项目验收主体）在当前 IMU 分析软件 ChatGPT 项目会话明确确认允许与 M4 同批完善数据来源分类、构建版本和事件追溯缺口，不授权额外真实硬件/实车操作、M5 行为模型或未授权数据公开。
- 验收证据：独立核对见 `docs/M3_SOFTWARE_ACCEPTANCE.md`；raw 事件切片、来源指纹及算法参数已有证据，但缺可审计 measured 来源、精确构建提交追溯及完整原始录制/标签关联；真实测量与标注集缺失。用户确认保持 IMPLEMENTED，原标准不变。
- 状态依据：保持 IMPLEMENTED；本切片已补软件来源/构建/温度追溯字段，但没有 measured 真实设备样本、独立来源审计或人工标签数据。事件到原始录制由事件时间区间及 raw 切片、完整录制指纹关联；本地数据层尚无独立标签库。真实样本缺口不自动验收。
- 实现证据：事件记录包含 ID、起止索引/时间、时长、Peak、RMS、crest factor、均匀时间轴可得的主频、主轴、强度等级/范围、波形规则、独立行为未知字段、算法参数、raw 起止波形、来源和规范化 SHA-256。M4 provider 批次追加对来源声明/核验依据、独立温度时间轴、每批时钟元数据及 gap 类型保留；连续录制 sidecar 指向带 SHA-256 的逐批 JSONL capture log（导入端只报告文件存在，不冒称已核对哈希）；IIO sidecar 额外写入规范化 scan layout JSON 与 SHA-256。命令行采集接受操作者来源声明及核验依据并原样保存；声明不改变来源类别，IIO/TCP 仍为 unspecified，fake/虚拟源仍为 simulated。连续录制开始时只快照一次 `report_metadata`，并由该次采集产生的所有事件窗口复用同一软件/构建元数据；事件文件继承 provider 传入的 source classification basis，包含自定义来源。构建身份无法确认时标 unknown。捕获日志存在不代表已核对哈希，记录的核验依据不构成独立审计。真实 measured 来源与标签关联仍缺。
- 集成证据：CLI JSON 报告、GUI 分析报告和事件列表随 PR #25 集成；来源/构建/温度追溯及 provider gap/clock 追溯随 PR #30（merge `d85e50d92d8e7ede5734658bb16cf32e7e41cd00`）集成；连续录制 capture-log 随 PR #31 集成；IIO event window 与 layout hash 随 PR #33（head `f0813b7d669ebf3e706b6a8e6631b4795f05bdec`，merge `ed0e866ea72056fbcb35b587430e0953c32f1351`）集成。CLI 来源声明透传和连续/事件 sidecar 构建元数据由 PR #34 覆盖；CI、评审、合并状态以该 PR 实时记录为准。
- 测试证据：既有 `tests/test_events.py`、`tests/test_events_cli.py`、`tests/test_events_gui.py`、`tests/test_providers.py` 和 `tests/test_streaming.py` 覆盖来源分类、sidecar、指纹、温度/时钟/gap 及 capture-log；`tests/test_event_capture.py` 核对 CLI 来源声明与核验依据透传、事件分类依据保留、采集只取一次构建元数据快照且连续/事件输出一致。当前代码完整本地回归 177 passed，Ruff 与 `git diff --check` 通过；MAEF 0.2.3 requirement check 为 43 项 VALID、0 issues、exit 0。真实来源审计和 measured/标签样本仍无证据。
- 验收证据：独立核对见 `docs/M3_SOFTWARE_ACCEPTANCE.md`；软件追溯覆盖有所补齐，但缺可审计 measured 来源、真实测量及人工标签集。用户确认保持 IMPLEMENTED，原标准不变。
- 状态依据：保持 IMPLEMENTED；软件记录不冒充来源审计、真实采集或正式验收；事件记录到原始录制由时间区间、raw 切片及指纹关联，本地仍无独立标签库。真实样本缺口不自动验收。
## M4：真实传感器接入与实时录制（025–028 软件研发已批准，硬件实测另行授权）


## REQ-IMU-025 Provider 接入 IIO、TCP 与 ASM330 类设备

- 需求状态：IMPLEMENTED
- 来源：`docs/ARCHITECTURE.md` Providers、`docs/ROADMAP.md` M4、`docs/REQUIREMENT_SOURCES.md`「数据来源、采集、存储」。
- 目标与范围：通过 Provider 接入 Linux IIO buffer、TCP 远程源和实际传感器，优先验证 ASM330 系列；接口不与单一芯片绑定。
- 验收标准：以实际设备/驱动验证数据、单位、时间戳、配置及错误；模拟/CSV provider 与硬件 provider 能并存。
- 批准依据：2026-12-05 用户（项目验收主体）在当前 IMU 分析软件 ChatGPT 项目会话明确确认批准 M4 全阶段软件研发范围；历史候选采样率、量程、缓存长度等不自动定案。
- 实施授权：用户 2026-12-05 独立授权 M4 软件设计、实现、模拟/fake provider、虚拟 IIO、TCP 回环、测试、评审和普通 PR 通过门禁后集成；真实设备连接、配置写入、采集、实车操作及实测验收须按实际环境另行授权。详见 HANDOVER.md。
- 实现证据：PR #30 提供 `Provider` 生命周期协议、独立 ACC/GYRO/温度 `ProviderBatch`、requested/effective 配置及其状态、显式 gap（批次缺号不伪报样本数）、`RecordingAssembler` 与 IIO scan 解码器。当前 IIO 软件切片支持虚拟 fixture 及 `capture-iio DEVICE LAYOUT OUTPUT` 显式只读 buffer 读取；layout JSON 可定义 scan 解码、单位和缩放。新增 `capture-sysfs PROFILE OUTPUT` 仅轮询配置文件显式列出的 raw 属性，可只读读取 scale/offset 和操作者列出的配置属性，不发现设备、不打开或启用 buffer、不写 sysfs；每轴保存原始/换算值及 CLOCK_MONOTONIC 主机读取起止/耗时，ACC/GYRO/TEMP 时间分别记录，失败轴形成 gap 而不伪造样本。sysfs 来源固定为 `unspecified`，因为路径本身不能独立证明芯片/来源；无设备时间戳/序号时无法测出硬件丢样或重复。此为软件能力，尚未在 ASM330LHH 目标环境运行。设备发现及 scan layout 校验仍未实现；现有 buffer 读取调用方提供设备路径和 layout，且 buffer 须由外部预先启用。虚拟 IIO fixture 始终标为 simulated。frame 限 65,536 bytes、批次读上限 1 MiB、`frames_per_batch` 限 1–256；ACC/GYRO 三轴单位须一致，温度通道须声明为已换算的 `degC`。
- 集成证据：provider 核心由 PR #30（merge `d85e50d92d8e7ede5734658bb16cf32e7e41cd00`）集成；TCP/连续录制切片由 PR #31 集成；只读 IIO provider、虚拟 IIO 与事件采集由 PR #33（head `f0813b7d669ebf3e706b6a8e6631b4795f05bdec`，merge `ed0e866ea72056fbcb35b587430e0953c32f1351`）集成；来源声明、核验依据及构建追溯由 PR #34（head `edb43407ba64e89b117062e4a7ae243f648879f4`，merge `f90d52572b8e5e436b43eccae615a144921b1730`）集成。
- 测试证据：`tests/test_providers.py` 覆盖独立时钟、IIO binary scan 物理缩放、配置 unknown、gap、批次元数据、CSV 往返及错误拒绝；OS pipe 回归核验只读非阻塞 flags、EAGAIN 后部分 scan 保留及超限帧拒绝。新增 `tests/test_sysfs_provider.py` 验证显式 sysfs 映射、原始/换算样本、只读配置读回与 requested/effective 并存、读取耗时/主机时间、失败轴 gap、来源保持 unspecified 及 CLI CSV/sidecar/capture-log 输出，并拒绝 NaN/±Inf 观测配置。`tests/test_event_capture.py` 覆盖虚拟 IIO CLI、来源分类、layout sidecar JSON/hash 及本批 source/build provenance。PR #34 最终 head 的既有全量回归为 177 项通过；本批仅运行 sysfs、provider、streaming 相关 32 项，没有重复全量回归。上述均属软件验证，不构成设备或网络部署验收。
- 验收证据：本次独立需求核对建议仅确认已有软件交付范围，不构成正式验收或真实设备验收；见 `docs/M4_SOFTWARE_ACCEPTANCE.md`。PR #34 精确 head CI run `47531440034` 的 Python 3.11/3.12 均 SUCCESS，独立评审无阻断；本地 177 项回归复用既有记录。
- 状态依据：维持 IMPLEMENTED：既有 IIO/TCP 实现已集成；本分支 sysfs 轮询切片只有在通过 PR 门禁并集成后才计入正式集成证据。状态不表示 ASM330 或任一真实设备已验收。目标硬件访问缺失，未读取/验证真实驱动 sysfs layout、实际 ODR/采样质量或来源；设备发现、scan layout 自动校验及来源独立审计仍为明确缺口，原真实设备验收标准不变。硬件实验进展见 `docs/M4_HW01_ASM330LHH.md`。


## REQ-IMU-026 连续流、断连恢复和实时录制

- 需求状态：IMPLEMENTED
- 来源：`docs/ROADMAP.md` M4、`docs/REQUIREMENT_SOURCES.md`「数据来源、采集、存储」「界面与操作」。
- 目标与范围：连续采集、连接中断/恢复、事件触发录制、采集配置、实时/离线复用核心分析；明确丢包和数据缺口。
- 验收标准：断连恢复、时间戳连续性、取消、数据完整性和资源边界均在真实流源测试。
- 批准依据：2026-12-05 用户（项目验收主体）在当前 IMU 分析软件 ChatGPT 项目会话明确确认批准 M4 全阶段软件研发范围；历史候选采样率、量程、缓存长度等不自动定案。
- 实施授权：用户 2026-12-05 独立授权 M4 软件设计、实现、模拟/fake provider、虚拟 IIO、TCP 回环、测试、评审和普通 PR 通过门禁后集成；真实设备连接、配置写入、采集、实车操作及实测验收须按实际环境另行授权。详见 HANDOVER.md。
- 实现证据：PR #31 增加 `capture-tcp HOST PORT OUTPUT`、可配置连接/读取超时与有限重连、逐批增量 CSV + sidecar/capture-log 写入；EOF 和传输 reset 显式记录并尝试恢复，远端序号缺失显式记录，恢复后继续录制。CLI 要求时长/批次上限，或显式 `--unbounded` 并提示存储可持续增长；Ctrl-C 可结束采集。本批有界事件缓存与阈值触发 CSV 窗口现可用于 TCP 和 IIO CLI；配置原始轴绝对峰值、释放滞回、前/后窗口及批次数/样本数/估算字节上限。事件批次接收单调时间在 provider read 返回后立即采样，再执行主录制写盘。窗口保存完整 provider 批次，不裁剪传感器时间戳；元数据标明请求/实际覆盖、截断及资源限制。GUI 增加 TCP 实时采集、工作线程、停止操作和最近 10 秒原始波形显示，事件窗口可选配置原始阈值、前/后秒数及 ACC/GYRO source；完成后回读主 CSV 并显示独立事件文件列表。连接/读超时为默认停止延迟边界。尚无真实设备长流、实测取消延迟/资源门槛或目标速率完整性验收。
- 集成证据：基础连续流随 PR #31 集成；有界事件触发窗口、Linux IIO 入口及 GUI 实时 TCP 事件捕获随 PR #33 集成；来源和 build metadata 随 PR #34（head `edb43407ba64e89b117062e4a7ae243f648879f4`，merge `f90d52572b8e5e436b43eccae615a144921b1730`）集成。真实流源验收未完成。
- 测试证据：`tests/test_tcp_provider.py`、`tests/test_streaming.py` 验证 loopback EOF/reset 重连、显式批次 gap、超时、CLI 输出和开环录制选择、限制批次/取消停止、完整/中断文件、分块哈希、大日志低内存路径、不同传感器时间戳及不覆盖现有文件；`tests/test_event_capture.py` 覆盖触发迟滞、前后批次窗口、独立时钟/gap 保留、提前结束、资源上限、拒绝超大批次、事件 CSV/sidecar 及来源/构建元数据；GUI 测试核对各自 sensor clock 波形、可选事件参数传入 bounded recorder 及界面启用状态。PR #34 最终 head 的既有全量软件回归为 177 项通过。仅软件 fake/回环验证，不能替代真实流源验收。
- 验收证据：本次独立需求核对建议仅确认连续 TCP 接入/GUI 实时呈现/限量录制/有限重连的已集成软件范围；真实流源条件下的验收未完成，见 `docs/M4_SOFTWARE_ACCEPTANCE.md`。PR #34 CI run `47531440034` 的 3.11/3.12 均 SUCCESS；独立评审无阻断；复用已有 177 项回归记录。
- 状态依据：升为 IMPLEMENTED 是因为 CLI/GUI 连续采集、有限重连、增量录制、中断/gap 标记、停止与资源边界均有代码、回归及集成证据。不得以 loopback/fake 结果替代真实设备/流源验收；原要求的真实时间戳连续性、数据完整性、取消延迟及资源门槛不变。


## REQ-IMU-027 事件前后缓存与触发式录制

- 需求状态：IMPLEMENTED
- 来源：`docs/REQUIREMENT_SOURCES.md`「数据来源、采集、存储」「采样实验建议」。
- 目标与范围：连续环形缓冲保留事件前后数据；历史建议为事件前 2 秒、后 3 秒，不能假设芯片 FIFO 容量足够。
- 验收标准：在目标 ODR/通道数下验证缓冲覆盖、触发延迟、溢出及写盘完整性；原始时钟不被截断/伪造。
- 批准依据：2026-12-05 用户（项目验收主体）在当前 IMU 分析软件 ChatGPT 项目会话明确确认批准 M4 全阶段软件研发范围；历史候选采样率、量程、缓存长度等不自动定案。
- 实施授权：用户 2026-12-05 独立授权 M4 软件设计、实现、模拟/fake provider、虚拟 IIO、TCP 回环、测试、评审和普通 PR 通过门禁后集成；真实设备连接、配置写入、采集、实车操作及实测验收须按实际环境另行授权。详见 HANDOVER.md。
- 实现证据：有界接收时钟 ring buffer 保存完整独立 ACC/GYRO/温度 provider 批次，并以 caller-supplied raw-axis peak threshold/hysteresis 触发窗口；TCP 和 IIO CLI 使用现有 CSV/JSON sidecar/capture-log 格式，IIO event 文件保留规范化 layout/hash。GUI TCP capture 可选设置 ACC/GYRO threshold 和前/后窗口，运行期间锁定配置，并分别呈现关闭、未触发或已保存事件文件。边界批次完整保留并标记实际覆盖、截断及资源限制；不补造样本、改 sensor clock 或推断行为。默认窗口不采纳历史 2/3 秒候选。目标 ODR 下的缓冲覆盖/触发延迟/溢出仍待目标硬件实测。
- 集成证据：TCP 事件触发随 PR #31 集成；Linux IIO 与 GUI event-window 扩展随 PR #33 集成；来源和构建元数据追溯随 PR #34（head `edb43407ba64e89b117062e4a7ae243f648879f4`，merge `f90d52572b8e5e436b43eccae615a144921b1730`）集成。目标 ODR 下硬件覆盖仍待实测。
- 测试证据：`tests/test_event_capture.py` 验证 TCP 与 IIO CLI 的前后窗触发和事件落盘、IIO layout JSON/hash 保留、独立 sensor clocks/gaps、预历史不足、流结束截断、资源限制、滞回和错误诊断；`tests/test_events_gui.py` 覆盖 GUI 参数传递、运行时锁定和禁用/未触发结果区分。fake provider 始终为 simulated。
- 验收证据：本次独立需求核对建议仅确认已有 software ring-buffer、触发滞回、前后窗口写盘和边界/资源诊断实现范围，见 `docs/M4_SOFTWARE_ACCEPTANCE.md`。PR #34 CI run `47531440034` 的 3.11/3.12 均 SUCCESS，独立评审无阻断；复用 177 项回归记录。
- 状态依据：升为 IMPLEMENTED 是因为 TCP/IIO CLI 和 GUI TCP 工作流已有实现、集成和测试证据。实际 ODR/通道数下的覆盖时长、溢出、触发延迟和写盘完整性仍需授权后的目标硬件验证，不能据此标为 VERIFIED。


## REQ-IMU-028 采样率、量程、带宽与 FIFO 配置验证

- 需求状态：APPROVED
- 来源：`docs/REQUIREMENT_SOURCES.md`「采样实验建议」、`docs/SIGNAL_ANALYSIS.md` M4。
- 目标与范围：实际区分 ODR、内部滤波有效带宽和 FIFO 容量；候选 ACC 833/1667 Hz、±2/4g（高冲击候选±8/16g），GYRO 416/833 Hz、±250°/s；必须按具体型号/驱动验证。
- 验收标准：记录配置值与实际输出频响/时钟；超 Nyquist/带宽的分析显式裁剪；高冲击和正常范围安全分开实验。
- 批准依据：2026-12-05 用户（项目验收主体）在当前 IMU 分析软件 ChatGPT 项目会话明确确认批准 M4 全阶段软件研发范围；历史候选采样率、量程、缓存长度等不自动定案。
- 实施授权：用户 2026-12-05 独立授权 M4 软件设计、实现、模拟/fake provider、虚拟 IIO、TCP 回环、测试、评审和普通 PR 通过门禁后集成；真实设备连接、配置写入、采集、实车操作及实测验收须按实际环境另行授权。详见 HANDOVER.md。
- 实现证据：provider 配置合同区分 requested/effective/status；`capture-iio --request-config NAME=VALUE[:UNIT]`只记录请求，不写硬件，IIO provider 对有效值统一保留 unknown。新增 sysfs provider 可以在显式 profile 中只读观察有效 scale/offset 和其他配置属性，并与 requested 值并存；不会自动发现属性或推导未读取的有效量程/带宽/FIFO，也不配置设备。目标 ASM330LHH profile、实际 ODR/scale/bandwidth/FIFO、输出频响与 Nyquist/带宽裁剪行为仍需实际设备/驱动核验，未宣称完成配置验证。
- 集成证据：requested/effective provider 合同随 PR #30 集成；IIO `--request-config` sidecar 保留 requested 值而 effective 为 unknown，随 PR #33（head `f0813b7d669ebf3e706b6a8e6631b4795f05bdec`，merge `ed0e866ea72056fbcb35b587430e0953c32f1351`）集成。目标型号 ODR、scale、带宽、FIFO 和频响仍未实测。
- 测试证据：软件测试核验 requested 值记录、effective unknown、未写入设备配置和单位/layout traceability；没有实际设备配置或频响测试。
- 验收证据：无。
- 状态依据：维持 APPROVED；本分支的软件只读属性观察实现尚待 PR 集成和代码评审。原验收还要求实际配置与输出频响/时钟核验，不能由夹具或 CI 替代。目标设备及实测证据缺失；原硬件/真实流验收标准不变。试验状态见 `docs/M4_HW01_ASM330LHH.md`。


## REQ-IMU-029 低功耗、休眠唤醒和中断保留

- 需求状态：PROPOSED
- 来源：`docs/REQUIREMENT_SOURCES.md`「真实行为识别、数据集及实车验证」「后续扩展候选」。
- 目标与范围：分别验证停车休眠、传感器/MCU 中断、IRQ 唤醒、事件前数据保留及高功耗分析阶段；避免被唤醒后才开始采样而丢失事件。
- 验收标准：在目标整车功耗/唤醒延迟预算下测量漏事件与能耗，记录传感器内部 FIFO/中断限制。
- 批准依据：无；M4/M6 候选设计。
- 实施授权：本次 M4 软件授权覆盖 025–028 的采集、缓存和恢复；本项跨 M4/M6 的低功耗、整车休眠唤醒、IRQ/功耗专项仍为候选，实际硬件和 M6 实施须另行授权。
- 实现证据：未实现低功耗采集/唤醒。
- 集成证据：无。
- 测试证据：无硬件电流或唤醒实验。
- 验收证据：无。
- 状态依据：保留 PROPOSED；不阻塞 025–028 软件研发，不将普通事件前后缓存等同整车休眠唤醒验收。

## M5：标注数据和真实行为识别（候选，未获实施授权）


## REQ-IMU-030 人工标注数据集与版本管理

- 需求状态：APPROVED
- 来源：`docs/ROADMAP.md` M5、`docs/REQUIREMENT_SOURCES.md`「真实行为识别、数据集及实车验证」。
- 目标与范围：交付 M5-A 离线数据集、人工标注和不可变版本管理，以及 M5-B 确定性事件级离线检测评估。以显式路径引用已有 CSV/JSON 录制，复用严格读取、sidecar、规范化 fingerprint、来源追溯和 `robust_noise_gate_v1` 事件检测；提供版本化 JSON manifest、JSONL 标注、离线 CLI 和可追溯 JSON/文本评估报告。完整需求与实现契约见 `docs/architecture/REQ_IMU_030_DATASET_EVALUATION.md`。
- 标签定义：`impact` 仅表示有独立观察依据的瞬态冲击，不推断车辆碰撞；排除仅由波形推断的碰撞。`scrape_or_sustained_contact` 要求独立依据确认接触/摩擦，排除来源不明的持续振动。`normal_vehicle_operation` 要求独立观察确认正常操作，排除仅凭波形推断操作。`environmental_or_road_vibration` 要求独立依据确认环境/路面来源，排除无法定位来源的振动。`no_event` 只表示标注者完整审核的闭区间内没有目标事件，未检查空白不得填为 no_event。`unknown` 表示无法可靠确定类别、来源或时间，不得转换为正常或负样本。各标签的机器可读 includes/excludes 定义固化于 taxonomy `imu_behavior_v1`。标注状态独立于标签，至少支持 `unlabeled`、`reviewed`、`disputed`、`unjudgeable`；这些非有效已确认记录不得自动并入正例或负例。
- 目标与边界：每个录制样本记录来源类型及其依据、原始文件相对路径与 SHA-256、sidecar 摘要、规范化 recording fingerprint、采集/传感器/安装上下文（缺失显式为 unknown）、标签定义版本、人工标注者可选 pseudonym、依据、状态、有效审核窗口及修订原因。有效审核范围由人工明确标记；窗口外不视为无事件。对未标注、unknown、争议及不可判断的区间从可评分时长中排除并给出原因。
- M5-B 评估：只评估确定性事件检测，不做行为分类。匹配区间采用现有事件报告的秒制 `start_time_s`/`end_time_s`；两端作为记录边界，持续时长按 `end-start`。匹配规则版本 `event_window_match_v1` 固定为：时间容差每侧 0.05 秒，匹配候选对按容差扩展区间的 IoU ≥ 0.25 入图；在候选图上先最大化一对一匹配数，再最大化 IoU 总和，完全并列按稳定的样本、人工标签及检测事件 ID 排序。零时长窗口按同一容差扩展后计算。每个检测最多匹配一个人工事件；已匹配人工事件的其余候选检测记为 duplicate-trigger FP，且仍计入总 FP；无候选人工事件的检测记为 FP。原始起止偏差另行报告，不用容差修正其数值。评估前冻结算法参数和匹配规则版本，不得事后为提升分数调阈值。
- 有效时长：只累计人工明确标为 `reviewed` 且具有可评分标签的审核窗口并扣除显式排除窗口；只有 `no_event` 标签区间能提供确认负例覆盖。窗口外、unknown、disputed、unlabeled 和 unjudgeable 区间不进入负例时长。审核窗口需落在录制的加速度时间范围内，标签窗口必须完全属于有效审核窗口；否则拒绝该版本或把显式排除范围记为不可评分，不能默认为无事件。误报率以可评分审核时长折算为每小时，分母为零返回 N/A。
- 评估指标：事件级 TP/FP/FN、Precision/Recall/F1、重复触发数、每小时误报率、匹配事件起止时间偏差（有符号及绝对值中位数/P95）、各标签检出表现、可评分/排除时长及未匹配/歧义数。分母为零或无可比事件时返回 N/A；无合法人工标签时明确返回未评估状态，不伪造零错误。
- 数据与隐私：数据集版本不可变；修订生成新版本，保存父版本、变更原因和前后摘要。输入录制、sidecar 与历史版本均只读，不覆盖已有目标；新版本目录原子发布且目标已存在时失败。默认不复制 VIN、车牌、精确位置、个人身份或无关敏感 metadata。路径必须相对显式 source root，拒绝绝对路径、越界路径、符号链接逃逸及未支持 schema。SHA-256 只证明字节一致性，不证明授权、真实性或采集来源。
- 来源分层：`simulated`、`measured`、`unspecified` 独立报告，不合并成真实准确率。measured 仍须记录来源声明和核验依据；哈希不替代核验。允许明确标记的合成样本及已授权数据验证软件；真实标注数据可后补，但没有真实人工标注数据时不得宣称真实产品性能、碰撞识别准确率或整个 M5 阶段验收完成。
- 非目标：REQ-031/032 行为分类、训练或推理服务，真实碰撞识别准确率目标，云数据库、云服务、账号、多用户服务、模型平台、真实硬件/实车操作及 M6。原“GUI 新模块”边界依用户 2026-12-20《IMU Analyzer 人工标注与评估可视化持续研发授权》修订：允许在现有 IMU Analyzer 桌面应用内增加离线数据集浏览、人工标注、版本管理、完整性验证及事件评估工作流；不得建设独立应用。
- 验收标准：旧 CSV/JSON 录制格式可读且源文件字节不变；数据集及标注 schema 严格拒绝未知版本/字段、重复 JSON 键、非有限数字和非法路径；修订可追溯且历史不可变；状态/标签/有效窗口语义正确；以独立手算 oracle 覆盖最大基数优先的一对一全局匹配、IoU/容差边界、并列稳定性、重复触发、多对多、零时长、未知/争议/未标注、空数据和零分母；任一源文件/sidecar/fingerprint/标注/算法配置变化都不能静默复用旧报告；来源分层、隐私过滤和可评分时长可复算；CLI 示例可运行并产生机器可读及可读报告。另提供固定种子、单命令合成 Demo，端到端覆盖检出、漏检、误报、重复触发、边界偏差、未审核排除、有效时长、来源分层、源文件及不可变数据集完整性；独立 oracle 不复用生产私有匹配函数。GUI 在现有 PySide6/pyqtgraph MainWindow 内分批提供：（1）选择/新建/打开数据集工作目录与独立来源目录，浏览样本、版本 ZIP、父哈希链、完整性状态和历史/当前标注；引用原波形和 ACC 时间选区，能输入精确时间、标签、契约状态、pseudonym、依据、supersedes 与修订原因，并以原 API 追加不可变版本；标注模式隐藏检测结果，未审核空白单独显示且不产生 no_event。（2）后台完整性验证、原检测器与确定性评估；在评估模式展示人工标注/检测窗口、覆盖、TP/FP/FN/重复/范围外、指标、偏差及 simulated/measured/unspecified 分层，可定位波形并独占创建 JSON 报告；零分母显示 N/A。GUI 与 CLI 共用底层数据契约/验证/检测/评估实现。耗时工作不阻塞 GUI，旧任务不能污染新选择；版本写入检查父哈希并拒绝来源变化、分叉、并发冲突和既有目标，不覆盖来源或历史版本。提供桌面可运行流程及有效 GUI 验证证据。离屏自动测试不宣称原生对话框/目标平台已验收。模拟和软件通过不等于实测性能验收。
- 批准依据：用户在 2026-12-20 提交的《IMU Analyzer REQ-IMU-030 持续研发与 MAEF V0.4 真实项目试用》明确批准 REQ-IMU-030 的 M5-A/M5-B 范围及完整软件研发，并批准使用合成/已授权数据验证软件。
- Demo 补充实施授权：用户在《IMU Analyzer REQ-IMU-030 完整评估 Demo 持续研发授权》中批准固定种子合成评估 Demo、完整 CLI、独立预期 oracle、测试/评审/文档及本条和当前交接校正；允许产品 PR 在既有门禁满足后自动合并。明确排除 REQ-031/032、M6、真实硬件/实车、GUI、UIM 及正式 MAEF 升级。
- 桌面工作流实施授权：用户在《IMU Analyzer 人工标注与评估可视化持续研发授权》中批准将 REQ-030 的 GUI 非目标修订为现有桌面应用内的离线数据集/人工标注/验证/评估能力，并连续实施两批：数据集浏览与人工标注；完整性验证与事件评估展示。批次间无需再次授权。继续排除 REQ-031/032、模型训练、M6、真实硬件/车辆、UIM、独立应用和正式 MAEF 升级；真实数据仅作必要准备，不据模拟结果声明真实性能。
- 整体 UI 视觉与实施授权：用户于 2026-12-18 确认以 [`docs/design/ui/imu-analyzer-ui-reference.png`](design/ui/ui-guideline.md) 为正式视觉基准，批准在现有 PySide6/pyqtgraph MainWindow 内连续进行五批增量重构：设计资料/主题和主窗口骨架；ACC/GYRO 双波形及现有实时采集页；历史/分析/频谱/时间轴；REQ-030 数据集/标注/评估迁移；联调、响应式布局、视觉回归和说明。允许相关测试、缺陷修复、独立评审、产品 PR 及满足现行门禁后自动合并，无需批次间再次审批。采用原图中的深色工业层级、左导航、紧凑顶栏、ACC/GYRO 分区波形、属性检查栏、底部时间/事件工作区和状态栏；原图演示数值不作为默认设置或设备/性能事实。
- 整体 UI 实施边界：只重组和呈现当前已存在的软件能力；复用 PySide6、pyqtgraph、采集线程、分析算法、数据集 API、数据契约和评估器。不可改变数据格式、时间基准、检测器参数或匹配规则；保持 ACC/GYRO 时间戳各自来源。`simulated`、`measured`、`unspecified` 及未知值真实呈现；算法输出不能成为人工真值，标注模式默认隐藏算法叠加。REQ-031/032、训练、M6、硬件/车辆、GUI 新平台、数据库和 MAEF 框架变更仍在授权之外。
- 整体 UI 验收补充：五个页面均须由实际程序呈现和可用；运行真实桌面截图按正式原图检查结构比例、色彩、字体层次、工程单位、时间刻度、可读性及状态提示。在 1280×720、1366×768、1920×1080 验证控件可达、无裁切/遮挡及波形可读；窄屏可折叠导航/属性面板。验证 ACC/GYRO 独立时间轴、双样本切换、缩放/平移、时间选区、事件定位、标注修订、后台评估和报告导出。离屏测试与 GUI 功能测试不能替代真实桌面视觉对照。详细规则见 [`docs/design/ui/ui-guideline.md`](design/ui/ui-guideline.md)。
- 实现证据：M5-A/M5-B 核心能力包含版本化只读来源 ZIP 数据集、追加标注、审核状态/窗口、来源与哈希追溯、确定性事件评估及 JSON/文本报告；核心位于 `src/imu_analyzer/dataset.py`、`src/imu_analyzer/dataset_cli.py`。完整合成 Demo 与独立复算入口位于 `scripts/demo_req_imu_030.py`，步骤和预期结果见 README。GUI 批次一新增公开只读快照 API、目录/父哈希链及安全追加协调器 `src/imu_analyzer/dataset_workspace.py`，并由 `src/imu_analyzer/dataset_ui.py` 接入现有 `MainWindow` 的可折叠停靠区；源文件仍由现有 recording loader 加载，标注仍调用原 `add_annotation` 数据契约。
- 集成证据：核心数据集/评估能力由 PR #55 集成，merge SHA `bd1d49253a6850f4beca5acb66407ed3410abbfc`。桌面批次一由 PR #57 集成，merge SHA `3c036542f2241ac7ce47b62a5c258f61d25d94f3`；批次二事件评估页的 PR/merge SHA/CI 以 GitHub 实时状态为准并在同一交付证据更新。
- 测试证据：PR #55 的 `tests/test_dataset.py` 15 项通过、seeded simulator CLI 流程通过；PR head `3db62e1409566196e518e40918d289f189e019d0` 的 CI run `50236890800` 和 merge push run `50237116193` 的 Python 3.11/3.12 均成功。Demo 定向回归 `tests/test_dataset.py tests/test_req_imu_030_demo.py`：17 passed；Demo 独立 oracle 与端到端 CLI 均通过。PR #57 head `813a7572c9028c43d1fbec6e521f4d77df2734a0` 的 Python 3.11/3.12 CI run `50254239260` 均 SUCCESS，独立技术复评 PASS。批次二最终本地全量回归：398 passed、43 subtests passed；离屏端到端 GUI/CLI 对照和显示交互测试通过，Ruff 检查通过；MAEF 0.3.29 `requirement check` 对注册表为 VALID/exit 0。模拟/离屏证据不构成真实性能或原生桌面验收。
- 验收证据：无；项目正式产品验收尚未完成。
- 状态依据：需求保持 `APPROVED`；M5-A/M5-B 软件已实现并集成，当前合成 Demo 有定向测试证据。合并、CI、独立技术复评和 MAEF 校验均不等于正式产品验收，不将此需求升级为 `VERIFIED`。


## REQ-IMU-031 轻微碰撞/剐蹭与正常操作行为分类

- 需求状态：PROPOSED
- 来源：原产品目标与 `docs/REQUIREMENT_SOURCES.md`「振动检测、强度及分类」「真实行为识别、数据集及实车验证」。
- 目标与范围：研究停车低速追尾/侧撞/倒车接触、剐蹭，与车门/后备箱关闭、人员上下车、车辆推动/拖车、附近车辆、风雨、施工、空调/电机、道路振动的区分；未知和不可观测接触可保留 unknown。
- 验收标准：定义可检测范围和标签；不同安装位置/刚柔结构传递效应纳入评估；不声称单个 IMU 覆盖所有局部碰撞。
- 批准依据：产品愿景已记录；该 M5 行为识别范围尚未单独批准。
- 实施授权：M5 未授权，需单独批准。
- 实现证据：未实现行为识别；M1 的冲击模拟不等于碰撞分类。
- 集成证据：无。
- 测试证据：无真实标注/分类测试。
- 验收证据：无。
- 状态依据：愿景候选，未获实施授权。


## REQ-IMU-032 分类器训练和模型版本

- 需求状态：PROPOSED
- 来源：`docs/ROADMAP.md` M5、`docs/REQUIREMENT_SOURCES.md`「真实行为识别、数据集及实车验证」。
- 目标与范围：规则引擎先作为基线，之后按证据比较决策树/随机森林等模型；管理训练数据、模型版本、输入特征和导出；不提前引入深度学习。
- 验收标准：可复现训练/评估；模型、特征、标签及阈值版本可追溯；不泄漏训练车辆/批次到测试。
- 批准依据：无；M5 候选设计。
- 实施授权：M5 未授权。
- 实现证据：无模型训练或导出功能。
- 集成证据：无。
- 测试证据：无。
- 验收证据：无。
- 状态依据：PROPOSED。


## REQ-IMU-033 真实数据评估与性能目标

- 需求状态：PROPOSED
- 来源：`docs/REQUIREMENT_SOURCES.md`「真实行为识别、数据集及实车验证」。
- 目标与范围：按车辆/采集批次隔离训练与测试；报告混淆矩阵、召回率、误报率、unknown、误报/漏报案例，并明确统计口径。
- 验收标准：足量且独立的真实数据、预先约定场景/置信区间/判定目标；模拟准确率不得作为实车准确率证据。
- 批准依据：无。历史候选目标（召回≥95%、正常关门误报≤1%、停车误报≤1次/车/周、识别延迟≤500ms、事件数据完整性100%、功耗服从整车预算）都未经批准、口径和样本量未定义。
- 实施授权：M5 未授权。
- 实现证据：无真实行为性能评估。
- 集成证据：无。
- 测试证据：没有符合上述隔离策略的真实测试集。
- 验收证据：无。
- 状态依据：保留目标候选，禁止将其作为现有承诺。


## REQ-IMU-034 事件与分析报告导出

- 需求状态：PROPOSED
- 来源：`docs/REQUIREMENT_SOURCES.md`「界面与操作」、`docs/ROADMAP.md` M5。
- 目标与范围：生成包含事件列表、波形、统计、识别结果、参数及数据来源的报告；原始波形和派生结论可区分。
- 验收标准：报告可复核回原始数据与模型/参数版本；unknown 与置信度缺失如实呈现。
- 批准依据：无；报告优先级存在历史讨论差异（曾建议较早提供，正式路线列 M5），当前路线依 `docs/ROADMAP.md`。
- 实施授权：M5 未授权。
- 实现证据：当前只输出 CSV 与 CLI 基础统计，无事件/分类报告。
- 集成证据：无。
- 测试证据：无报告测试。
- 验收证据：无。
- 状态依据：未解决优先级差异前保持 PROPOSED。


## REQ-IMU-035 受控采集方案与标签覆盖

- 需求状态：PROPOSED
- 来源：`docs/REQUIREMENT_SOURCES.md`「真实行为识别、数据集及实车验证」。
- 目标与范围：评估软质可控冲击、不同位置/强度、车辆关门/后备箱/上下车、附近车辆、空调、风雨/道路等对照。历史候选数量为前后保险杠各30、侧面60、车门30、正常关门100、后备箱50、上下车50、附近车辆100、空调50，加长时环境采集；仅作为试验草案。
- 验收标准：先经安全/隐私/样本量审查批准实验方案，再完整记录位置、力度、安装、设备和标签；不造成车辆损害。
- 批准依据：无；试验数量未获批准。
- 实施授权：M5 实采及任何车辆实验未授权。
- 实现证据：无实车采集能力。
- 集成证据：无。
- 测试证据：无真实数据。
- 验收证据：无。
- 状态依据：候选数据方案保持 PROPOSED。

## M6：产品化和嵌入式路线（候选，未获实施授权）


## REQ-IMU-036 可安装产品与发布优化

- 需求状态：PROPOSED
- 来源：`docs/ROADMAP.md` M6、`docs/REQUIREMENT_SOURCES.md`「真实采集、数据集、产品化」。
- 目标与范围：在有真实部署场景后优化安装包、启动/配置、升级和诊断体验；以现有 Python 桌面工具为基线。
- 验收标准：定义目标 OS/设备、安装升级回滚、兼容性与支持策略；按真实使用测量，不先设定未经验证的优化目标。
- 批准依据：无；M6 路线项。
- 实施授权：M6 未授权。
- 实现证据：当前有 Python 包/CLI/GUI 入口，但没有产品级安装优化或发布计划验证。
- 集成证据：无 M6 交付。
- 测试证据：无安装包验收。
- 验收证据：无。
- 状态依据：桌面开发入口不等于产品化验收。


## REQ-IMU-037 算法移植与传感器端 MLC/FSM

- 需求状态：PROPOSED
- 来源：`docs/ROADMAP.md` M6、`docs/REQUIREMENT_SOURCES.md`「后续扩展候选」。
- 目标与范围：只有分析稳定且硬件需要时才评估 C/C++ 算法移植、ASM330 类 MLC/FSM/事件中断、MCU 低功耗执行；软件阈值与硬件阈值分开验证。
- 验收标准：与 Python 参考向量比较数值/行为；验证量化、内存、功耗、延迟、事件保留及唤醒丢样。
- 批准依据：无；M6 技术路线候选。
- 实施授权：M6 未授权。
- 实现证据：当前全 Python，无 C/C++ 移植或 MLC/FSM 集成。
- 集成证据：无。
- 测试证据：无目标硬件/移植回归。
- 验收证据：无。
- 状态依据：PROPOSED。


## REQ-IMU-038 车载低功耗分级检测

- 需求状态：PROPOSED
- 来源：`docs/REQUIREMENT_SOURCES.md`「后续扩展候选」。
- 目标与范围：候选两级设计：停车期低功耗一级检测，事件时保存 FIFO/前后缓存并唤醒主机二级分析；低功耗和正常运行分别验证。
- 验收标准：整车供电预算、静默误报、唤醒延迟、事件漏采和数据完整性经真实板级评估。
- 批准依据：无；架构候选。
- 实施授权：M6 未授权。
- 实现证据：无低功耗车载执行路径。
- 集成证据：无。
- 测试证据：无硬件证据。
- 验收证据：无。
- 状态依据：候选，不代表当前产品支持防盗/拖车检测。

## M6 之后及横向候选（PROPOSED，不自动立项）


## REQ-IMU-039 高速数据格式与额外 Provider

- 需求状态：PROPOSED
- 来源：`docs/REQUIREMENT_SOURCES.md`「数据来源、采集、存储」「后续扩展候选」。
- 目标与范围：只有 CSV/JSON 在真实长时高频规模下不足时，再评估二进制文件、HDF5、串口 MCU 或新增 Provider。
- 验收标准：以实际数据规模比较空间、吞吐、随机访问、恢复和兼容性；不提前引入数据库或格式。
- 批准依据：无；候选扩展。
- 实施授权：未授权。
- 实现证据：M1 当前采用 CSV+JSON sidecar。
- 集成证据：无。
- 测试证据：无扩展格式测试。
- 验收证据：无。
- 状态依据：需求触发条件尚不存在。


## REQ-IMU-040 多传感器/车辆信号融合

- 需求状态：PROPOSED
- 来源：`docs/REQUIREMENT_SOURCES.md`「后续扩展候选」。
- 目标与范围：候选接入 CAN 车速/轮速、麦克风、多个 IMU/压电传感器或摄像头触发；需评估覆盖、供电、隐私、权限与成本。
- 验收标准：先选定具体传感源、法律/隐私边界、同步和量化收益；不能默认全部设备都必需。
- 批准依据：无；候选。
- 实施授权：未授权。
- 实现证据：当前仅单组 ACC/GYRO 数据模型。
- 集成证据：无。
- 测试证据：无。
- 验收证据：无。
- 状态依据：未获产品立项/阶段授权。


## REQ-IMU-041 其它领域应用

- 需求状态：PROPOSED
- 来源：`docs/REQUIREMENT_SOURCES.md`「后续扩展候选」。
- 目标与范围：机器人、无人机、工业振动、设备状态、道路质量、姿态/导航等仅为潜在场景；不得自动扩成当前车载产品模块。
- 验收标准：每个领域须另有目标用户、数据、风险与价值验证，再独立立项。
- 批准依据：无；历史讨论中的应用候选。
- 实施授权：未授权。
- 实现证据：无领域专用功能。
- 集成证据：无。
- 测试证据：无。
- 验收证据：无。
- 状态依据：保持 PROPOSED。


## REQ-IMU-042 本地化 UI 与刷新体验

- 需求状态：PROPOSED
- 来源：`docs/REQUIREMENT_SOURCES.md`「界面与操作」「非功能、架构和验证约束」。
- 目标与范围：中文 UI、仪器式布局和 20–30 FPS 刷新率均是历史建议，不是已承诺的 M1 标准。
- 验收标准：先通过用户研究确定语言/布局和目标设备；帧率以真实记录规模测量并设口径。
- 批准依据：无；可选改进/实验建议。
- 实施授权：未授权。
- 实现证据：当前界面为基础桌面视图，没有正式中文/帧率要求。
- 集成证据：无。
- 测试证据：无帧率/本地化验收。
- 验收证据：无。
- 状态依据：保持 PROPOSED，不将建议值变成门槛。


## REQ-IMU-043 公开仓库隐私与测量来源边界

- 需求状态：APPROVED
- 来源：用户 2026-12-04 明确要求保持公开仓库且只提交通用技术资料、不暴露企业内部资料；`docs/REQUIREMENT_SOURCES.md`「用户明确提出的目标与授权」。
- 目标与范围：仓库只保存通用技术和获准的产品资料；不得提交企业内部信息、凭据、私人或未授权实测数据。样本必须标清模拟/实际来源。
- 验收标准：提交前核对新内容来源/授权；实际数据另核隐私、脱敏和公开许可；模拟数据不标为实测。
- 批准依据：用户明确的仓库与资料边界。
- 实施授权：本需求不是扩大数据采集授权；任何实测数据公开仍需适当许可。
- 实现证据：仓库当前使用文档和模拟数据；无企业内部资料宣称。
- 集成证据：本仓库公开主线和历史 PR；每个新增样本需再审查。
- 测试证据：无自动敏感数据扫描/数据来源认证证据。
- 验收证据：规则已确认，但不宣称存在自动审计或全仓隐私验证。
- 状态依据：发布边界获批准；实际内容仍须逐次检查。


## REQ-IMU-044 Ubuntu 本地验证版与可复制诊断闭环

- 需求状态：IMPLEMENTED
- 来源：用户 2026-12-06 提交的“IMU Analyzer Local Validation Edition 0.1 自主持续研发与本地可验证版本交付任务”。
- 目标与范围：复用现有 M1–M4 软件能力，交付无需真实 IMU/TBOX 的 Ubuntu 本地验证流程，供用户以确定性模拟场景及自己的 CSV/版本化 JSON 记录运行数据质量检查、分析和可复制诊断。只复用已有需求能力并补齐串接缺口；不建立第二套分析/数据/需求系统。
- 验收标准：Python 3.11+ Ubuntu 源码安装步骤可执行；八类明确标记 `simulated` 的六轴场景由 seed 与参数确定且可复现；CSV/JSON 导入保留原始独立时钟、单位、来源和配置并明确拒绝坏数据，不静默修正或补样；CLI 可执行模拟、分析、数据质量诊断及全场景验证；现有 GUI 可配置生成模拟数据、导入记录、查看六轴/采样质量/事件并导出原始、分析及诊断报告；诊断 JSON/Markdown/短文本含软件/构建/OS/Python、source、输入 SHA-256、设备/配置元数据（可用时）、算法版本/参数、样本/质量/间隔、事件摘要、错误/警告与耗时；source kind 只信显式来源元数据，不将模拟数据标为 measured；事件行为推断未知时输出 unknown。模拟/CSV 软件测试不声明真实硬件性能、识别准确率或正式实测验收。
- 批准依据：用户 2026-12-06 明确要求交付 Local Validation Edition 0.1，并逐项给出 A–F 功能和自动化验证标准。
- 实施授权：上述离线验证版范围获用户独立实施授权，可自主完善模拟场景、CSV/JSON 导入诊断、已有分析复用、CLI/GUI、诊断报告、Ubuntu 安装/启动、测试、评审、修复及普通 PR 通过门禁后合并。不得据此连接/操作 TBOX、修改配置/驱动/HAL、实施真实或实车碰撞实验，不得启动 M5/M6 或修改 MAEF 源码。
- 实现证据：最终功能代码提交 `ea1a4205627c869739b82b96652053fe1d28f7f3`（初始切片 `7a2c9ff9e4e40cf7303e48510dbf061e5e90cd83`，并含评审修复提交）。已交付版本化严格 JSON 与 CSV/JSON dispatch、确定性模拟场景、统一诊断/CLI、GUI 控制及后台导出、Ubuntu 启动说明。
- 集成证据：实现经 PR #37 持续集成；当前 PR head、最新 CI/评审及最终 merge 状态以 GitHub PR #37 为准。旧提交 `ea1a420` 的评审与 CI 是历史证据，不自动代表与当前 M4 主线合并后的新 head 已复核。
- 测试证据：原实现 SHA `ea1a4205627c869739b82b96652053fe1d28f7f3` 有 195 项 pytest、Ruff、增量格式检查和 shell 语法通过的历史结果；具体日志见 `quality/evidence/m4-local-validation-edition-0.1-final-tests.txt`。本次与最新 main 集成后的新 head 需通过 PR #37 最新 CI；以对应 head 的 Actions 为准。模拟与 CSV 软件测试不构成硬件验证。
- 验收证据：无；用户要求交付不等同于本项正式验收。
- 状态依据：保持 IMPLEMENTED；离线软件能力已实现，产品验收 `NOT_ASSESSED`，不推导为 VERIFIED。既有 REQ-IMU-034 的 M5 识别/事件报告范围和 REQ-IMU-036 的 M6 产品化范围保持 PROPOSED，M5/M6 不在本授权内。


## REQ-IMU-045 独立嵌入式 IMU Collector 与 Ubuntu 实时接收

- 需求状态：APPROVED
- 来源：用户 2026-12-07 提交的“IMU Analyzer — Embedded IMU Collector 开发任务”。编号 044 已由仍开放的 PR #37 使用；为避免并行 PR 重号，本项使用 045。
- 目标与范围：在嵌入式 Linux 上提供无 GUI、轻依赖的独立 `imu-collector`，完成 IIO 设备发现/只读诊断、受保护的 sysfs 与 IIO buffer 采集、独立传感器时钟/序号/gap 维护、有限缓存及版本化网络发送；Ubuntu IMU Analyzer 复用既有记录、分析、实时显示及 GUI 流程接收。交付 C1 设备发现/sysfs、C2 IIO buffer 基础、C3 TCP client 与 Ubuntu 接收、C4 诊断/缓存/恢复集成、C5 受控 IIO Buffer 连续采集五批。
- 验收标准：设备按能力/通道和名称发现，不依赖固定 IIO 编号；读取 scale/offset/ODR/scan layout/权限诊断且绝不把请求值冒充有效值。scan layout 正确处理索引、字节序、存储位宽、对齐、timestamp 和坏帧。ACC/GYRO/TEMP 使用独立时间轴与序号，显示对齐状态、gap、重复/非法帧统计；不插值、不伪同步、不用 Ubuntu 接收时间替代设备时间。Buffer 启动前检查启用状态/占用风险，无法证明安全时失败关闭；不得抢占 Sensor HAL、关闭 mirror、停止服务或改驱动。TCP 有版本化握手/协商、JSON 控制消息、带长度/版本/序号/校验的二进制数据帧、有限缓存、断连恢复及清晰状态日志。CLI 提供 discover/inspect/capture/stream/status/version/help，配置使用 JSON 且日志不泄漏凭据。ARM64 安装/构建/卸载步骤和本机模拟 IIO/TCP 自动测试覆盖所列失效模式；模拟源固定标记 `simulated`。Ubuntu 端继续复用 Analyzer 现有 ProviderBatch、RecordingAssembler、CSV/sidecar、Stream/GUI/分析核心，并保持 JSON-lines `capture-tcp` 兼容。用户已依据其提供的目标环境事实（aarch64、Python 3.10.15、glibc 2.35、无编译器）决定第一版使用独立 Python 3.10 标准库与纯 Python zipapp；该事实未由 Codex 在 TBOX 独立验证。真实设备及真实信号结果另列验收，不可由模拟替代。
- C5 验收补充：首个 `plan-iio-buffer` 必须只读呈现 HAL 原始状态、device/driver/parent 身份、缓冲区及 scan 状态、ODR 当前值与可用值、FD owner、输出容量、exact sysfs before/after、恢复顺序及完整操作 SHA。执行要求再次确认 SHA，配置所有目标 channel/length/watermark 后才启用 buffer；正常及异常路径均需关闭 FD、禁用本次启用的 buffer、按原值恢复、仅恢复原本 active 的 `sensor_hal_daemon`。禁止写 ODR/scale/offset、访问 mirror、停止其他进程或修改驱动。模拟验证须覆盖多设备独立 timestamp、104/208/416 Hz 合成输入、scan padding/endian/shift、短读/gap、TCP v1 重用、bounded CSV/sidecar/hash及生命周期失败恢复；软件模拟结果不能证明目标硬件性能、所有权、FIFO丢样率或正式碰撞识别能力。SIGKILL/掉电的自动恢复和并发打开竞态若未有持久恢复机制/内核独占保障，须明确作为限制，不能声称已通过。
- 批准依据：用户 2026-12-07 明确要求交付 Collector、Ubuntu 接收端、模拟测试及部署文档，并划定 M4 软件范围。
- 追加授权依据：用户 2026-12-07「M4-HW 真实硬件部署与验收」消息，明确由用户本地操作员在 TBOX 执行 primary-only 只读发现/检查、限时 sysfs 采样与可信 LAN stream，并将完整终端输出带回复核；Codex 不直接连接 TBOX。此项不授权 sysfs 写入、Buffer 启停/打开、mirror raw、HAL/驱动修改、实车操作或公开私有原始波形。
- 实施授权：允许在 IMU Analyzer 仓库内自主细化设计、实现 C1–C4 软件、建立模拟 IIO/TCP fixtures、运行自动化测试、评审修复并按普通 PR 门禁集成。用户 2026-12-08 最新“C5 IIO Buffer Continuous Capture”消息追加授权 C5 软件和模拟实现，并允许代码实现一个精确 digest 确认后的隔离执行入口，该入口限于 `sensor_hal_daemon` 的停止/恢复、所选 primary IIO 的 scan enable、buffer length/watermark/enable；ODR/scale/offset、mirror、其他服务、驱动、设备树和实车操作明确排除。当前批次仅开发、模拟测试、文档和准备可审核计划；不得在真实 TBOX 执行 buffer 写入、打开 `/dev/iio:*`、停止 HAL 或连续采集，须对每次真实执行另行确认计划及授权。不得启动 M5/M6，不修改 MAEF 源码。
- 实现证据：C1 Python 3.10 标准库只读发现/采样/本地记录已集成于 PR #38；C2 scan parser/虚拟 reader 与 unknown ownership fail-closed guard 已集成于 PR #39；C3 版本化 TCP v1、独立 Collector client、Ubuntu `ProviderBatch`/录制/GUI listener 已集成于 PR #40；C4 有界批次/字节发送队列、丢弃与未发送数据计数、封顶指数退避及重连状态、服务端重启后重接、协商的逐批写盘 ACK、远程 start/stop/status/device_info 白名单、接收端完整性计数、sidecar 诊断和虚拟 IIO→TCP→CSV 集成已集成于 PR #41。旧 `capture-tcp` JSON-lines 路径保持独立。C1–C4 的 `imu-collector stream` 仍执行 sysfs polling；C5 将另加受控 IIO Buffer→TCP 入口。真实设备 ownership 与 FIFO 连续采样仍待独立核验。OverlayFS no-hardlink 发布修复使用 Linux `renameat2(RENAME_NOREPLACE)` 原子发布数据与 sidecar，保留 SHA-256、fsync、失败清理及数据先发布/sidecar 最后完成标记；已集成于 PR #45/main `dd8483d0f2926d8de47dcf49c8ce3395a8c74648`，真实 TBOX OverlayFS 操作员复测仍待完成。详见 `docs/EMBEDDED_IMU_COLLECTOR.md`、`docs/EMBEDDED_COLLECTOR_TCP_V1.md` 与 `docs/M4_HW_DEPLOYMENT.md`。
- 集成证据：C1 PR #38、C2 PR #39、C3 PR #40、C4 PR #41 均已合并。PR #41 head `46b5708e882a2b5950419e73bb2535b89eac6593` 合并提交/main 为 `760cfb466acc1f37f2d95adad39efbd9d5edf6be`；最新 head CI run `47768948555` Python 3.11/3.12 通过，独立技术评审结论绑定同一 head。PR / Actions 为远端状态权威。 PR #42 将现场部署诊断及 Python 3.10 zipapp provenance 集成至 main：最终 head `91b8a2798d70c199ddb8e8a3e60c3cdf2367278d`，CI run `47774993412` 的 Python 3.11/3.12 成功，独立复评无遗留项，squash/main commit `6d6d2b99e82ae48d742a9141701a963b52105ceb`。
- 测试证据：C4 验证覆盖重连/服务重启与进程重启 epoch、队列条数与字节上限及溢出、未送达计数、2000 批负载的内存/文件描述符边界、协议分片/超时/重复与丢序、磁盘写入失败时不 ACK、ACK 写盘确认、远程控制白名单、虚拟 IIO 到 Analyzer CSV/sidecar。合并前 Python 3.11 全量 pytest 256 passed/9 subtests，最新版 Collector unittest 52 项、TCP 专项14项、Ruff通过；Python 3.10.15 标准库 Collector 38 项及 C1 17 项通过；zipapp Python 3.10 `-S` version/help smoke 通过。逐条输出和 hash 见 `quality/evidence/m4-embedded-collector-c4-validation.md` 与同目录日志。所有 TCP/IIO 信号均为模拟数据。
- 部署工具增量：构建脚本把 source Git SHA 嵌入 zipapp 的 `version`、本地 capture sidecar 与 TCP `device_metadata`；TBOX 一次性检查脚本输出 CPU/kernel/Python/libc、包 SHA、版本和 IIO 元数据；capture 配置可带有界实验标签/安装方向，diagnostics 输出设备、有效属性读回、host 观察频率/时间范围、读取异常原因、gap、来源和文件哈希；Ubuntu 附带只读 capture-summary 脚本，流式扫描 capture JSONL 并汇总 source、commit、receiver 计数与文件哈希。现场 config 示例为占位 selector，须以本次检查识别出的 primary 路径替换。当前工作分支/PR 状态以 GitHub 实时查询为准。
- 部署软件测试证据：初始 Python 3.11.18 全量 pytest **258 passed、11 subtests**；独立评审发现构建 SHA 未区分 dirty worktree 和摘要器对非对象 JSON 缺少结构校验，修复后的 Python 3.11.18 全量为 **263 passed、11 subtests**，Python 3.10.15 build/summary/Collector 专项 **44 passed**；Ruff lint、shell syntax、MAEF requirement check 与 progress check 均通过。Python 3.10 `-S` zipapp 和只读检查脚本在模拟 sysfs 树上通过；该模拟平台为 x86_64/glibc 2.41，不构成目标 ARM64/TBOX 验证。本次 no-hardlink 发布修复的 Python 3.10 Collector/标准库组件测试、Python 3.11/3.12 全量回归、Ruff 与 MAEF 校验结果及原始日志见 `quality/evidence/m4-embedded-collector-overlayfs-validation.md`。这些软件/模拟结果不构成目标 ARM64/TBOX 验证。历史日志仍见 `quality/evidence/m4-hw-deployment-*`。
- 验收证据：无真实 TBOX/ASM330LHH 采集及验收证据。用户 2026-12-07 最新消息授权其本机操作者按 `docs/M4_HW_DEPLOYMENT.md` 执行限定的 primary-only 只读发现、inspect、sysfs capture 与隔离 LAN stream 检查；Codex 仍无 TBOX、SSH/ADB、IIO/HAL 访问。本授权不允许写 sysfs、启停/打开 buffer、访问 mirror raw、停止 Sensor HAL、实车试验或公开原始私有波形。
- C5 Qualcomm BSP 兼容证据：规划和生命周期复核共用只读 sysfs 身份解析；合成测试覆盖显式设备链接、IIO 直接隶属 I2C client、缺失/错误驱动、双路不同父设备、冲突父设备和缺失/错误传感器名称。ASM330LHH 校验 ACC/GYRO 角色名称、选中节点的驱动和共用物理父设备。现场复核见 `docs/M4_HW_DEPLOYMENT.md`。
- C5 Qualcomm Linux systemd 兼容证据：固定单元 `sensor_hal_daemon.service` 的状态使用有时限的 `is-active`、PID 和 cgroup 交叉验证。模拟覆盖未知状态、停止/恢复失败及异常回滚。真实 HAL 只读复核和采集验收仍待现场，见 `docs/M4_HW_DEPLOYMENT.md`。
- C5 恢复可靠性证据：双设备故障注入验证 Provider 关闭不确定时的设备隔离、分阶段配置写入、异常 HAL 安全门禁和恢复诊断保留。模拟 SIGTERM 验证正常清理及部分录制，仍待真实设备验收。
- 状态依据：`REQ-IMU-045` 保持 `APPROVED`；PR 集成和软件测试不等于真实硬件验收。用户提供的 ARM64/Python/glibc 历史环境事实尚未由当前包在 TBOX 实际运行验证。真实设备型号、primary 映射、实际 ODR/采样质量、单位/温度换算、HAL 共存与振动样本均待操作者输出；M5/M6 未启动。
