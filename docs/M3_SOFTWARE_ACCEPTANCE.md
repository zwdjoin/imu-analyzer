# M3 独立需求级软件验收与 M4 准备

## 正式验收决定与后续授权（2026-12-05）

2026-12-05 用户（项目验收主体）在当前 IMU 分析软件 ChatGPT 项目会话明确确认：正式验收通过 REQ-IMU-023，限本报告已有 API/CLI/GUI 软件语义分离及未知输出证据；不宣称行为识别、真实混合样本覆盖或真实识别准确率。REQ-IMU-019–022、024 保持 IMPLEMENTED，原验收标准、真实环境/设备/标注缺口保留；024 还有软件来源分类、构建版本与追溯缺口，获准与 M4 同批完善。

依据：PR #25 软件交付（merge `d3b9ce25dde2d0e64bbb0ce468c393296243165f`、CI 47510362812 双版本成功、独立技术评审、126 项回归记录）；本报告独立核对随 PR #26 合入（merge `98af7cc1e6694e30ecb08c22f781d1eaceec7c10`），PR #27/#28 补充恢复证据。此次正式决定不是新增测试或真实数据验收。

M4 既有 REQ-IMU-025–028 软件范围已另获批准与实施授权：IIO/TCP provider、实时采集、录制、缓存、断连恢复、配置及来源管理。真实硬件与实车操作按环境另行授权；跨 M4/M6 低功耗唤醒专项 REQ-IMU-029 仍为候选，M5/M6 不启动。M4 可先用 fake/虚拟 IIO 与 TCP 回环验证，不能冒充实测。授权以 HANDOVER.md 为准。原报告正文以下作为历史快照保留。

## 历史独立核对及方案（正式决定前）

记录日期：2026-12-05  
基线：`main` merge commit `d3b9ce25dde2d0e64bbb0ce468c393296243165f`；PR #25 head `1bd7410d61ed8bb40b697de1c7650d31920d0b8e`。  
范围：独立核对 REQ-IMU-019 至 024 的软件证据；准备 M4 候选实施切片。本文不是项目验收主体的正式签收，也不改变需求状态或 M4 授权。

## 核对方法与基线证据

