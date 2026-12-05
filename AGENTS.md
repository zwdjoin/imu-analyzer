# 研发入口
先读 HANDOVER.md、CODEX_START.md 和 docs/ 中的需求、架构、验收、路线图、信号分析及 MAEF 验证要求。
`docs/PRODUCT_REQUIREMENTS.md` 是唯一正式需求记录；`docs/REQUIREMENT_SOURCES.md` 仅作历史来源输入。新增或调整需求先按编号及语义查重，命中时更新原 REQ，不另建注册表。每次活动分别记录需求批准、实施授权、实现、集成、测试和验收证据；`APPROVED` 不代表可实施，测试/合并也不自动代表 `VERIFIED`。提交需求相关变更前运行 `maef requirement check --registry docs/PRODUCT_REQUIREMENTS.md` 并核对进程退出码。M4+ 仍需单独授权；M3 当前授权及 M2 验收决定见 HANDOVER.md。
研发实施范围和合并授权以 HANDOVER.md 中最新有效用户决定为准。当前 M3 及不扩大范围的既有 M1/M2 遗留产品事项已授权；不得扩展到 M4+、重大架构变更、框架源码修改或不可逆操作。范围内普通需求细化、设计、测试和修复无需逐项确认。
优先安装并验证实际可用 MAEF Skill；遵循其正式接入方式，避免覆盖现有项目文件或重复建设任务系统。若冲突，保留原文件并记录，按授权采用最小安全替代；不得声称未验证能力可用。
产品优先，小步交付，按需使用 Agent，保留真实验证证据、Git 状态及恢复检查点。模拟与实测分开，公开仓库不得提交企业内部资料、凭据、私人或未授权数据。
