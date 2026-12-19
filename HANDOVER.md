# 项目交接与执行授权

## 当前恢复摘要：软件使用闭环收尾（PR #61）

- 基线为最新核对的 `main` `49c41ae43a5da199496917cdee77e78e37d88d93`（PR #60）。软件修复及截图证据在代码/证据提交 `b088fa987ce244fea123184121098899b496a6d7`；性能基线随后在 `3b4bf5a2915ad3a5bb4e4a701ffd34ca2cd38077` 保存，交接和文档修订为后续增量。PR #61 当前最终 head、CI 和合并状态以 GitHub 实时记录为准。此次用户另行授权在质量门禁满足后合并 PR #61；最终集成 SHA 应以 GitHub merge 记录为准。
- 实际缺陷：数据集样本切换/清空后，分析检查面板残留旧样本的 `Analysis complete` 状态。`_clear_dataset_recording()` 现在在清理波形、统计、播放、报告和事件视图时将状态重置为 `No recording loaded.`；回归测试验证旧波形、保存状态和状态文字均被清理。
- 轻量独立评审绑定 PR #61 head `3b4bf5a`，无阻断。复核确认异步 dataset 读取、完整性检查和评估回调使用上下文代数，并核对工作区、ZIP 路径/哈希、样本及来源目录；样本或版本切换后的过期结果会被丢弃。主窗口信号分析为同步执行，本次未发现异步分析回调会覆盖清空后状态的路径。
- 软件闭环使用 seed 模拟数据，实际启动 PySide6/Xfce/X11 应用；覆盖实时采集、历史、信号分析、事件分析、数据集/标注页面，数据集导入、人工标注修订、不可变版本保存、重新验证、确定性评估、事件定位及 GUI 报告导出。GUI 核心指标与独立现有评估 API 一致。所有结果仅为软件工作流/确定性规则验证，不代表真实碰撞识别准确率。证据、限制及真实数据准备清单见 [`quality/evidence/software-usage-closure/README.md`](quality/evidence/software-usage-closure/README.md)；机器可读性能数据见 [`baseline.json`](quality/evidence/software-usage-closure/baseline.json)。
- 性能诊断仅在云端 Linux/Python 3.12 对 1k/10k/约100k 模拟样本各测一次：最大样本 JSON 加载 0.139s、分析 0.251s、offscreen Qt 绘图更新 0.391s、累计进程峰值 RSS 约 298 MiB；实时 GUI 进程观察约 229 MiB。非 SLO，非物理桌面/传感器延迟保证。截图及尺寸限制也记录在上述证据 README。
- 剩余真实环境工作：尚无经授权的真实 IMU 样本、真实设备/安装姿态和时钟/采样质量数据、独立标注及真实评估结果。现有能力包括 IMU Collector 的发现/检查/采集与传输软件、Analyzer 录制导入、sidecar/fingerprint/版本链验证、人工标注与评估工具；实际 TBOX/IIO/HAL 兼容、所有权/独占采集条件、目标设备持续采样质量及真实场景结果仍未现场验证。本轮未操作硬件、HAL 或车辆，未改变需求验收状态。
- 下一阶段准备（仅计划，须由用户明确决定并授权真实采集）：先选非车辆台架和传感器安装方案；提供设备/地点/操作者授权、目标传感器与设备信息、采样/时钟/量程可读信息、允许的场景及数据留存授权。建议采集静止基线、正常搬动/放置等负例、经批准的安全台架轻微碰触/结构振动样本及已知干扰场景；不使用实车或真实碰撞，除非另有专项授权。采前冻结采集配置和来源标识；采后核查时间戳单调性/jitter、缺失/重复/削顶、ACC/GYRO 各自时钟、单位/朝向、安装松动、静止噪声及 sidecar/fingerprint/hash。原始录制只读留存，以 reviewed `no_event` 基线开始标注；不确定事件标 `unknown`/`disputed`/`unjudgeable`，由两名标注者独立标注并裁定分歧。用户需决定样本场景、设备/场地许可、参与者与数据留存政策、标注人员、事件匹配容差/覆盖率及是否申请真实采集授权；本条不是启动采集或 M5/M6 的授权。

### 本次软件使用闭环的交付质量门禁

- 定向测试 `tests/test_dataset_ui.py tests/test_ui_shell.py tests/test_analysis_workflow.py`：19 passed；Ruff 与 `git diff --check` 通过。未重复此前 398 项全量回归或完整 GUI 流程。
- PR #61 最新 head、状态、CI、独立评审及 merge 结果以 GitHub 实时记录为准。仅在 required CI、review 和分支保护满足后合并；不得把该提交或模拟数据结果表述为 REQ-IMU-030 VERIFIED/正式产品验收。

## 当前恢复摘要：正式工业 UI 基准与五批重构（2026-12-20）

- 用户确认采用工业深色界面原图，授权在现有 PySide6/pyqtgraph 主窗口连续完成五批重构；保持业务算法、数据契约及 ACC/GYRO 时间语义，不实现虚假的设备/系统设置能力，不操作真实硬件/车辆，不启动 REQ-031/032/M6，不修改 MAEF。
- PR #59 已合入 `main`，squash commit `2e1adb35b8d40a17db8105c6b5a495ba9a19fd0e`；本地已 fetch，`origin/main` 指向该提交。独立产品工作分支 `/workspace/imu-analyzer-industrial-ui` 为 `feature/industrial-ui-refactor`，现有 UI 修改尚未提交、未推送、未创建产品 PR；原 work 分支及既有工作树未修改。
- 原图已从该提交实际提取并查看，路径 `docs/design/ui/imu-analyzer-ui-reference.png`，文件 976,899 bytes、1672×941 PNG；SHA-256 `09ac32565f239c40da52c83bb839e1a2a5432db1e76868f02ccdf63cb7625c53`，与用户给定值一致。UI 规范和视觉验收标准位于 `docs/design/ui/ui-guideline.md`，REQ-030 已补充本次授权、页面范围和验收要求。
- 当前本地实现已包含主窗口导航/工具栏/状态栏、五个既有工作区入口、ACC/GYRO 独立时间轴双波形、实时值、历史/分析/频谱/事件工作区、事件时间轴、已有数据集面板迁移、响应式导航/属性栏及统一深色 plot 主题。主题规范位于 `docs/design/ui/ui-guideline.md`；实际 GUI 截图脚本 `scripts/capture_industrial_ui_evidence.py`。没有新增业务算法、数据契约或虚构设备/设置页。
- 验证：定向 Qt/数据回归 **44 passed**；最终完整仓库回归 `PYTHONPATH=.:collector QT_QPA_PLATFORM=offscreen uv run --extra test pytest -q` 为 **400 passed、43 subtests passed**；全仓 Ruff 与 `git diff --check` 通过。隔离 MAEF 0.3.29 执行 `maef requirement check --registry docs/PRODUCT_REQUIREMENTS.md`：VALID/exit 0，REQ-030 保持 APPROVED，issue 0。Xfce/X11 1364×1024 云桌面运行实际 MainWindow 并通过 Qt `QWidget.grab()` 获取实时、历史、分析、事件、数据集标注五页截图；1280×720、1920×1080 截图为真实 Qt 窗口小部件抓取的目标尺寸渲染，不是各分辨率物理显示器验证。1366×768 请求被当前窗口管理器夹为 1180×812。实际桌面输入已生成模拟样本、点击历史/分析页面、拖动 ACC 时间选区（Peak/RMS 覆盖由 1000 变为 887 样本）；鼠标滚轮缩放未确认。证据及尺寸边界见 `quality/evidence/industrial-ui/README.md`。截图现已包含深色绘图画布、GYRO 正确标签、窄屏隐藏导航标题和统计值换行。
- 下一步：提交当前修正和最终截图，独立技术评审绑定最新 head；推送并建产品 PR，核对正式 CI、分支保护和 PR 状态，满足门禁后按授权合并。REQ-IMU-030 保持 `APPROVED`；正式产品验收仍 `NOT_ASSESSED`。MAEF 不升级、不修改。

### 前期 REQ-030 桌面工作流恢复摘要（历史）

## 当前恢复摘要：REQ-IMU-030 桌面工作流批次二（2026-12-20）

