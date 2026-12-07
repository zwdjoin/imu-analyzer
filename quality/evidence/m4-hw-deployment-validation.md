# M4-HW 部署与现场验证准备证据

日期：2026-12-07 UTC。此记录区分开发主机软件验证与真实 TBOX 结果；当前没有用户现场输出。

## 基线与范围

- 开发分支从 GitHub 最新 main `760cfb466acc1f37f2d95adad39efbd9d5edf6be` 创建。PR #38–#41 已在该基线前集成 C1–C4。
- 沿用正式需求 `REQ-IMU-045`，状态保持 `APPROVED`；当前批次是带 Git build identity 的 zipapp、copyable diagnostics、primary-only sysfs 现场命令和 Ubuntu capture 摘要。没有启用物理 IIO Buffer、执行 TBOX 连接、HAL/SensorService 查询或采集真实信号。
- 用户最新消息授权其本地操作员按 `docs/M4_HW_DEPLOYMENT.md` 在 TBOX 对 primary 设备执行只读发现/检查、限时 sysfs polling capture 和可信 LAN 流验证；Codex 云环境没有 TBOX/ADB/SSH/硬件可达性。拒绝 mirror raw、buffer/配置写入、停 HAL、改驱动和实车操作。

## 代码/工具变化

- `scripts/build_imu_collector.py` 将源码 Git SHA 嵌入 zipapp；`version`、capture sidecar 和 TCP HELLO device metadata 都返回此 build commit。
- `imu-collector diagnostics` 输出软件版本/commit/Python、数据文件名/格式/SHA、被选设备及配置快照、sysfs 读回采样频率、用户态观察频率/时间范围、耗时、gap、最多16类具名读取错误，以及“不能证明真实硬件频率/丢样”的明确说明。
- capture JSON 配置支持有限字段 `capture_context`（实验标签、安装方向）。sysfs 输入的来源仍是 `unspecified`；没有传感器时间戳/序号不造样本、不把观察时钟描述为硬件 ODR。
- `scripts/tbox_imu_readonly_check.sh` 一次打印 CPU/kernel/Python/libc、包 SHA/build identity 和 IIO 元数据。它不读取 raw、不访问 `/dev/iio:*`、不访问 buffer 控制节点。可通过 `IMU_IIO_SYSFS_ROOT` 指向模拟树做开发验证。
- `scripts/summarize_analyzer_capture.py` 逐行扫描 Ubuntu `.capture.jsonl`，汇总 Collector commit/声明、设备/时间轴/配置、receiver counters、gap、批次数和 CSV/log 哈希，不把完整波形加载进内存。
- TBOX 配置模板和从部署到用户回贴的完整步骤见 `docs/M4_HW_DEPLOYMENT.md`。所有模板路径均为占位符，须由当次 inspect 输出确认，不能照抄历史 device 编号。

## 实际验证

- Python 3.11.18 全量：`PYTHONPATH=.:src:collector QT_QPA_PLATFORM=offscreen .venv/bin/python -m pytest -q`，**258 passed、11 subtests**；退出码0。输出 `quality/evidence/m4-hw-deployment-py311-full.log`。
- Python 3.10.15 C1：`PYTHONPATH=.:src:collector python3.10 -m unittest discover -s tests -p 'test_collector_c1.py'`，**17 passed**。
- Python 3.10.15 标准库 Collector：`PYTHONPATH=src:collector python3.10 -m unittest tests.collector.test_collector_client_stdlib tests.collector.test_iio_buffer tests.collector.test_reliable_stream tests.collector.test_wire_protocol`，**38 passed**。
- Ruff lint：`ruff check src tests collector scripts/build_imu_collector.py scripts/summarize_analyzer_capture.py`，exit0。
- `sh -n scripts/tbox_imu_readonly_check.sh`、`git diff --check`、`maef requirement check --registry docs/PRODUCT_REQUIREMENTS.md` 均 exit0；需求校验仍显示 REQ-IMU-045 APPROVED。
- Python 3.10.15 `-S` zipapp version/help 以及只读脚本对临时 simulated IIO 树的执行成功。环境为本地 x86_64/glibc 2.41，设备名称 `virtual-primary-accel`；这不是 ARM64、TBOX、ASM330LHH 或真实测量证据。最终由本任务提交构建的包 SHA 和 build commit 在提交后补录。
- 初次 Python 3.10 测试的一条失败是新增 `device_metadata.collector_build_commit` 断言暂时放在低层客户端测试中；该测试不声明设备元数据。断言移至 `stream` CLI 集成握手测试，并在之后的 Python 3.11 全量及 Python 3.10 38项回归均通过。失败尝试不作为当前代码缺陷状态，也未删除记录。

