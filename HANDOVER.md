# 项目交接与执行授权

2026-12-04 用户明确授权：保持公开仓库、只提交通用技术资料；自主持续研发 M1；可完善 M1 需求/设计并自动开发、测试、评审、修复和集成；普通功能 PR 通过质量门禁后可自动合并。不得实施 M2+、修改 MAEF 框架源码、绕过仓库保护或暴露敏感资料。

## 当前状态

- MAEF 0.1.0；Skill `maef:maef-native-development` 在当前会话显式加载。上游固定版本及环境证据见 `docs/MAEF_VALIDATION.md`。
- 工作分支 `feat/m1-signal-data-core`。基线 `21ef1fa6454f10befb6ff6468f2b66324bf8ec47`。M1 产品实现已提交，包括六轴模型、模拟、CSV/JSON、统计 CLI、波形 UI 和播放/暂停/定位。
- 实现提交 `781b3c56522c6dfd936342e308cdf519e5cba3f0` 的本地 16 项测试和 Ruff 通过；GitHub Actions run `47309632285` 在 Python 3.11、3.12 上 lint、核心测试和 offscreen GUI 测试通过。
- PR #1：`https://github.com/zwdjoin/imu-analyzer/pull/1`，head 为上述提交，开放；检查通过，但当前没有 review decision，未合并。
- MAEF `M1-RECORDING-PLAYBACK` 为 DONE。`M1-SIGNAL-CORE` 留在 VERIFYING：原 lease/fencing token 过期后，MAEF 0.1.0 CLI 无法对 VERIFYING 任务续租/重新领取，finish 被拒；保留证据，不改框架代码。
- M1 尚未全部验收：Windows/macOS 真实桌面测试和 GUI 文件对话框端到端流程未执行。不要将云端 headless CI 记为跨平台桌面通过。
- MAEF 原生任务/进度与验证证据见 `.maef/progress.json`、MAEF runtime 状态及 `quality/evidence/`。本地运行时数据库不替代版本控制进度快照。

## 恢复与下一步

先运行 `maef progress recover --project . --remote --pr 1 --evidence-path .maef/progress.json --evidence-path quality/evidence`，确认最新远端 PR head 与检查结果；读取 `AGENTS.md`、`CODEX_START.md`、`docs/`。继续完成可自动化的 M1 产品验收与缺陷修复，不实施 M2+。合并前须获得 PR review 决策、确认 head 对应全部门禁通过且不绕过分支保护。真实 Windows/macOS 验收需在可用桌面环境完成；MAEF core 任务继续保持 VERIFYING，除非官方可用操作能在不修改框架源码的前提下安全恢复其状态。
