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

## 上一轮 MAEF 核对与恢复记录（2026-12-05）
- 上游 `zwdjoin/maef` `main` 当前已核实为 `878b50508e4057c94fd759988dff6cb2ab64e2e0`；包版本仍为 `0.1.0`，因此以完整 Git SHA 而非版本号辨别最新版。通过上游 `scripts/verify_skill_sync.py --inspect` 检查 MAEF 官方目录、当前项目副本、旧安装副本及显式读取文件。
- 最新 MAEF Skill SHA 为 `1a2f3894dee1782c01759ab4ac76ee75fe189784d13b74e7d12c8291a41b6e84`，已按上游唯一来源部署至 `.agents/skills/maef-native-development/`；项目副本所有文件及 manifest 与该提交匹配。旧 `/workspace/.imu-analyzer-tools/venv` Skill SHA `c789cddc...` 保留未覆盖。新 MAEF 0.1.0 CLI 在独立虚拟环境按官方 editable 安装方式来自该提交；含 `requirement` 子命令。已有 Markdown 需求继续作为唯一需求权威，没有另建注册表。
- 上一轮查看的云端技能目录页面未列出 MAEF；验证脚本报告 `host_discovered=UNKNOWN`、`host_loaded=UNKNOWN`。显式读取上游 Skill 和仓库副本不等同于宿主自动发现或加载。当前会话后续确认目录为分页列表，并在第二页发现并读取 MAEF Skill，见下方本次记录；因此不能用第一页缺项断言完整目录中不存在 MAEF。该轮环境为 Codex Cloud Linux x86_64、Python 3.12.14；项目 venv 为 Python 3.11。宿主暴露原生协作工具；当时由独立 Reviewer 完成只读评审。未发现 token 使用遥测能力，token 用量不可取得。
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

## 需求登记实际应用与未落实根因（2026-12-05）