- 用户在《IMU Analyzer 人工标注与评估可视化持续研发授权》中批准：修订 REQ-030 GUI 非目标，在现有桌面应用连续交付两个批次（数据集浏览/人工标注；完整性/事件评估展示），批次间不再申请实施授权；允许必要设计、测试、独立评审、产品 PR 与门禁满足后自动合并。明确不建设独立应用、不启动 REQ-031/032/M6、不用未经授权真实数据、不操作真实硬件、不改 UIM/正式 MAEF。
- 批次一独立 worktree `feature/req030-annotation-ui` 基于 `4e33213833e065168bc28f00cee10dc3928aac74`，PR #57 已合并至 main `3c036542f2241ac7ce47b62a5c258f61d25d94f3`。最终 head `813a7572c9028c43d1fbec6e521f4d77df2734a0` 的 CI run `50254239260`（Python 3.11/3.12）均成功，独立技术复评 PASS；PR 无需另记 formal GitHub approval。
- 批次二使用另一个独立 worktree `feature/req030-evaluation-ui`，从合并后的 main `3c036542f2241ac7ce47b62a5c258f61d25d94f3` 创建。已实现后台完整性复验和确定性评估、逐样本结果/来源分层显示、TP/FP/FN/重复/范围外/未评分行、ACC 事件叠加定位、来源目录切换时丢弃旧报告及无覆盖 JSON 导出。完整项目本地回归 398 passed、43 subtests；Ruff 源码/测试检查通过。批次二 PR、最终评审、CI、merge SHA 待处理；REQ-IMU-030 保持 APPROVED，正式验收 NOT_ASSESSED。
- MAEF 候选仍为 0.3.29 / `769783e379f06f546958e797255659c69088f005`，正式配置与 revision 100 账本未迁移。已知 progress INVALID 来源是 main-only 仓库快照缺少历史 PR commit；可见 PR refs 后历史检查为 VALID_WITH_HISTORICAL_WARNINGS，原警告保留，不补造历史结果、不降低门禁。候选 native Skill 加载、真实模型身份及不可读遥测继续 UNKNOWN；本轮未复现新框架缺陷。
- 真实样本验收仍需获得明确授权/脱敏数据来源、ACC/sidecar 完整样本、独立盲标与分歧裁决流程、来源分层和算法/评估配置冻结；本轮只做准备，不采集数据或设定未经批准的真实性能阈值。

### 前一批次恢复证据：REQ-IMU-030 合成评估 Demo（2026-12-20）

- 本段是前一批次 Demo 授权的历史记录；其当时“GUI 未授权”的限制已被上方新的桌面工作流授权修订。PR #55 的核心成果及模拟证据保持有效。
- Demo 恢复时的 main 是 `bd1d49253a6850f4beca5acb66407ed3410abbfc`。PR #55 head `3db62e1409566196e518e40918d289f189e019d0` 已合并；Python 3.11/3.12 CI runs `50236890800` 与 `50237116193` 成功。此前交接所写的 main `70a3ed1`、PR 未集成及 M5 未启动均已过时。M5-A/M5-B 已实现、测试并集成；整个 M5 尚未正式验收，其他 M5 需求未获授权。
- 一条命令 `.venv/bin/python scripts/demo_req_imu_030.py` 在独立新输出目录完成 seeded simulator、数据集创建、连续标注修订、验证和评估，生成机器可读报告及人类摘要。预期/观察 TP/FP/FN 为 2/2/1，重复 FP 1，Precision 0.5、Recall 2/3、F1 4/7、有效审核 18.69s、未审核排除 0.8s、FP/hour 385.232745；该短合成窗口数值不代表产品性能。REQ-IMU-030 仍为 APPROVED；软件实现、集成及模拟测试已有证据，正式产品验收与真实数据性能尚未完成。
- PR #55 的交付是版本化只读来源数据集、追加标注、离线事件评估及 CLI，merge SHA 为上述当时 main。其 GitHub formal Review 记录为空；历史评审记录属于独立技术评审，不应写成 formal approval。桌面两批后续 PR/CI 及评审证据分别见上方当前摘要及 `docs/PRODUCT_REQUIREMENTS.md`。
- 本轮 MAEF 独立恢复固定候选为 0.3.29 / `769783e379f06f546958e797255659c69088f005`，安装和 Skill 文件副本隔离；正式 MAEF 0.3.16 配置、45 项需求及 revision 100 账本未改。初始 `progress check INVALID` 是 main-only 快照缺少历史 PR commit 对象；获取可见 PR refs 后变成 `VALID_WITH_HISTORICAL_WARNINGS`，保留 4 个不可用历史对象警告。候选 `progress recover` 为 `NEEDS_REVALIDATION` 是历史状态，未批量恢复或改写历史。原生宿主 Skill 加载、模型身份、Token/资源计量均 UNKNOWN；没有确认 MAEF 产品缺陷。
- 独立恢复当时无用户历史资料补充、无真实硬件操作。恢复及试验数据详见 `quality/evidence/m5-maef-v04-trial/independent-session-recovery.md`。实际研发时间/机器资源计量未提供；可见的测试/演示命令时长只按命令记录，不推估总投入。
- M4 软件切片状态见下文；真实 TBOX/IIO/HAL 部署、连续实流、采样质量和设备性能仍缺。此段记录 Demo 阶段的下一步建议，已由后续获批的桌面工作流任务 supersede；真实标注验收条件仍未满足。

## 当前恢复摘要：M4 软件收尾与真实硬件边界

- 当前 main：`d9f355c35cb4bf1ab6589ca0d97f43a9c29eb4d6`。PR #37（Ubuntu Local Validation Edition）已合并：head `9b251010eb190759b2741106cde67dd80f0ccbd1`，merge `069aefe4e0e455c2b35639894cb44501959948c8`，CI run `50212328876` 的 Python 3.11/3.12 均 SUCCESS，独立 Reviewer 对最终 head 的结论 PASS；本地集成回归 364 passed/39 subtests。REQ-IMU-044 保持 IMPLEMENTED，产品验收 NOT_ASSESSED。
- PR #38–#42、#45–#46、#48–#49、#51 已合并，涵盖 Collector C1–C5、部署、OverlayFS、Qualcomm IIO 识别、HAL 生命周期及恢复能力。PR #53 修复 Issue #52 的计划摘要动态磁盘空间问题及悬空 symlink 冲突检查；最终 head `1e420e4f379e58aa990201c680aa770ea0c18046`，merge/current main `d9f355c35cb4bf1ab6589ca0d97f43a9c29eb4d6`，CI run `50214821844` 的 Python 3.11/3.12 均 SUCCESS，独立复评 PASS；Issue #52 已关闭。PR #37/#53 的 GitHub formal Review 列表为空；当时 GitHub 显示可合并，branch-protection API 对当前集成返回 403，不能据此声称有 formal approval。
- Issue #50 仍 OPEN/Deferred：待获准的真实 Buffer/timestamp 证据；不得据历史只读结果推断当前设备状态或调整 clock 语义。M4 硬件证据尚缺真实 Collector 部署采集、连续/长时间运行、真实时间戳与采样率/丢样质量、端到端实流、振动/冲击标注样本。没有真实识别准确率结论。
- 需求状态不变：REQ-IMU-024–027 `IMPLEMENTED`；REQ-IMU-028、045 `APPROVED`；REQ-IMU-044 `IMPLEMENTED`，但正式产品验收未确认。软件/模拟测试、CI、合并与 MAEF 检查均不等于真实硬件验收或需求 `VERIFIED`。M5-A/M5-B 已交付软件且 REQ-IMU-030 尚未验收；其他 M5 需求未授权，M6 未启动。
- MAEF 稳定版 `0.3.16`；本轮未安装/启用候选 V0.4，未修改框架源码。revision 99 progress check 为 VALID；remote recover 发现 revision 99 checkpoint 停在 PR #53 合并前 SHA `48c70b6...`，而 PR #53 head `1e420e...` 与 merge `d9f355c...` 已核实。按官方机制登记 revision 100 后，`progress check` 仍 VALID/exit 0；再运行 remote recover 仍为 `NEEDS_REVALIDATION`/exit 1，checkpoint SHA 已与 main 一致，但 `current_task=null` 且没有 PR reference，恢复器报告 `CHECKPOINT_FRESHNESS_UNKNOWN`，不再是旧的 stale-after-merge。恢复器保留 245 个 UNKNOWN 测试、34 个 UNKNOWN 任务、101 个 unresolved tests 和 3 条历史失败；没有将其当成本轮产品测试失败或删除。验收仍 NOT_ASSESSED。REQ check 45 项 VALID/exit 0。
- 初始未跟踪 `docs/reports/` 是既有工作，必须保留且不纳入本次提交。
- M4 当前基线与验收缺口见 [`docs/M4_SOFTWARE_CLOSEOUT.md`](docs/M4_SOFTWARE_CLOSEOUT.md)；本轮恢复摘要见 `quality/evidence/m4-software-closeout-recovery.json`。

## 当前验收决定及实施授权（2026-12-05，M4 软件研发）

