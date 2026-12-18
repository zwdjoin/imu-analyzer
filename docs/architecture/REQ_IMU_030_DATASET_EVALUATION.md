# REQ-IMU-030 数据集与事件评估实现契约

状态：按用户 2026-12-20 授权实施。该文档约束 M5-A/M5-B 软件范围，不定义 M5 其他需求或实车性能验收。

## 交付切片

1. `dataset init` 建立初始数据集版本；`dataset add-sample` 显式导入一个现有 CSV/JSON 录制的引用与摘要；`dataset annotate` 以新版本追加人工记录或修订；`dataset verify` 校验归档完整性及来源文件；`dataset evaluate` 运行当前事件算法并输出 JSON/CLI 报告。
2. 每个版本是一个仅含 `manifest.json` 和 `annotations.jsonl` 的 ZIP 包。它记录 schema/taxonomy 版本、样本引用、标注行摘要、父版本、父归档 SHA-256 和修订原因。新包先写同目录临时文件并 fsync，再以文件系统原子 no-replace 发布；目标已存在时失败。原版本永不改写。
3. 原始录制文件及 sidecar 位于用户显式给定的 source root 外部；数据集仅保存 root 内相对路径、字节 SHA-256、sidecar SHA-256（若存在）及现有 `recording_fingerprint`。source root 的绝对路径、原始 source 字符串和 recording metadata 不复制进数据集。

## 桌面工作流（2026-12-20 后续授权）

在现有 PySide6/pyqtgraph `MainWindow` 内增加右侧可折叠数据集工作区，不创建独立应用或重构主窗口。新增 `dataset_workspace` 作为协调层：扫目录并检查单一 dataset_id、连续版本号、父归档 SHA-256 链及不含符号链接的常规 ZIP；追加操作要求所选父版本仍为无歧义最新 tip、归档摘要一致且下一个目标不存在，依旧调用 `dataset.py` 的原子 no-replace API。来源 root 与数据集工作目录由用户分别选择，来源永不复制或写入。

浏览/标注模式只显示人工标注和人工审核空白覆盖；算法检测默认隐藏，点击进入评估页才启用评估显示。ACC 是事件时间基准，GYRO 仅供上下文浏览且不假定时钟同步。已审核、争议、不可判断、未标注与未审核间隙以不同视觉样式表示；间隙是即时计算的覆盖补集，不持久化成 `no_event`。编辑字段仅使用当前数据契约标签/状态，`reviewed` 需要标签，`unlabeled` 不带标签，`unjudgeable` 仅允许 unknown；完整审核的负例只能显式选 `reviewed/no_event`。保存修订时 `supersedes` 指向所选活动记录，变化原因、依据与 pseudonym 依原 API 写入新 ZIP。

耗时验证、录制读取、归档扫描和评估使用 `QThread`；每个任务捕获工作目录、归档路径/hash、样本与选择代号，完成时仅在界面上下文一致时应用结果。写入操作串行，不强制终止运行线程；关闭窗口时等待任务完成。第二批评估结果必须调用同一公开底层 evaluator；若暴露全部检测项，仅新增报告字段，不变更既有匹配算法或评分。报告导出绑定输入版本、样本、算法配置和输入摘要，并以 exclusive create 防止覆盖。

批次一验收：GUI 创建/打开工作目录，正确拒绝损坏、缺祖先、版本分叉/重复及父哈希不符；引用并校验源文件后将录制加载到 ACC 波形；精确修正区间并保存标签/审核/pseudonym/依据/修订原因和 supersedes；原始文件、sidecar、父 ZIP 字节不变；unknown/disputed/unjudgeable/unlabeled 与未审核间隙区分且没有隐式负例；切换 GYRO 时禁止提交标注；线程结果随样本/版本切换被丢弃。

批次二验收：来源文件、sidecar、fingerprint 任一变化都会阻止检测评估；GUI 调用现有检测器和确定性评估器并显示全部事件及匹配状态；GUI/CLI 对同版本核心计数与指标一致；分母为零显示 N/A；点击结果定位 ACC 波形；报告 JSON 与界面使用一致数据并不可覆盖已有文件；模拟来源分层、完整性失败与后台任务状态有自动化覆盖。Qt 离屏测试证明控件/API 流程，不等同真实桌面用户验收。

## Schema 与隐私

- manifest 顶层字段固定为 schema=`imu_analyzer_annotation_dataset`、schema_version=1、dataset_id、dataset_version、parent、created_at_utc、change_reason、taxonomy、samples、annotations_sha256。taxonomy `imu_behavior_v1` 为每个标签保存 meaning/includes/excludes；未知字段、重复 JSON key、非有限数、重复 ID 和错误版本均拒绝。
- 样本含 sample_id、source_path、source_sha256、sidecar_path/source_sidecar_sha256、recording_fingerprint、source_kind、source_basis、sensor_context、analysis_window、quiet_baseline_seconds。source_path 必须为 source root 内规范化 POSIX 相对路径；不接受绝对路径、`..`、反斜线或符号链接越界。加载器只复用项目已有 CSV/JSON schema，不静默兼容未知格式。
- `sensor_context` 只接受传感器型号及受控枚举安装/车辆状态；不保存 VIN、车牌、经纬度、个人身份、自由格式原始 metadata。标注者使用本地 pseudonym；依据文本限长并拒绝明显的 email/电话号码模式。哈希用于完整性，不能证明来源真实性、标签质量或数据授权。
- JSONL 行含 annotation_id、sample_id、start_time_s、end_time_s、label、status、annotator_id、basis、recorded_at_utc、supersedes。每次修改复制父版本现行日志并追加新行；旧行保留，supersedes 链验证后只把末端记录用于本版本评估。不能形成跨样本、跨区间或循环修订。
- 标注区间为秒制闭边界 `[start_time_s, end_time_s]`，且必须有限、非负、起点不大于终点并处于加速度记录时间范围。覆盖审阅通过各条有效 `reviewed` 标注区间的并集显式记录；只有人工 `no_event` 区间提供确认负例。unlabeled、unknown、disputed、unjudgeable 区间列入排除范围，不自动转成负例。标签版本固定为 `imu_behavior_v1`。

