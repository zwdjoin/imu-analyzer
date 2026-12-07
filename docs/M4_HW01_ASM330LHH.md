# M4-HW01 ASM330LHH 接入与轻微碰撞验证记录

> 状态更新（2026-12-07）：本文记录了此前不可访问 TBOX 时的核查结果。当前 main `760cfb466acc1f37f2d95adad39efbd9d5edf6be` 已集成 Collector C1–C4；部署包、操作者 primary-only 检查步骤、10秒/30秒 capture、Ubuntu TCP/分析流程及 HAL 待核实问题见 [`M4_HW_DEPLOYMENT.md`](M4_HW_DEPLOYMENT.md)。这次执行环境仍无 TBOX 连接，不能据包构建或模拟结果声称真实硬件验收通过。REQ-IMU-045 保持 APPROVED。

日期：2026-12-06（Asia/Shanghai）  
范围：REQ-IMU-025 与 REQ-IMU-028 的 M4 硬件验证准备及 sysfs 只读采集软件切片。  
结论级别：本记录是本轮可复核的执行状态，不是项目验收主体的正式需求验收。

## 执行结论

用户提供的目标环境信息为 ASM330LHH、Android LXC `tbox-8538`、Linux `5.15.170-qki-consolidate-android13`，I2C bus 7/address `0x6a`；primary ACC/GYRO/TEMP 据称为 IIO device5/device3/device7，mirror device4/device6 被 `sensor_hal_daemon` 占用；当前 ODR 据称为 104 Hz，ACC ±2g，GYRO scale 0.000076 rad/s/LSB。这些是用户提供的环境报告摘要，本会话没有在目标设备上独立核实。

本轮运行环境是 Cloud x86_64 容器，内核 `6.18.64`。目标报告 `/home/nio/IMU_ENVIRONMENT_REPORT.md` 未挂载；容器没有 `/sys/bus/iio/devices`、`/dev/iio:device*`、`/dev/bus/usb` 或 `adb`，且不能解析 `tbox-8538`。因此没有连接 tbox，没有读取任何目标 sysfs/IIO/HAL 节点，也没有开始或保存任何真实数据。没有对设备作写入或服务操作。

| 要求 | 本轮结论 | 证据 / 限制 |
|---|---|---|
| A. sysfs 硬件接入 | **未能在硬件上验证**；提供了通用只读 sysfs 轮询入口 | `capture-sysfs` 接受显式 profile，不发现设备、不碰 IIO buffer、不写 sysfs。目标节点、单位、温度转换和设备映射均待现场只读核对。 |
| B. 采样质量 | **未知，未测** | 无样本，不能报告实际频率、间隔分布、最大读延迟、单调性、丢失/重复数、ACC/GYRO 偏差或 TEMP 关联。软件按每通道记录主机单调时钟读取起止时间，并输出各轴读取中点时间；没有 sensor timestamp/sequence 时硬件丢样与重复不可辨识。 |
| C. 真实轻微碰撞表现 | **未知，未测** | 未进行敲击、振动、慢移或旋转采集；无真实信号、人工标签、误报/漏报、检测延迟、分割误差或分类统计。瞬态冲击不能单独作为车辆碰撞结论。 |
| D. HAL 连续数据方案 | **概念上可行，目标系统路径未核实** | 可优先评估 host-side Android Sensor HAL/SensorService client + 有界 TCP bridge，再复用现有 TCP Provider。Cloud 中没有 daemon、HAL 源码、Binder 服务或 `asm_accbuf`/`asm_gyrobuf`，无法核实 tbox 是否开放标准 Sensor API、权限、batch/flush、时间戳或跨 LXC 通信。 |
| E. 未解决项 | **目标环境访问是当前首要阻塞** | 需要在挂载目标报告及 primary sysfs 可读的环境恢复。device4/device6 mirror raw 禁止访问；本轮无此访问。实际设备/驱动/时钟/来源验证仍未完成。 |

## 已交付的软件能力（待 PR 集成）

新增 `SysfsPollingProvider` 和 `capture-sysfs PROFILE OUTPUT`：