2026-12-05 用户（项目验收主体）在当前 IMU 分析软件 ChatGPT 项目会话明确确认：
- REQ-IMU-023 正式验收通过；仅软件语义分离、未知输出和现有 API/CLI/GUI 证据，不宣称行为识别或真实混合样本覆盖。REQ-IMU-019–022、024 保持 IMPLEMENTED，原验收标准与实测缺口保留。REQ-IMU-013 真实设备标定/温度补偿及 Windows/macOS 实机验收继续延期。
- 允许继续完善 REQ-IMU-024 数据来源分类、构建版本及事件追溯缺口，与 M4 同批实施。区分 simulated/measured/unspecified、来源声明与核验依据；保留原始录制指纹、事件区间、算法/构建版本和标签关联，无法取得的真实提交或设备信息标 unknown，不虚构 measured 或哈希。
- 批准并独立授权 M4 全阶段软件研发（REQ-IMU-025–028）：Linux IIO/TCP 数据源、统一 provider/batch 接口、实时采集与显示、连续录制、事件前后缓存、断连恢复、丢样诊断、采样配置及来源元数据；复用 M1–M3 数据及分析核心。允许 fake/虚拟 IIO、TCP 本地回环与故障注入验证；不把模拟测试当作实测。
- 真实硬件连接、配置写入、真实采集及实车操作按实际环境另行授权；原需求硬件/真实流验收标准不变。历史候选采样率/量程/缓存长度不自动固化；REQ-IMU-029 跨 M4/M6 低功耗/休眠唤醒及整车功耗专项仍为候选。M5/M6、重大架构/公共契约变更、破坏性操作、MAEF 源码修改及公开敏感数据未授权。
- 沿用 MAEF 需求管理及普通 PR 质量门禁后自动合并规则：相关测试/回归、适用独立技术评审、需求校验、最新 PR head 必需 CI、无未解决阻断与仓库保护全部满足。低风险文档沿用现有门禁。不因普通任务完成逐项请示；在软件授权范围内自动持续研发。真实数据或硬件条件仅阻塞受影响实测与验收，不阻塞独立软件切片。既有不扩大范围的 M1–M3 修复授权保留。

## 当前恢复入口（M4）

<!-- maef:current -->

### Collector 记录文件 OverlayFS 修复（2026-12-07）

- 用户在真实 TBOX 报告：`mkstemp`、`fsync`、`os.replace` 成功，`os.link` 返回 `PermissionError(13, EACCES)`。这解释了当前 `write_recording()` 发布失败；该报告是修复前的真实目标环境证据。
- 分支 `fix/collector-overlayfs-recordings-20261207` 基于当时 main `1ae6e9c7fd0b98b152403c78e735153a0dda2c86`。实现提交 `f5ce773b0f139c79f72585f9de3ebbd9568af402` 在 `recording.py` 用 Linux `renameat2(RENAME_NOREPLACE)` 原子 no-replace 发布数据和 sidecar；保留 SHA-256、文件与目录 fsync、失败清理和“数据先、sidecar 最后”的完成标记。并发目标冲突安全失败；进程在两次发布之间被强制终止时，孤立数据没有 sidecar，后续采集拒绝覆盖。
- 同一实现提交的验证：Python 3.10.15 Collector 标准库专项 66 tests passed；Python 3.11.18 和 3.12.14 全量各 274 passed/29 subtests；全树 Ruff lint 和生产文件 Ruff format 检查通过。测试矩阵、SHA-256 原始日志及局限见 `quality/evidence/m4-embedded-collector-overlayfs-validation.md`。Python 3.10 下 Analyzer 全量套件不适用，因为项目要求 Python >=3.11。
- MAEF 0.2.3 `progress record` 已正式追加至 revision 86；`progress check` exit 0/VALID，C4 Collector 任务继续保持 IN_PROGRESS（等待最终 PR/CI/独立评审及 TBOX 实测）。revision 84 时 `progress recover --summary` 仍为 NEEDS_REVALIDATION/exit 1 的历史恢复状态保留，未删除旧记录或绕过状态机；真实 TBOX 修复后复测仍待操作员。
- 已从干净源码提交 `12bdab2472b140557e86b00cac825c01c4e7f59c` 构建独立包 `/tmp/imu-collector-overlayfs.pyz`（42,432 bytes，SHA-256 `9942787a7bb98e1ac855c85edf82e09a8f69f1c04293ecbecbe0dc0928137545`）。Python 3.10.15 `-S` 下 `version`、全局 `--help`、`capture --help` 通过；仅验证开发主机 Python 运行，不代表 TBOX 运行或真实设备采集。
- `REQ-IMU-045` 继续保持 `APPROVED`。本地模拟文件系统/中断测试不代表真实 TBOX 实测；合并后需操作员以新版 zipapp 在 OverlayFS 使用新的 JSON/CSV 文件名执行采集、核对 sidecar SHA-256 和冲突拒绝结果。仍不访问或修改 IIO/HAL/设备配置，不改变 TCP/旧协议，不启动 M5/M6。
- 历史 PR #45 后续已合并至 main `dd8483d0f2926d8de47dcf49c8ce3395a8c74648`。Reviewer 记录及 CI run `47797334398` 针对 head `dd1906c12e4e1ddeb8252aee9521f3c1913eef5b`，仅是历史 PR head 证据；真实 TBOX OverlayFS 操作员复测仍待完成。当前 C5 PR/CI/review 以 GitHub 实时状态为准。

### Collector JSON language policy (2026-12-07)

- User requested that configuration files contain no Chinese text while retaining Chinese labels in the UI. This software-only change is being developed on `fix/config-english-only-20261207`, based on main `b628db906f0a06448e2f2e36e57c674724ca89e7`.
- Collector config parsing rejects CJK text in decoded JSON keys and string values, including Unicode-escaped Chinese; error messages identify the JSON path. Ordinary English values and filesystem paths remain supported. GUI labels and localized presentation are unchanged.
- Regression coverage includes escaped Chinese orientation text and valid English orientation values. Deployment guidance requires the operator to describe the actual physical mounting orientation in English; example values are not assumed to match the device.
- No TBOX, sysfs, sensor, or hardware operation is performed. CI and MAEF checks must be recorded against the final branch head before claiming validation complete.


### M4-HW 真实部署恢复点（2026-12-07）

- GitHub main 当前为 `6d6d2b99e82ae48d742a9141701a963b52105ceb`。C1–C4 PR #38–#41 和部署/诊断 PR #42 已集成。PR #42 最终 head `91b8a2798d70c199ddb8e8a3e60c3cdf2367278d` 的 Actions run `47774993412` Python 3.11/3.12 成功；独立复评针对同一 head 无遗留项；squash merge 为当前 main SHA。
- PR #42 增加 git build/dirty provenance 的 Python zipapp、Collector 采集诊断、操作者本地只读 IIO 检查脚本、TBOX 配置模板、Ubuntu capture 摘要和完整现场步骤。说明见 [`docs/M4_HW_DEPLOYMENT.md`](docs/M4_HW_DEPLOYMENT.md)。
- 合并前最终验证：Python 3.11.18 全量 pytest **263 passed/11 subtests**；Python 3.10.15 provenance、摘要脚本和 Collector 专项 **44 tests passed**；Ruff、MAEF requirement check 与 progress check 均通过。详细日志位于 `quality/evidence/m4-hw-deployment-*`。
- 可复制 zipapp `/tmp/imu-collector.pyz` build commit `456a9e6aa35530d4bd537d57d0255aaf82bf19b3`，SHA-256 `ec5f5e3ffc6312aa41f95cef093df2a4f710a4435b27785ab8516e82494d5aac`。Python 3.10.15 `-S` version/help 与 simulated IIO 检查通过；模拟主机 x86_64/glibc 2.41，不构成 TBOX/ARM64 证据。
- 用户已授权其本地操作员按部署手册在 primary 设备执行只读发现/inspect、限时 sysfs capture 和可信 LAN stream，再复制终端输出。Codex 没有 TBOX/ADB/SSH/真实 IIO/HAL 接入；本轮未操作硬件。
- 不写 sysfs/ODR/scale，不访问 mirror raw、不启停或打开 Buffer、不读 `/dev/iio:*`、不停止 Sensor HAL、不改驱动、不做实车操作。host observation rate 不代表真实 ODR 或无丢样证明；HAL/SensorService、FIFO 所有权、实际时钟和真实事件样本均未知。
- `REQ-IMU-045` 仍为 `APPROVED`；软件/模拟验证和真实硬件验收保持分开。等用户现场输出后逐项评估 ASM330LHH 接入、采样质量、真实振动表现、HAL 可行性及剩余问题；M5/M6 未启动。
- MAEF 0.2.3 revision 84 progress check 为 VALID；remote recovery 仍 `NEEDS_REVALIDATION`/exit 1，历史 C4/其他 stale tasks/tests 保留。PR #42 的 GitHub CI、独立评审及合并状态为该交付的远端权威记录；未修改 MAEF 源码或删除历史。
### 历史 C4 软件交付记录（已由 PR #41 集成，2026-12-07）