## 仍待现场

- ARM64 Python 3.10.15 上 zipapp 是否能启动；目标当前 kernel、device names/paths、raw 属性、scale/offset、权限、configured sampling frequency、静态值/温度转换及输出摘要。
- sysfs 用户态轮询频率/间隔、最长读取时间、ACC/GYRO/TEMP 时间窗口差异、读取异常及 gap。即使 gap=0，也不能判定硬件转换无丢失。
- Ubuntu 实际网络连接、记录 close/sidecar/log hash、波形和事件工作流；真实振动表现需要固定台架、独立人工标签且不能从单次冲击推断车辆碰撞。
- HAL、SensorService/Binder 接口、daemon实际数据路径、primary/mirror FIFO关系、timestamp 时钟、温度能力、LXC网络可达性均未知。通用 Linux `buffer/enable` 不证明owner；没有平台支持的安全接口前维持 fail-closed。

等用户按 `docs/M4_HW_DEPLOYMENT.md` 回贴终端输出后再逐项判断 A–E；不将模拟/CI变为真实验收，不改变需求状态。

## 最终可复制包

- 源码 commit：`9ad1d0d0cd34576c1d13f8ee62ee1fa9243a06d0`。
- `/tmp/imu-collector.pyz` SHA-256：`2af40c14c02aa34d308a0a5db366b43d4268b0fcd55646b6d2b5608d3007dffe`。
- Python 3.10.15 `-S` 运行 version/help 成功；TBOX 检查脚本在临时模拟 IIO 根目录成功。模拟树是 x86_64/glibc 2.41，发现 `virtual-primary-accel`；不构成 ARM64、TBOX 或 ASM330LHH 实测。
- 完整可复制 stdout 见 `m4-hw-deployment-zipapp-version.log`、`m4-hw-deployment-zipapp-readonly-simulated.log`。该本地包不是 GitHub Release，用户可经云工作区下载或按提交 SHA 本地重建。

## 独立评审修正

- PR #42 首轮独立审查绑定 head `78b44c92c76693fd9bf5d4952de6a3522b55895f`，未发现硬件访问越界；指出构建脚本可能在 dirty 工作树标注 clean SHA（中等级）及 capture summary 对 JSON primitive 可能 traceback（低等级）。两项均已修复：build helper 检查完整 Git 状态并追加 `-dirty`；summary 检查 sidecar root、逐行 JSON 记录及 capture-log metadata 类型，并输出受控 CLI 错误。
- 修正后 Python 3.11 全量 **263 passed、11 subtests**；Python 3.10 专项 **44 passed**，Ruff 通过。此记录对应 PR 更新后的 head 与复评结果，待新 head 确认后补 SHA。
- MAEF 0.2.3 `progress record` 将部署准备和 6 项证据写入 revision 82；`progress check` 为 `VALID`, exit 0。检查的 `execution` 仍是 `INCOMPLETE`，因为真实 TBOX 操作尚待用户且历史 M4 task remains open；这不是验收。当前 progress snapshot 和机器输出见 `/.maef/progress.json` 与 `m4-hw-deployment-maef-progress-check.json`。
- MAEF revision 83 records the independent-review fixes against code commit `d50a2f40a0db9a93eef84472055e75d4006dc1f6` and three bound test artifacts. `progress check` is VALID, exit 0; execution remains incomplete pending PR gates and operator-run TBOX evidence.
- Rebuilt the final Python 3.10.15 zipapp at clean source commit `456a9e6aa35530d4bd537d57d0255aaf82bf19b3`; SHA-256 `ec5f5e3ffc6312aa41f95cef093df2a4f710a4435b27785ab8516e82494d5aac`. `-S` version/help and the simulated read-only script pass. The artifact identifies only the build source; simulated host is still x86_64/glibc 2.41, not TBOX/ARM64.

## PR #42 集成闭环

- GitHub PR #42 已 squash merge：最终 reviewed head `91b8a2798d70c199ddb8e8a3e60c3cdf2367278d`，merge/main commit `6d6d2b99e82ae48d742a9141701a963b52105ceb`。
- Python 3.11/3.12 CI run `47774993412` 均 SUCCESS；独立复评在最终 head 无遗留项。首轮 review findings 和修复见前节及 `m4-hw-deployment-pr42-final.json`。
- MAEF progress revision 84 将部署准备任务记录为 DONE，并将当前任务转到 `M4-HW01-SYSFS-POLLING`；`progress check` VALID/exit 0，执行整体仍 INCOMPLETE，接受状态 NOT_ASSESSED。REQ-IMU-045 仍 APPROVED，等待用户本地 TBOX/Ubuntu 输出。