- 仅从 profile 中明确列出的绝对 raw/scale/offset/配置属性路径读取；不枚举 device，不打开 IIO buffer，不写入属性。
- 每轮依次读取 ACC XYZ、GYRO XYZ 和可选 TEMP raw 值；记录每次读取的 `CLOCK_MONOTONIC` 开始、结束、耗时、raw 值、换算值和单位。向既有 `ProviderBatch`/CSV/capture log 输出，不维护另一套录制格式。
- ACC/GYRO/TEMP 使用各自的主机观察时间。三轴 observation time 定义为首轴读取开始至末轴读取结束的中点，不声称是传感器采样时间或同步采样时间。
- 读取 scale/offset 和 profile 列出的配置值只读观察。requested 与 observed effective 可同时保存；未列出的配置仍为 unknown。
- 某轴读取失败时该传感器整组三轴样本缺失并记录 `ProviderGap`，不填补或复制值。TEMP 单独记录或单独报告 gap。
- 来源分类固定为 `unspecified`。读取 sysfs 路径本身不能证明实际芯片、设备身份或样本来源，操作者声明也不提升来源可信级别。
- 对没有传感器时钟/序号的 raw polling，不计算硬件采样丢失和重复；主机轮询周期也不是传感器 ODR。

针对本切片运行 `.venv/bin/pytest -q tests/test_sysfs_provider.py tests/test_providers.py tests/test_streaming.py`：首轮 **29 passed**；独立评审发现 `NaN`/`inf` sysfs 配置值会退化为字符串，已修复并新增三种非有限值负例。修复后为 **32 passed**，Ruff 通过，需求校验 VALID/exit 0。两轮均覆盖显式映射、raw/换算值、观测配置与 requested/effective、主机时间/耗时、读取失败不造样本、来源保持 unspecified 及 CSV/sidecar/capture-log 输出。该结果只验证软件夹具，不是硬件证据。未重跑无关全量回归；修复后证据见 `quality/evidence/m4-hw01-sysfs-review-fix.md`。

本轮 MAEF 0.2.3 `requirement check --registry docs/PRODUCT_REQUIREMENTS.md`：**VALID，进程退出码 0**。官方 `progress recover --project . --summary` 仍为 revision 61 **NEEDS_REVALIDATION，退出码 1**；保留该框架状态及历史记录，没有删测试、改源码或绕过恢复状态机。完整原因依赖 `.maef/progress.json` 和 MAEF Issue #74 既有证据，简述见 `HANDOVER.md`。

## 目标设备只读核对步骤

现场仅在 primary 设备执行。先检查目录、名称、`name`、`scan_elements`、`sampling_frequency`、各轴 raw/scale/offset、温度 attrs 和权限；只执行 `cat`/`readlink`/`stat` 等只读操作。不得尝试读 device4/device6 raw，不得读写 buffer enable、trigger、scale、sampling_frequency 或其他配置，不得读寄存器。若提供的设备编号/轴名称与现场不符，停止配置 profile 并记录映射缺口。

profile 必须由现场实际观察到的路径和值构造，禁止把下面尖括号占位符当成路径：

```json
{
  "source_name": "sysfs-iio:explicit-primary-profile",
  "acceleration": {
    "x": {"raw_path": "<observed device5 in_accel_x_raw>", "unit": "m/s^2", "scale_path": "<observed x scale>"},
    "y": {"raw_path": "<observed device5 in_accel_y_raw>", "unit": "m/s^2", "scale_path": "<observed y scale>"},
    "z": {"raw_path": "<observed device5 in_accel_z_raw>", "unit": "m/s^2", "scale_path": "<observed z scale>"}
  },
  "angular_velocity": {
    "x": {"raw_path": "<observed device3 in_anglvel_x_raw>", "unit": "rad/s", "scale_path": "<observed x scale>"},
    "y": {"raw_path": "<observed device3 in_anglvel_y_raw>", "unit": "rad/s", "scale_path": "<observed y scale>"},
    "z": {"raw_path": "<observed device3 in_anglvel_z_raw>", "unit": "rad/s", "scale_path": "<observed z scale>"}
  },
  "temperature": {
    "raw_path": "<observed device7 in_temp_raw>",
    "unit": "degC",
    "scale_path": "<observed temperature scale>",
    "offset_path": "<observed temperature offset if present>"
  },
  "observed_settings": [
    {"name": "acc_odr_hz", "path": "<observed read-only ACC effective ODR attribute>", "unit": "Hz"},
    {"name": "gyro_odr_hz", "path": "<observed read-only GYRO effective ODR attribute>", "unit": "Hz"}
  ]
}
```