- C4 当前恢复点：本地分支 `feat/m4-embedded-collector-c4` 基于 main `d60f58441316dab4c8ae92d19339d4cbee5893e3`。PR #38/#39/#40 均已合并；PR #41 初始 head `a722bb2a9c761cbbab30991a3068b0ffeedf5ae8` 的 CI run `47767551779` Python 3.11/3.12 均 SUCCESS。独立评审发现 over-limit 及其他拒绝帧可能漏计 `invalid_frames`；实现已由 `3d2fffea51e0307fb7e56b645f43c79a059ea074` 修复，随后测试提交 `4f34a0d57f02f8f69db44d714bf913015b48973` 增加 malformed END/control 与 unexpected frame 的计数断言。当前本地待推送 revision81 检查点；最终 PR head CI/复评/合并需重新核实。保护副本仍在 `/tmp/imu-c4-preserve-20261207/`。
- C4 增量包括有界异步发送队列、overflow/abandoned 统计、上限指数退避、ACK-after-flush、同 Collector reconnect 与进程重启序号 epoch、接收端序号/时间戳/invalid frame 诊断、仅 start/stop/status/device_info 远程控制、virtual IIO→TCP→CSV/sidecar 集成。旧 `capture-tcp` 契约未改。`imu-collector stream` CLI 仍只做只读 sysfs polling；物理 IIO buffer 未开放，以免把 unknown owner 当成安全。协议无认证/加密，限可信隔离 LAN/保护隧道；没有跨进程 durable spool 或 exactly-once 承诺。
- C4 验证进展：Python 3.11 全量 pytest 256 passed、9 subtests，review-fix Collector unittest 51 项，随后增加计数断言后 Collector unittest 52 项/TCP 专项14项通过；C1 unittest 17 项、Ruff 通过。Python 3.10.15 标准库 Collector 测试38项及 C1 17项通过；Python 3.10 zipapp 在 `-S` 下 `version`/`--help` 运行成功。C4 另有5秒模拟端到端 soak 与2000批压力回归。精确命令、原始输出和制品 SHA-256 保存在 `quality/evidence/m4-embedded-collector-c4-validation.md` 与同目录日志。所有网络/IIO 测试使用模拟数据；没有访问 TBOX、真实 IIO、Sensor HAL 或实车。
- MAEF 0.2.3 官方 `progress record` 已追加到 revision 81：revision79/80保留原实现及invalid_frames修复证据；revision81登记 `4f34a0d57f02f8f69db44d714bf913015b48973` 的 Collector52项/TCP14项回归。revision81 `progress check` 为 VALID/exit 0；`progress recover --summary` 仍为 NEEDS_REVALIDATION/exit 1，既有历史 stale task/test 证据完整保留；未修改 MAEF 源码或绕过状态机。REQ-IMU-045 仍为 APPROVED，未升级 IMPLEMENTED/VERIFIED。最终 PR head 的 CI/复评/集成待完成。
- 本轮 C1 复核：GitHub PR #38 当前已合并（2026-12-07 03:43 UTC），最终 PR head `b0076f8a4d9291eac81dd4bf6442719ce88149e1`，main squash commit `cbd71fe4c8db9ca326659388cbfa5186a3157da0`。PR 描述已按最终事实修订。对该 merge commit 的干净归档分别运行 C1 测试：Python 3.10.15 unittest 17/17、Python 3.11.18 pytest 17/17；Python 3.10 zipapp 以 `-S` 禁用 site packages 后 `version`/`--help` 可运行，包 SHA-256 `9ec9391ee356ec7307fad804d49b0c7e72ae00e32966424b771e3db911572bc6`。PR CI run `47743960328` 双版本成功；独立技术评审无阻断记录在 PR comment `7471039577`，GitHub formal review 列表为空。MAEF 0.2.3 requirement check 与 progress check 均 VALID/exit 0（revision 78）。
- TBOX 环境事实（aarch64、Linux 5.15.170、Python 3.10.15、glibc 2.35、无编译器及 ldd/readelf）来自用户在真实 TBOX 的环境探测；本轮无设备/sysfs/TBOX 访问。以上 C1 测试均为开发主机合并源码和模拟 sysfs 测试，不构成真实传感器/驱动/采样验收；`REQ-IMU-045` 保持 APPROVED。
- 此次恢复使用的本地分支为 `feat/m4-embedded-collector-c4`，基线 main `d60f58441316dab4c8ae92d19339d4cbee5893e3`。分支上 C4 实验性未提交改动仍原样保留，没有推送或纳入 PR #38；当前不得将其描述为已集成。另以最新 GitHub 状态为准：C2 PR #39 与 C3 PR #40 已先后合并；PR #38 的 C1 交付范围与其后续 PR 分开追溯。

- 最新恢复：本地分支 `feat/m4-embedded-collector-c3` 基于 main `6ac66e20508bc2e4b3110bbbcf915c20b3b050f5`；C3 TCP v1/client/Analyzer receiver 在 `0193ee4f05f9c6b5fb323b4234469088a64cfbb9` 实现，`5f37c1c90724df957abc663bc2ca95c8e4368038` 修复 receiver 对 `read_batch(max_samples)` 的 caller cap 遵循。当前 C3 单会话且 stream 使用 sysfs polling；C2 IIO buffer 到 TCP、断线重连/状态/有界发送缓存仍属 C4 未完成项。PR/CI/评审结果以 GitHub 实时信息为准，不重复复制在交接文件。REQ-IMU-045 继续 APPROVED；没有正式验收，没有 TBOX/真实硬件访问，M5/M6 未启动。
- 本地模拟验证：实现 head `5f37c1c` 的 Python 3.11.18 全量项目测试 243 项及 9 subtests、Collector unittest 38 项、Ruff 均通过；capture/event 与 GUI listener 22 项通过。Python 3.10.15 下 C1 17、C2 scan parser 20、C3 wire 8、stdlib client/CLI fixture 3 项均通过；zipapp 构建、`version` 与 `stream --help` 运行成功。Python 3.10 不运行 host Analyzer receiver integration，因为 host package 要求 NumPy；receiver integration 由项目 Python 环境执行。精确命令/日志和模拟边界见 `quality/evidence/m4-embedded-collector-c3-validation.md`。MAEF revision 77 检查结果与历史恢复状态详见验证报告；新 PR head 的 CI/review 请查询 GitHub 实时信息。
- `REQ-IMU-045` 保持 `APPROVED`；用户已授权 C1–C4 软件及模拟研发，但未授权本会话访问 TBOX、真实 IIO、Sensor HAL 或实车。TBOX 的 aarch64/Linux 5.15.170/Python 3.10.15/glibc 2.35、无编译器信息来自用户，不是本 Agent 实测。Collector 使用 Python 3.10 标准库，不依赖 pip、编译器、NumPy/SciPy/PySide6 或 Analyzer 包；TBOX 运行仍待用户手工验证。
- C1 已合并 PR #38：最终 PR head `b0076f8a4d9291eac81dd4bf6442719ce88149e1`，squash main commit `cbd71fe4c8db9ca326659388cbfa5186a3157da0`，CI run `47743960328` 的 Python 3.11/3.12 均 SUCCESS；独立技术评审修复见 `quality/evidence/m4-embedded-collector-c1-reviewfix.md`。GitHub `reviewDecision` 为空；独立 Reviewer 的审查不应描述为 GitHub formal review。
- C2 PR #39 已 squash 合并，main merge `6ac66e20508bc2e4b3110bbbcf915c20b3b050f5`；最终代码 head `7dc64b1176e19cd6ac453502d8e44fa32876dfb7` 的 CI run `47750754578` Python 3.11/3.12 均 SUCCESS。早期 libEGL 阻断、CI 修复及独立技术复评记录保留于 `quality/evidence/m4-embedded-collector-ci-fix.md`, `m4-embedded-collector-c2-review-19e2fc9.md`；GitHub formal review 为空，独立复评不冒称正式 Review。
- C2 实现提交 `d18e2794e5e150ed5c3af5438e583530ecca4990` 增加 Python 3.10 标准库 scan type/index/alignment parser、有界虚拟 binary reader、timestamp/clock 保留、坏帧/非单调 gap 及 unknown ownership fail-closed guard。Python 3.10.15 C2 unittest 20 项通过；Python 3.11.18 全量回归 223 项及 9 个 subtests 通过，Ruff/format 通过；独立评审在 `94fc489` 发现 nonblocking FileIO 返回 None 被误认为 EOF，已在 `d18e279` 修复；local O_NONBLOCK pipe 回归通过，复评无阻断，证据见 `quality/evidence/m4-embedded-collector-c2-review-fix.md` 与 `quality/evidence/m4-embedded-collector-c2-simulated.md`。
- 通用 Linux IIO 仅提供 `buffer/enable`，不能证明进程所有权/独占性；通用 inspector 因而不能批准打开真实 buffer。`open_readonly()` 接受调用者注入的 ownership report，这是未来平台适配器的调用者信任边界；通用 sysfs inspector 不会产生“安全”报告，当前 CLI 不提供该入口。一个 scan frame 的启用通道共享该 frame timestamp；不同流保留不同 clock ID/time，未据此宣称物理采样率或同步。C2 仅完成软件模拟部分；真实驱动 scan layout、权限、有效 ODR/采样率、buffer 所有权均未验证。C3 TCP/Ubuntu receiver 与 C4 断连/端到端未实现。
- MAEF 0.2.3 progress revision 74 在合并 C2 后记录 C3 IN_PROGRESS。官方恢复结果仍保留历史 `NEEDS_REVALIDATION` 与 Issue #74/allowed_paths stale 判定；未删除历史、缩小权限、改 MAEF 源码或绕过状态机。PR #39 已集成；本 C3 head 及其 CI/独立评审仍待实时核验。