- **版本与安装：** MAEF `main` 最新核对提交为 `5abd39e04d87739d3448189e8b72b8b802c9d4be`，包版本仍为 `0.1.0`。#33（merge `8fcb34fb72188f9d6ddb229f477a28c48f46ac6b`）与 #35（merge `c2cab3e4204ad5e25d0c6def29f124921958f0f2`）均是最新主线祖先；GitHub 状态分别为 MERGED。校验实现与 #35 已在当前主线，CLI 对 `requirement` 返回结果中的 `exit_code`。本次按上游 README 的 `python -m pip install -e /path/to/maef` 方式，仅将隔离工具环境 `/workspace/.imu-analyzer-tools/maef-878b505-venv` 从 `878b50508e4057c94fd759988dff6cb2ab64e2e0` 更新为本地只读 worktree `/tmp/maef-main-5abd` 的 `5abd39e…`；`maef --version` 与包元数据均显示 `0.1.0`。项目运行依赖/源码未添加或修改 MAEF。
- **Skill 与宿主：** 当前 `skills.list` 第一页未列出 MAEF，分页第二页列出 `maef:maef-native-development`；随后 `skills.read` 成功，本会话因此有实际发现和显式读取证据。最新上游 Skill SHA `1a2f3894dee1782c01759ab4ac76ee75fe189784d13b74e7d12c8291a41b6e84` 与项目 `.agents/skills/maef-native-development/` 完全匹配，采用最新 verify 脚本复核 `skill_files_status=MATCH`。宿主元数据不可查询：verify 脚本仍报告 `host_discovered/host_loaded=UNKNOWN`；其结论是“无宿主提供的观测”，不能推翻本会话工具目录与读取记录，也不能证明历史会话状态。由此不能断言上一轮 Skill 一定未加载。
- **规则与格式：** 已阅读最新 `docs/requirements/README.md`、Skill 的“需求记录与状态维护”以及 `src/maef/requirements.py`。权威需求属于消费项目；优先复用原需求文件；标题须为 `## REQ-...`；默认状态为 `PROPOSED / APPROVED / IMPLEMENTED / VERIFIED`；需求批准与独立实施授权分开；各次晋级须记录可检查证据。校验器解析 H2 编号标题、状态/状态映射和字段存在：`APPROVED+` 需 `批准依据`/`需求批准`，`IMPLEMENTED+` 需 `实现证据`/`实现`，`VERIFIED` 另需 `验收证据`/`验证证据`。它不校验语义查重、证据路径/内容/真实性、审批身份或产品验收，不自动编号或改写文档。
- **为何上一轮未落实（按证据分类）：** MAEF #33/#35 与其 Skill 已包含足够规则和只读命令；本次对最新与此前所用 878b505 Skill 的比较显示需求记录规则已存在。上一轮验证记录称“没有 MAEF Skill 项/宿主状态 UNKNOWN”，但当前目录实际分页即可发现；历史宿主当时是否载入仍不可追溯，所以“Skill 未加载”不是已证实根因。规则也不是 MAEF 缺失：上游文档明确要求对现有权威文件做最小维护。可证实的**项目入口遗漏**是此前 `AGENTS.md`/`CODEX_START.md` 没有明确指定正式需求记录、查重/晋级证据及必须执行的验证命令。主要是**执行偏差**：上一轮只核对 CLI 帮助/已有 MAEF 状态，没有把现存需求文档升级成 MAEF 可解析格式，也未运行 `requirement check`；把“不要另建需求系统”错误地等同于“不能升级现有需求文件”。本轮从原 main 版本抽取的旧文档用实际 CLI 得到 `INVALID`、`未找到 REQ 编号标题`、进程退出码 1，直接复现了遗漏。**框架能力不足不是基本需求登记的阻塞**；边界在于校验器是只读语法/字段存在检查，不负责语义查重或证据真实性，这属于 MAEF 明确声明的能力范围，须由项目记录与人工对账补足。
- **项目正式记录：** `docs/PRODUCT_REQUIREMENTS.md` 已成为唯一正式需求记录，历史来源仍留在 `docs/REQUIREMENT_SOURCES.md`；用 43 个稳定编号逐项对照来源文档、原需求、架构/路线/信号设计、实际实现、测试、PR 和阶段验收。每项分别保留批准、实施授权、实现、集成、测试、验收字段。M1 Linux 阶段用户已接受，但 Windows/macOS 实机与原生对话框仍延期；`REQ-IMU-011` 保持 APPROVED，`M1-PLATFORM-ACCEPTANCE` 保留 BLOCKED，`M1-SIGNAL-CORE` 的过期租约及 VERIFYING 账本状态不伪装为需求验收。`REQ-IMU-004` 保留 IMPLEMENTED 而不提升 VERIFIED，因为没有独立 `.txt` 路径/拒绝提示验收证据。M2–M6 所有登记项均为 PROPOSED，未授权、未实施。
- **实际校验：** 将满足格式的完整登记复制前，旧 main 文档失败（exit 1）；修正后对项目文件执行精确命令 `maef requirement check --registry docs/PRODUCT_REQUIREMENTS.md`，返回 `VALID`，43 条、无问题、进程退出码 0。隔离副本分别追加重复 `REQ-IMU-001`、将状态改为 `BLOCKED`、移除 VERIFIED `REQ-IMU-002` 的验收证据，三者均为 `INVALID`/exit 1，分别报告重复编号、未声明状态和缺少 VERIFIED 验收证据。对正式文件连续两次运行均为 43 条/相同状态计数、输出字节一致，文件摘要不变，证明检查只读且重复整理没有产生新 ID。完整摘要及复现步骤见 `quality/evidence/maef-requirement-check-20261205.txt`。
- **限制与待追溯：** 43 项均有来源/证据字段，但字段齐全不等于内容经过 MAEF 认证。当前可明确的专项证据缺口包括：Windows/macOS 目标机及系统对话框验收延期；TXT 扩展名专用用例未找到；性能交互/内存基线未测且没有批准门槛；MAEF 旧 fencing token 无恢复路径（上游 issue #46 已报告）。这些缺项在条目状态和验收文本中分别保留，没有用 M1 Linux 阶段验收或校验器 exit 0 代替。
- **后续维护与交接：** 已把唯一需求权威、查重更新原条目、状态分离及校验命令写入 `AGENTS.md`、`CODEX_START.md` 和 `HANDOVER.md`；README 已链接该正式记录。没有新增数据库、需求状态机或框架源码。Token 遥测在当前宿主不可用；精确主动工时未由宿主暴露，故不估填。PR/评审/CI 与合并结果待本需求变更分支集成后回填。
