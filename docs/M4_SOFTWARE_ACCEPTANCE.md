# M4 软件需求级核对与硬件验证计划

日期：2026-12-05。核对基线为 main `f90d52572b8e5e436b43eccae615a144921b1730`，其树与 PR #34 精确评审 head `edb43407ba64e89b117062e4a7ae243f648879f4` 一致。

本文是独立需求级核对和验收建议，不替代项目验收主体的正式确认。状态 `IMPLEMENTED` 仅表示可定位的实现已交付，不等于满足全部需求验收标准；本报告不建议任何 M4 需求升级为 `VERIFIED`。

## 需求逐项核对

| 需求 | 当前状态 | 已实现并集成的软件范围 | 软件缺口 / 真实设备验收缺口 | 状态建议 |
|---|---|---|---|---|
| REQ-IMU-024 | IMPLEMENTED | 事件 raw 切片、事件/批次时钟和 gap、布局 JSON/hash、算法参数、软件构建身份；来源字段区分 `simulated` / `measured` / `unspecified`。PR #34 为连续录制及其事件文件快照一次构建信息，并保留操作者来源声明和核验依据。fake 与虚拟 IIO 固定为 `simulated`；IIO/TCP 保持 `unspecified`。 | 声明及核验依据是操作者输入，不是独立审计；当前真实 IIO 不能被验证为 `measured`；没有真实采集、独立来源审计及标注数据集。文件存在不代表 capture log 哈希已核验。 | 保持 IMPLEMENTED；保留原真实来源和标注验收缺口。 |
| REQ-IMU-025 | IMPLEMENTED | Provider 生命周期和独立 ACC/GYRO/温度批次；fake、TCP、虚拟 IIO；显式只读 IIO buffer 读取；调用方提供的 scan layout 解码、物理缩放和单位检查；PR #30/#31/#33/#34 已集成。 | 无设备发现；不从 sysfs 枚举设备或读取/验证 scan-element layout；调用方需手动给设备路径和 layout，buffer 需由外部先启用。无目标 ASM330/驱动验证、effective 设置读取、设备来源独立审计及真实采样。 | IMPLEMENTED 合适：软件 IIO/TCP Provider 已交付。该状态不表示目标芯片或硬件验收通过。 |
| REQ-IMU-026 | IMPLEMENTED | TCP CLI 和 GUI 实时采集、有限重连、增量 CSV/sidecar/capture log、取消与中断文件、批次 gap 诊断；GUI 显示实时波形和采集状态；M1–M3 分析核心复用。fake 与 loopback 覆盖协议、断连、超时、恢复和文件一致性。 | 没有真实驱动/远程流的长时运行、目标速率完整性、真实时钟连续性、实际取消延迟及目标资源门槛测量。IIO 只读读取路径不负责设备发现或启用 buffer。 | IMPLEMENTED 合适：约定的软件工作流已实现并集成。真实流源验收仍按原标准待办。 |
| REQ-IMU-027 | IMPLEMENTED | 有界接收时钟 ring buffer、峰值阈值/释放滞回、前后批次窗口；TCP/IIO CLI 与 GUI TCP 事件工作流；资源限制、提前结束、窗口截断、原始独立时钟/gap 和事件文件追溯。 | 目标 ODR/通道数下的缓存覆盖、实际触发延迟、溢出和落盘完整性尚未测量；fake/虚拟 IIO 只能验证软件逻辑。 | IMPLEMENTED 合适：软件事件缓存与工作流已交付。目标设备性能测试仍待办。 |
| REQ-IMU-028 | APPROVED | 配置合同可保存 requested/effective/status；IIO CLI 可记录 requested 配置而不写设备；当前 effective 明确为 unknown。既有 M2 频域分析具有软件 Nyquist 约束。 | 缺少读取有效 ODR、量程、滤波带宽、FIFO/buffer 参数的 Provider 实现；没有 requested 与读回值比较、实际时钟 ODR 核对、设备输出频响验证。IIO 对 sysfs 不做读取或配置写入。 | 保持 APPROVED：需求有批准和授权，但有效配置读回/验证软件路径尚未实现到可识别交付程度。不要用 `unknown` 冒充配置验证。 |

025–027 的状态升级只反映已有软件交付，不是对需求全部硬件验收标准的豁免。024 保持既有状态。025–028 均未被本次核对认定为正式验收通过。

## 可复用的交付证据