### M4-HW01 ASM330LHH 真实硬件批次（2026-12-06）

- 最新 `origin/main` 为 `669fcc2f9a4f1117caacb6ee9e4478a1512a6479`（PR #35）。当前分支 `feat/m4-hw01-sysfs-polling` 在该 main 上增加通用只读 sysfs polling provider 与 `capture-sysfs`；实现/PR 集成仍待后续门禁，不据此变更 REQ-025/028 验收状态。
- 本环境不是目标 tbox：目标报告未挂载，`/sys/bus/iio/devices`、`/dev/iio:device*`、`adb` 缺失，`tbox-8538` 无法解析。没有读取设备/HAL、连接服务或生成真实数据。A–E 当前逐项事实、只读台架流程与 HAL 候选方案见 `docs/M4_HW01_ASM330LHH.md`；访问检查及测试输出见 `quality/evidence/m4-hw01-sysfs-validation.md`。
- 软件切片明确只读显式 profile 中的 raw/scale/offset/配置属性，不发现/打开/启用 buffer、不写配置；每次读取保存 raw、换算值及 CLOCK_MONOTONIC 起止/耗时；无传感器时钟/序号时不推断硬件采样频率、丢样/重复；失败轴记录 gap；源类型保持 unspecified。目标 primary path/units 尚未核对，不能将夹具数据或用户提供的环境摘要称作实测。
- PR #36 首个 head `73d2d5e812dae1601fb42391da65e12eb7aa54af` 的 CI run `47543524715` 为 Python 3.11/3.12 SUCCESS；`gh run watch` 自身因 Actions 注解返回非零，但 `gh run view` 确认 workflow/jobs 全成功。该 head 独立评审发现 NaN/±Inf observed setting 被宽泛异常回退为字符串，已在本地修复并增加负例，修复后相关回归 32 passed、Ruff 通过、requirement check VALID/0。首个 head 的 CI/评审不能算作修复后 head 的证据；推送后需重新核对新 head CI 与 Reviewer。初始和修复验证记录见 `quality/evidence/m4-hw01-sysfs-validation.md`、`quality/evidence/m4-hw01-sysfs-review-fix.md`。
- MAEF 0.2.3 `progress record` 已在 revision 62 记录第一版适配器及其 29 项测试；官方 recover 仍保留 revision 61 `NEEDS_REVALIDATION`/1 和 Issue #74 范围/失效判断问题。修复后提交需在后续 revision 追加匹配新实现 SHA 的测试和 checkpoint；不删除历史记录或修改 MAEF 源码。
- REQ-025 保持 IMPLEMENTED，REQ-028 保持 APPROVED；M4 软件状态不因通用适配器而等价为硬件验收。M4-HW01 剩余前置：在实际可访问 tbox 的环境只读核实 primary device3/5/7 的名称/axis/raw/scale/offset/effective ODR、temperature 转换和权限，再执行有界 smoke capture 和人工标注台架批次。device4/device6 mirror raw 始终禁止触碰；不得操作配置、FIFO 或 daemon，不做实车测试。没有数据集/碰撞统计，M5/M6 未启动。

- 最新主线为 `f90d52572b8e5e436b43eccae615a144921b1730`。PR #33（head `f0813b7d669ebf3e706b6a8e6631b4795f05bdec`，merge `ed0e866ea72056fbcb35b587430e0953c32f1351`，CI run `47529433060`）及 PR #34（head `edb43407ba64e89b117062e4a7ae243f648879f4`，merge `f90d52572b8e5e436b43eccae615a144921b1730`，CI run `47531440034`）均已合并；两者 Python 3.11/3.12 均 SUCCESS，独立评审均无阻断。PR #34 review `https://github.com/zwdjoin/imu-analyzer/pull/34#issuecomment-7439719212`。GitHub 认证已恢复可用，PR #33/#34 远端交付无待推送成果；原 `feat/m4-linux-iio-provider` 分支及 `81abd5b` 历史保留。
- PR #34 最终 head 已有 177 项本地全量回归、Ruff 与需求校验记录；CI/评审核对未重跑全量回归。MAEF 需求校验在本次需求整理后重新运行，结果记录在下方报告。无硬件连接、配置写入或真实数据采集。
- MAEF CLI 为隔离安装 0.2.3，上游 main `e760a89e274a881ca820599bb57a066dc2cb0ce4`，Skill 已加载，Issue #64 已关闭（PR #69 merge `21d5518355ee00856278799b97cc71cd9b126a6e`）。恢复 revision60 时，命令 `maef progress recover --project . --remote --pr 33 --pr 34 --summary` 对 main `f90d525...` 返回 `NEEDS_REVALIDATION`/exit 1，22 stale tasks、115 stale tests；详见 `quality/evidence/m4-recovery-r60-post-pr34-summary.json`。这是产品变化、测试变化、需求/流程文档变化及证据文件变化的混合结果，并非 115 项测试运行失败。恢复器将 `allowed_paths` 同时用于 scope authorization 与 stale path matching，相关 task stale 会传播到测试证据；MAEF 框架反馈已用 `maef feedback capture` 留存，已报告上游 [Issue #74](https://github.com/zwdjoin/maef/issues/74)。不删除或改写历史任务/测试、不缩小原权限、不伪造提交、不改框架源码。
- 本次通过 MAEF `progress record` 将 revision60 追加为 revision61，修正检查点：当前授权 PR #33/#34 已合并、GitHub 认证可用；移除过期“推送 PR #33”阻塞。M4-STREAM-RECORDER 仍 IN_PROGRESS；M4 需求级建议及剩余软件/硬件验收边界见 [`docs/M4_SOFTWARE_ACCEPTANCE.md`](docs/M4_SOFTWARE_ACCEPTANCE.md)。
- 本次 M4 需求状态对账：REQ-IMU-024 保持 IMPLEMENTED；025–027 升至 IMPLEMENTED（软件实现已可定位并集成）；028 保持 APPROVED（有效配置读回/实际采样率对照尚无完整软件路径）。没有需求标为 VERIFIED。真实设备发现、sysfs layout/配置读取、ODR/量程/带宽/FIFO、来源独立审计及目标流验收仍缺；Windows/macOS 继续延期，REQ-029/M5/M6 未授权。

### 历史交接记录

以下内容按当时 revision 与 PR 状态保留；当前恢复状态以上方 `maef:current` 摘要和 GitHub 实时 PR 为准。