配置并复核 profile 只引用 primary raw paths 后，先执行有限时长 smoke capture；不要使用 `--unbounded`：

```sh
imu-analyzer capture-sysfs ./asm330lhh-primary.json ./capture-smoke.csv --duration 10
```

再在固定台架分别运行静止噪声、轻微敲击、连续机械振动、较明显敲击、缓慢移动/旋转五种独立标签试验。每种情况用独立新输出文件，记录安装方向、台架/敲击工具和位置、环境、实际配置快照、profile hash、起止主机时间、来源声明和操作者；保存 `.csv`、`.csv.json`、`.capture.jsonl` 并计算 SHA-256。原始文件应由实验责任人本地保存，不把未脱敏设备信息或未经授权的原始波形上传公共仓库。不要让自动分类结果充当人工标签。

## 采样质量和信号判读方法

按 capture log 的各 raw read 区间、向量 observation 时间和批次起止时间分别报告实际主机轮询频率/间隔分布、各通道最大读取耗时、时间戳单调性、read error/gap 数量、ACC 与 GYRO observation 轴差异及 TEMP 关联。把观测轮询速率与读取耗时一起解释。逐轴文件读取不是原子快照，ACC XYZ、GYRO XYZ 彼此不同时刻；读回的主机时间不能给出芯片真实转换时间。缺少硬件时钟或序号时，丢样和重复必须标成“不可判定”，不能用相邻值差分声称精确丢失数。

由验收责任人对原始波形人工标注活动区间、事件边界及实验类别后，复用 M3 基线、事件触发/分割、强度与规则分类分析。分别计算基线误报、已标注事件漏报、触发延迟、分割边界误差及 unknown/规则类别输出；报告样本量和每个样本的标签来源。只可下结论为台架轻微冲击/振动样本表现。单次瞬态冲击不等价于车辆碰撞；实车碰撞和车辆行为推断不在本批范围。

## HAL 连续数据调查计划

先在目标系统只读检查 `sensor_hal_daemon` 的实际打开节点、调用链/日志和对外 SensorService 可见性，不停止、不重启、不附加调试器、不读被占用的 mirror raw。若系统允许普通 Android Sensor API，应验证 ACC/GYRO/TEMP 可见性、SensorEvent timestamp 的时基、batch/flush 支持、最大报告延迟、Binder 权限以及进入 LXC 的可达性。优先由宿主机上的最小桥接进程消费标准 Sensor API 或现有已授权 HAL 输出，通过长度有界、带 sequence/timestamp/unit/config/source 元数据的 TCP JSON 送到现有 TCP Provider；在 LXC 与宿主的网络隔离条件下只先做无硬件 loopback 验证。若普通 Sensor API 不暴露 IMU/温度或无权限，再评估由设备维护方提供受支持的 daemon socket，而不是争抢 FIFO、绕过 HAL 或修改服务。

尚未访问目标机的 daemon 源码/配置、`asm_accbuf`/`asm_gyrobuf` 格式、Binder 服务或 LXC 网络，故当前仅是候选方案，不是已验证可行的具体部署设计。

## M4 硬件恢复入口

解除阻塞所需的是让后续执行环境实际位于/挂载 tbox 目标空间，并提供 `/home/nio/IMU_ENVIRONMENT_REPORT.md` 及 primary sysfs 的只读可见性。恢复后先独立核实节点与传感器映射、只读取配置，再用有限 smoke capture 检查转换和输出完整性。任何路径、单位、温度换算、权限或 requested/effective 配置无法确认时，停止真实采集并保留 `unspecified`。本记录未产生数据集、真实硬件结论、碰撞识别准确率或正式验收状态变更。
