# MAEF 自动持续研发验证

## 本次环境与能力证据（2026-12-04）
- 项目基线 `21ef1fa6454f10befb6ff6468f2b66324bf8ec47` 与 `origin/main` 一致，基线仓库工作区干净；经验证远端 `main` 对应同一提交。
- 当前宿主提供 `maef:maef-native-development` Skill。本会话通过技能接口读取该 Skill，证明本会话可调用和显式加载，不推断未来会话自动发现。
- MAEF 仓库 `zwdjoin/maef` 在临时环境外工具目录获取，固定提交 `5932470082fd395af48663df60e404d5f34b0bf4`、包版本 `0.1.0`。来源由只读 GitHub HTTPS 和 MAEF README 核实；`scripts/verify_skill_sync.py` 返回 PASS。CLI 可调用 `progress recover`、项目任务记录命令。CLI 与 Skill 可用状态分开记录。
- 宿主状态报告 Cloud `running`、共享桌面能力启用但状态 `unknown`，未观测可调用原生委派工具，因此本轮按低冲突数据切片单 Agent 执行。没有据此推断无限续跑或持续运行保证。
- MAEF `project init` 与 `task create / transition / lease / start / verify / finish` 均已实际验证。CREATED 状态不可 lease，按状态机改为 READY 后领取成功，是预期约束。
- 初次 `maef progress recover` 返回 `RECOVERY_INFO_ONLY`，发现尚无进度台账，随后按原生接口初始化。当前 `.maef/progress.json` revision 8，check 返回 VALID，含三个 M1 任务和十四项哈希绑定测试证据。回放和 GUI 文件流程任务 DONE；core 任务仍 VERIFYING。
- 云机实际 Python 3.11.18；uv 下载官方 CPython 并安装依赖。云端无头测试须设置 `QT_QPA_PLATFORM=offscreen`。MAEF 工具和解释器在 `/workspace/.imu-analyzer-tools`，不写入仓库依赖目录。

## 实际交付与当前边界

`781b3c56522c6dfd936342e308cdf519e5cba3f0` 的 16 项本地测试、Ruff 和 CI run `47309632285` 通过。后续 `6bb6f8e3bda062815b6fa2e4cbde85782a4922f3` 的 16 项测试、Ruff、run `47310597816` 通过；实现 head `070a6e2a71056eea0b4f261c5bd470f4cac65a7a` 的 17 项本地测试、Ruff、run `47311172454` 通过；包含文档/进度记录的 PR head `9372fe05584af064520a8c50be55622094794c13`（与主线 merge tree 相同）的 run `47311650423` 也在 Python 3.11/3.12 全通过。项目功能包括六轴独立时间轴、模拟、CSV/JSON、原始区间 Peak/RMS、CLI、三轴 UI 及播放/暂停/定位/GUI 文件往返。详细结果与哈希证据见 `quality/evidence/` 和 `.maef/progress.json`。

MAEF 回放与 GUI 文件流程任务已 DONE。core 任务的 fencing token 过期后，`task finish` 被拒；0.1.0 CLI 不允许 VERIFYING 任务续租或返回 READY。此为有命令结果与上游状态机实现支持的生命周期限制；未修改 MAEF 源码。GUI 往返测试发现 sidecar `source` 丢失并已修复；17 项本地回归、Ruff 和双版本 CI 全通过。PR #1 已于 2026-12-04 squash 合并至 `main`（merge SHA `0e1ca8966eec1bb93cc04e98f9636fe74645a4fa`）；没有 review 记录，普通 merge 成功且未使用保护绕过。Windows/macOS 实机验收及原生文件对话框行为仍待完成，故不能宣告 M1 全部验收。M2+ 不在授权范围。