- PR #32 的事件缓存、GUI TCP 录制、虚拟 IIO fixture 已 squash 集成到 main merge `74f43128287d8affdb9f71607fa830cc179d9422`；最终 PR head `9298b12fe3ecdb94ddd90945e3a9fbc38c59f708` 的 3.11/3.12 CI 成功，独立技术评审无阻断（PR 评论 `https://github.com/zwdjoin/imu-analyzer/pull/32#issuecomment-7438612682`）。M4 仍未正式验收。
- 当前分支 `feat/m4-linux-iio-provider` 基于上述 main；实现提交 `9833185d863f2ff83108c608a71d268d5364fc1b` 增加 `IioDeviceProvider` 与 `capture-iio DEVICE LAYOUT OUTPUT`：仅打开调用方明确选择的 buffer 路径，read-only/nonblocking；不做设备发现、sysfs 读写、配置写入或 buffer 启用，要求外部已预配置；explicit layout JSON 定义 scan ABI。requested 配置可保存到 sidecar，effective 始终 unknown，device source 分类固定 unspecified；TEMP 必须用 degC，fake fixture 走独立 simulated virtual provider。未访问真实硬件。
- 精确实现提交回归 171 passed，Ruff 通过，MAEF 0.2.3 requirement check 43 项 VALID/exit 0；证据 `quality/evidence/m4-iio-*9833*`。MAEF `progress record` 已到 revision 52；progress check 应保持 VALID，task `M4-STREAM-RECORDER` 仍 IN_PROGRESS。提交/PR/CI/独立评审待本批完成。MAEF 0.2.3 上游为 `e760a89e274a881ca820599bb57a066dc2cb0ce4`，隔离安装 `/tmp/maef-0.2.3-venv`；环境共享 CLI 仍 0.1.0。项目 Skill 副本显式同步到 0.2.3 且摘要匹配；云 Skill 可读，宿主自动发现/加载仍 UNKNOWN。MAEF Issue #64 实时 CLOSED；官方恢复仍 NEEDS_REVALIDATION/exit 1，历史 51 stale tests/17 M1/M2 tasks 保留且不绕过。scope-audit 的 TASK-NNN 与项目 M4-* task ID 不兼容，未造第二 task ID。
- revision53 复核修复：独立评审针对原 PR #33 head `826c508e1fad3bad33b546ee232f9422722cf8ee` 指出 IIO 超大 frame layout 可触发巨量读取；已限制 frame 为 65,536 bytes、decoder 单批读取为 1 MiB、frames_per_batch 为 1–256，并增加 pipe 测试核验只读/非阻塞 flags、EAGAIN 时部分帧保留及恢复读取。软件回归 173 passed，Ruff 通过；最终正式需求记录由 MAEF requirement check 43 项 VALID/exit 0。
- MAEF 0.2.3 `progress record` revision60/`progress check` VALID。推送后的官方 `progress recover --remote --pr 33` 结果已存 `quality/evidence/m4-iio-recovery-r60.json`：NEEDS_REVALIDATION/exit 1、`ready_to_resume=false`，115 stale tests（M1 30、M2 21、M3 12、M4 52）与 22 stale tasks。恢复器将 task 实现 SHA 至当前 head 间命中 `allowed_paths` 的变化判为 stale：M4 task 基线 `81abd5b` 之后命中 `HANDOVER.md` 和 4 个 `quality/evidence/m4-live-event-*` 文件；M1–M3 各任务也有源码、测试或文档在旧实现提交后变化。依赖 stale tasks 的 71 项 required tests 状态为 REQUIRED_STALE，44 项历史测试为 HISTORICAL_UNRESOLVED；其中 M4 的 174 项回归与 task 实现 SHA 匹配，但所属 task stale 仍导致 required-stale。MAEF Issue #64 已 CLOSED（PR #69 合入）；目前证据指向项目进度允许路径变化触发的保守 stale 判定，历史记录均保留，本轮未改 MAEF 源码。
- PR #33 实时快照（更新本 HANDOVER 前）：head `2b5a9565c94c3ecb8050c09bd13491825f1929ad` 的 Python 3.11/3.12 checks 均 SUCCESS（run `47528458543`）；独立评审评论 `https://github.com/zwdjoin/imu-analyzer/pull/33#issuecomment-7439302535` 确认产品代码无阻断，并要求修正过时交接状态。GitHub branch-protection REST 查询返回 403 Resource not accessible by integration，具体规则无法读取；当时 PR `mergeStateStatus=CLEAN`、`mergeable=MERGEABLE`。PR #29 已合并。以下修订会更新该 PR 的恢复状态及 REQ-024–028 追溯；新 head 的 CI/评审需重新核对。
- M4 交付证据：IIO CLI 与 GUI TCP capture 复用 bounded event-window recorder；IIO 事件文件带 layout JSON/hash，GUI 显示独立事件输出并区分 disabled/no-trigger。PR #33 尚未并入 main，也未达到真实设备验收。当前全量 174 tests、Ruff、MAEF requirement check 43 项 VALID；本地代码评审见 `quality/evidence/m4-live-event-review-r59.md`，最新远端评审按 PR 评论与新 head 核对。实际 IIO 驱动/layout/单位/ODR/量程/带宽/FIFO、配置写入、来源核验、目标速率和真实采集仍需设备环境另行授权；REQ-IMU-029/M5/M6 未授权。

- 最新恢复（MAEF revision 46）：PR #30 已合并，main merge `d85e50d92d8e7ede5734658bb16cf32e7e41cd00`。本地新修复 `541c17e395cda3faef12748620a1119392219332` 补上 JSON 行中途 EOF 的 gap/重连；上一轮评审提出的 reset 重连、分块哈希、显式无限录制和 measured 文本校验也已闭环。M4 TCP provider/连续录制软件切片仍不写硬件配置，TCP source 保持 unspecified，fake 为 simulated；REQ-024/025/026 标准不变。事件前后缓存与 GUI 实时采集仍待后续 M4 切片，REQ-028 实际有效配置/频响待目标设备验证。
- revision 46 通过 MAEF 0.2.2 `progress record` 记录 M3/M4 任务范围和匹配测试。新增断点回归后，目标测试 17 项、全量 155 项通过，Ruff 通过，需求校验 VALID/exit 0；`progress check` 为 VALID/exit 0（24 tasks/88 tests）。官方 `progress recover --summary` 为 NEEDS_REVALIDATION/exit 1、`ready_to_resume=false`，仅保留既有 51 项 stale tests/17 项 M1/M2 stale tasks；M3 事件、M4 provider-core 和当前 M4-stream 任务已与对应测试对账。恢复摘要与证据见 `quality/evidence/m4-stream-recovery-r46.json`、`m4-tcp-stream-validation-r45.md` 和相关 revision 43/45 检查输出。MAEF Issue #64 仍 CLOSED（PR #69 修复），没有修改 MAEF 源码。
- PR #31 中代码已推送，EOF 中途重连等最终代码 head `d4c15cdcd3f97ab3da8622de1c7df186b4b860aa` 获独立评审无阻断（评论 `https://github.com/zwdjoin/imu-analyzer/pull/31#issuecomment-7438055516`），CI run `47520303251` 的 Python 3.11/3.12 均成功。评审指出此前恢复段落把 `040912b` 误称实时 head且把 `541c17e` 误称未推送，现已更正。该 checkpoint 提交只更新项目交接/进度/证据，代码与测试未变化；合并前仍须以 GitHub PR #31 的当前 head 与 checks 为准。下一项继续 M4 事件前后缓存和 GUI 实时采集/显示。真实 IIO/TCP 实测、硬件配置写入、实车均未执行且仍需按环境单独授权；REQ-029、M5/M6 未授权。
- PR #29（授权提交 `1f3610631065498d3cd5b8ef804eb2bd89dd8675`）已合并，main merge `b760d2a6d0ceda881ab31d65d44cfd035efd9fe3`。PR #26–29 已集成；M3 软件证据仍见 `docs/M3_SOFTWARE_ACCEPTANCE.md`，唯一需求权威为 `docs/PRODUCT_REQUIREMENTS.md`。
- MAEF 上游 main 已更新为 0.2.2（`21d5518355ee00856278799b97cc71cd9b126a6e`）；本机另在 `/tmp/maef-0.2.2-venv` 从该上游提交安装隔离 CLI。MAEF PR #69 已合入并关闭 Issue #64，修复了当前必需测试与已被替代历史测试的恢复判定；本轮已用 0.2.2 实际运行 `progress check`/`recover`，旧版本 0.2.1 与 Issue OPEN 的历史描述不再适用。原生 MAEF Skill 包 `maef:maef-native-development` 在本会话可发现并已显式读取；Skill API 不提供与上游 0.2.2 的版本/同步校验信息，故只确认可加载，不声称其内容与 0.2.2 完全同步。没有修改 MAEF 源码。
- PR #30（`feat/m4-provider-core`）已开放，首个产品 head `8a866a4bb6d70a1d499f407cc4b9f6ca6238cdae`。实现 provider/batch 契约、fake 与虚拟 IIO 纯软件切片、来源/构建/温度追溯以及 gap/时钟/单位保真。138 项全量测试、Ruff、需求校验和独立技术复审均通过；评审提出的单位混用、批次缺失被误报为样本数及按批时钟元数据覆盖问题已经修复。最终 head 与对应 CI/评审以实时 PR 为准。
- MAEF progress revision 40 已由 0.2.2 `progress record` 记录：M3 三个共享事件工作流任务及 M4 provider core 均以同一实现提交的全量测试、Ruff、需求校验重新对账。`progress check` 为 VALID/exit 0（24 tasks/70 tests）；`recover` 仍按官方结果为 NEEDS_REVALIDATION/exit 1，51 个 stale tests、17 个 stale tasks 均属于原 M1/M2 证据；这些旧 ID/失败未删除。Issue #64 的恢复逻辑问题已由 MAEF PR #69 修复并关闭，不再是框架缺陷。实际恢复摘要见 `quality/evidence/m4-recovery-r40.json`。
- PR #30 已开放；本批需求、测试证据和 revision 40 checkpoint 均在该功能 PR 中。`m4-provider-core-local.md` 保留最初 135 项结果和 MAEF 0.2.1 的修复前快照，因为历史进度记录引用其原始 SHA；修复后三项评审问题后的权威验证是 `m4-provider-core-validation-r38.md`。最终 PR head 的 CI/评审及集成状态以实时 GitHub 为准。下一项已授权的软件任务是 TCP/连续流录制、断连恢复、丢样诊断与有界事件前后缓存；继续复用 CSV/sidecar、`ImuRecording` 和 M1–M3 分析。真实硬件、配置写入与采集仍另行授权，REQ-029、M5/M6 未授权。
- 每个相关产品 PR 同批维护原 REQ 的实现范围、测试、集成引用和剩余缺口；无需求影响的变更不强制改需求文档。合并事实以实时 GitHub 为准，不仅为记录 merge SHA 另开 PR。完成软件交付后逐项报告真实验收缺口，不自动进入 M5/M6。

