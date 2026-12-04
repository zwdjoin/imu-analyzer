# 项目交接与执行授权

2026-12-04 用户明确授权：保持公开仓库、只提交通用技术资料；自主持续研发 M1；可完善 M1 需求/设计并自动开发、测试、评审、修复和集成；普通功能 PR 通过质量门禁后可自动合并。不得实施 M2+、修改 MAEF 框架源码、绕过仓库保护或暴露敏感资料。

## 当前状态

- MAEF 0.1.0；Skill `maef:maef-native-development` 在当前会话显式加载。上游固定版本及环境证据见 `docs/MAEF_VALIDATION.md`。
- 工作分支 `feat/m1-signal-data-core`。基线 `21ef1fa6454f10befb6ff6468f2b66324bf8ec47`。已交付六轴模型、模拟、CSV/JSON、统计 CLI、波形 UI、播放/暂停/定位及 GUI 打开/保存/重载往返。
- 最新实现提交 `070a6e2a71056eea0b4f261c5bd470f4cac65a7a`：本地 17 项测试和 Ruff 通过；GitHub Actions run `47311172454` 在 Python 3.11、3.12 上 lint、核心测试和 Qt offscreen GUI 测试通过。
- PR #1：`https://github.com/zwdjoin/imu-analyzer/pull/1`，head 为上述提交，开放；检查通过，但 reviewDecision 为空，无 review，未合并。
- MAEF `M1-RECORDING-PLAYBACK`、`M1-GUI-FILE-FLOW` 为 DONE。`M1-SIGNAL-CORE` 留在 VERIFYING：原 fencing token 已过期，0.1.0 CLI 不能对 VERIFYING 任务续租或重新领取，finish 被拒；保留证据，不改框架代码。
- M1 尚未全部验收：Windows/macOS 真实桌面与原生文件对话框行为未验证。云端 headless CI 不能视作跨平台桌面验收。
- MAEF 原生任务/进度与验证证据见 `.maef/progress.json`、MAEF runtime 状态及 `quality/evidence/`。本地运行时数据库不替代版本控制进度快照。

## 恢复与下一步

先运行 `maef progress recover --project . --remote --pr 1 --evidence-path .maef/progress.json --evidence-path quality/evidence`，确认最新远端 PR head 与检查结果；读取 `AGENTS.md`、`CODEX_START.md`、`docs/`。继续完成其余 M1 自动化验收与缺陷修复，不实施 M2+。合并前须有适用的 PR review 决策、确认 head 对应全部门禁通过且不绕过分支保护。真实 Windows/macOS 验收需在可用桌面环境完成；MAEF core 任务保持 VERIFYING，除非官方操作可安全恢复其状态。
