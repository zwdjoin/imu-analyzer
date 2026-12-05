# 现有MAEF能力如何与原生协作配合

仅当任务需要相应能力时读取，不以安装MAEF替代Codex原生委派，也不将文字规则当执行权限。

- 项目资料：`maef project deploy/upgrade`默认只计划，显式apply才写入；`deployment-audit`核对管理文件/项目引用。已有项目可用project-sidecar保留项目AGENTS/config；不能覆盖现有文件或手改锁以消除漂移。
- 交接恢复：`maef project handover --create/--recover`保存/读取获授权交接，不自动批准任务；部署中断按现有recover/clean契约处理，先核对外部状态，不盲目重放。
- 范围检查：`maef project scope-audit --path ... --base ... --head ... --task-id TASK-001`读取base中的任务定义，核对实际提交路径。PASS只表示路径匹配；base可信性、任务批准及业务验收另行核实，不能伪造approved字段让检查通过。
- 参考契约：`maef contract validate --path ... --schema-version 1.1`为显式只读校验；需要contracts可选依赖，缺依赖应明确失败，不临时放宽断言。
- 知识与上下文：产品知识仍由项目自有文档/Skill维护；发现与加载由Skill引导Agent按需完成。`context build`当前只读取固定入口和可选任务需求路径，不是通用仓库爬虫或语义检索器。`project init`按需创建MAEF记录及捕获/会话目录，不扫描、导入或重组产品知识。已有session archive、knowledge capture/propose/approve/publish/reconcile保留原行为：capture需显式来源输入，不等于自动发现、正式需求或发布；记录、提案、批准与发布不混同，不能凭本Skill创造审批来源。
- 任务状态与反馈：已有task/revision/lease/fencing原语、events、feedback等CLI仍保留。已过期的`LEASED`、`RUNNING`或`VERIFYING`任务可显式执行`maef task recover --project ROOT --id ID --reason REASON`；该操作在事务中递增fencing token并将任务置为`BLOCKED`。随后需按当前revision显式转回`READY`、重新领取并使用新token；恢复不代表任务自动重跑、证据通过或产品验收。并发恢复仅允许一个调用成功，旧token继续被拒。它不认证Agent身份，也不提供自动调度。任务/状态工具不表示完整scheduler/runner/Bridge或可信无人值守闭环已接入。原生工作流不自动创建或迁移真实数据库；确需使用这些机制时遵循项目授权和已有接口。

源码与精确版本以本次MAEF交付为准。Skill同目录sync.json绑定框架版本、维护文件与技能文件摘要，只证明同步快照，不认证身份或证明语义正确。CI发现漂移后应审查相关说明、测试和边界，再显式刷新记录；不得在CI中自动刷新来掩盖变化。

本Skill随MAEF wheel交付到安装环境的share/maef/skills/maef-native-development；不会自动写全局Codex配置或覆盖已安装的用户Skill。分别确认Skill文件已安装、宿主已发现、当前会话已加载；前一项不能证明后两项。不同Codex宿主和版本的发现方式可能不同，以目标环境实际支持的方式为准。若曾把Skill复制到其他位置，需要按新版本差异显式更新那份副本，不能把包内更新称为外部副本已加载。

新项目和已有项目都可先用自然语言开始产品研发。Python CLI、项目初始化记录、集成提案及协作资料部署均按需使用，不是加载Skill或开始编码的前提。`simple`、`standard`、`strict`当前是`project init`保存的标签，不会切换CLI行为或质量门禁；实际约束以消费项目规则为准。

- 原生进度关联：`maef progress init/record/check/recover`显式启用项目自有账本，保留变更/任务/测试/实现提交与修订检查点。check/recover只读，不启动SQLite、不执行测试命令或自动接管任务；它的描述性阶段不替代现有正式Task状态。

已有project-sidecar引用正常变化时，使用`maef project reference-review --path ROOT --reference PATH --evidence REVIEW`只读复核计划；显式`--apply --plan-file PLAN`只更新已登记项目引用摘要，恢复使用`reference-review-recover`。首次部署无锁仍重新deploy plan，不伪造已部署。复核证据摘要不认证审批，未列变化或旧部署未完成先阻断；旧handover双写风险未关闭，独立试用可用单独规划的项目报告交接。不得编辑锁来消除漂移。

候选证据完整性可复用maef.candidate_evidence.evaluate纯函数；项目提供门禁清单与当前commit。READY_FOR_INDEPENDENT_REVIEW不是批准/ACCEPTED。产品契约和业务执行权留项目；开发任务证据不授予设备业务租约。不要复制候选检查器或新建第二任务库；正式门禁变化先提案。详见CANDIDATE_EVIDENCE契约。

候选证据检查设门禁/条目/文件预算，超限与根级链接必须BLOCKED；不能拆分或删减项目必需门禁绕预算。无状态重算不等恢复正式任务，approved/actor/reviewer均不认证身份。

需要区分上游、项目副本、安装和显式读取来源时，在 MAEF 源码 checkout 运行 `python scripts/verify_skill_sync.py --inspect`，按已知路径提供 `--project-skill`、`--installed-skill` 或 `--explicit-skill`。只有文件与本地 Git blob 匹配时才认定提交来源。现有 `MAEF_VERSION.json` 是包的来源声明，需同清单摘要及可访问的源提交比对。宿主发现与实际加载没有独立宿主证据时保持 `UNKNOWN`。