## 历史 M3 独立软件验收与恢复入口（正式决定前）

- 基于 main merge `d3b9ce25dde2d0e64bbb0ce468c393296243165f` 和 PR #25 实际交付，软件证据与逐项剩余缺口见 [`docs/M3_SOFTWARE_ACCEPTANCE.md`](docs/M3_SOFTWARE_ACCEPTANCE.md)。复用 PR #25 最终 head CI（Python 3.11/3.12 成功）、独立评审及 126 项全量回归；本次未重复回归。
- REQ-IMU-019–024 均继续保持 `IMPLEMENTED`，等待项目验收主体正式确认。REQ-023 的软件语义分离标准有充分实现/测试证据，行为推断仍为 unknown。REQ-024 的 raw 事件切片、数据指纹、算法 ID/参数存在，但缺显式 measured 来源类别和构建 commit 追溯。真实环境、设备校准、标注数据与准确率均未验证。
- M4 仅保留方案准备：REQ-IMU-025–028 最小 IIO 纵切片、接口、采集/验证方案均在该报告中；用户本轮明确要求 M4 仍需独立授权。没有开始实现、任务创建、硬件接入或数据采集。
- MAEF 上游 main 现为 0.2.1（commit `35e2940bb276bcc53edfc6f0c6927bd53bc4d021`），当前隔离 CLI 仍为 0.2.0；Issue #64 仍 OPEN。并已直接检查 0.2.1 `src/maef/progress.py::_test_evidence`，确认旧测试 commit 与任务当前实现 SHA 不匹配时仍进 stale_tests；上游对应测试继续断言该路径。本轮未运行隔离复现，也未升级 MAEF或重写历史。旧 `r35` recover 是 PR 合并前快照，后续若需 MAEF 任务恢复，应按官方当前版能力刷新并保留 `NEEDS_REVALIDATION` 原状。
- 在当前产品 main `8ebbc472ebef7a5b223c1ab93501770fe8b47cc4` 实际运行 MAEF 0.2.0 本地只读 recover：revision 35，`NEEDS_REVALIDATION`/exit 1，59 stale tests、17 stale tasks、ready_to_resume=false。摘要持久化于 `quality/evidence/m3-acceptance-recovery-current-main.json`。该命令未查询实时 GitHub PR，缓存远端 refs 的限制保留；不要把它误报为远程 PR 复核。
- 恢复时不要重做已通过的 M3 软件功能。先等待主体确认逐项软件验收建议；补证若涉及真实测量须取得相应独立授权。M4 只有另行授权后从 REQ-IMU-025 起执行。

## 历史验收决定及实施授权（2026-12-05，M3）

2026-12-05 用户（项目验收主体）在当前 IMU 分析软件 ChatGPT 项目会话明确确认：
- 正式验收通过 REQ-IMU-014 至 REQ-IMU-018，保留 `docs/M2_SOFTWARE_ACCEPTANCE.md` 的逐项范围限制，尤其 REQ-IMU-018 仅代表性 GUI/CLI 数值一致，非全字段等价。
- REQ-IMU-013 软件实现与合成参考证据保留，真实设备标定及温度补偿验收延期，保持 IMPLEMENTED，不阻塞后续软件研发。Windows/macOS 实机及原生文件对话框验收继续延期。
- 批准 M3 全阶段正式需求 REQ-IMU-019 至 024（环境噪声基线、有效振动事件分割、动态强度分级、规则波形分类、输出语义分离、事件记录与验证集），独立授权自动持续研发。既有 M1 遗留范围内修复授权继续有效；M2 已交付功能按需修复回归，不重复开发，不擅自改变验收标准。
- 在本仓库自主细化需求、设计、拆解、实现、测试、评审、修复、集成，沿用 MAEF 需求管理及原普通功能 PR 质量门禁后自动合并规则。相关测试/回归、适用独立评审、需求校验、最新 PR head 必需 CI、无未解决阻断及仓库保护均须满足；低风险文档沿用现有适用门禁。
- M3 采用可调实验阈值及可复现合成/参考样本先交付软件；真实背景、安装/量程校准和标注数据不足时如实保留实测缺口，不伪造数据，不把候选 mg 分档定为量产阈值，不宣称真实碰撞准确率。检测、强度、波形与行为独立输出，允许 unknown。既有真实样本验收标准不因延期其他需求而取消。
- M4–M6、额外候选、重大架构/公共契约变更、不可逆操作、MAEF 源码修改、额外硬件/实车采集及敏感资料公开未授权。框架问题走上游 Issue。授权持续至 M3 可交付范围完成、用户撤销/变更或真实停止条件；普通任务完成不停止，真实数据缺口只阻塞受影响验收。

## 历史恢复入口（M3，PR #25 合并前）

- 用户最新授权已随 PR #24 合并至 main：merge `119267d8e6e65907e9146cc317ca3da51b15f08e`；M2 REQ-014–018 正式验收，013/跨平台限制和 M3 授权如本页首节。授权与 CI 的实时证据以 GitHub PR #24 为准。
- M3 产品实现提交 `77089b2d891480ee9a231c33b33ec8a54917976e` 覆盖 REQ-019–024 的 API、CLI 与 GUI 事件分析；PR #25 开放中，当前分支 `feat/m3-event-baseline`。独立审阅在原 PR head 提出的两点非阻断建议已修复：短时高峰现标作 `short_transient_high_crest` 并在 GUI 显示为实验规则；检测窗与事件 RMS 按真实经过时间梯形加权。126 项全量本地测试及 Ruff 通过，测试工件为 `quality/evidence/m3-event-workflow-r35.md`。六项需求均保持 IMPLEMENTED，不标 VERIFIED。
- MAEF 上游 main 为 0.2.0，Issue #64 实时状态仍 OPEN。progress revision 35 的 `progress check` 为 VALID/exit 0、22 tasks/64 tests、acceptance NOT_ASSESSED；执行摘要只因延期的 M1 Windows/macOS 实机验收为 INCOMPLETE。官方 `progress recover --summary` 为 NEEDS_REVALIDATION/exit 1，59 stale tests / 17 stale tasks：53 个旧测试/17 个旧任务来自 #64，另 6 个 M3 测试是两个已被后续实现 SHA 取代的历史运行；当前 `77089b2` 三个测试及三项 M3 任务均非 stale。未删除历史或绕过状态机。证据见 `quality/evidence/m3-progress-check-r35.json`、`quality/evidence/m3-recovery-r35.json`。云端宿主 Skill 可发现且本会话已加载，但副本比上游 MAEF 0.2.0 Skill 包旧；按隔离读取的上游规则执行，未修改框架源码或项目安装。
- 当前 `.maef/progress.json` revision 35 已保存最新 M3 实现及测试结果。质量门禁最终应以 PR #25 最新 head 的 CI 和刷新后的独立审阅为准；PR URL `https://github.com/zwdjoin/imu-analyzer/pull/25`。保留 revision 31–35 历史快照。
- MAEF 0.2.0 远端恢复证据 `quality/evidence/m3-recovery-r35-remote-pr25.json` 显示远端查询成功；当时 PR #25 head `20aeb90f15562e4fd611e1354fae757dcc2ffc25` 为 OPEN，可合并，CI run `47510146548` 的 Python 3.11/3.12 均 SUCCESS。精确 head 的独立只读审阅无阻断，记录于 PR comment `https://github.com/zwdjoin/imu-analyzer/pull/25#issuecomment-7436574515`；其中两项建议已实现并通过该 head CI。MAEF 远端 recover 仍因历史与 superseded 记录返回 NEEDS_REVALIDATION；不将该框架恢复状态当作 PR 产品质量门禁或产品验收。
- 新会话从最新 main 与本授权 PR 恢复，先读当前摘要、相关需求及必要证据。执行需求校验及适用 progress recover；按影响范围复用有效测试，不因旧证据警告重复开发或无差别重测。若框架缺陷仍在，记录真实阻塞，继续独立且已授权的 M3 软件切片。
- 下一步：核对当前 PR #25 最新 head、必需 CI、审阅和仓库保护；在所有门禁对精确 head 通过后自动合并。随后提交 M3 逐项产品验收建议，并保留真实标定、真实噪声/温度、误报/漏报、真实标签准确率和跨平台缺口；MAEF VALID、CI 成功或任务 DONE 都不等于正式产品验收。无需为填写 merge SHA 单独开状态 PR。

