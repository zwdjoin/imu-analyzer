# M4 ASM330LHH 部署与现场验收步骤

状态：部署工具和现场操作步骤；TBOX/真实传感器结果尚待操作者执行并回贴。正式需求沿用 `REQ-IMU-045`，仍为 `APPROVED`；本文件不代表硬件验收通过。

## 1. 交付边界

`imu-collector.pyz` 是纯 Python zipapp，只使用 Python 3.10 标准库，不需要 TBOX 上的 pip、编译器、NumPy、SciPy、PySide6 或 IMU Analyzer 包。代码为 Python 纯源码，ARM64 上由目标设备的 Python 3.10.15 解释器运行；无需本机编译或与目标 glibc 链接。

本轮 TBOX 操作仅限操作者确认的 primary 设备。`discover` 只读 IIO 名称、通道/scan 元数据、sampling_frequency 字段、scale/offset 路径和访问位；不读取 raw 样本、不打开 `/dev/iio:*`、不读取或更改 buffer 控制，也不改任何配置。`inspect` 是只读元数据核验；`capture` 只顺序读取 JSON 明确列出的 primary `*_raw` 与 scale/offset。代码遇到设备名/路径含 `mirror` 时拒绝采样。所有时钟都是主机 `CLOCK_MONOTONIC` 观察时间；没有硬件时间戳或序号时，硬件 ODR、FIFO 丢样/重复和 ACC/GYRO 同步状态均不可由 sysfs 轮询证明。

TBOX 环境版本、芯片名、IIO 映射及之前报告的 ODR/scale/温度均应在本次运行重新核验。旧的 device 编号只可作为线索，不可直接复制到配置文件。

## 2. 构建及传到 TBOX

在已检出此次提交的 Ubuntu/开发主机使用 Python 3.10+ 构建，并确认包内包含 Git build SHA：

```sh
python3 scripts/build_imu_collector.py --output dist/imu-collector.pyz
python3.10 dist/imu-collector.pyz version
python3.10 dist/imu-collector.pyz --help
python3 -c 'import hashlib,pathlib; p=pathlib.Path("dist/imu-collector.pyz"); print(hashlib.sha256(p.read_bytes()).hexdigest(), p.stat().st_size)'
```

从 Ubuntu 终端按操作者自己的 SSH 登录名和 TBOX 地址复制程序与只读检查脚本（替换两个占位值）：

```sh
scp dist/imu-collector.pyz scripts/tbox_imu_readonly_check.sh USER@TBOX_HOST:/tmp/
```

在 TBOX 用普通用户放入自己的目录；不要为了采样提升权限或改 sysfs 权限：

```sh
mkdir -p "$HOME/imu-collector"
cp /tmp/imu-collector.pyz /tmp/tbox_imu_readonly_check.sh "$HOME/imu-collector/"
cd "$HOME/imu-collector"
python3.10 ./imu-collector.pyz version
python3.10 ./imu-collector.pyz --help
```

卸载时仅删除 `$HOME/imu-collector` 中经确认的 zipapp、配置、状态、捕获和诊断文件；没有安装服务、系统文件或依赖。

## 3. 一次性只读检查

在 TBOX 执行并把整段输出复制给 ChatGPT：

```sh
cd "$HOME/imu-collector"
sh ./tbox_imu_readonly_check.sh ./imu-collector.pyz
```

输出包含内核/CPU/Python/libc、包 SHA-256、Collector 版本与 build commit，以及 IIO 设备发现 JSON。发现会列出镜像设备的元数据以便辨别名称，但不会读它们的 raw、buffer 内容或控制属性。仅凭列表不要挑选设备；依据现场的 `name`、传感器通道和操作者已有硬件拓扑判断 primary。若 ACC/GYRO/TEMP 映射不唯一或名称不符，先停在诊断阶段。

逐个核验操作者确认的 primary selector（从上一步结果复制，不预设 device 编号）：

```sh
python3.10 ./imu-collector.pyz inspect --device '复制的 primary ACC selector'
python3.10 ./imu-collector.pyz inspect --device '复制的 primary GYRO selector'
python3.10 ./imu-collector.pyz inspect --device '复制的 primary TEMP selector'
```

`inspect` 展示的 sampling_frequency 是 sysfs 配置读回值，不等同于实际用户态观察频率，更不能证明转换连续性。不要把 mirror selector 放入 capture 配置。若需额外查看 primary `buffer/enable` 以了解既有状态，只允许由操作者单独读一次该 primary 的文本值；不要打开 `/dev/iio:*`、写控制属性或触碰 mirror buffer。generic Linux 不能从 enabled 位确认 buffer 的进程所有权，所以本程序不启用 IIO buffer。

## 4. 10 秒静态采样

