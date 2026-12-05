# M2 软件功能独立需求级验收核对

## 正式验收决定（2026-12-05，项目验收主体确认）

2026-12-05 用户（项目验收主体）在当前 IMU 分析软件 ChatGPT 项目会话明确确认：正式验收通过 REQ-IMU-014 至 REQ-IMU-018，保留本报告逐项软件验收范围限制；REQ-IMU-013 真实设备标定及温度补偿验收延期，保持 IMPLEMENTED，不阻塞后续软件研发。

| 需求 | 正式决定 | 验收边界 |
|---|---|---|
| REQ-IMU-013 | IMPLEMENTED，实测延期 | 软件与合成参考齐备；真实设备量程、标定姿态、温度轨迹、留出误差及批准容差仍待核对 |
| REQ-IMU-014 | VERIFIED | 已知输入幅频响应、边界、参数追溯及 raw 保留；不包括零相位、设备级性能或未经实测的平台承诺。 |
| REQ-IMU-015 | VERIFIED | 独立数学参考、公式、单位和边界；描述性特征不等于碰撞或行为分类。 |
| REQ-IMU-016 | VERIFIED | 已知信号频率/幅值、Nyquist/源带宽与分辨率；不承诺超出来源带宽的性能。 |
| REQ-IMU-017 | VERIFIED | 已知不规则信号误差、抗混叠、原始时间轴保留与显式重采样；插值不恢复原采集缺失的信息。 |
| REQ-IMU-018 | VERIFIED | 参数与算法版本、raw/derived 报告、GUI/CLI 代表性数值一致（ACC RMS、主频、频带能量、滤后 RMS）；不宣称所有报告字段、所有序列及 ACC/GYRO 输出逐项等价。 |

依据：本报告原独立核对由 PR #23 集成（merge `f6e258f3a03ea7a86a4d72ded5b1823e6e8a6136`，最终 head `8d639b6c1d6a6321e08da2e2ac322562723d6e07`，CI run `47503331577` 成功）。本次确认不是新增测试、平台实测或整套设备性能验收。下方原始核对报告保留当时建议和历史状态，当前正式状态以本决定与 PRODUCT_REQUIREMENTS.md 为准。M3 另获实施授权，见 HANDOVER.md；不由本验收自动推出 M4+ 授权。

## 历史核对报告（PR #23，正式决定前）

日期：2026-12-05（Asia/Shanghai）。本文件是针对正式需求的证据核对与验收建议，**不是验收主体签署的正式验收决定**。需求状态继续为 `IMPLEMENTED`，待项目验收主体确认后才可按 MAEF 规则更新为 `VERIFIED`。

## 范围和决定规则

依据 `docs/PRODUCT_REQUIREMENTS.md` 的 REQ-IMU-013 至 REQ-IMU-018 原文验收标准，并对照 `docs/REQUIREMENT_SOURCES.md`、`docs/SIGNAL_ANALYSIS.md`、当前 main、测试、PR 集成证据和 MAEF 恢复记录。M2 软件功能可独立核对；REQ-013 的真实设备标定/温度实测缺口不自动阻断其它五项。模拟数据、数学参考、CI 成功、PR 合并和 MAEF 只读校验均不等同正式需求验收。

