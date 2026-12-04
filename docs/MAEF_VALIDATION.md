# MAEF 自动持续研发验证

## 本次环境与能力证据（2026-12-04）
- 项目基线 `21ef1fa6454f10befb6ff6468f2b66324bf8ec47` 与 `origin/main` 一致，基线仓库工作区干净；经验证远端 `main` 对应同一提交。
- 当前宿主提供 `maef:maef-native-development` Skill。本会话通过技能接口读取该 Skill，证明本会话可调用和显式加载，不推断未来会话自动发现。
- MAEF 仓库 `zwdjoin/maef` 在临时环境外工具目录获取，固定提交 `5932470082fd395af48663df60e404d5f34b0bf4`、包版本 `0.1.0`。来源由只读 GitHub HTTPS 和 MAEF README 核实；`scripts/verify_skill_sync.py` 返回 PASS。CLI 可调用 `progress recover`、项目任务记录命令。CLI 与 Skill 可用状态分开记录。
- 宿主状态报告 Cloud `running`、共享桌面能力启用但状态 `unknown`，未观测可调用原生委派工具，因此本轮按低冲突数据切片单 Agent 执行。没有据此推断无限续跑或持续运行保证。
- MAEF `project init` 与 `task create / transition / lease / start / verify / finish` 已实际验证。CLI 首次对 CREATED 任务尝试 lease 得到 `只有 READY 任务可领取`，按其状态机改为 READY 后成功领取并 RUNNING。正在使用任务 ID `M1-SIGNAL-CORE`、fencing token 1。此为正常状态约束，不是框架缺陷。
- `maef progress recover --project .` 返回 `RECOVERY_INFO_ONLY`，指出新项目尚无进度台账和验收证据。它只读识别，不自动恢复执行；这符合文档声明。由 MAEF init/task 状态和 Git 提交/测试记录构成恢复点，之后会再次验证恢复输出。
- 云机实际 Python 3.11.18；uv 下载官方 CPython 并安装依赖。云端无头测试须设置 `QT_QPA_PLATFORM=offscreen`。MAEF 工具和解释器在 `/workspace/.imu-analyzer-tools`，不写入仓库依赖目录。

## M1-SIGNAL-CORE
实现六轴独立时基不可变模型、六类固定种子模拟信号、严格 CSV/JSON 元数据读写、原始区间 Peak/RMS 与 JSON CLI。`tests/test_data_core.py` 当前 10 项通过，Ruff 检查通过。CLI 生成 10 个 ACC 与 8 个 GYRO 样本、解析统计 JSON成功，缺文件返回退出码 2。逐项结果绑定实际 Git commit，并在之后每轮更新。

当前 16 项测试和 Ruff 均在云工作区本地通过。远端 CI 的 lint 步骤通过；原先整体 pytest 步骤在 Ubuntu/Python 3.11、3.12 均返回退出码 3。Actions 检查注释未提供 pytest 详情，日志下载被环境代理拒绝（`results-receiver.actions.githubusercontent.com` 返回 HTTP 403）；因此尚不能断定这是 Qt/XCB 系统依赖、测试收集错误或产品回归。CI 已拆分非 GUI 和 GUI 测试，并补装 Xvfb/XCB 运行依赖用于定位；待远端复验。PR #1 仍开放，尚无审查结论；未合并。

自动评审、平台 CI、合并和桌面运行数据随后续实际观察填写，不以本地检查推断远端 CI 或跨平台 GUI 通过。M1 仍须完成桌面波形 UI 与交互、保存回放、GUI 无头集成测试及 Windows/macOS 实机验收。M2 及后续不在本次授权范围。
