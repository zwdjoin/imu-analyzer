# 项目交接与执行授权

2026-12-04 用户明确授权：保持公开仓库、只提交通用技术资料；自主持续研发 M1；可完善 M1 需求/设计并自动开发、测试、评审、修复和集成；普通功能 PR 通过质量门禁后可自动合并。不得实施 M2+、修改 MAEF 框架源码、绕过仓库保护或暴露敏感资料。

## 当前状态（最新核对，2026-12-05）

- 当前阶段验收决定及证据见 `docs/MVP_ACCEPTANCE.md`、`docs/MAEF_VALIDATION.md` 最新章节。本次需求对账基于 `2501ef93a96d8b1584c1930f7c90398372558edb`；PR #6 已合入，squash merge `f576733d19a80bca50c7586b006016285f4ee422`，CI run `47480084416` 的 Python 3.11/3.12 均成功。PR #5 记录 Linux 阶段已接受、Windows/macOS 延期；后续以 GitHub 实时 main/PR 为准。
- 用户延期 Windows/macOS 实机及原生对话框验收，当前 Linux 阶段已接受；全平台验收未完成。MAEF revision 13 保留三个任务 DONE、core VERIFYING、平台 BLOCKED；`progress check` VALID，`recover` 仍 NEEDS_REVALIDATION（旧任务实现路径后续改变）；上游 #46/#48 已反馈，未修复。M2 未授权。
- 新会话优先读取最新验收/验证记录、revision 13 checkpoint 及实时 GitHub 状态；不重复开发已集成功能。需求记录校验、根因、隔离负例和 PR #6 证据见 `docs/MAEF_VALIDATION.md` 与 `quality/evidence/maef-requirement-check-20261205.txt`。
- 唯一正式需求记录为 `docs/PRODUCT_REQUIREMENTS.md`；历史材料仅由 `docs/REQUIREMENT_SOURCES.md` 提供来源。每次需求新增/变更先查重并更新原 REQ，区分需求批准、实施授权、实现、集成、测试及验收；运行 `maef requirement check --registry docs/PRODUCT_REQUIREMENTS.md` 后按实际退出码确认。当前需求管理应用及根因证据见 `docs/MAEF_VALIDATION.md` 的“需求登记实际应用与未落实根因”章节。

## 历史交接快照（PR #1）

- MAEF 0.1.0；Skill `maef:maef-native-development` 在当前会话显式加载。上游固定版本及环境证据见 `docs/MAEF_VALIDATION.md`。
- `main` merge commit `0e1ca8966eec1bb93cc04e98f9636fe74645a4fa` 来自 PR #1 squash merge。PR head `9372fe05584af064520a8c50be55622094794c13` 与主线 tree 完全一致。
- 已集成六轴模型、模拟、CSV/JSON、统计 CLI、波形 UI、播放/暂停/定位及 GUI 打开/保存/重载往返。实现提交 `070a6e2a71056eea0b4f261c5bd470f4cac65a7a` 的 17 项本地测试和 Ruff 通过；Actions run `47311172454` 在 Python 3.11、3.12 上 lint、核心测试和 Qt offscreen GUI 测试通过。合并提交与 PR head 为同一 tree。
- PR #1 `https://github.com/zwdjoin/imu-analyzer/pull/1` 已于 2026-12-04 合并；没有 review 记录，普通 squash merge 成功且未使用保护绕过。
- MAEF `M1-RECORDING-PLAYBACK`、`M1-GUI-FILE-FLOW` 为 DONE。`M1-SIGNAL-CORE` 留在 VERIFYING：原 fencing token 已过期，0.1.0 CLI 不能对 VERIFYING 任务续租或重新领取，finish 被拒；保留证据，不改框架源码。
- M1 尚未全部验收：Windows/macOS 真实桌面与原生文件对话框行为未验证。云端 headless CI 不能视作跨平台桌面验收。
- 进度与测试证据见 `.maef/progress.json` revision 8、MAEF runtime 状态及 `quality/evidence/`。本地运行时数据库不替代版本控制进度快照。

## 历史恢复说明（PR #1，当前以最新章节为准）

先运行 `maef progress recover --project . --remote --pr 1 --evidence-path .maef/progress.json --evidence-path quality/evidence`，确认 PR #1 的 merge SHA；读取 `AGENTS.md`、`CODEX_START.md`、`docs/`。M1 产品实现已在 main。下一步是 Windows/macOS 真实桌面与原生文件对话框验收；Linux 云环境不能替代这些平台。MAEF core 任务保持 VERIFYING，不能复用已过期 token，也不能修改 MAEF 源码来绕过状态机。