| 需求 | 核对结论（建议） | 当前正式状态 | 主要证据 | 剩余缺口 |
|---|---|---|---|---|
| REQ-IMU-013 | 软件功能已实现、合成数据可复核；真实设备验收不满足，整体不建议 VERIFIED | IMPLEMENTED | PR #12/#18/#19/#22；`tests/test_calibration.py`、`tests/test_temperature.py`、`tests/test_calibration_fit_cli.py`、`tests/test_analysis_workflow.py`；下节实测方案 | 无真实标定姿态、温度轨迹、留出实测误差报告和已批准容差 |
| REQ-IMU-014 | 软件验收标准有现存证据覆盖；建议验收通过 | IMPLEMENTED | `tests/test_filtering.py`；`quality/evidence/m2-pr14-review-8176199.md`；PR #14 CI run `47487873546`，双 Python 版本通过、独立技术评审；PR #17 工作流 | 正式验收主体确认。验收范围不包括未经声明的零相位或设备级性能承诺 |
| REQ-IMU-015 | 软件验收标准有独立数学参考证据覆盖；建议验收通过 | IMPLEMENTED | `tests/test_time_domain.py`；`quality/evidence/m2-time-domain-local-a4bc4d5.md`；PR #15 CI run `47489970282`、双版本及独立评审；PR #17 GUI/CLI 工作流 | 正式验收主体确认；描述性特征不等于碰撞识别/分类 |
| REQ-IMU-016 | 软件验收标准有已知信号、Nyquist 和分辨率证据覆盖；建议验收通过 | IMPLEMENTED | `tests/test_spectral.py`；`quality/evidence/m2-frequency-local-d911964.md`；PR #16 CI run `47491225726`、双版本及独立评审；PR #17 UI/CLI 集成 | 正式验收主体确认；未声明超出传感器源带宽的性能 |
| REQ-IMU-017 | 软件验收标准有不规则信号误差/拒绝静默分析证据覆盖；建议验收通过 | IMPLEMENTED | `tests/test_sampling.py`；`quality/evidence/m2-sampling-validation-8176199.md`；PR #10/#14 集成，PR #14 CI run `47487873546` 双版本及独立评审；`tests/test_analysis_workflow.py` | 正式验收主体确认；插值不能恢复原采集不存在的信息 |
| REQ-IMU-018 | 参数、版本、raw/derived 和 GUI/CLI 代表性结果一致证据覆盖；建议在声明测试边界下验收通过 | IMPLEMENTED | `tests/test_analysis_workflow.py`；`quality/evidence/m2-analysis-workflow-local-fa7f894.md`；PR #17 CI run `47494545842` 双版本及独立评审；PR #22 更新的温度来源/摘要 | 正式验收主体确认。既有 parity 测试比较代表性数值（时域 RMS、主频、频带能量、滤后 RMS），并非逐字段/所有 ACC 与 GYRO 输出等价测试；两端调用共享分析核心 |

## 逐项软件证据及核对

### REQ-IMU-013

正式标准要求可复现标定方法报告坐标、偏置及静态/动态分量误差，并在真实量程未知时明确未知。代码可载入显式仿射校准、拟合多姿态偏置/变换和温度偏置系数，支持时序温度 CSV、按 ACC/GYRO 时间轴插值且不外推；测试使用已知合成参数核对可恢复性、诊断、原始数据保留和算法输入约束。PR #22 已合并：merge `dc86960e43195a6f090b910e95952c955300ed87`；最终 feature head `8449616657e5d9dcf373aedae622a9ee731a488a` 的 Actions run `47500050701` 双版本成功，并有独立技术评审。主线集成事实已核实。

以上是软件能力与合成数学参考证据，不是传感器性能实测。当前没有设备真实量程/坐标定义、稳定实测姿态数据、完整温度轨迹、留出校准误差或经项目主体批准的误差阈值；不可填造数据，需求保持 IMPLEMENTED。量程未知必须继续显式标记未知。

#### 后续真实标定采集数据格式

**姿态拟合 JSON**（每个传感器单独采集/拟合；数字为空待采，不是样例测量）：

```json
{
  "sensor": "acceleration",
  "input_unit": "<设备原始单位，例如 counts；填写实际值>",
  "unit": "m/s^2",
  "reference": "<设备/安装/夹具/参考仪器/坐标约定/采集批次>",
  "measured_means": [],
  "expected_vectors": [],
  "temperatures_c": [],
  "reference_temperature_c": null
}
```

运行 CLI 所需键与限制：`sensor` 为 `acceleration` 或 `angular_velocity`；`measured_means` 和 `expected_vectors` 必须是同形 `N×3` 数组。无温度项拟合至少需要四个非共面姿态；温度拟合至少需要五个姿态/温度样本（联合设计矩阵包含三轴、温度差和截距），并且满秩、条件数不高于实现限制。温度字段成对提供，每个姿态一个温度及参考温度。将 JSON 占位说明替换为实采内容后运行：

```bash
imu-analyzer fit-calibration poses.json calibration.json
```

温度日志另存为严格 CSV `time_s,temperature_c`，两列均为有限数，时间严格递增；时间使用记录共同的单调 elapsed-time 基准，必须完整覆盖 ACC 和 GYRO 各自记录时间范围，不允许外推。分析时用 `imu-analyzer analyze recording.csv --calibration calibration.json --temperature-csv temperature.csv --features --report report.json`。报告会保存输入源、SHA-256、温度区间及采样数。实际传感器量纲、量程、坐标、时间基准必须由操作者记录，软件不推断。

#### 采集场景与标定方法