把 `docs/imu-collector.tbox-static.example.json` 复制到 TBOX 的工作目录。只将三个 `primary_device_paths` 替换为刚核验的 primary 绝对路径，并填写实际安装方向。 配置 JSON 的 key 和字符串值不得包含中文/CJK 文本；请用英文描述实际安装方向，例如仅在符合实物时使用 `pcb-horizontal-z-up`。Analyzer GUI 中的中文显示标签不受此限制。不要改 ODR/scale/offset 或 buffer 属性。`poll_interval_s=0.01` 是请求的主机轮询间隔；实际观察速率以输出统计为准，不代表传感器 ODR。duration 与 max samples 都有上限。

```sh
cp imu-collector.tbox-static.example.json static.json
vi static.json
python3.10 ./imu-collector.pyz capture --config static.json
python3.10 ./imu-collector.pyz diagnostics asm330-static-noise.json
```

如果配置已被编辑至其他目录，按实际位置传入文件路径并调整 `output`。成功时会在终端打印样本数、gap、读取错误原因、逐传感器 host observation 频率/时间范围/最大读取耗时和文件名；Sidecar 包含设备/配置快照、来源 `unspecified`、实验标签、数据 SHA-256 及诊断。输出文件不会覆盖已有文件；出现“already exists”时请换新输出名。

数据文件先写入同目录临时文件并 `fsync`，再以 Linux `renameat2(RENAME_NOREPLACE)` 原子发布；sidecar 以相同的禁止覆盖方式最后发布，并在两步之间同步目录。此路径不依赖硬链接，也不以 `os.replace()` 覆盖目标，适用于支持 `RENAME_NOREPLACE` 的 OverlayFS。若已有数据文件或 sidecar，采集将拒绝覆盖。若进程在数据发布后、sidecar 发布前被强制终止，只有数据文件而没有 sidecar 表示记录不完整；保留该文件供人工诊断，并改用新的输出文件名。强制终止可能留下隐藏 `.partial` 临时文件，程序不会擅自删除可能属于并发采集的临时文件。当前修复已通过开发主机的模拟冲突/中断测试；仍需操作员在 TBOX OverlayFS 上执行一次新文件采集，确认真实文件系统运行结果。

## 5. 运动测试

每类实验单独复制 `docs/imu-collector.tbox-motion.example.json`，设定唯一 `experiment_label`、实际安装方向及新输出文件名。每次最多 30 秒、每个传感器最多 3600 次轮询样本。固定台架，分别采：静止、缓慢旋转、轻微单次敲击、连续轻微敲击、周期性振动、较明显敲击。不要在车上操作，不进行实车碰撞测试。每组单独运行：

```sh
python3.10 ./imu-collector.pyz capture --config motion-static.json
python3.10 ./imu-collector.pyz diagnostics asm330-motion-test.json
```

第二条命令中的数据文件名应和配置 `output` 完全一致。不要只把自动分类结果用作标签；请保留人工记录的动作和时间区间。无硬件时间戳时不报告精确的硬件丢样率。单次瞬态冲击不解释为车辆碰撞。未取得已标注样本前不报告分类准确率。

## 6. Ubuntu TCP 与实时分析

TCP v1 没有认证/加密，只能在用户确认的隔离可信 LAN 或另有保护的隧道运行。先在 Ubuntu 启动一个有 60 秒上限的监听；把输出名改成新的文件名：

```sh
imu-analyzer capture-collector tbox-live.csv --listen-host 0.0.0.0 --port 9101 --duration 60 --max-samples-per-stream 256 --events
```

在 TBOX 将 `docs/imu-collector.tbox-stream.example.json` 复制为 `stream.json`，设置已核验 primary 路径和 Ubuntu 可达 LAN IP，然后启动有界 stream：

```sh
cp imu-collector.tbox-stream.example.json stream.json
vi stream.json
python3.10 ./imu-collector.pyz stream --config stream.json
python3.10 ./imu-collector.pyz status --file ./imu-collector-status.json
```

也可以使用 Analyzer GUI 中的 **Listen for Collector** 操作接收并查看波形。结束后 Ubuntu CSV sidecar 和 `.capture.jsonl` 记录应保留原始 ACC/GYRO 时间轴、host-observation 时间戳类型、温度、来源声明、配置和 receiver diagnostics；它们不会把 ACC/GYRO 伪同步。保存完成后在 Ubuntu 对录制执行：

```sh
sha256sum tbox-live.csv tbox-live.csv.json tbox-live.csv.capture.jsonl
imu-analyzer analyze tbox-live.csv --events --features --spectrum --report tbox-live-analysis.json
python3 scripts/summarize_analyzer_capture.py tbox-live.csv
```

