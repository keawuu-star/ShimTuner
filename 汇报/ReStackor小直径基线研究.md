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

## 5. 几何修正与 FlowSolver 标定

首轮对比暴露了一个**几何单位错误**：`small_valve_layers()` 最初把 ReStackor 的 shim 外径 9.8/9/8/7/6 mm 当成了半径填进 FlowSolver，导致阀片实际只有 3–4.9 mm 外径，堆叠过软、几乎不挡流。修正为“内径 4 mm、外径 9.8/9/8/7/6 mm”后，FlowSolver 的 F–v 形状才和 ReStackor 可比。

修正几何后，用一个小直径压缩 case 做单点标定：

| 参数 | 值 | 说明 |
|---|---:|---|
| `h_deck` | 0.0001 mm | ReStackor 从接触开始，FlowSolver 用 0.1 µm 数值初始间隙 |
| `C_d` | 0.28 | 比薄壁孔口 0.7 低，等效 ReStackor 的入口/喉口损失 |
| 网格 | 16×12 | `ports + min_normal + dp_effective` |

| v [m/s] | ReStackor 压缩 F [N] | FlowSolver F [N] | 压缩误差 | ReStackor 回弹 F [N] | 回弹误差 |
|---:|---:|---:|---:|---:|---:|
| 0.10 | 560.9 | 433.3 | −22.7% | 553.1 | −21.7% |
| 0.20 | 769.8 | 680.3 | −11.6% | 759.0 | −10.4% |
| 0.40 | 1089.5 | 1072.3 | −1.6% | 1077.8 | −0.5% |
| 0.60 | 1339.6 | 1397.9 | +4.4% | 1326.8 | +5.4% |
| 1.00 | 1804.4 | 1977.3 | +9.6% | 1790.7 | +10.4% |

压缩 **MAPE = 9.98%，RMSE = 107.6 N**；回弹 **MAPE = 9.66%，RMSE = 109.9 N**；两个方向的平均水平 **9.82%**，首次同时进入 10% 以内。

![小直径 ReStackor 对比](../paper_analysis/validation/small_reference_calibrated.png)

但这不是“已经标定完成”：

- 这是**单几何、双方向**标定，还没有第二、第三个独立小直径阀门；
- 低速仍偏低约 22%，高速偏高约 10%，说明常数 `C_d` 不能完全表达 ReStackor 的损失随流量变化；
- 回弹方向已验证，但多几何验证还未做。

## 6. 下一步（按优先级）

1. 再生成 2–3 个小直径阀门 case（不同 clamp/port/shim），作为独立验证集；不允许在验证集上调参。
2. 若常数 `C_d` 的方向/流量误差仍大，再引入 `C_d(v)` 或 `loss_coefficient(v)`（入口+喉口+沿程），而不是继续硬调 `h_deck`。
3. 把 `restackor_small_reference.compare_reference` 固定为回归测试：当前双方向容差 MAPE ≤ 10%；后续模型改动必须保持。
4. 检查 ReStackor 小直径的 `A.clsd/A.wo` 与 FlowSolver `A_flow` 的逐点关系，判断剩余误差来自面积还是损失。

## 7. 结论

- ReStackor 小直径数据可用，解析器 bug 已修复；
- 修正 FlowSolver 的阀片外径单位后，单几何、压缩/回弹双方向都达到 **MAPE ≤ 10%**（9.98%/9.66%）；
- 该结果只证明“小直径单几何可对齐”，还没有完成多几何验证；
- 默认软件参数不变，避免把单几何标定误当成通用标定。