1. **加速度计坐标与静态偏置/比例/非正交性**：固定最终安装状态或记录夹具变换，将传感器依次置于六个已知静态方向（+X、−X、+Y、−Y、+Z、−Z）。参考向量由当地重力参考及已记录机体坐标约定产生，不预设当地重力数值；每一姿态稳定后采集原始 ACC 时间戳/三轴值，记录稳定区间、均值、离散程度、单位、固件量程设置和夹具方向。仅稳定均值写入姿态表。六面不平行姿态可检查三轴拟合；若实际结构允许，应另采未参与拟合的倾斜留出姿态。
2. **陀螺仪偏置和尺度/轴映射**：在具备已知角速度的转台/夹具上，逐轴施加正、反方向的已知角速度；只做静止零速不能独立验证尺度。记录参考仪器及溯源、方向、角速度、单位、稳定窗口和原始三轴均值。无法取得可溯源角速度参考时，只能报告静止偏置，不声称完成全矩阵陀螺仪标定。
3. **温漂**：在传感器规格允许的稳定温度点重复相同姿态/角速度序列。温点要有足够跨度且稳定，不虚构工作温区；温度记录器应与 IMU 时钟对齐并全程覆盖。拟合温度项至少需要不同温度且联合设计矩阵满秩、条件数满足程序限制；保留拟合姿态/温度点和未参与拟合的温度/姿态留出集。
4. **静态/动态分量验证**：保持已知姿态采集静止段，记录参考静态向量；使用独立施加并由参考设备记录的动态运动段验证分量对齐、单位和残差。不能将所有低频信号默认视为重力，也不以软件输出自证参考真值。

#### 后续实测验收步骤

1. 验收主体先确定设备型号、安装坐标、量程设置、温度范围和可接受偏置/方向/尺度/静态残差/动态残差/温度补偿误差阈值，并留存审批出处；无门槛时只能报告数值，不能声称达到未批准指标。
2. 采集上述带原始时间戳的原始 ACC/GYRO、姿态/转台参考、温度原始读数及元数据；保留不可改写原件和 SHA-256。CSV 可使用产品格式 `acc_time_s,acc_x,acc_y,acc_z,gyro_time_s,gyro_x,gyro_y,gyro_z`，温度用上述独立 CSV；每条记录记录单位、时间基准和缺失/异常情况。
3. 用训练姿态/温度点调用拟合 CLI；复核坐标方向、偏置、变换矩阵、拟合残差 RMS/最大范数、温度系数、参考温度及条件数。保留软件版本、输入摘要和生成校准包。
4. 对未参与拟合的已知姿态、角速度和温度序列加载校准包与温度 CSV，计算校准前后各轴误差、向量误差、静态/动态分量误差和温漂前后误差；核对 raw 数据未变、温度覆盖无外推、CLI/GUI 报告源摘要一致。
5. 由验收主体按预先批准阈值逐项判定。提交原始文件摘要、方法、采集环境、误差表、异常说明及复现命令；只有真实数据及正式批准结论齐备时，才重新评估 REQ-013 并更新原编号状态。

### REQ-IMU-014

**结论建议：满足当前软件功能验收标准。** `tests/test_filtering.py` 的已知多频正弦输入检查低通/高通/带通的幅值响应、采样规则边界与 raw 不变；截止频率非法值和不均匀轴显式拒绝也覆盖。`src/imu_analyzer/filtering.py` 结果携带参数、采样率、因果单程相位方式和启动稳定估算；PR #14 双版本 CI、独立评审证据见 `quality/evidence/m2-pr14-review-8176199.md`。PR #17 在分析报告/UI 中集成原始与滤后波形/谱比较。此结论不对硬件采样性能、零相位或全平台 GUI 实机作额外承诺。**未缺必须补跑的测试**；待正式验收主体确认。

### REQ-IMU-015

**结论建议：满足当前软件功能验收标准。** `tests/test_time_domain.py` 以不等间隔时间、多项式信号及独立算式检查 jerk 和单位；手算 Peak/RMS/crest/Pearson kurtosis、积分能量比、峰数与持续衰减边界；覆盖零/常量信号未定义量、窗口边界、最少样本、ACC/GYRO 独立时钟和显式动态分量对齐/拒绝。`docs/SIGNAL_ANALYSIS.md` 明确描述结果不是碰撞/事件分类。PR #15 合并并通过双版本 CI、独立审查；PR #17 将所选工作流接入 GUI/CLI。详细记录见 `quality/evidence/m2-time-domain-local-a4bc4d5.md` 与 `quality/evidence/m2-pr15-integration-0c04194.md`。**未缺必须补跑的测试**；待正式验收主体确认。

### REQ-IMU-016