## 历史初始化授权（2026-12-04）

2026-12-04 用户明确授权：保持公开仓库、只提交通用技术资料；自主持续研发 M1；可完善 M1 需求/设计并自动开发、测试、评审、修复和集成；普通功能 PR 通过质量门禁后可自动合并。当时不得实施 M2+、修改 MAEF 框架源码、绕过仓库保护或暴露敏感资料；M2 授权已由下文 2026-12-05 新决定更新。

## 历史实施授权（2026-12-05，M2 用户确认）

用户原意：M2 全阶段自动持续研发；允许并行处理不扩大范围的 M1 遗留产品问题；继续使用 MAEF 已有需求管理功能；普通功能 PR 通过质量门禁后允许自动合并。

- 需求批准范围：正式记录 REQ-IMU-013 至 REQ-IMU-018 的 M2 专业信号分析；其中 REQ-IMU-018 的事件检测/分类及事件报告仍属于后续阶段，不在本次授权内。技术候选参数、性能阈值及实车结论不因本次阶段批准而自动定案。
- 实施授权：在 IMU Analyzer 仓库内自主细化上述需求、详细设计、拆解任务、开发、测试、评审、修复、集成和维护需求记录。允许并行处理 M1 遗留缺陷及必要测量；不批准新的性能门槛或范围扩展。Windows/macOS 与原生文件对话框验收仍延期，有真实环境时可补齐，不阻塞 M2。
- 普通功能 PR 仅在相关测试与回归、适用的独立技术评审、需求记录校验、最新 PR head 必需 CI 通过、无未解决阻断且仓库保护允许时自主合并。低风险文档按现有适用门禁。不得绕过保护、伪造批准或证据。
- M3–M6、额外候选、重大架构/公共契约改变、破坏性操作、框架源码修改、实车数据采集或公开敏感资料均不获本次授权。框架缺陷通过上游 Issue 反馈。
- 本授权至 M2 交付范围完成、用户撤销/变更或真实停止条件出现为止，不因普通任务结束或会话切换而失效，也不自动延伸至下一阶段。
- 批准来源：2026-12-05 当前 ChatGPT IMU 分析软件项目会话的用户明确确认。本记录分别保存需求批准与实施授权，不代表任何 M2 功能已实现或正式验收。

## 历史状态（M2 授权前后快照，2026-12-05）

- 当前阶段验收决定及证据见 `docs/MVP_ACCEPTANCE.md`、`docs/MAEF_VALIDATION.md` 最新章节。本次授权写入前的主线为 PR #7 合并提交 `eb908b442808f38a34f243aae5609836c2a613fa`；此前需求对账基于 `2501ef93a96d8b1584c1930f7c90398372558edb`；PR #6 已合入，squash merge `f576733d19a80bca50c7586b006016285f4ee422`，CI run `47480084416` 的 Python 3.11/3.12 均成功。PR #5 记录 Linux 阶段已接受、Windows/macOS 延期；后续以 GitHub 实时 main/PR 为准。
- 用户延期 Windows/macOS 实机及原生对话框验收，当前 Linux 阶段已接受；全平台验收未完成。MAEF revision 13 保留三个任务 DONE、core VERIFYING、平台 BLOCKED；`progress check` VALID，`recover` 仍 NEEDS_REVALIDATION（旧任务实现路径后续改变）；上游 #46/#48 已反馈，修复状态须按实时上游核对。M2 已获下述新授权。
- 新会话优先读取最新验收/验证记录、revision 13 checkpoint 及实时 GitHub 状态；不重复开发已集成功能。需求记录校验、根因、隔离负例和 PR #6 证据见 `docs/MAEF_VALIDATION.md` 与 `quality/evidence/maef-requirement-check-20261205.txt`。
- 唯一正式需求记录为 `docs/PRODUCT_REQUIREMENTS.md`；历史材料仅由 `docs/REQUIREMENT_SOURCES.md` 提供来源。每次需求新增/变更先查重并更新原 REQ，区分需求批准、实施授权、实现、集成、测试及验收；运行 `maef requirement check --registry docs/PRODUCT_REQUIREMENTS.md` 后按实际退出码确认。当前需求管理应用及根因证据见 `docs/MAEF_VALIDATION.md` 的“需求登记实际应用与未落实根因”章节。

## 历史恢复点（PR #23 验收确认前）

最新恢复点为 MAEF progress revision 30，主线 `dc86960e43195a6f090b910e95952c955300ed87`。M2 软件需求级独立核对和逐项建议见 `docs/M2_SOFTWARE_ACCEPTANCE.md`：REQ-014–018 等待项目验收主体确认，确认前原状态为 IMPLEMENTED；REQ-013 保留真实设备标定、温度轨迹和实测误差缺口，并提供采集/验收方案。MAEF `progress recover --remote --pr 22` 当前实际为 NEEDS_REVALIDATION/exit 1，53 个测试记录与 17 个任务记录需复核；MAEF Issue #64 OPEN，禁止删除历史/绕过状态机/修改框架源码。Windows/macOS 验收延期；M3–M6 未授权。下一步由验收主体逐项确认 014–018；REQ-013 待实测数据。

## 历史交接快照（PR #1）

- MAEF 0.1.0；Skill `maef:maef-native-development` 在当前会话显式加载。上游固定版本及环境证据见 `docs/MAEF_VALIDATION.md`。
- `main` merge commit `0e1ca8966eec1bb93cc04e98f9636fe74645a4fa` 来自 PR #1 squash merge。PR head `9372fe05584af064520a8c50be55622094794c13` 与主线 tree 完全一致。
- 已集成六轴模型、模拟、CSV/JSON、统计 CLI、波形 UI、播放/暂停/定位及 GUI 打开/保存/重载往返。实现提交 `070a6e2a71056eea0b4f261c5bd470f4cac65a7a` 的 17 项本地测试和 Ruff 通过；Actions run `47311172454` 在 Python 3.11、3.12 上 lint、核心测试和 Qt offscreen GUI 测试通过。合并提交与 PR head 为同一 tree。
- PR #1 `https://github.com/zwdjoin/imu-analyzer/pull/1` 已于 2026-12-04 合并；没有 review 记录，普通 squash merge 成功且未使用保护绕过。
- MAEF `M1-RECORDING-PLAYBACK`、`M1-GUI-FILE-FLOW` 为 DONE。`M1-SIGNAL-CORE` 留在 VERIFYING：原 fencing token 已过期，0.1.0 CLI 不能对 VERIFYING 任务续租或重新领取，finish 被拒；保留证据，不改框架源码。
- M1 尚未全部验收：Windows/macOS 真实桌面与原生文件对话框行为未验证。云端 headless CI 不能视作跨平台桌面验收。
- 进度与测试证据见 `.maef/progress.json` revision 8、MAEF runtime 状态及 `quality/evidence/`。本地运行时数据库不替代版本控制进度快照。

## 历史恢复说明（PR #1，当前以最新章节为准）

先运行 `maef progress recover --project . --remote --pr 1 --evidence-path .maef/progress.json --evidence-path quality/evidence`，确认 PR #1 的 merge SHA；读取 `AGENTS.md`、`CODEX_START.md`、`docs/`。M1 产品实现已在 main。下一步是 Windows/macOS 真实桌面与原生文件对话框验收；Linux 云环境不能替代这些平台。MAEF core 任务保持 VERIFYING，不能复用已过期 token，也不能修改 MAEF 源码来绕过状态机。
- 本地可复制 zipapp：源码 build commit `456a9e6aa35530d4bd537d57d0255aaf82bf19b3`，`/tmp/imu-collector.pyz` SHA-256 `ec5f5e3ffc6312aa41f95cef093df2a4f710a4435b27785ab8516e82494d5aac`；Python 3.10.15 `-S` version/help 和 simulated IIO 只读脚本 smoke 通过。该包仅在 x86_64/glibc 2.41 模拟树运行，非 TBOX/ARM64 证据。其版本输出和完整模拟检查输出见 `quality/evidence/m4-hw-deployment-final-package-*`。
- PR #42 首轮独立审查针对 head `78b44c92c76693fd9bf5d4952de6a3522b55895f` 提出 build SHA dirty 标记和异常 JSON 类型处理两项修正；修正后 263 项 Python 3.11 全量测试、11 subtests，Python 3.10 专项 44 项、Ruff 均通过。PR 更新后的最终 head、CI 和独立复评需再核实；真实 TBOX 输出继续待用户。
- MAEF 官方 `progress record` 已推进到 revision 83，新增 build provenance/summary robustness 修复及对应 Python 3.11/3.10/Ruff 证据；`progress check` VALID。PR #42 首轮评审要求修正已在代码 commit `d50a2f40a0db9a93eef84472055e75d4006dc1f6` 完成，等待推送后的新 head 复评和 CI。
