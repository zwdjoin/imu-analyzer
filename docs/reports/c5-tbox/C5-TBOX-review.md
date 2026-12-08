# C5 TBOX 硬件验收准备

2026-12-08（Asia/Shanghai）｜提交审核｜C5 **VERIFYING**，REQ-IMU-045 **APPROVED**。

## 诊断结论

| 审核问题 | 本轮结论 |
| --- | --- |
| 真实设备适配 | C5 的只读入口、模拟解码、生命周期及传输回归通过。ARM64 TBOX 上的包与运行时、驱动 ABI 及权限待证。 |
| IIO 映射 | ACC、GYRO、TEMP 的真实编号、驱动、父设备及 primary/mirror/FIFO 关系均待现场核对。 |
| Scan layout | 两个模拟节点的布局匹配 C5 解析器。真实启用掩码、type、stride、padding 和字节语义待证。 |
| Buffer 连续采集 | 样例可作为保守起点。真实控制范围、读回取整、有效 FIFO 容量、超时及溢出行为待证。 |
| ACC/GYRO 同采 | C5 支持两个节点和符合约束的共享节点。需由 TBOX 驱动拓扑及双路台架数据确认并发和时钟关系。 |
| HAL 所有权 | 先完成只读 FD、服务状态和共享 FIFO 核对。需独占时，由单独授权的 C5 生命周期接管并逐项恢复。 |
| ODR、时间戳、丢样和质量 | 本轮只有模拟证据。以下验收表定义真实数据与独立参考之间的核验方法。 |
| 恢复 | 现场须保留已审核的精确写入清单和原值，并核对 HAL 客户端健康及整个设备控制快照。 |

执行环境为 x86_64 Cloud，缺少 IIO sysfs 和 Android init 接口。会话没有 TBOX 连接或现场快照。检查脚本及计划已在本地准备和测试，真实设备只读执行和实采均待进行。本轮只在 Cloud 读元数据和运行模拟，无真实设备写操作。

## 基线、现有工具及包证据

