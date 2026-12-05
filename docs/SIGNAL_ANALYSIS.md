# 振动分析技术基线（后续算法候选）
## 信号与分类
六轴 ACC/GYRO；保留原始值、时间、量程、滤波设置和来源。静态重力、偏置、动态运动分开；高通不适合所有低频行为。背景噪声、轻微振动、瞬态冲击、连续不规则振动、周期振动、持续随机振动、强烈冲击、低频晃动为模拟/研究场景，并非互斥真实行为标签。
四维输出：事件有无、动态强度、波形类型、行为推断（允许未知）；碰撞和正常关门可能高度相似。
## 算法
M1：选区统计 Peak=max(abs(x))；RMS=sqrt(mean(x²))，明确原始或去静态分量；合成数据提供已知参考值。
M2：校准、滤波、Jerk=差分/实际时间间隔、峰值因子、峭度、FFT（窗函数及幅值归一化）、Welch PSD、STFT、频带能量和三轴特征。频率上限不超过 Nyquist 及有效带宽；不均匀数据先验证并采用明示的重采样策略。初始候选频带 0–5、5–20、20–50、50–100、100–200、200–400 Hz，按采样条件裁剪。
M3：背景稳健统计 median+ k*1.4826*MAD，噪声底限、滞回、事件期间冻结基线；短时 RMS/峰值触发并分割，分析峰值、持续时间、方向、频谱集中度及衰减。初始动态峰值实验分级（mg）：[0,5)、[5,20)、[20,50)、[50,200)、[200,500)、>=500，需实测标定，不代表碰撞严重性。规则分类优先，无法判断输出 unknown。
M4 实验建议：ACC 833/1667 Hz、±2/4g；GYRO 416/833 Hz、±250°/s，实际支持与滤波带宽需验证。事件前2秒后3秒为主机环形缓存候选，不假设芯片 FIFO 足够；独立时间戳。低功耗唤醒与正常运行分开验证。
M5：独立真实标注集，按车辆/采集批次拆分训练和测试，评估混淆矩阵、召回率、误报率及未知类别。覆盖轻微碰撞、剐蹭、正常关门、人员上下车、环境振动；不得由模拟准确率推断实车准确率。单个 IMU 不能保证识别所有轻微接触。
本文件不是 M2+ 实施授权。

## M2 detail: sampling diagnostics and explicit resampling

The raw `SensorAxis` timestamp vector and channel arrays remain immutable. Sampling diagnostics report the median interval and nominal rate, min/max intervals, and maximum relative interval deviation; the default uniformity tolerance is 1%. Resampling is an explicit analysis operation that returns a derived `SensorAxis` and records its requested/effective rate and anti-alias cutoff. A gap larger than three median intervals is rejected rather than interpolated. When reducing rate, the samples are first linearly interpolated onto a complete uniform median-rate grid; a Hamming-windowed sinc FIR is then applied in that uniform index domain before interpolation to the output grid. The final output is bounded by the filtered grid time extent. No importer, UI view, or raw statistic silently invokes resampling.

The current Butterworth implementation is causal and single-pass, so phase is distorted and a startup transient occurs. `startup_transient_estimate_samples` is a pole-envelope settling estimate: per SOS section, compute the sample count for its dominant pole envelope to decay below 0.1% and sum the section estimates. It is an estimate, not an exact count of affected outputs; an impulse-response test checks the threshold for the documented low-pass case.

## M2 detail: time-domain features

Time-domain analysis operates on an explicitly selected `SensorAxis` time range, uses its actual timestamps, and does not silently remove gravity or bias. The recording API accepts an explicitly computed dynamic acceleration channel only when it has the same timestamps as the recording acceleration; the result labels whether it used that dynamic component or the recording acceleration. Per-axis and three-axis magnitude results include sample Peak (`max(abs(x))`), sample RMS, crest factor (`Peak / RMS`, undefined for a zero RMS signal), Pearson kurtosis (population central fourth moment divided by variance squared; undefined for constant data), jerk peak/RMS from a second-order-edge finite difference against the real time vector (units are sensor unit per second), duration, and count of local maxima of `abs(x)` (optional minimum prominence, default zero). Decay time is the first post-absolute-peak timestamp whose sample and all remaining samples stay at or below 10% of that peak; it is undefined when the signal never reaches that condition. Axis energy ratios use trapezoidal integration of each channel squared over time; all ratios are undefined for zero total energy. Gyroscope angular-rate magnitude statistics use the same definitions. Net orientation change is integrated from trapezoidally averaged angular rate with piecewise-constant quaternion increments, only for units `deg/s` or `rad/s`; it is a drift-prone relative rotation magnitude without bias correction, gravity fusion, or an absolute heading reference. These are descriptive features, not event or collision classifications.