最后一条在终端打印可复制 JSON，汇总 Collector build commit、设备/时钟/配置声明、receiver 计数、gap、文件大小和 SHA-256；它只读 CSV、sidecar 与 capture JSONL，逐行扫描日志，不加载完整波形到内存。报告里的事件和波形分类只代表当前算法输出；行为推断仍为 unknown。请将 Ubuntu 接收端输出摘要、`summarize_analyzer_capture.py` 结果、`tbox-live-analysis.json` 事件摘要和各文件 SHA-256 一并复制到对话。原始数据留在用户自己的设备，除非确认公开许可，不要提交到公共仓库。

## 7. 接收端统计和真实数据边界

对比 Collector `samples`/`gaps`、Ubuntu `acceleration_samples`/`angular_velocity_samples`/`temperature_samples`、CSV 行数及 receiver sidecar 的 frames/missing/duplicate/invalid/timestamp 计数。区分 Collector 读取错误、sender queue drop/abandonment、接收端序号 gap 和 Analyzer 写盘失败。ACK 在 host writer flush 后发送；它不提供持久离线 spool 或 exactly-once。

sysfs 轮询没有 sensor sequence/timestamp，因此即使 gap 为 0，也不能推出硬件没有漏样。读回 ODR、用户态轮询频率、物理输出频率是三个不同概念。按有观测间隔和最长读取耗时解释采样质量。若物理频率要求高于已观察轮询能力，停止将 sysfs 结果用于频谱/分类结论；后续需先由平台维护方确认可安全共享的 HAL API/primary buffer 路径，不能自行争用 FIFO。

## 8. HAL / IIO Buffer 调查边界

当前只有用户历史报告说明 mirror Buffer 曾被 `sensor_hal_daemon` 使用；本任务环境不能读取 TBOX 进程、HAL 源码、Binder/SensorService 或 `/proc`。因此 HAL 路径、`asm_accbuf`/`asm_gyrobuf` 字节 ABI、primary/mirror FIFO 关系、owner、timestamp clock、batch/flush、温度暴露、LXC 网络可达性均为 **未知**。候选优先方案是宿主机经受支持 Android Sensor API 读取，再以有界、带原始 SensorEvent timestamp 的网络桥送现有 Collector TCP Provider；可行性要等设备维护方提供接口/权限及只读现场输出核实。若这些条件没有公开接口，不尝试调试/停止 HAL，也不读取被占用 mirror raw。

## 9. 用户回贴内容与验收

本轮只建立部署并提供现场步骤；当前无任何真实设备运行输出。请复制回贴：

1. 一次性只读检查的完整终端输出。
2. 三个操作者确认的 primary inspect 输出。
3. 静态与每种动作 capture 的 Collector 最终 JSON 摘要及 diagnostics 输出。
4. Ubuntu TCP listener 的最终计数、sidecar receiver diagnostics、分析事件摘要和文件 SHA-256。
5. 若可提供，Sensor HAL/标准 Sensor API 与 primary buffer **只读状态/文档**；不要提供 mirror raw、凭据或包含隐私的波形。

据此再判断 A：sysfs 接入，B：采样质量与所需分析是否匹配，C：真实台架事件表现，D：HAL 连续数据方案，E：剩余权限/硬件问题。需求状态在项目验收主体审阅证据前保持 `APPROVED`；模拟/CI 或“状态0 gap”均不升为 `VERIFIED`。

## 10. C5 IIO Buffer 只读计划及执行边界

C5 新增了独立 IIO Buffer 计划与连续采集入口，沿用 C2 scan decoder、C4 可靠 TCP v1 和 CSV/sidecar no-replace 发布。示例配置位于 `docs/imu-collector.iio-buffer.example.json`。当前任务仅实现软件并使用模拟环境验证；本轮不得在 TBOX 执行 buffer 配置或采集。

将当前开发分支构建的 `imu-collector.pyz` 与示例配置复制到 TBOX 后，先在 TBOX 只读运行：

```sh
python3.10 ./imu-collector.pyz plan-iio-buffer --config ./imu-collector.iio-buffer.json
```

它输出当前 HAL 状态、发现设备身份/driver/parent、当前 buffer 与 scan 配置、ODR 读回和可用范围、`/proc` FD owner 快照、拟写 sysfs 路径的 before/after、回滚顺序、输出目录空间，以及绑定稳定操作参数和硬件状态的 SHA-256。目录可写性、剩余空间、输出/sidecar 是否存在等实时输出前置检查仍显示在计划中，但不进入确认摘要；执行时会重新检查，unknown/冲突/镜像/已启用 buffer/空间不足/输出冲突仍会在任何采集副作用前拒绝。它不停止 HAL、不打开 IIO devnode、不写任何 sysfs。

物理执行命令格式为：

