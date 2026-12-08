# C5 解析器与 TBOX Scan Layout 对照

基线 `067234599bf9f999db8536633febd06ac530de7b`。实际 TBOX 快照待采，下面的 16 B/24 B 示例均为合成推导。

| 核对项 | C5 行为 | 真实待填证据 |
| --- | --- | --- |
| 设备指纹 | 选择器解析为设备路径，生命周期以 name、driver、parent 复核。mirror 名称/路径拒绝进入采样计划。 | ACC/GYRO/TEMP 分别记录 selector、canonical sysfs、name、parent、driver、character devnode 与运维拓扑证据。 |
| 当前 mask | 通过原始 `scan_elements.*.en` 运行相同 `IioScanLayout`；全禁用、缺 timestamp 或不完整轴组会报告解析错误。 | 按每个节点记录原值和错误；关闭状态下当前 mask 可为空，仍需审拟用 mask。 |
| 拟启用 mask | 按 C5 计划选择完整 XYZ、按需 TEMP、单一 timestamp；按 index 排序，拒绝重复/非法 index。 | 使用 `proposed_layout_and_blockers.value.devices`，以及有效时正式 `proposed_plan.value.stdout.plan.lifecycle.devices`。 |
| 类型 | le/be，signed/unsigned，storage 8/16/32/64 bit，realbits 和 shift 必须落在存储字内；重复 lane 类型不受支持。 | 将原始 type 与 `decoded_types` 逐行核对，并确认 vendor 内核遵循同一 ABI。 |
| Timestamp | 恰好一个 `in_timestamp`、全宽且 shift 0；实际使用需要明确的时间单位与配置匹配的驱动 clock。 | 收集 type/index、`current_timestamp_clock` 和平台时间戳实现。只为了算当前结构而设的脚本标签 `structural_only` 不提供时钟证据。 |
| Scale/offset | 发现阶段按轴或角色列路径；计划核对有效 scale，保留读回和单位；GYRO 的 IIO rad/s 转 deg/s。 | 确认读回和驱动单位定义，offset 缺失应记为缺失，项目转换约定需单独验证。 |
| Stride 与 padding | channel 对齐 = min(storage bytes, 8)，随后按最大对齐补齐尾部。 | 若内核暴露 scan_bytes，用相同设备、同一 mask、可确认的新鲜状态与预测对照。没有有效属性则记录未知，由驱动 ABI 或获批后真实字节/帧证据验证。 |

## 已验证的合成布局

模拟节点分别为 `iio:device8`（ACC）和 `iio:device2`（GYRO）。使用固定的 fixture 编号只是测试输入。每路分别得到下表。模拟另设 `iio:device9` mirror，raw 路径设为 FIFO；脚本顺利完成且原控制文件逐字节一致。

| 通道 | _en | scan index | type | byte offset | 通道前 padding |
| --- | ---: | ---: | --- | ---: | ---: |
| X | 1 | 0 | le:s16/16>>0 | 0 | 0 |
| Y | 1 | 1 | le:s16/16>>0 | 2 | 0 |
| Z | 1 | 2 | le:s16/16>>0 | 4 | 0 |
| timestamp | 1 | 3 | le:s64/64>>0 | 8 | 2 |

每帧预测 16 B，尾部 padding 为 0。若共享节点连续索引中六个 16-bit 轴在前且时间戳仍为 64-bit，轴位于 0/2/4/6/8/10，时间戳位于 16，前置 padding 4 B，预测 24 B；此行只是实验吞吐计算条件。

## 现场填写格式

| 设备与 mask | 原始 type/index/en 证据 | C5 offset/padding/stride | 驱动独立 stride/ABI | 审核结果 |
| --- | --- | --- | --- | --- |
| primary ACC 实测 | 待采 | 待采 | 待采 | 未判定 |
| primary GYRO 实测 | 待采 | 待采 | 待采 | 未判定 |
| TEMP 或共享节点 | 待识别 | 待识别 | 待识别 | 未判定 |

[解析器](https://github.com/zwdjoin/imu-analyzer/blob/0672345/collector/imu_collector/iio_buffer.py) · [计划构建](https://github.com/zwdjoin/imu-analyzer/blob/0672345/collector/imu_collector/iio_capture.py)
