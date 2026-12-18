# M4 软件收尾与验收建议

日期：2026-12-18。核对基线：GitHub `main` `d9f355c35cb4bf1ab6589ca0d97f43a9c29eb4d6`。

本报告整理 M4 已集成软件、可复用的软件验证证据和仍待真实硬件确认的事项。它不是项目验收主体的正式验收，不改变正式需求状态，也不授权硬件操作、M5/M6 或 MAEF V0.4。

## 当前软件交付基线

- PR #37 Local Validation Edition 已合并，merge `069aefe4e0e455c2b35639894cb44501959948c8`。交付确定性模拟、严格版本化 JSON/CSV 导入、CLI/GUI 诊断和可复制报告。最终 head `9b251010eb190759b2741106cde67dd80f0ccbd1` 的 CI run [50212328876](https://github.com/zwdjoin/imu-analyzer/actions/runs/50212328876) 中 Python 3.11、3.12 均成功；独立 Reviewer 对该 head PASS；本地集成回归 364 passed、39 subtests。REQ-IMU-044 保持 `IMPLEMENTED`，未正式验收。
- PR #38–#42、#45–#46、#48–#49、#51 已合并：Collector C1–C5、IIO/TCP 软件接入、部署和诊断、OverlayFS no-replace 文件发布、Qualcomm IIO 身份核对及受保护生命周期/恢复。PR #46 的 IIO Buffer 代码与模拟覆盖不构成目标设备 Buffer 所有权或真实采集验收。
- PR #53 已合并，关闭 Issue #52。最终 PR head `1e420e4f379e58aa990201c680aa770ea0c18046`，merge/current main `d9f355c35cb4bf1ab6589ca0d97f43a9c29eb4d6`；CI run [50214821844](https://github.com/zwdjoin/imu-analyzer/actions/runs/50214821844) Python 3.11/3.12 均成功，独立复评 PASS。改动确保动态可用磁盘空间不改变 C5 计划摘要，同时仍在执行副作用前重新做实时预检；文件及悬空 symlink 冲突均 fail-closed。
- Issue #50 仍 OPEN/Deferred，等待操作员提供真实 IIO Buffer timestamp clock 证据。不得从历史观察推断设备当前状态。

PR #37 和 #53 的 GitHub formal Review 列表为空。独立 Agent 评审证据来自项目会话中的只读评审，不应描述为 GitHub formal approval。GitHub branch-protection API 返回 403；当时 PR 显示 CLEAN/MERGEABLE 且按既有授权完成集成。

## 需求状态与验收边界

当前状态按唯一正式记录 [`PRODUCT_REQUIREMENTS.md`](PRODUCT_REQUIREMENTS.md)：

| 需求 | 当前状态 | 收尾结论 |
|---|---|---|
| REQ-IMU-024 | IMPLEMENTED | 事件记录/来源/算法与构建追溯软件已集成；真实采集来源独立核验和标注集缺失。 |
| REQ-IMU-025 | IMPLEMENTED | Provider、IIO/TCP、Collector 软件已集成；设备实际 scan layout/权限/驱动连接证据仍需现场核对。 |
| REQ-IMU-026 | IMPLEMENTED | 实时流、TCP 重连、录制及诊断有软件/模拟证据；真实长时间流和目标设备资源表现未验证。 |
| REQ-IMU-027 | IMPLEMENTED | 事件前后缓存和软件工作流已集成；真实 ODR 下触发延迟、覆盖范围、溢出与落盘完整性未知。 |
| REQ-IMU-028 | APPROVED | requested/effective 配置读取、目标硬件有效值和频响证据仍不足；不得升级。 |
| REQ-IMU-044 | IMPLEMENTED | Local Validation Edition 软件已交付；产品正式验收 NOT_ASSESSED。 |
| REQ-IMU-045 | APPROVED | Collector 软件和模拟测试已交付；真实 ASM330LHH/TBOX 验收未完成。 |

不得把需求校验 `VALID`、任务阶段、模拟测试、CI 或 PR 合并自动视为产品验收或 `VERIFIED`。

## 硬件验收剩余清单

本轮没有连接 TBOX、读取 sysfs/IIO、打开真实 Buffer 或 `/dev/iio:*`、停止/改变 Sensor HAL、读 mirror raw、写硬件配置或开展实车测试。

