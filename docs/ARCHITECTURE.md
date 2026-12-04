# 总体架构 V0.1
采用模块化单体。推荐 Python 3.11、PySide6、PyQtGraph、NumPy、SciPy（按实际需要引入）、pytest、pytest-qt、Ruff；后期 scikit-learn。CSV + JSON 元数据优先，HDF5 按需要引入；不预设数据库、微服务、GPU 或 C++ 算法库。
## 分层
UI（波形、数据源、回放、统计、后续事件/频谱）→ Application（采集控制、回放、分析调度）→ Analysis Core（统计、滤波、检测及分类逐步增加）→ Data Core（统一样本、批次、配置、事件、存储）与 Providers（Simulator、CSV/TXT，后续 TCP/IIO）。CLI 复用 Application/Core。
## 约束
算法不依赖 UI；Provider 不依赖具体算法。实时和离线复用算法，原始数据不可变，结果带来源与参数。单位明确（内部规范由详细设计决定，建议 SI，显示可选 mg、g、°/s）。时间轴及通道采样率真实保留；绘图降采样不影响分析结果。长文件和高频绘制避免阻塞 UI，资源有界并可取消。数据错误可诊断。
候选目录：src/imu_analyzer/{core,providers,processing,analysis,storage,application,ui,cli}、tests/{unit,integration,algorithms,gui,fixtures}、datasets/synthetic、docs/、.github/workflows。按需创建，不提前搭空壳。MAEF 管理目录由实际版本生成，不自造替代系统。
详细接口、线程模型、文件契约、安装与 CI 方案由 Codex/MAEF 在 M1 内完善。重大技术路线变更需用户批准。