- PR #33：head `f0813b7d669ebf3e706b6a8e6631b4795f05bdec`，merge `ed0e866ea72056fbcb35b587430e0953c32f1351`；CI run [47529433060](https://github.com/zwdjoin/imu-analyzer/actions/runs/47529433060) 的 Python 3.11/3.12 成功；独立评审无阻断，见 [PR #33 review](https://github.com/zwdjoin/imu-analyzer/pull/33#issuecomment-7439422452)。
- PR #34：head `edb43407ba64e89b117062e4a7ae243f648879f4`，merge/main `f90d52572b8e5e436b43eccae615a144921b1730`；CI run [47531440034](https://github.com/zwdjoin/imu-analyzer/actions/runs/47531440034) 的 Python 3.11/3.12 均 SUCCESS；精确 head 独立评审无 P1/P2 阻断，见 [PR #34 review](https://github.com/zwdjoin/imu-analyzer/pull/34#issuecomment-7439719212)。评审未重复运行全量回归。
- PR #34 head 既有全量本地回归为 177 passed，定向回归 25 passed，Ruff 与 `git diff --check` 通过；已有 `HANDOVER.md` 记录可复用，本次未重复运行无关全量测试。
- PR #34 head 的 MAEF 需求校验记录为 43 requirements VALID、0 issues、exit 0。本次需求状态整理后再次运行同一只读校验；结果以本 PR 检查证据为准。
- MAEF `progress check` 在官方追加 revision61 后返回 VALID/exit 0，24 tasks/119 tests；执行摘要仍为 INCOMPLETE（M1 跨平台验收、M4-STREAM-RECORDER 仍未完成），acceptance 为 NOT_ASSESSED。该检查只验证台账一致性，不代表 M4 验收。

CI、回归和评审证明交付质量，不等同于正式需求验收或真实硬件验收。

## 本地真实硬件验证计划（未执行）

以下工作需真实设备/驱动环境及相应操作另行授权。本次没有连接设备、写配置或采集真实/实车数据。计划仅面向固定台架，不含车辆安装或道路采集。

### 0. 授权和准备条件

1. 先确定设备型号/板卡版本、传感器序列号、操作系统/kernel、IIO driver/module 版本、供电和安装方式，以及该台架的安全振动范围。
2. 单独明确允许的动作：只读 sysfs 检查、打开 IIO buffer、开始/停止真实采样、写配置、使用振动台。未获授权的动作保持不执行；本次默认均未授权。
3. 先在无设备 fixture 上验证将使用的 scan layout 和记录目录。实测文件必须使用新目录，禁止覆盖既有采集。

### 1. 设备发现、scan layout 与通道核对（REQ-025）

1. 在授权后枚举 `/sys/bus/iio/devices/iio:device*`、设备名、驱动链接及 buffer 节点；保存只读清单、kernel/driver 版本、设备标识和采集人/时间。
2. 对 ACC、GYRO、温度和 timestamp 通道读取 `scan_elements/*_en`、`*_index`、`*_type`、`scale`、`offset`、`sampling_frequency_available` 等实际存在的属性。按 `index` 核实 frame 字节布局、signedness、endianness、storage/real bits、shift、重复数、单位和时钟域；不要按通道名猜 ABI。
3. 将实际 sysfs layout 与传给当前 CLI 的显式 layout JSON 逐项比对，保存 JSON 和 SHA-256；分别用已知 byte fixture 检查解码符号、scale/offset、温度换算及 scan 对齐。layout 不吻合时停止，不采集并不推断数据。
4. 当前软件没有上述发现与 sysfs 一致性核验功能；本计划中的发现/读取需由获授权操作人员只读完成或先实现对应软件切片。不得把人工填入的 layout 描述为软件自动发现。

### 2. requested/effective 配置和实际采样率（REQ-025/028）

1. 首次验证只记录当前设备设置，不写配置。对每个 sensor 保存 requested 值（若有）与设备读回的有效 ODR、scale/range、filter cutoff/bandwidth、buffer length/watermark 和 FIFO 属性；记录 unavailable/unknown，不填猜测值。
2. 使用 `capture-iio` 以经人工核对的只读 layout 读取短时台架流，保存原始独立时间戳、batch sequence、gap、完整配置 sidecar、capture log 和来源分类依据。当前 IIO provider 不会读取有效配置，不能把其 `effective=unknown` 改写为实测值；如果实现未先补齐读回，应把本项标记为软件能力缺口并由审阅者核对外部只读日志。
3. 每个传感器时钟单独计算 timestamp delta 的中位数/分位数、线性拟合频率和缺样区间，比较驱动 ODR 读回与时钟实测值。记录时钟来源、精度和测量窗口；不以行数/时长补造采样率，不合并 ACC/GYRO 时钟。
4. 仅在另行授权后测试配置写入：每个参数单独改动，保存写前/写入请求/写后读回；确认 requested/effective/status 正确反映拒绝、量化和驱动别名。异常时恢复已记录的安全设置并停止后续测试。

### 3. 连续流、断连和数据完整性（REQ-026）

1. 先以 fake/TCP loopback 注入 EOF、reset、延迟和序号跳变；此类测试已有软件证据，不在本批重复。
2. 获授权后用固定台架实源进行短时、限定大小连续录制；采集中检查 ACC/GYRO/温度各自时钟、gap 事件、CSV 行数与 capture-log batch 数，安全停止后核对 sidecar 和日志哈希。
3. 在另行授权环境中受控断开/恢复传感器或 TCP 链路，核对中断/恢复状态、gap 诊断、数据不重复、不伪造补样及取消时间。记录 CPU、RSS、写盘速率和文件增长；目标资源上限应在实验前批准，不从模拟数据推定。

### 4. 前后缓存、事件时延和溢出（REQ-027）

