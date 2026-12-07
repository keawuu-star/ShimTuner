# ReStackor 小直径基线研究

日期：2026-12-07  
范围：只在 ReStackor 试用版允许的小直径（shim OD < 10 mm、valve ≤ 11 mm）内取基线，不跑论文 45 mm 工况。

## 1. 已确认的试用版限制

- 当前安装包 `restackor.lic` 首行为 `Demo ReStackor v0.93.3e`，不是 pro/trial。
- 规则：**shim 直径 < 10 mm，valve 直径 ≤ 11 mm**；超出会直接拒绝。
- 结论：不能把它当作论文 45 mm 的基线；但小直径数据可以作为该尺寸级别的数值实验数据。用户已明确接受这一点。

## 2. 小直径 case

`paper_analysis/small_reference_probe.py`：

| 参数 | 值 |
|---|---:|
| D.valve / D.rod | 10 / 4 mm |
| N.port / r.port / d.port / w.port | 4 / 1.5 / 2.5 / 3.0 mm |
| h.deck | 0.5 mm（ReStackor deck 深度，不是 FlowSolver 的初始间隙） |
| Did | 4 mm |
| shims（face→clamp） | 9.8/9/8/7/6 mm，t=0.15/0.15/0.15/0.15/0.20 mm |
| clamp/nut | Ø6 / Ø6 |
| 油 | ReStackor 默认 40 °C 油 |
| 方向 | MVc / MVr |

ReStackor 输出：`paper_analysis/small_reference/restackor_compression.csv`、`restackor_rebound.csv`。

## 3. 关键解析修正

`restackor.csv` 第一列标题写作 `Fstack`，实际是**轮/轴位移（或时间步）**，不是 `Uwhl`。直接用第一列当速度会把 F–v 曲线整体错位，出现“v=0 时 F=138 N”的假点。

`FlowSolver/restackor_adapter.py` 已改为：

1. 优先解析 `stack.out` 的最终 `Uwhl ... Fshaft ...` 表；
2. 多张表时只取**最后一张**（前一张是 ReStackor 的中间力平衡结果）；
3. `restackor.csv` 仅作 fallback。

对应测试：`test_parse_stack_out_uses_final_table`。

## 4. 小直径压缩基线（ReStackor）

| v [m/s] | Fshaft [N] | Fstack [N] | Pressure [MPa] |
|---:|---:|---:|---:|
| 0.10 | 560.9 | 50.0 | 8.50 |
| 0.20 | 769.8 | 68.6 | 11.65 |
| 0.40 | 约 1089 | 约 97 | 约 16.5 |
| 0.60 | 1339.6 | 119.6 | 20.3 |
| 1.00 | 1804.4 | 160.8 | 27.4 |

特点：力面积 `A_eff=π/4(10²−4²)=65.97 mm²`，因此 `Fshaft≈Δp·A_eff`，与当前 `dp_effective` 口径一致；但 ReStackor 的压差明显高于简单孔口估算，说明它包含入口/喉口/沿程损失，不能只用 `C_d=0.7` 的薄壁孔口。

## 5. FlowSolver 首轮对比与问题

同一名义几何、`ports + min_normal`、默认 `h_deck` 解释下：

| FlowSolver h_deck | F(0.1) | F(0.4) | F(1.0) |
|---:|---:|---:|---:|
| 0.50 mm | 0.10 N | 1.21 N | 7.0 N |
| 0.04 mm | 72.9 N | 474.8 N | 840.9 N |
| ReStackor | 560.9 N | 约 1089 N | 1804.4 N |

两个问题：

1. **`h.deck` 语义不同**：ReStackor 的 `h.deck` 是阀口 deck 深度；FlowSolver 的 `h_deck` 是阀片初始间隙。直接把 0.5 mm 搬过来，等于给了一个 0.5 mm 的初始泄漏间隙，压力被严重低估。
2. **流动损失模型不同**：即使把初始间隙调到 0.04 mm，ReStackor 在中低速仍高约 2–7 倍；ReStackor 的入口收缩、喉口、沿程损失比当前 `C_d` 模型强得多。

因此现在不能宣称“小直径基线已标定”；应该先建立 **同一物理间隙定义**，再用 ReStackor 的 `Yport/A.clsd/A.wo` 反推有效流通面积/损失系数。

## 6. 下一步（按优先级）

1. 在适配器中把 ReStackor 的 `Yport`（阀口升举）与 FlowSolver 的实际间隙分开：FlowSolver 初始 `h_deck` 设为接近 0，而不是 ReStackor 的 deck 深度。
2. 用 ReStackor 小直径数据反推 `A_eff(v)`，拟合 FlowSolver 的 `C_d(v)` 或新增 `loss_coefficient(v)`（入口+喉口+沿程），目标 MAPE ≤ 10%。
3. 生成一组小直径 case（2–3 个阀门、压缩/回弹），作为独立验证集；不要用调参点当验证点。
4. 在 FlowSolver 中加 `restackor_small_reference` 回归测试，固定 CSV 和容差，防止后续改动破坏基线。

## 7. 结论

- ReStackor 小直径数据可用，但当前 FlowSolver 的 `h_deck` 语义和损失模型与 ReStackor 不一致；
- 先修正这两项，再谈“标定提升精度”；
- 解析器 bug 已修复，避免继续用错位的 F–v 数据做校准。