## 事件检测评估规则

- 每个样本的 `analysis_window` 由导入者明确或默认为完整加速度时间范围。检测只用现有加速度轴 `robust_noise_gate_v1` 与其默认 `EventDetectionConfig`。分析窗口起始段 `quiet_baseline_seconds` 必须被人工 `reviewed/no_event` 覆盖；该基线段不作为检测分数区间。检测配置和算法版本写入报告。
- 评分区间是当前版本中 `status=reviewed` 且标签为已知类别的活动标注区间并集；unknown/disputed/unlabeled/unjudgeable 不进入有效时长。检测到的事件裁剪到评分区间并集后参与匹配；无与评分区间正时长重叠的检测不计 TP/FP，并在范围外计数中报告。
- 规则 `event_window_match_v1`：将裁剪后每个标签与检测区间向两侧各扩 0.05 s，再裁回评分区间并集；候选边要求 IoU ≥ 0.25。用确定性最大权二分匹配：优先最大匹配基数，其次最大化 IoU 总和；完全并列按 sample_id、annotation_id、event_id 的字典序稳定处理。每个标签/检测最多匹配一次；单个样本最多评估 256 个事件标签和 256 个检测事件，超过即明确拒绝并提示拆分录制样本，以限制离线匹配开销。零时长事件同样按 0.05 s 容差扩展后计算；无法形成正时长并集时不建立候选边。
- 匹配标签只含四类目标事件；`no_event` 是人工确认的覆盖区间，不是事件节点。已匹配标签之外、仍有候选边的多余检测为 duplicate-trigger FP；其余未匹配检测也是 FP。未匹配人工事件为 FN；duplicate-trigger 计数是 FP 子集，不重复增加 FP 总数。
- 报告提供 TP/FP/FN、Precision/Recall/F1、重复触发数、有效审核秒数、排除秒数/原因、每小时 FP、每标签事件检出数，以及匹配事件 start/end 有符号偏差和绝对偏差的中位/P95。零分母返回 null 并附 `not_applicable` 原因；无真实 measured 标签时不输出真实性能结论。simulated/measured/unspecified 独立分层。
- 报告绑定 manifest SHA、annotations SHA、各输入/sidecar SHA、recording fingerprint、taxonomy、source 声明状态、算法 ID/version/config、match rule/version、程序版本与运行 UTC 时间。任何来源或配置变动都须新运行，不缓存旧评估。

## 安全发布与回归判据

- 读取 zip 前检查条目名、条目数、总解压大小、重复成员、压缩炸弹比例和 symlink 位；仅准许两个 schema 文件。解析后重新校验所有摘要。
- 新版本 ZIP 在目标同目录生成临时文件，文件/目录 fsync 后执行平台原子 no-replace 发布。若宿主文件系统不支持安全原语则 fail-closed，保留原始版本并报告环境限制。
- 验证覆盖：输入录制和 sidecar 字节不变、fingerprint/sidecar 变化拒绝、root 路径越界和 symlink 逃逸、未知 schema/字段、重复 JSON key、NaN/Infinity、版本目标冲突、父版本不可变、annotation supersedes、状态/标签分离、审核区间并集、确认 no_event 时长、多对多一对一全局匹配、最大基数优先、IoU/容差精确边界、并列稳定、重复触发、零时长/空数据/零分母、独立 oracle、来源分层及隐私拒绝。

## M4/M5/M6 关系

M5-A/M5-B 仅读现有 M4 录制与 provenance；不改变 M4 数据契约、硬件操作或原验收标准。缺少真实标注样本不阻塞离线软件功能，但会使真实产品性能验收保持 UNKNOWN/NOT_ASSESSED。REQ-031/032 与 M6 不在本设计或实施中。

## 现有桌面应用实施记录

- 批次一通过 PR #57 合并至 main `3c036542f2241ac7ce47b62a5c258f61d25d94f3`：目录版本链、样本/标注浏览、ACC 标注及不可变追加。
- 批次二在同一 `MainWindow` 停靠面板中启用评估页。耗时校验/评估复用 QThread 和 `evaluate_dataset`；评估报告共用 CLI 的 `write_evaluation_report`。结果按所选样本展示 TP/FP/FN、重复和范围外检测、未评分标签、指标、审核/排除时长、起止偏差及三类来源分层。事件窗口可叠加到已加载的 ACC 波形，表格行可定位选区。导出仅创建新 JSON 文件，不覆盖已有路径。
- 报告与所选 ZIP SHA、数据集版本、样本、来源 fingerprint、检测器版本及逐样本参数绑定。后台返回时检查 UI 的版本/样本上下文；来源或归档完整性失败会丢弃结果。未运行 REQ-031/032、模型训练、真实数据/硬件/车辆验收。
