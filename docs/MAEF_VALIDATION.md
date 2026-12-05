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

## 最新 MAEF 核对与恢复记录（2026-12-05）
- 上游 `zwdjoin/maef` `main` 当前已核实为 `878b50508e4057c94fd759988dff6cb2ab64e2e0`；包版本仍为 `0.1.0`，因此以完整 Git SHA 而非版本号辨别最新版。通过上游 `scripts/verify_skill_sync.py --inspect` 检查 MAEF 官方目录、当前项目副本、旧安装副本及显式读取文件。
- 最新 MAEF Skill SHA 为 `1a2f3894dee1782c01759ab4ac76ee75fe189784d13b74e7d12c8291a41b6e84`，已按上游唯一来源部署至 `.agents/skills/maef-native-development/`；项目副本所有文件及 manifest 与该提交匹配。旧 `/workspace/.imu-analyzer-tools/venv` Skill SHA `c789cddc...` 保留未覆盖。新 MAEF 0.1.0 CLI 在独立虚拟环境按官方 editable 安装方式来自该提交；含 `requirement` 子命令。已有 Markdown 需求继续作为唯一需求权威，没有另建注册表。
- 当前云端技能目录没有 MAEF Skill 项；验证脚本报告 `host_discovered=UNKNOWN`、`host_loaded=UNKNOWN`。显式读取上游 Skill 和仓库副本不等同于宿主自动发现或加载。当前实际环境为 Codex Cloud Linux x86_64、Python 3.12.14；项目 venv 为 Python 3.11。宿主暴露原生协作工具；本次由独立 Reviewer 完成只读评审。未发现 token 使用遥测能力，token 用量不可取得。
- 恢复确认 main 为 PR #1 与 #2 合并后的 `f78dfccd5df9f410ac6946e021374a6e2fda25a6`；无 open PR，旧回放及 GUI 文件流任务已 DONE，`M1-SIGNAL-CORE` 仍如实保留 VERIFYING（旧 fencing token 过期）。本轮仅从评审发现派生新 M1 任务 `M1-REVIEW-FIXES`，用最新 CLI 创建、READY、租约及 RUNNING，不重建已完成功能。
- 独立评审在既有 M1 树发现：非第一张轴图拖选不会联动统计；短正时长可令 ACC 样本数为零，IMPACT 路径抛出 IndexError。证据见 `.maef/evidence/m1-review-findings.md`。修复后目标回归 3 项通过，全套 19 项通过，Ruff 通过。评审者将在新 PR 精确 head 与 CI 完成后复核。
- 本次当前会话可见时长记录：从首个该修复会话时间戳 2026-12-05 03:28 UTC 至当前记录约 10 分钟；这是工具事件窗口，不等于净主动编码时间。此前会话的净耗时无遥测可回溯。token 用量不可获取。
- PR #3：`https://github.com/zwdjoin/imu-analyzer/pull/3`，head `a09817d211c4ffee9b2f485d125624d4a8b3f070`。CI run `47474637587` 在 Python 3.11/3.12 均通过。独立 Reviewer `/root/m1_acceptance_review` 对同一 SHA 只读复核，无阻塞项；结论已写入 PR 评论。无人类介入修复或评审；自动化工具/agent 协作均有记录。普通 squash merge 门禁已满足，合并后仍须核实主线状态。
- Cloud Linux 桌面端实际启动窗口并生成模拟样本；可见三轴图、source、样本与 Peak/RMS 统计。此为 Linux 原生窗口冒烟，不代表 macOS/Windows 或系统原生文件对话框已验收。
- squash merge `ab5e55aede9d4501e85e97de51105851f440e832` 后，主线 push CI run `47475054336` 在相同 SHA 上的 Python 3.11/3.12 lint、核心/CLI 与 Qt GUI 检查全部通过；API jobs 证据归档于 `quality/evidence/m1-review-main-ci-ab5e55a.json`。`gh run watch` 曾因仓库现有 actions Node.js 20 弃用注解返回 3，但两个 job 实际结论均为 SUCCESS。
- MAEF progress 更新至 revision 12；新增 `M1-PLATFORM-ACCEPTANCE` 并置 BLOCKED，明确缺 Windows/macOS 桌面目标环境。历史 stale 测试仍保留原状态，`M1-SIGNAL-CORE` 因 0.1.0 VERIFYING 租约恢复限制仍 VERIFYING；没有将该账本状态等同正式 M1 验收。
- MAEF 通用生命周期缺陷的最小复现已保存至 `quality/evidence/maef-verify-expiry-reproduction.txt`，已反馈上游 issue #46：`https://github.com/zwdjoin/maef/issues/46`；没有更改框架源码。未发现 token 用量遥测。当前会话事件窗口约 20 分钟（03:28–03:48 UTC）；这不是净主动工时。未完成 Windows/macOS 桌面和原生对话框验收，不宣布 M1 整体验收完成。M2+ 未启动。

## 独立验收核对与上游反馈（2026-12-05）
- GitHub 证据基线 `fbaa8e57cfacd80c95123af35f5ae1937eb7ae96`，PR #3/#4 已合并，main CI run 47475424267 双版本成功，无开放 PR。项目报告 19 项全量、3 项定向、Ruff、Linux 桌面冒烟通过；本次为远端证据核对，未重跑。独立技术评审有项目记录/PR 评论引用，正式 GitHub Review 列表为空，不冒称账户批准。
- revision 12：回放、GUI 文件流、评审修复 DONE；core VERIFYING；平台 BLOCKED。用户明确延期 Windows/macOS 验收，当前阶段不等待；账本保留原始 BLOCKED 事实，未运行 CLI 或强制改状态。后续有环境时恢复平台验收。宿主 Skill 自动加载仍 UNKNOWN；Token 无遥测；约 20–22 分钟为报告的事件窗口而非净工时。
- MAEF main `5abd39e04d87739d3448189e8b72b8b802c9d4be` 相对本轮使用的 878b505 仅需求文档变化。上游 [#46](https://github.com/zwdjoin/maef/issues/46) 与 [#48](https://github.com/zwdjoin/maef/issues/48) 均开放、P0、待实施授权，已追加本项目实际证据。#46 为任务租约恢复缺口；#48 为交接当前摘要滞后与重复合并记录开销。checkpoint 指向历史有效提交本身不是缺陷，须结合实时主线核对。未修改框架或重新复现。
- 本次验证表明真实研发、独立评审、集成、跨会话记录恢复和缺陷反馈具备实际证据；完整自动状态闭环、宿主自动加载、跨宿主未完成任务接管及跨平台验收仍未证明。M2 未获实施授权。