**结论建议：满足当前软件功能验收标准。** `tests/test_spectral.py` 以已知单频/多频信号核对 FFT 频率与幅值、DC/Nyquist 归一化、Welch PSD 积分功率、STFT 帧/频率结果；检验分辨率参数、Nyquist 及源带宽裁剪、非均匀轴拒绝和退化通道行为。结果返回窗函数/采样率/段长与频率分辨率；GUI/CLI 组合工作流由 PR #17 集成。PR #16 对最终 head 双 Python CI 成功并有独立技术复核（`quality/evidence/m2-pr16-integration-11c724d.md`）。**未缺必须补跑的测试**；待正式验收主体确认。

### REQ-IMU-017

**结论建议：满足当前软件功能验收标准。** `tests/test_sampling.py` 使用已知规则/不规则正弦与高低频组合，比较重采样前后抗混叠误差；检查采样抖动/漂移、大间隙拒绝和原始数组不变。`tests/test_analysis_workflow.py::test_cli_requires_explicit_resampling_for_irregular_spectral_input` 证明频域路径先拒绝不规则输入，明确重采样才继续且输出带宽不超过来源 Nyquist。PR #10/#14 已集成；PR #14 的抗混叠修复有精确 head CI 和评审。GUI/CLI 重采样报告携带来源/速率/支持带宽。**未缺必须补跑的测试**；待正式验收主体确认。

### REQ-IMU-018

**结论建议：在既有测试声明范围内满足 M2 软件功能验收标准。** `tests/test_analysis_workflow.py` 从 GUI 和 CLI 对同一确定性输入执行相同校准/温度/重采样/滤波/频谱参数，对照 ACC 时间域 RMS、主频、频带能量、滤后 RMS；还检查 GUI raw/滤波 PSD 与 STFT 绘图、报告可导出/复读、算法与 schema 版本、units、选择边界、输入路径保护和 raw/derived 标签。CLI 导出包括原始/派生数组与参数，GUI 导出包含同类内容。算法/报告序列化定义见 `src/imu_analyzer/serialization.py`、`docs/SIGNAL_ANALYSIS.md`。PR #17 双版本 CI 成功并获独立 review；PR #22 为温度来源摘要追加集成和 CI 证据。

**验收边界**：既有 GUI/CLI parity 断言检查代表性数值，不比较所有序列/所有报告键逐字段相等；因两端复用相同核心，这可支持现有声明但不应夸大。若验收主体要求更强的全字段等价，可另批准/登记为验收补充，不把它误述成当前实现缺陷。**未缺必须补跑的测试**；待正式验收主体确认。

## 需求批准、实现、集成、测试和验收边界

REQ-013–018 的批准与实施授权记录仍在 `docs/PRODUCT_REQUIREMENTS.md`、`HANDOVER.md`；本文件只补充对现有实现、测试、集成证据的独立核对结果与建议，不替验收主体签署正式验收。REQ-014–018 建议通过的软件范围结论分别对应各自标准，验收主体可逐项采纳或要求补证。正式状态统一保留 `IMPLEMENTED`，直到其确认后更新原条目为 `VERIFIED` 并记录确认者、日期和边界。

## MAEF 恢复与框架证据

- 当前主线：`dc86960e43195a6f090b910e95952c955300ed87`；PR #22 已集成，CI run `47500050701` 双版本成功；独立技术评审记录在 PR #22 对话中。MAEF CLI 版本为环境虚拟环境中的实际安装版；项目 registry check 结果单独保存于本轮证据。
- MAEF `progress check` 在本次 checkpoint 记录前为 `VALID`、exit 0、revision 29、19 tasks/55 tests；更新 checkpoint 至 revision 30 后再次检查仍为 `VALID` / exit 0、19 tasks/55 tests。执行仍为 INCOMPLETE（Windows/macOS 的 `M1-PLATFORM-ACCEPTANCE`），acceptance 为 `NOT_ASSESSED`。该协调检查不是产品验收。
- 官方 `maef progress recover --project . --remote --pr 22 --evidence-path .maef/progress.json --evidence-path quality/evidence` 返回真实 `NEEDS_REVALIDATION`、exit 1；恢复器报告历史任务/测试有 53 个 test records、17 个 task records 需要复核。保留这一结果及主线历史，不改旧测试、租约或 MAEF 源码。
- MAEF 上游 [Issue #64](https://github.com/zwdjoin/maef/issues/64) 状态为 OPEN，记录“替代的历史测试使恢复持续 NEEDS_REVALIDATION”的独立复现；本项目继续使用合法恢复输出，不绕过状态机。M3–M6 仍为候选/未授权；Windows/macOS 验收继续延期。