- 按 `docs/PRODUCT_REQUIREMENTS.md` 的原验收标准逐项核对实现、GUI/CLI 报告结构、已有单元/集成测试、独立技术评审及最新 PR head CI；保留真实数据验收标准，不以软件合成测试替代。
- PR #25 已合并，最终 head 与 merge commit 见上方。GitHub Actions run [47510362812](https://github.com/zwdjoin/imu-analyzer/actions/runs/47510362812) 在 Python 3.11、3.12 均 SUCCESS。
- 复用 `quality/evidence/m3-event-workflow-r35.md` 的一次全量回归：126 passed；Ruff、`git diff --check` 通过。没有重跑这 126 项。
- 独立技术评审记录：[PR #25 评论](https://github.com/zwdjoin/imu-analyzer/pull/25#issuecomment-7436574515)，最终功能代码对应 SHA `20aeb90f15562e4fd611e1354fae757dcc2ffc25`；之后只追加交接/恢复记录，无产品代码变化。
- MAEF requirements check 既有证据为 `quality/evidence/m3-event-requirement-check.json`（MAEF 0.2.0：43 项、VALID）。本次只新增验收/恢复文档，没有改变正式需求 registry；校验器不评价产品证据真实性或正式验收。

## 逐项结论

| 需求 | 已验证的软件功能 | 覆盖不足或未实现的软件能力 | 真实数据验收缺口 | 独立验收建议 |
|---|---|---|---|---|
| REQ-IMU-019 环境基线 | 初始静止窗口的中位数中心、median + k×1.4826×MAD 门限、最低噪声底、按真实时间加权 RMS、静止段慢更新及事件/释放确认期冻结；CLI/GUI 配置可见。已有独立公式、噪声水平、漂移和冻结合成参考测试。 | 初始窗口被假定安静；不能自动验证其真实部署时是否满足。没有温度通道驱动的基线模型或校准阈值。 | 不同背景、安装位置、温漂下的基线稳定性、误触发率与门限适用范围尚无实测。 | **软件切片通过；整体需求待实测与主体确认。** |
| REQ-IMU-020 触发与分割 | 起止/释放滞回、最短时长、时间戳分割、录制尾部封口；覆盖不均匀时间、尖峰、相邻脉冲、边界及漂移的确定性样本。CLI/GUI 可选传感器并展示事件列表、标记和定位。 | 没有在线流延迟、吞吐和取消验证；离线算法不能据此宣称实时表现。 | 不同噪声/安装条件的误报、漏报、重复切分和分割延迟均未知；固定阈值仍须按设备调校。 | **离线软件功能通过；真实事件性能待测与主体确认。** |
| REQ-IMU-021 动态强度 | 使用输入单位下的峰值；仅按调用方提供的连续显式区间分档；不配置时为 `unclassified`，不确定度为 `not_estimated`。UI/CLI/API 将强度字段与检测/波形/行为分开。 | 没有传感器量程/安装校准、不确定度估计及正式强度等级定义；历史 mg 档未作为默认值。 | 量程、安装位置、校准误差和等级边界没有真实设备证据。 | **软件字段和保守未知路径通过；等级含义与校准需真实数据及主体确认。** |
| REQ-IMU-022 波形规则 | 周期振动和短暂高峰等有限启发式规则；规则状态显式为实验性，歧义/不足样本返回 `unknown`；不产生碰撞行为判断。 | 仅覆盖少数规则，不覆盖需求列举的完整标签集合；置信度无估计，分类器未实现。 | 没有真实带标签样本、混淆矩阵、误分类分析或跨车辆/安装场景评估。模拟器场景不能充当准确率。 | **有限规则代码路径通过合成测试；完整分类能力和真实分类验收未通过/未覆盖，待实测及主体确认。** |
| REQ-IMU-023 语义分离 | API 的 `DetectedEvent` 分开保存检测事件、强度等级、`waveform_type` 与 `behavior_inference`；CLI/GUI 报告再次以独立对象输出 detection、dynamic intensity、waveform type、behavior inference。检测结果为空时事件数组为空；单个事件 detection=true。行为字段明确为 `unknown`/`not_inferred`、confidence=null；瞬态波形仅给 morphology 规则标签，不映射为车辆碰撞。GUI 对规则实验性有提示。现有 CLI/GUI 测试检查字段分离、unknown 保留和 GUI 展示。 | 行为推断模型不存在，且目前所有行为都 unknown；这满足“不冒充/可未知”的软件语义契约，但不提供行为识别能力。没有混合/真实未知标签集验证 UI 呈现覆盖。 | 真实混合样本和人工标注不足，无法验收行为语义覆盖或任何识别准确率。 | **REQ-IMU-023 的软件语义分离标准通过；行为识别能力未实现且不属于本项已交付能力。整体正式状态仍由主体确认。** |
| REQ-IMU-024 事件记录/数据层 | 单事件含 ID、时间/索引、时长、样本数、Peak/RMS/crest、可得主频、峰值轴、阈值、规则、强度范围及未知语义。CLI/GUI 事件对象都携带事件起止的 raw waveform 切片；CLI 另导出选区 raw/analysis/filtered 波形。SHA-256 指纹覆盖完整 ACC/GYRO 时间戳、通道值、单位、source 和 metadata。事件记录含 `robust_noise_gate_v1` 算法版本/参数；整体报告含软件、schema、analysis contract 版本。 | **来源分类缺口：**`simulator:` 前缀才标 `simulated`，其余一概为 `unspecified`，没有显式 `measured` 类型或可信的采集来源声明。算法 ID/参数/报告版本已存在，但报告没有记录构建提交 SHA，不能单凭报告锁定具体源码 revision。事件 raw 切片和 CLI 选区 raw 可追溯，但 GUI 事件导出没有独立可保存的全量原始录制副本契约。 | 没有实际硬件记录和人工标签集；因此 simulated 与实际 measured 数据集未形成可比较/分层样本集，也不能验证来源声明可信性。 | **事件级 raw、算法参数与指纹能力通过软件核对；模拟/实测分层及源代码构建追溯未完全满足验收意图，正式需求需保留 IMPLEMENTED 并由主体确认缺口。** |

### REQ-IMU-023 完整标准判断

软件接口、CLI 和 GUI 将“检出事件”“动态强度”“波形形态”和“行为推断”作为分立字段。空事件列表表示当前选区未检出事件；事件对象显式表示检出。强度等级缺省未知，波形类型可未知，行为推断明确不执行。GUI 展示实验规则提示，CLI 导出字段本身也保留分类状态与规则。由此，正式验收标准中“不把一类输出冒充另一类、未知/混合保留不确定性”的软件部分满足现有代码及测试证据。行为模型未实现并不使语义隔离失败，但不能据此声明产品具有行为分类功能。真实混合信号/标注样本仍是需求整体验收缺口。

### REQ-IMU-024 数据追溯判断

事件 raw 切片来自未校准/未滤波的 recording sensor；规范化 SHA-256 指纹覆盖源 recording 的两个 sensor 时间轴、值、单位及元数据。报告记录 detector algorithm version/config，且 M2 分析链以独立 component 字段标出分析输入。代码确实保留 raw event 与算法参数。缺口是源分类仅有 `simulated`/`unspecified`，而非显式、可审计的 `measured`；不能把所有非模拟源猜成实测。报告有固定软件/schema 版本，但缺精确构建 commit 标识。GUI 事件导出随总分析报告保存，不等同一个完整、独立的数据集/标注库。REQ-024 的完整原验收条款因此尚不能整体通过。

## 状态及实测待办

以上是独立需求级的软件证据判断，**不是验收主体签收**。`docs/PRODUCT_REQUIREMENTS.md` 中 REQ-IMU-019–024 保持 `IMPLEMENTED`，不升级为 `VERIFIED`。正式验收应逐项由项目验收主体确认；其中 019/020 的环境性能、021 的设备校准、022 的标注准确度、023 的真实未知/混合语义覆盖、024 的真实数据分层/标签追溯必须按原标准补证。Windows/macOS 延期及 REQ-IMU-013 的真实标定/温度补偿缺口维持原决定。

## M4 实施准备（未授权开发）

M4 现有正式候选为 REQ-IMU-025–028：IIO/TCP provider 与真实器件验证、连续流录制/断连恢复、事件前后缓存、采样率/量程/带宽/FIFO 配置验证。下述内容供用户审阅及单独授权后执行；本轮不新增代码、驱动、硬件操作或数据采集。

### 最小可运行切片建议

先完成 Linux IIO provider 的单传感器连续读取和停止/错误路径，再接入现有 `SensorAxis`/`ImuRecording`，落盘现有 CSV v1 + `.csv.json` 元数据，并通过现有 `imu-analyzer analyze --events --report` 离线分析同一录制。若 IIO 设备/驱动不可用，先对 provider 接口和确定性 fake source 做软件集成；不能把 fake 数据标成 measured。TCP provider 可作为后续独立切片，不能阻塞最小 IIO 纵切片的接口隔离。

### 建议 provider / batch 数据接口

- `SensorProvider` 生命周期：`discover() -> DeviceDescriptor[]`、`configure(config) -> EffectiveConfiguration`、`start()`、`read_batch(timeout) -> SampleBatch | Gap | EndOfStream`、`stop()`；明确 `close/error`，支持取消，不允许 UI 线程阻塞。
- `DeviceDescriptor`/配置记录 device/provider/driver ID、固件或设备版本（能读取时）、通道、单位、ODR、量程、带宽和 FIFO 配置；分别保留 requested 与 effective 配置，未读字段为 unknown。
- `SampleBatch` 以 ACC/GYRO 独立 `SensorAxis` 样本块表示，携带源硬件时间戳（及原始 tick/时钟域）、单调接收时钟、序号/溢出计数、单位和缺口标记。转换到秒不得重排/伪造样本；异步通道不强行对齐。Gap 是显式记录，不插值补齐原始记录。
- 落盘优先沿用现有 `acc_time_s,acc_x,...,gyro_time_s,...` CSV 和 JSON sidecar；sidecar 增加 provider/device/config/clock/gap/session 元数据。是否需新的会话/块格式在授权后的设计评审决定，不提前建库。

### 采集与验证方案

1. 软件集成：fake provider 覆盖批次边界、不同 ACC/GYRO 频率、超时、取消、错误、断连、重连及显式 gap；CSV 回放与实时采集最终得到相同 `ImuRecording`/分析 API 输入。
2. Linux IIO 硬件验收：记录板卡、芯片/驱动、通道映射、单位、requested/effective ODR/scale/bandwidth/FIFO、时钟源与原始时间戳；实测静止、受控低幅振动和频率扫动；核对无伪样本、时间单调性、丢样计数、配置生效及分析频带限制。
3. 存储/恢复：在目标速率持续写入并强制拔除/恢复设备，核对前后数据、间断位置、文件可恢复性、写盘错误、资源上限和停止延迟；事件缓存深度按实测 FIFO/速率计算，不预先固化历史 2s/3s 候选。
4. 设备数据分层：采集前明确设备所有权和许可、记录来源类别、配置、安装位置、温度/环境及操作者；实测源必须显式标记 `measured` 并追溯 session。模拟/fake 只用于软件测试，绝不混入真实评估集。
5. 分析复用：采集文件只走既有 M1–M3 parser、标定/滤波/重采样/特征/事件链；记录算法参数和源数据指纹。真实事件分类准确率需后续有授权的标注数据阶段，不作为 M4 单纯接入成功的结论。

### M4 授权边界与下一步

用户本轮明确指出 M4 实施仍需独立授权。以上仅是方案，不创建 M4 任务、不改 REQ-IMU-025–028 状态、不接触真实设备、不采集实车数据。后续恢复入口：先由用户确认 M4 实施范围、可用 Linux IIO 设备/驱动及 TCP 是否纳入首批；授权后从 REQ-IMU-025 的 provider 最小切片开始，更新原正式需求和 MAEF 任务，不重复 M1–M3 工作。

## MAEF 版本与恢复问题

- 本宿主隔离可执行文件仍为 MAEF 0.2.0；GitHub 当前 MAEF `main` 为 `35e2940bb276bcc53edfc6f0c6927bd53bc4d021`，上游 `pyproject.toml` 版本已是 0.2.1。上游未发布 latest release（API 404），本轮未升级工具或运行未经验证的新版本。
- GitHub Issue [#64](https://github.com/zwdjoin/maef/issues/64) 当前仍为 OPEN。直接检查上游 main `35e2940bb276bcc53edfc6f0c6927bd53bc4d021`（MAEF 0.2.1）的 `src/maef/progress.py::_test_evidence`，仍对每条测试比较 test commit 与任务当前 implementation commit，并把不匹配的非 NOT_RUN 历史测试计入 stale；`tests/test_progress.py::test_old_test_evidence_and_open_pr_are_distinguished` 仍覆盖旧测试被列 stale 的路径。源码检查确认 Issue #64 所述机制仍在；本轮没有在隔离复现仓库重跑回归用例。
- 在当前 main `8ebbc472ebef7a5b223c1ab93501770fe8b47cc4` 上运行 MAEF 0.2.0 本地只读恢复，仍为 `NEEDS_REVALIDATION` / exit 1，59 stale tests、17 stale tasks、`ready_to_resume=false`；完整摘要见 `quality/evidence/m3-acceptance-recovery-current-main.json`。此命令没有查询 GitHub PR 实时状态，输出明确提示远端 tracking refs 是缓存快照。
- 更早 PR #25 远程恢复摘要 `quality/evidence/m3-recovery-r35-remote-pr25.json` 同为 59/17，但其 head 是合并前 SHA；仅作历史对照，不替代当前 main 检查。
- 不删除或改写旧测试历史，不绕过状态机，不修改 MAEF 源码。M3 产品需求证据与 MAEF 租约/恢复阻塞分开记录；独立软件验收不依赖伪造 MAEF 任务闭环。

## 恢复检查点

当前产品 main 为 `8ebbc472ebef7a5b223c1ab93501770fe8b47cc4`。继续时读取本文件、`HANDOVER.md` 最新章节、`docs/PRODUCT_REQUIREMENTS.md` 中 REQ-IMU-019–028 与现存测试/CI 证据。M3 正式验收状态等待项目验收主体；M4 方案等待单独授权。MAEF 当前恢复仍被历史证据阻塞；不要据此重做已完成 M3 产品代码。