真实验收仍需由获授权的现场操作员按现场步骤提供可复制的终端输出和数据证据，至少包括：

1. 设备/驱动映射、primary 通道、scan layout、有效 scale/offset/ODR、权限及设备关联；配置属性只读核验。
2. 真实短时与连续采集的原始数据、来源声明、设备快照、host/传感器时间戳区别、间隔分布、异常/缺口和文件摘要。
3. 在明确批准且安全的台架上验证真实 IIO Buffer 所有权、采样连续性、时间戳时钟域、过载/丢样和长时间运行。C5 将启用受控硬件生命周期路径；执行前仍须按当前用户授权重新核对计划、实际操作范围和环境状态。不得把本报告视为该操作的授权。
4. TCP 实流断连恢复、采集端/接收端样本数核对、ACK/重传语义、文件关闭及 Analyzer 回读。
5. 经人工标注的静止噪声、正常振动、不同方向/强度轻微冲击、连续/多次冲击样本；统计误报、漏报、延迟、分割误差及类别。不把单次冲击推断为车辆碰撞，不宣称无标注数据的识别准确率。
6. Issue #50 的 timestamp clock 原始属性及 Buffer 样本；如需要任何设备写操作、停止服务、mirror/FIFO 操作或车辆测试，应暂停并申请单独授权。

现场数据应使用新路径保存，保留原始数据及 SHA-256。不得将 simulated 样本标记为 measured，也不得覆盖历史采集。

## MAEF 恢复状态

使用已批准稳定版 MAEF `0.3.16`，未启用候选 V0.4，未修改框架。revision 99 的 `progress check` 为 VALID，但官方远端恢复发现 checkpoint 仍指 PR #53 合并前提交；PR history 和 merge 已核实。恢复器将 245 条历史测试列为 UNKNOWN、34 个任务需复核，并保留 3 条历史失败记录，因此结果为 `NEEDS_REVALIDATION`/exit 1。此为历史证据与任务追溯未全部重新验证，不代表这些功能在当前 main 上测试失败。当前 checkpoint 已在 revision 100 对齐到 main；未清理 UNKNOWN/失败证据，也未强行改任务完成状态。Formal acceptance 为 NOT_ASSESSED。

本次 `maef requirement check --registry docs/PRODUCT_REQUIREMENTS.md`：45 项 `VALID`，exit 0。revision 100 `maef progress check`：VALID/exit 0（35 tasks/245 tests，execution INCOMPLETE，acceptance NOT_ASSESSED）。revision 100 `maef progress recover --remote --pr 37 --pr 53 --summary` 仍为 `NEEDS_REVALIDATION`/exit 1：checkpoint SHA 与 main 相同，不再报告 stale-after-merge；因 checkpoint 没有当前任务/PR reference，恢复器给出 `CHECKPOINT_FRESHNESS_UNKNOWN`。恢复结果还保留 245 个 UNKNOWN 测试、34 个 UNKNOWN 任务、101 个 unresolved tests 和 3 条历史失败（含 Python 3.10 环境缺少 NumPy导致的无关测试导入失败，以及早期 Local Validation 集成调用方式失败）。这些是旧证据/记录状态，不是本次产品回归失败。未删除或改写这些记录，正式验收仍 NOT_ASSESSED。

## 下一步研发建议（本轮不实施）

路线图已有 M5 “样本标注、行为分类、模型评估及报告”；正式需求记录中的 REQ-IMU-030 已为 `PROPOSED`。作为未来可独立云端研发的候选，可考虑先做**离线标注集管理与可追溯评估**：导入已有记录及事件窗口，人工标注类别/未知、标注者和版本；保存原始录制指纹、分割范围、算法/build 版本；以标注集版本运行离线混淆矩阵、误报/漏报、分割和延迟指标，并明确 simulated/measured/unspecified 分层。

候选验收标准：相同输入/标注/算法版本重复评估结果可复现；每项结论可追溯到原始文件与窗口；unknown 可保留；模拟与实测分层不可混算；无实测人工标注时不报告真实准确率。依赖 M4 来源与构建追溯元数据稳定，并需评估隐私、标签定义和标注一致性。与 M4 收尾无代码依赖，但属于 M5 范围；需用户单独授权，本轮未实施、未改变 REQ-IMU-030 状态。