```sh
python3.10 ./imu-collector.pyz capture-iio-buffer --config ./imu-collector.iio-buffer.json --execute --confirm-plan-sha256 '<exact-plan-sha256>'
```

该执行会临时停止原本 active 的 `sensor_hal_daemon`，只写计划列出的 scan `*_en`、`buffer/length`、`buffer/watermark`、`buffer/enable`，采集并发布 CSV/sidecar 后关闭 devnode、禁用自己启用的 buffer、按 journal 逆序恢复配置，并仅恢复原本 active 的 HAL。它不会写 ODR/scale/offset 或操作 mirror。上述命令本轮**不得运行**；必须先把具体计划、预期影响和恢复步骤交由用户审批并获得该次 TBOX 操作的单独授权。即使取得授权，也不得在状态不匹配、FD owner 不明或 HAL 恢复失败时继续使用设备。`/proc` 检查无法消除并发进程竞态；SIGKILL/掉电无法由进程内回滚捕获，遇到中断需由设备操作员先确认 buffer/HAL 状态再恢复。

真实设备 ODR、连续 timestamp 质量、FIFO overflow、实际丢样、网络重连表现及事件检测均仍待现场证据；软件模拟、zipapp smoke 和合并 CI 不代表真实硬件验收。

### Qualcomm BSP 上的 ASM330LHH 身份复核（只读）

1. 使用新版 zipapp 的 Python 3.10 `version` 核对 build commit，并复算交付的 SHA-256。运行 `discover --json`，根据本次发现结果填写 C5 配置的 ACC/GYRO 路径。期望 ACC 名称 `asm330lhh_accel`、GYRO 名称 `asm330lhh_gyro`，编号可能在重启后改变。
2. 在 C5 JSON 顶层设置 `"identity_profile": "asm330lhh_i2c"`，即使误选了两个不同型号的节点也能阻止生成计划。根据现场读回和驱动声明核对 `expected_sampling_frequency_hz`（本次报告为两路 104 Hz）。首轮省略可选 TEMP。
3. 以现有批准的权限运行 `python3.10 -S ./imu-collector.pyz plan-iio-buffer --config ./imu-collector.iio-buffer.json`。若输出计划，核对 `writes_performed=false`、两路 `driver=st_asm330lhh_i2c`，以及两路 `parent` 都解析到同一规范 I2C client 路径（报告中的 basename 为 `7-006a`）。解析器支持传统 `device/driver` 链接和由 IIO bus link 直接进入 I2C client 子层级的布局，显式链接与设备祖先冲突会拒绝。
4. 若身份通过后出现 HAL/FD、scan 元数据、速率或权限 blocker，保留完整只读输出并停止在该阶段。只读计划和身份确认不提供连续采集、真实 ODR 或 HAL 接管验收证据。软件兼容任务中只使用合成 sysfs，没有执行 TBOX 复测。

### Qualcomm Linux systemd 的 HAL 复核（只读）

1. 核对 zipapp 的 `version` 与发布 SHA-256，并读取 `cat /proc/1/comm`。当 PID 1 为 `systemd` 时，C5 使用固定系统单元 `sensor_hal_daemon.service`。Android init 环境继续使用已有属性接口。
2. 需要人工复核时，可分别在现场现有权限下运行 `timeout 8s systemctl --system --no-ask-password is-active sensor_hal_daemon.service` 和 `timeout 8s pidof sensor_hal_daemon`。对每个返回 PID 检查 `/proc/<PID>/cgroup`，确认其 systemd 层级属于 `/system.slice/sensor_hal_daemon.service`。预期是 active 且有归属匹配的 PID，或 inactive 且无匹配进程。
3. 使用上一节的 primary ACC/GYRO 配置运行 `python3.10 -S ./imu-collector.pyz plan-iio-buffer --config ./imu-collector.iio-buffer.json`。可在配置顶层设 `"hal_timeout_s": 8`，默认 8 秒，允许大于 0 且不超过 60 秒。systemd 的单次状态、停止或恢复各用一个截止时间，包含命令与该操作内的状态复核。
4. 成功计划应有 `writes_performed=false`、`plan.lifecycle.hal.backend=systemd`、`service=sensor_hal_daemon.service`、`initial_state` 及 `pids`。若返回 HAL state unknown，记录错误及现场只读证据。命令失败、超时、状态与进程不一致或 cgroup 不匹配均阻止生成计划。设备、FD、scan、ODR 和其他计划门禁继续生效。
5. 本步骤仅运行只读计划。服务停止、启动、IIO 写入、打开设备或采集须按单次执行另行授权。若以后获批执行而 systemd 命令超时，服务管理器中可能仍有作业，必须依据恢复结果重新核对 HAL 和设备状态。