- GitHub `main` 与独立检出均为 `067234599bf9f999db8536633febd06ac530de7b`，`git status --short --branch` 为 `## main...origin/main`。原工作区为干净的 `work` 分支，HEAD `12d473bea9c6ac7598e4fae0e3ec3e4900304522`。PR #46 集成为 `616a949dddfde1e380b0ece7914c793fa19ecdf4`，随后 PR #47 只改 HANDOVER 和 C5 证据文档。HANDOVER 记录 PR #46 最终 head `41417c7`、CI run `47983410537` 和独立复审 PASS。MAEF 权威进度 revision 93 仍为 VERIFYING，checkpoint 行动文字早于 PR #46 合并，历史恢复状态 NEEDS_REVALIDATION 保留。正式需求状态以需求登记页为准。 [HANDOVER](https://github.com/zwdjoin/imu-analyzer/blob/0672345/HANDOVER.md) · [进度记录](https://github.com/zwdjoin/imu-analyzer/blob/0672345/.maef/progress.json) · [正式需求](https://github.com/zwdjoin/imu-analyzer/blob/0672345/docs/PRODUCT_REQUIREMENTS.md#req-imu-045-独立嵌入式-imu-collector-与-ubuntu-实时接收)
- 已审查 CLI、discovery、scan decoder、capture、lifecycle、recording 与 C5 专项测试。CPython 3.11.18 在干净主线上运行 Collector suite，**85 passed、11 subtests passed**。历史证据包括 Python 3.10.15 Collector 及 3.11/3.12 全量测试。脚本以 Python 3.10 语法解析，通过假设备布局、错误哈希拒绝、raw FIFO 陷阱、控制值不变和缺少所有权的 fail-closed 检查。 [Collector 测试](https://github.com/zwdjoin/imu-analyzer/tree/0672345/tests/collector) · [历史验证](https://github.com/zwdjoin/imu-analyzer/blob/0672345/quality/evidence/m4-c5-validation.md)
- `scripts/build_imu_collector.py` 构建纯标准库 zipapp。现有 `probe_collector_target.sh` 负责运行时工具链探测，`tbox_imu_readonly_check.sh` 负责版本、SHA 和基础发现。新增 Python 脚本复用包内 discovery、解析器、所有权探测和计划命令，补充结构化配置读回及两套 mask 布局。历史 TBOX 脚本仍可单独用于快速现场核对。部署文档的 `capture` 属于 raw 轮询，本轮排除。 [部署指南](https://github.com/zwdjoin/imu-analyzer/blob/0672345/docs/M4_HW_DEPLOYMENT.md) · [脚本目录](https://github.com/zwdjoin/imu-analyzer/tree/0672345/scripts)

| 包 | 可追溯信息 | 实际核验情况 |
| --- | --- | --- |
| 历史 `imu-collector-c5.pyz` | 日志为 68,628 bytes，Python 3.10.15，build `0fa3fe8d5c9992ff39a6a006068aad09c9dc9cac-dirty`。SHA-256 `627d842c53d01b8a254692250239fb32b843cb1142bad17ebe54c5e0b24186a8`。 | 仅日志可见。待取得文件、复算并核对构建来源；dirty 树差异未知。 |
| 本轮 `imu-collector-main.pyz` | 由上述干净 main 以仓库脚本构建，68,625 bytes。SHA-256 `594fde755f822ee06e71a471aabef50ef3028c8a99198276c143a203408a0528`。 | 文件已复算，Python 3.12.14 下 version/help、模拟 discover/inspect、配置和计划入口已运行。TBOX 上需用 Python 3.10.15 对拟用的同一份文件复验。 |

[历史包构建日志](https://github.com/zwdjoin/imu-analyzer/blob/0672345/quality/evidence/m4-c5-zipapp-0fa3fe8.log)

## 现场只读操作

1. 用既有获准的现场账户、执行上下文及已校验包运行下列命令。诊断 JSON 写到指定的普通证据目录。ARM64、Python 3.10.15、glibc 2.35 应分别在报告中读回。确认执行环境和 Sensor HAL 位于可见的 PID/设备命名空间。默认脚本先从文件复算 SHA，符合指定的已知可信摘要后才运行包。脚本可在模拟目录使用 `--root`，现场保留默认值。
2. 审核 `devices` 的设备路径、`name`、`identity_probe`、父驱动及通道。交叉核对板级拓扑、内核/设备树或供应商驱动资料及 HAL 依赖。若 ACC/GYRO/TEMP 出现多个候选或同一 chip 的 primary/mirror 关系不明，先请设备维护方认领映射。进程列表无匹配或部分 FD 不可见时，所有权仍未知。
3. 用仓库示例 JSON 创建真实候选文件。按确认的 primary 路径填 `devices.acceleration`、`devices.angular_velocity`；TEMP 先仅做映射。使用可验证的当前 ODR、唯一输出文件名、已批准的实验范围和受控输出目录。随后追加 `--config /path/to/c5.json` 运行脚本。看 `config_status`、`proposed_layout_and_blockers` 及 `proposed_plan.value`。计划命令成功时核对 `writes_performed=false`、`mode=read_only_plan`、每个 before/after 和 `plan_sha256`；成功退出还需检查 `output_preflight.blockers` 及各 `rate_eligible`。若无有效计划，输出中的错误就是现场证据。
4. 原样保留 JSON，另用表格标注实际物理设备、芯片、driver、parent、角色和证据来源。现场 JSON 与本轮 `check-results.json` 的 Cloud/模拟记录分别归档。若须只读诊断现有授权采集文件，可运行 `python3.10 ./imu-collector-main.pyz diagnostics --recording /path/to/existing.csv`；本轮没有真实 sidecar。C5 ODR 复核以原始 sidecar、CSV 和独立参考为准，通用 diagnostics 摘要使用轮询语义和不同的配置字段。

```sh
python3.10 -I -B ./tbox_c5_readonly.py ./imu-collector-main.pyz \
  --sha256 594fde755f822ee06e71a471aabef50ef3028c8a99198276c143a203408a0528 \
  > ./tbox-c5-readonly.json
```

## 实验方案（待按现场原值补齐和审批）

实验目的为验证 ASM330LHH 双路连续输出、C5 真实字节布局、时间和样本完整性、CSV/TCP 一致性，以及失败后的完整恢复。使用固定、安全台架和独立的人手观察恢复，安排可接受的 HAL 中断窗口。经授权先做一次短时本地 CSV，恢复并核验后做 30 s 静态基线，再用已知角度/角速率及六面重力夹具采动态证据。TCP 单独分阶段，随后在获准的受控链路中进行一次重连检查。每次运行重新生成并审核单次计划。样例参数是提案。

| 参数 | 初始提案与现场选择条件 |
| --- | --- |
| ACC/GYRO | 经 identity、驱动和拓扑确认的 primary，两个角色都须具备完整 XYZ、合法 scale 和 buffer timestamp。支持分开节点；共享节点须确认驱动支持组合 mask，且 C5 解析出同一对 ODR 属性并要求一致的请求速率。 |
| ODR | 仅当两路的驱动 available 列表和当前配置读回同时支持时，选 104 Hz。若不同，按实际已支持的读回值和项目目标重审。C5 没有 ODR 写入步骤。 |
| 通道 | 每节点按所承担角色选 XYZ 与一个 `in_timestamp`。组合节点选六轴与一个 `in_timestamp`。TEMP 基线仅识别，确需同步温度时另审其 scale、通道、ODR 及容量。 |
| Buffer | 候选 length 512、watermark 64、batch_frames 32。核对现场控制节点的写权限、驱动限制、回读和读取就绪条件，`watermark <= length`。若驱动上报硬件 FIFO，与内核软件队列容量分开核对。 |
| 边界 | 建议首次 5–10 s、随后 30 s；样例 cap 20,000/角色、最大文件 256 MiB。实际批准的 cap 需高于 `ODR × 预计有效时长` 并留余量。记录启动耗时和首末有效样本时间。首次保持 TCP 关闭。 |
| 吞吐 | 原始负载 `Σ(每节点 stride × 每节点 scan/s)`。示例双节点 16 B × 104 × 2 = **3,328 B/s**；单节点六轴理想 stride 24 B，104 Hz 为 **2,496 B/s**。上述假设为 16-bit 轴、64-bit 时间戳。512/104 ≈ 4.92 s 理论容量，64/104 ≈ 0.615 s 名义水位时延。另实测 CSV/TCP 字节和每路积压、最大读间隔、轮询及队列裕量。 |

### 写操作逐项审批表

原值取现场最终计划的 `plan.lifecycle.devices[].attributes.write_plan[]`、`buffer_controls` 及 `plan.lifecycle.hal`。以下真实原值仍空缺；填齐规范路径、每行 before/after、设备指纹、HAL 初始属性、FD/PID、包摘要、配置摘要以及计划摘要后才具备执行审批条件。计划里没有差异的控制不写。实际命令及 `--execute --confirm-plan-sha256` 只在该计划获单独授权后使用。

| 变更对象 | 原值来源 | 拟目标 | 验证和回滚 |
| --- | --- | --- | --- |
| Android init `sensor_hal_daemon` | `init.svc.sensor_hal_daemon` 及 PID/FD，必须确认 running 或 stopped | 原 active 时临时 inactive，原 inactive 时无操作 | 停后确认属性、PID/FD 及驱动消费者。所有 IIO 恢复成功后，仅恢复初始 active，再核对真实 HAL 客户端功能。 |
| 每个 `scan_elements/*_en` | 每个精确路径的 before | 审批 mask 内 1，其余 0 | 每次写后读回并复算 layout；关闭所有自有 buffer 后沿日志逆序恢复并读回。 |
| `buffer/length` | 每节点 before | 候选 512 | 读回精确值并核对关联控制；逆序恢复原值、核对水位受限时的兼容性。 |
| `buffer/watermark` | 每节点 before | 候选 64 | 读回精确值及驱动约束；逆序恢复原值。 |
| `buffer/enable` | 每节点必须可读且为 0 | 1，所有节点都配置完成后再启用 | 读回 1；关闭本次 reader 后，仅对本次取得所有权的节点恢复 0 并确认。 |
| 运行输出 | CSV 和 sidecar 均不存在；记录普通目录与剩余容量 | 新 CSV、sidecar，按需要增加 TCP 接收端记录 | 核对无覆盖、哈希、计数和发布状态；异常留作证据并隔离标记，复测用新路径。 |

### 所有权、释放和异常恢复

- 只读计划要求 buffer 初始关闭、FD probe 完整、没有非 HAL owner、HAL 状态明确。即使目标没有可见 HAL FD，也需确认 HAL 所用镜像是否共用芯片/FIFO，并审查停止 HAL 对其他传感器及业务的影响。出现其他 owner、正在启用的 buffer、容器权限盲区、拓扑冲突或服务不能进入预期状态时，终止该次。禁止临时杀进程、放宽权限或争用 mirror。
- 保存实际计划到独立证据卷或远程终端，保留原值和现场维护负责人。操作期间排除其他读者，HAL 停稳后重查 FD 和快照。归档计划的磁盘写入本身可能改变目标卷 free bytes，导致下一次 digest 不同；按新计划审查，禁止用旧摘要或跳过确认。把配置文件和包 SHA 绑定到审批记录，现场执行同一文件。
- C5 正常及可捕获异常路径会关闭 provider，完成有界 sender 收尾，再恢复生命周期。按实现先禁用本次启用的 buffer，再逆序恢复 scan/length/watermark，最后按原状态恢复 HAL，然后完成 recording 发布。TCP 收尾可能延长 HAL 停机，应计入批准窗口。
- SIGKILL、掉电、会话中断或恢复报错时，暂停后续运行。由设备维护方在另行批准的恢复操作下，重新解析身份和 FD，检查日志最后已确认步骤。确认 C5 reader 已释放、没有第三方接管后，仅关闭本次拥有的 buffer；按实际已发生写入逆序恢复并逐项读回。若水位/长度恢复受驱动约束或任何控制值既非原值也非目标，保留现场并由维护方根据驱动规则出具恢复决定。设备仍启用、配置未恢复或身份不明时不得启动 HAL。恢复初始 active 后核对进程、状态及批准的业务健康检查，重跑只读快照并比较。
- 源码观察到 provider 构造失败且 stream 已登记为 `provider=None` 时，回滚循环不会显式关闭该 stream。人工预案需确认 C5 进程退出及 FD 消失后再做恢复验证。回滚对意外的 enable 读回也应由外部复查确认严格等于原值 0。当前任务保留软件实现，现场将这些异常分支作为中止和人工接管点。 [生命周期实现](https://github.com/zwdjoin/imu-analyzer/blob/0672345/collector/imu_collector/iio_lifecycle.py)

## 真实采集验收记录

门槛为建议值，须在实验审批时结合器件/驱动规格、台架参考精度和业务需求确认。取有效稳态区间评价采集品质，同时单列启停边界和所有异常。缺关键证据为未完成，超过获批门槛或发生下列失败事件为失败。

| 指标 | 需留证据和判据 |
| --- | --- |
| ACC ODR / GYRO ODR | 分别以原始传感器时间戳计算 `(N-1)×10^9/(t_last-t_first)` 和整窗单位时间样本数，示例误差 ≤ ±2%；按单路和双路结果对比。C5 `effective_frequency_hz` 为系统配置读回。要验证物理转换 ODR，需驱动/硬件计数、可信 FIFO 时基或经批准的 DRDY 外部测量。 |
| Timestamp | 每角色逐样本严格递增；记录重复、反向、无效值计数和 `current_timestamp_clock`。比较环境同一 clock 的观测区间与延迟。分设备分别保留时钟，只有受控共同事件和可识别时间基准才能判定同步误差。 |
| Sampling interval | 输出 ns/ms 的 min、mean、max、median、p95、p99 和分布，分别记录 C5 首末样本、关闭边界。104 Hz 对应 9.615 ms 名义间隔。以大于 1.5T 触发缺样调查，另核对异常短间隔和批量赋时。 |
| Sample gap | 正常稳态基线要求零已识别 gap、无截断帧、无溢出增量。用序号、时间差和驱动计数交叉核对；C5 序号为采集端生成，FIFO 计数不可见时，硬件绝对丢样仍未知。 |
| Data integrity | 双路均出样且重叠时长达审批目标；每帧合法、无 NaN、无溢出饱和（超量程动作另行标记）；样本、间断与异常记录一致。字节布局应由驱动 ABI 描述或仅在另行授权的验证中用真实记录、观测帧长度和参考动作交叉确认。 |
| ACC quality | 六面静态姿态验证轴与符号，静态范数以 9.80665 m/s² 为参考，候选限 ±5%；报告每轴均值/RMS 和动态受控动作响应、饱和、回稳。 |
| GYRO quality | 静置按轴记录 deg/s 零偏和标准差，候选绝对均值 ≤ 1 deg/s；以已知角速率/角度验证符号、比例因子和积分误差；校验 rad/s→deg/s。 |
| TCP | 发送端批次、ACK、重连、queue drop 与接收端序列及净样本对账，并与同次 CSV 的样本键、时钟、值及 gap 对比。接收端丢失、重复提交、乱序或无法解释差异均失败。 |
| Recording | CSV 实际 SHA-256 与 sidecar 一致，样本与 gap 行数按角色对账，校验来源、构建提交、完整状态、收尾及恢复错误；出现 partial 或哈希不符失败。 |
| Recovery | 进程退出后 FD 已释放；scan、length、watermark、enable 及相关只读属性与基线逐项核对；HAL 与初始状态一致，原 active 时提供批准的客户端功能证据；回读异常或超出停机窗口失败。 |

## 待解决与后续硬件验收

1. 现场只读检查缺少 TBOX 会话与拟部署文件的现场读回。先取得报告、硬件驱动/板级映射、PID/FD 可见性信息及实际包的 SHA-256，再确认 ACC/GYRO/TEMP 身份。
2. 验证 legacy `buffer/` 与 `scan_elements/` 布局、实际硬件 FIFO 拓扑、时间戳来源、独立 ODR/丢样参考和 HAL 可中断窗口。若仅提供 `buffer0` 控制、非标准节点、scan type 或驱动拒绝组合 mask，记录兼容性阻塞并另行确定处理范围。
3. 生成精确读回计划，核对原值/新值及回滚可行性、容量、维护人员、门槛及异常处置，提交用户单次审查。
4. 取得明确授权后逐次完成短时本地、台架质量、TCP 及恢复验证。使用每次独立的计划、输出路径、诊断证据。最终由项目验收人评定是否满足 REQ-IMU-045。