1. 在台架上使用可重复、安全且有独立时间参考的激励；不使用车辆/道路事件。保存激励器触发日志和测量误差。
2. 使用预先确认的 ODR/通道组合，先从最小窗口开始，再逐步增加前后窗口。量化触发前覆盖、触发到保存延迟、后窗覆盖、最大缓存字节、CPU/RSS 和是否 overflow；每次记录请求值、实际覆盖及窗口截断原因。
3. 重复空闲、单脉冲、间隔脉冲和接近缓存容量测试，核对原始传感器时间戳与样本不被裁切或补造，窗口事件与完整连续录制能按时间区间和哈希追溯。性能不达预定目标时保留失败记录，不更改旧验收门槛。

### 5. 来源审计、波形和分析边界（REQ-024/028）

1. 记录设备型号/序列号、板卡安装照片/台架编号、驱动/kernel、layout hash、配置只读导出、测试操作人、独立见证人、采集开始/结束时间及原始文件 SHA-256。来源声明和核验依据须由独立审阅人对照原始台架记录核实；仅操作者自述时保留 `unspecified`。
2. 将真实样本和合成/虚拟样本分目录并分别索引；不得把 fake 或虚拟 IIO 标成 measured。行为分类如需验收，另需带标注定义/标注人员/分歧处理记录的独立标签集；M5 未授权，本计划不训练分类器。
3. 使用校准/已知输入的台架信号测频响、带宽、Nyquist 和 clipping；正常振幅与高冲击量程分开。REQ-IMU-028 的有效设置读回和物理频响是两个分别留证的项目。
4. 验收文件需同时保留原始数据、layout/config sidecar、逐批 capture log、分析算法与构建版本、来源审计、校准参考、结果和偏差。任何不可得元数据显式标 unknown。

## MAEF 恢复及可复现问题

- MAEF CLI 0.2.3；当时上游 main 为 `e760a89e274a881ca820599bb57a066dc2cb0ce4`。Issue #64 已于 PR #69 合入后关闭（merge `21d5518355ee00856278799b97cc71cd9b126a6e`）；其历史证据恢复问题与本次观察到的路径级失效判定分开。
- 在 revision60、PR #34 head（tree 与当前 main 相同）执行 `maef progress recover --project . --remote --pr 33 --pr 34 --summary`：`NEEDS_REVALIDATION`、exit 1、22 stale tasks/115 stale tests、`ready_to_resume=false`。115 项是 `REQUIRED_STALE` 71 项与 `HISTORICAL_UNRESOLVED` 44 项，不表示这些测试执行失败；另 2 项为 `SUPERSEDED`、2 项 `REQUIRED_CURRENT`。细节见 [`quality/evidence/m4-recovery-r60-post-pr34-summary.json`](../quality/evidence/m4-recovery-r60-post-pr34-summary.json)。
- 路径对比区分：M4 provider 任务命中真实 `providers/__init__.py`、`providers/iio.py` 和 `tests/test_providers.py`；M4 recorder 任务命中 `cli.py`、`event_capture.py`、`streaming.py` 与 `tests/test_event_capture.py` 的真实产品/测试变化，同时也命中需求记录和历史证据。M3 GUI/CLI 任务有自身源代码/测试变化。M1/M2 也会因宽泛 `src/**`、`tests/**` 权限路径匹配到不属于该旧任务的后续功能；另有 525 次（跨 task allowlist 重叠计数）历史 `quality/evidence/**` 命中、34 次流程文档命中、7 次需求契约文件命中。按任务重叠统计另有 114 次源码路径、86 次测试路径命中；这些数量是 path-to-task 匹配计数，不是唯一文件数，也不表示每个历史任务语义上都被改动。
- 具体原因已从 MAEF 0.2.3 源码核实：`progress.py` 以 task `allowed_paths` 同时判定授权范围内的路径是否变化并使任务 stale；stale task 后关联测试证据也会 stale。`scope_audit.py` 同样以 `allowed_paths` 做 in-scope 分类。问题是 `allowed_paths` 同时承载权限边界和测试失效依赖，且路径级 glob 无法表达任务语义/测试依赖。既有证据和授权范围未删除/缩小，未伪造实现提交，未修改 MAEF 源码。
- 已使用 `maef feedback capture` 登记 `FB-418F375E5E53`，并向框架上游提交 [Issue #74](https://github.com/zwdjoin/maef/issues/74)，建议将写入授权范围与 stale 依赖路径解耦并增加相关回归。
- 官方 `maef progress record` 将 revision60 追加为 revision61，只修正当前 checkpoint：PR #33/#34 已合并、GitHub 认证可用、旧推送阻塞已清除；保留原 22/115 stale 证据和 M4-STREAM-RECORDER `IN_PROGRESS`。Issue #64 的修复没有被误报为项目历史证据自动恢复。

## 后续恢复

继续 M4 时先按本报告的需求缺口补软件能力和软件验证，尤其 IIO 设备发现/scan layout 与 sysfs 核验、effective 配置/实际 ODR 读回、独立来源审计。真实设备读写和真实采集须在实际环境单独授权后按上述台架计划执行。不得进入 M5/M6，也不得把任何 fake/虚拟结果写成真实识别率或真实数据验收。
