# FlowSolver · 挠度场 + 流道 → 压力场

ShimTuner 项目的第二半：给定**阀片挠度场** `w(r)` 与**总流量 Q**（或活塞速度 v），
求阀片/活塞面之间流道的**稳态压力场** `p(r)`、截流压降与阻尼力 `F`。
服务于最终的 `Q → w → P → w′` 定点迭代器（见 [`../ShimTuner/ShimTunerPhysics.md`](../ShimTuner/ShimTunerPhysics.md)
「模拟逻辑设计」）。

## 物理模型（v1）

```
Q ──▶ 活塞窗口(射流) ──▶ 截流面积 A_th ──▶ 径向间隙流道 h(r) ──▶ 外缘背压 p_back
```

1. **有效流通面积**（文档 RESTACKOR §7.5 的候选截面最小值）
   ```
   A_outer = N · w_out · h(r_out)
   A_side  = 2N · ∫ h(r) dr        （两个径向侧边，r_in → r_out）
   A_inner = N · w_in · h(r_in)     （默认关闭；内缘下游被夹持/座面封闭）
   A_th = min(A_outer, A_side[, A_inner]) = A_flow
   Δp_curtain = ρ Q² / (2 C_d² A_th²)
   ```
   默认 `flow_area_model="min_normal"`，同时输出 `A_flow`、生效截面
   （`outer/side/inner`）与各候选面积。旧的外缘帘幕模型保留为
   `flow_area_model="curtain"`，仅用于 A/B 对照。输入 `w_port` 是**中心半径
   r_port 处的弧长**，求解时按等张角换算到内/外缘；径向宽度 `dr_port`
   决定候选截面位置。
2. **射流效应**（油束冲击阀片）
   ```
   v_port = Q / A_th,   p_jet = ½ ρ v_port²,   F_jet = C_f ρ Q² / A_th
   ```
   射流在阀片上的作用足迹为椭圆高斯：周向 σ=`w_out/2`、径向 σ=`dr_port/2`，
   中心位于窗口外缘 `r_curt`，供挠度求解器作为**局部压力包**施加。
3. **径向间隙流**（黏性 + 惯性，次要项）
   ```
   u(r) = Q / (2π r h)
   dp/dr = −12 μ u / h² + ρ u² (1/r + h′/h),     p(r_outer) = p_back
   p_up = p(r_port) + Δp_curtain
   ```
4. **定常旁通孔**（常通孔，可选、固定几何）
   ```
   A_b = n · π/4 · d_b²                    （与阀片挠度无关，不参与迭代）
   Q_b = C_d,b · A_b · sqrt(2 Δp / ρ)      （薄壁孔）
   Q_total = Q_main + Q_b                  并联分流，Δp 由两者共同决定
   ```
   求解时对 `Q_main` 做一维求根，使 `Q_main + Q_b(Δp(Q_main)) = Q_total`；
   `Q_b` 不进入阀片载荷（旁通油不经过阀片底面），但通过改变 Δp 影响 `F_damper`。
5. **油液黏度（工作温度 T）**
   ```
   ASTM D341 (Walther):  log10(log10(ν+0.7)) = A − B·log10(T[K])
   A、B 由 (40°C, KV40) 与 (100°C, KV100) 两点确定 → ν(T)

   ASTM D2270 (VI):  VI = (L − KV40)/(L − H)·100
   L = 0.8353·KV100² + 14.67·KV100 − 216
   H = 0.1684·KV100² + 11.85·KV100 − 97
   ```
   `KV40/KV100 > 0` 时求解使用 `ν(T)`，否则用 `黏度 ν（手动）`；
   VI 用于校验（输入 VI 与 KV40/KV100 反算值偏差 >5 时告警）。
6. 输出
   - 阻尼力 `F_damper = (p_up − p_back) · A_eff`，`A_eff = π/4 (d_p² − d_rod²)`；
   - 阀片受载 `F_shim = ∫(p−p_back)dA + F_jet`；
   - 损失分解（截流/黏性/惯性）、`Re`、截流流速、`Q_main/Q_bypass` 分流；
   - 告警（空化、湍流、间隙过小、常通孔分流占比过高）。

**v1 假设**：轴对称、不可压、定常、层流；无空化/湍流/choked-flow 模型；
挠度场是输入（尚未闭环）。这些都在报告的 `notes` 里明示。

## 文件

| 文件 | 内容 |
|---|---|
| `channel_flow.py` | 物理内核：`PistonSpec` / `FluidSpec` / `PowerLawGap` / `ArrayGap` / `solve_point` / `solve_split`（常通孔并联）/ `solve_curve`，自带数值自检 |
| `optimization.py` | 目标 v–F 反推内核：离散片库、归一化误差带、确定性搜索、完整目标重排与高保真复核 |
| `flow_checker.py` | Tk GUI（深色主题、双图、KPI/告警面板；含常通孔 Ø/个数/C_d） |
| `chamber.py` | P2 准静态腔室压力网络（气室绝热 p2/p1、Eq.11 力，实验口径） |
| `couple_demo.py` | Q→w→P→w′ 定点迭代命令行演示 |
| `backend/` | FastAPI 服务：`/api/health`、`/api/config`、`/api/models`、`/api/analyze`、`/api/iterate`、`/api/rod-curve`、可取消的 `/api/optimize` |
| `desktop/` | Electron 桌面版（Flow Studio：单点 / 耦合 / Q–F / v–F / 目标反推） |
| `run-desktop.bat` | 一键启动桌面版（自动建 venv / 装依赖 / 拉起后端） |
| `tests/` | 后端数值回归 |

## 快速开始

```powershell
cd "D:\Desktop\shim stacker\FlowSolver"

# 1) 物理自检（无需 GUI；约 1 s）
python -X utf8 channel_flow.py

# 2) Tk GUI
python -X utf8 flow_checker.py

# 3) 数值后端（可选，任何前端都可调用）
python -m backend --port 8761
# http://127.0.0.1:8761/docs

# 4) Electron 桌面版（Flow Studio）
run-desktop.bat
```

依赖：`numpy`（必需）、`matplotlib`（GUI）、`fastapi`/`uvicorn`（后端）。
本仓库 `..\.venv` 已含全部依赖。

## 演示数据（默认活塞）

| 参数 | 值 |
|---|---|
| 活塞 / 杆径 | Ø46 / Ø18 mm |
| 窗口 | 6 个：周向宽度 8 mm（弧长）× 径向宽度 4 mm，中心半径 16 mm（单窗张角 28.6°） |
| 夹持直径 / 最大阀片直径 | 18 / 42 mm（内部按半径 9 / 21 mm 计算） |
| 初始间隙 h_deck | 0.10 mm |
| 油液 | ρ=850 kg/m³，ν=15 cSt（或 T + KV40/KV100/VI 自动外推） |
| 挠度场 | 幂律：外缘抬升 0.15 mm，h = 0.1 + 0.15·x² |

默认工况（v = 0.25 m/s，即 Q ≈ 0.35 L/s）：
`F ≈ 2917 N`，`Δp ≈ 2.073 MPa`，截流占 97%，射流滞止压 ≈ 0.983 MPa（最小法向面积模型，生效截面为侧边 `side`，`A_flow ≈ 7.32 mm²`）。
低工况（v = 0.05 m/s）黏性项才与截流项同量级——这正是"截流面积主导"的判据。

## 定常旁通孔（常通孔）对阻尼力的影响

常通孔是活塞/阀片上加工的**固定截面油孔**（如 2×Ø1.0 mm），与"窗口 + 阀片间隙"
主阀路径**并联**。它的几何不受阀片挠度影响，因此闭环迭代过程中始终是同一个 `A_b`；
迭代只改变 `Q_main` 与 `Q_b` 的分配比例（`Q_main + Q_b = Q_total`，
`Q_b = C_d,b·A_b·√(2Δp/ρ)`）。

静态挠度场（外缘抬升 0.15 mm，v=0.25 m/s，`A_flow≈7.32 mm²`）下：

| 常通孔 | A_b (mm²) | F (N) | Δp (MPa) | Q_b 占比 |
|---|---|---|---|---|
| 无 | 0 | 2917.3 | 2.073 | 0 % |
| 1×Ø1.0 | 0.785 | 2440.2 | 1.734 | 25.8 % |
| 2×Ø1.5 | 3.534 | 1446.0 | 1.027 | 44.5 % |
| 2×Ø2.0 | 6.283 | 955.3 | 0.679 | 58.5 % |

低速段常通孔的相对影响更大（v=0.02 m/s：无孔 57.5 N → 2×Ø1.0 时 38.3 N，−33%）；
高速段主阀开度大、常通孔占比下降。在**闭环迭代**中（3 片堆叠，12×8 网格，2×Ø1.0）：

| v (m/s) | 无孔 F (N) | 有孔 F (N) | Q_bypass (mL/s) |
|---|---|---|---|
| 0.05 | 90.3 | 79.1 | 11.2 |
| 0.15 | 216.3 | 201.6 | 17.9 |
| 0.25 | 322.1 | 306.5 | 22.0 |

配置入口：`piston.bypass_d_mm / bypass_n / bypass_Cd`（请求体）、
Tk GUI 与桌面端「活塞数据」中的**常通孔 Ø / 个数 / C_d**、
命令行 `--bypass-d 1.0 --bypass-n 2 --bypass-cd 0.62`。
报告与 KPI 会给出 `Q_total / Q_main / Q_bypass` 与分流占比，分流 >50%/>90% 时告警。

## 计算性能

分层有限元是主要耗时项；已做以下加速（`DeflectionSolver/shim_layered.py`）：

1. **弹性刚度缓存**：`nl=False` 时弹性 K 与载荷/接触状态无关，只装配一次；
2. **接触罚项增量叠加**：每个接触活动集只需把罚项加到缓存的 K 上，不再重装全部单元；
3. **LU 分解缓存**：按接触活动集（packbits 键）缓存 `splu`，同一活动集跨载荷直接回代；
4. **活动集热启动**：用上一次求解的接触状态作为初值，外层迭代通常 1–2 次即收敛；
5. **流动求解向量化**：压力积分由 Python 循环改为 `cumsum`；
6. **vK 热启动**：非线性求解支持 `U0`，耦合迭代后续步用上一轮位移场起步；
7. **Newton 单次装配**：`_newton` 每次迭代只装配一次（同时得到 r 与 K），不再重复装配；
8. **vK 装配缓存**：弯曲/剪切单元刚度、索引与 Gauss 数据预计算，只重算膜力非线性项；
9. **接触活动集热启动（非线性）**：vK 求解沿用上次接触状态，减少外层循环；
10. **`nl_tol`**：逆优化终验默认 `1e-3`（与 `1e-4` 的力差 <0.05%）；
    通用耦合接口仍默认 `1e-6`；
11. **扇区降维（周期对称）**：载荷是 N 重周期（N 个均布窗口；轴对称载荷同样成立）时，
    只解 1/N 扇区 + 旋转周期约束 `u_s = R(2π/N)·u_m`，DOF 降为 1/N，结果与整环一致。

实测（3 片堆叠，v=0.25 m/s）：

| 场景 | 优化前 | 优化后 |
|---|---|---|
| 线性分层 solve，12×48（n_dof 7200） | ≈6458 ms/次 | **≈2.5 ms/次** |
| 线性耦合单点 12×12 | ≈3.8 s | **≈0.11 s** |
| 窗口扇区耦合单点 12×48 | ≈66 s | **≈0.8 s** |
| Q–F 曲线 6 点（桌面冒烟） | ≈30 s | **≈1 s** |
| vK 单次 solve 12×12（n_steps=1） | ≈1293 ms | **≈350 ms** |
| vK 耦合单点 12×12 | ≈16.7 s | **≈3.3 s**（nl_tol=1e-4）/ ≈4.2 s（1e-6） |
| 2D vK 6 点 16×12（2026-12 热路径） | — | **≈7.4–8.0 s 总** |
| 1D 轴对称 linear 6 点 | — | **≈0.02–0.03 s 总** |
| 1D 轴对称 vK 6 点 | — | **≈0.20–0.23 s 总** |
| 线性 + 窗口分布 12×48（扇区 6×8） | — | **≈0.05 s/点** |
| **vK + 窗口分布 12×48（扇区 6×8）** | **≈183.6 s/点** | **≈3.0 s/点（≈60×）** |

外侧帘幕 + 层序修正后实测：线性 12×12 **212.3 N**、线性+窗口 12×48 **234.8 N**、
vK 12×12 **271.4 N**、vK+窗口 12×48 **289.8 N**。扇区降维后
**vK + 窗口分布 12×48 从 183.6 s/点降到约 3 s/点（约 60×）**，
F 与迭代次数与整环一致（289.8 N / 10 次）。
vK 的剩余时间主要在 Newton 迭代与稀疏分解；下一步可做 Aitken/Anderson 外层加速、
向量化稀疏组装，或分阶段 vK（线性收敛后 1–2 次 vK 修正）。

## Tk GUI（零依赖，最快上手）

* 左侧：活塞几何 / 油液 / 系数（C_d、C_f）/ 挠度场（幂律或导入 CSV、JSON）/ 工况；
* 右侧：`h(r)` 与 `p(r)`（双 y 轴）、`F(v)` 曲线，标注落座/窗口/外缘半径；
* 报告：F、Δp、A_th、截流流速、射流滞止压、Re、损失分解、告警；
* 参数改动 300 ms 防抖自动重算。

## 桌面端（Electron · Flow Studio）

**推荐**：双击项目根目录的 `ShimTuner.exe` → 选择「Flow Studio」（见根 README「一键启动」）。
启动器会复用本目录的 `node_modules` 与 `.venv`，无需批处理。

备用：

```powershell
cd "D:\Desktop\shim stacker\FlowSolver"
run-desktop.bat            # 或: cd desktop && npm start
```

* 后端由 Electron 主进程自动拉起（`python -m backend`，随机空闲端口，健康检查/重启）；
* 渲染层手写 Canvas 图表（与 DeflectionSolver 桌面版同一 `chart.js`），零前端依赖；
* **五种模式**：
  * 单点求解：活塞/油液/系数/幂律挠度场/工况 → `p(r)`、`F(v)`、KPI、损失分解；
  * 耦合迭代：阀片堆叠 + 迭代参数（α、容差、最大迭代、网格、vK 开关）→
    残差收敛曲线 + 收敛后的 `p(r)`、`w(r)`、F/KPI；
  * **Q–F 曲线**：给定 v 区间与点数，逐点闭环迭代（相邻点热启动）→
    F(Q) 曲线 + 逐点迭代次数/残差 + 汇总 KPI；
  * **v–F 杆速**：流量由杆侵入油缸的体积速度决定 →
    `F(v)` 曲线（可加回弹分支）；`Q_valve/Q_rod` 为线性换算，只列在报告表格中；
  * **目标反推**：编辑/导入目标 v–F，设置离散阀片库与搜索预算，后台搜索
    可增删、重排、更换外径/厚度的有序堆叠；显示阶段进度、取消、Pareto
    候选、目标/预测曲线与逐点误差，并可把候选套用或保存为项目方案；
    「计算加速」默认关闭并行，可显式开启 Auto/2/4/6 个 2D 终验进程，
    同时可关闭轴对称快路径或进程内缓存；

![目标 v–F 反推工作台](doc/optimize_mode.png)

* 导入/导出工况 JSON（`shimtuner-flow-case/1`），复制报告；
* **避震项目管理**（侧栏「避震项目」）：
  * 新建 / 打开 / 保存 / 另存为项目；项目目录默认 `文档\ShimTunerProjects`；
  * 项目文件包含项目名称、车型/编号、安装位置、阀类型、备注，以及**多套方案**：
    **阀片组方案**（layers 列表）与**限流孔方案**（窗口/常通孔参数）；
  * 同一项目中可随时切换阀片组/限流孔方案，立即套用输入并重算，随项目一起保存；
  * 读取项目时自动填回全部工况与方案，并读取 `project.reserved` 等**预留字段**；
    未识别字段原样保留，保存时不会丢失（可用于对接测功机/PLM）；
  * 示例文件：`FlowSolver/projects/示例-前减震.json`；
* **阀体设计（草图 / 工程图）**：顶栏「阀体设计」打开；
  * **草图**：圆 / 矩形 / 多段线绘制 + 角色标注（活塞外圆、杆孔、夹持圆、
    最大阀片外圆、窗口、常通孔），自动识别活塞/窗口/夹持/阀片参数；
    右侧参数表可直接编辑，草图与参数双向同步；图元支持拖动，同心圆拖动
    直接修改半径。支持「从当前参数」生成草图、撤销/重做、缩放/平移，快捷键
    `Ctrl+Z` / `Ctrl+Y` / `F` / `+` / `-` / `Enter` / `Esc`；
  * CAD 草稿在关闭设计页和保存项目后保留；设计页内的绘制、数值修改、导出
    都不会触发模拟。必须显式点击「应用参数」，主界面随后只把旧结果标记为
    过期，由用户点击「运行」计算。草稿状态会区分“未应用修改”和“与当前
    模拟输入不同”，便于发现主界面参数在草稿之外发生了变化；
  * **工程图**：半剖 CAD 视图，按识别参数（或当前求解输入）自动绘制
    活塞体（剖面线）、阀片堆叠、夹紧环、窗口与常通孔，带直径/轴向尺寸
    与标题栏；可导出 **SVG / PNG**；
  * 工程图专用参数：**活塞厚度 t_p**、**常通孔中心半径 r_b**（仅绘图，不写回求解）；

![阀体设计草图](desktop/doc/design-sketch.png)
![阀体工程图（半剖）](desktop/doc/design-drawing.png)

* 冒烟测试：

```powershell
cd desktop
npm run smoke           # 单点模式端到端（Electron + 渲染 + 后端）
npm run smoke:iterate   # 耦合迭代模式端到端
npm run smoke:curve     # Q–F 曲线模式端到端
npm run smoke:rod       # v–F 杆速模式端到端
npm run smoke:optimize  # 目标反推低预算端到端（任务、候选、套用）
npm run smoke:design    # 草稿恢复 / 双向同步 / 不自动计算 / 工程图 / 项目摘要
npm run smoke:project   # 项目管理：payload / 方案切换 / 预留字段读取
npm run test:design     # design.js + valve-drawing.js 纯几何单测（Node）
```

## 耦合迭代接口 `/api/iterate`

请求：`layers[]` + `piston` + `fluid` + `coefficients` + `iterate{ v_mps, alpha,
tol_um, max_iter, relax_step_um, nl, n_radial, n_theta, window_load, window_contrast, sector_reduction, nl_tol }`。
后端调用 `DeflectionSolver` 的 `LayeredStack`（同级目录），用
`set_pressure(p(r,θ))` 施加流道压力与射流压力包，按 `w ← w + α·clip(w_P − w)`
迭代，返回：

```json
{
  "charts": {"convergence": {...}, "pressure": {...}, "deflection": {...}},
  "report": {"kpis": [...], "warnings": [...], "lines": [...]},
  "meta": {"converged": true, "iterations": 13, "residual_um": 1.17,
           "history": [...], "F_damper": 193.5,
           "standard_result": {"case_id": "iterate", "shaft_speed": 0.15,
                               "damping_force": 193.5, "converged": true}}
}
```

默认演示（3 片 18/42、18/36、18/30，v=0.15 m/s；**第 1 片贴活塞，油压作用其底面**）约 10 次迭代收敛，残差 ~1 µm，单点约 0.2 s。

### 标准结果输出（ReSTACKOR §10）

`/api/analyze` 与 `/api/iterate` 的 `meta.standard_result` 已按
[`RESTACKOR_SHIM_DAMPING_MODEL.md`](../RESTACKOR_SHIM_DAMPING_MODEL.md) §10.1
输出一行规范字段：`case_id, stroke_direction, shaft_speed, pressure_drop,
damping_force, damping_coefficient, stack_force, port_edge_lift, area_closed,
area_current, area_wide_open, volume_flow, pressure_compression,
pressure_rebound, pressure_reservoir, liquid_fraction, converged, iterations`
以及 `model_version/schema_version/calibration_id/input_hash/mesh_level/cavitating/extrapolated`。
`area_closed`/`area_wide_open` 在 P2 支路面积可用时分别填“固定支路”与“固定+针阀+clicker”面积；旧结果仍为空。
`meta.F_mid_N`/`meta.F_base_N` 按 `valve_type` 输出当前阀的贡献（另一个为 0），供 Fshaft 分解调试。
`input_hash` 是请求 JSON 的稳定短 SHA-256（16 位），`schema_version` 当前为
`restackor-result-v1`，用于复现和结果追溯。请求可带可选 `calibration_id`
（analyze/iterate 均支持），会写入 `meta.calibration_id` 与
`meta.standard_result.calibration_id`；不传则为空，不会自动套用标定参数。

命令行/标定脚本可直接转 CSV：

```python
from restackor_result import from_flow_result, write_csv
row = from_flow_result(res, case_id="abs1_comp_closed",
                       direction="compression", shaft_speed=0.4,
                       converged=True, iterations=11,
                       model_version="flow-fsi-v1.5", mesh_level="24x12")
write_csv([row], "result.csv")
```

`area_closed/area_wide_open` 目前留空（单次求解只算当前 clicker 状态）；
`pressure_compression/rebound` 是求解器边界压力，不是腔室动态压力；
`liquid_fraction` 在启用空化模型前为 1。

### 物理模型口径（P0，可选）

为把“产品默认模型”和“论文对照模型”分开，迭代/单点请求可显式选择三组口径；
缺省全部为 `legacy`，数值与 v1.2 完全一致：

| 字段 | 取值 | 说明 |
| --- | --- | --- |
| `load_model` | `legacy_full_land`（默认） | 夹持半径→窗口外缘整个环带承受 `p_up`（旧行为） |
| | `paper_annulus` | 论文等效环 `r0→a1`，`A_s=π(a1²−r0²)`，`r0=sqrt(a1²−A_s/π)` |
| | `ports` | 仅 N 个实际窗口扇区承压（周向等张角 + 径向窗口带） |
| | `port_ring` | 把窗口面积等效为 `r_port` 处的一圈等面积环带（面积同 `ports`；试验口径） |
| `flow_area_model` | `min_normal`（默认）/ `curtain` / `paper_perimeter` | `paper_perimeter` 为整圈外缘周向挠度积分（`A=r_out·Σh(θ)·Δθ`，不是单点 `2πa1h`） |
| `force_model` | `pressure_drop_sum`（默认） | 先叠加阀口/入口压降与槽道压降，再乘一次 `A_force` |
| | `paper_chambers` | 论文腔室压力：压缩 `F=Δp·A_p`、回弹 `F=Δp·A_eff` |
| | `dp_effective` | 旧兼容口径：总压降乘一次 `A_force` |
| | `chamber_network` | P2 准静态腔室：气室绝热 p_gas、p2/p1、`F=A_p p2−A_eff p1−F_static`（实验口径） |
| `load_start_radius_mm` / `compression_area_mm2` / `rebound_area_mm2` | 可选 | 显式给 `r0` 或 As；缺省由几何反算 |

`/api/analyze` 放在 `physics{...}`；`/api/iterate` 的同名字段直接放在 `iterate{...}`。
非 legacy 口径下结果 `meta` 会带 `load_area_mm2`、`F_load_N`、`F_pressure_chambers_N`、
`F_damper_model`，`F_stack` 不再把 `F_load` 与外缘积分重复相加。阀片内径由活塞安装位/紧固螺栓决定，允许小于杆径，不再告警；
夹持区内的悬伸由夹持边界约束，不参与外伸段变形。

**真实 3 窗口推荐组合**：`load_model=ports`、`flow_area_model=paper_perimeter`、
`force_model=pressure_drop_sum`（用户 3 窗口案例 v=0.4 m/s 时 F≈736.9 N/24×12，论文实验 860 N；12×12 约 712.7 N）。
其中载荷只压 3 个窗口（300.6 mm²），但油从阀片整圈外缘流出，流通面积按整圈外缘周向挠度积分；
`paper_annulus` 只是论文一维力法的等效环近似，不是真实 3 窗口的载荷形状。

**“压差 + 流道阻力”核查**：正确形式是先加各段压降再乘一次力面积，
`pressure_drop_sum` 是默认口径，数值等价 `dp_effective`；`paper_chambers` 保留论文面积口径。
把槽道压力积分再当第二个力相加的 `pressure_plus_channel`/`pressure_plus_viscous` 曾用于核验，已从模型目录移除。
该实验也表明小直径 A/B/D 明显恶化，因此两个错误口径已从模型目录移除。实验记录见
[`../汇报/阻尼力两部分叠加核查.md`](../汇报/阻尼力两部分叠加核查.md)。

**开阀压力判据（实验，默认关闭）**：`opening_pressure_MPa` 让阀片结构载荷只承受
`p_load=max(p_up-p_back-p_open,0)+p_back`，总阻尼力仍按完整 `p_up` 计算。默认 0 与旧结果
逐点相同；论文 30 点扫描 0/0.05/0.10/0.20/0.30 MPa 的整体 MAPE 为
6.84/9.73/14.47/24.91/35.20%，说明当前“连续扣除”定义会恶化论文拟合。因此该参数只作为
闭合分支/座面预紧模型的实验入口，不进入生产默认；完整实验见
[`../汇报/开阀压力判据实验.md`](../汇报/开阀压力判据实验.md)。

### 模型目录、接口与“模型实验台”（v1.3）

各计算口径不再散落在 UI 与 service 里，而是由
[`model_registry.py`](model_registry.py) 给出单一清单：

```text
load   : legacy_full_land | paper_annulus | ports | port_ring
flow   : min_normal | curtain | paper_perimeter
force  : pressure_drop_sum | paper_chambers | dp_effective | chamber_network
kernel : layered2d | axisymmetric | auto
```

`GET /api/models` 返回目录、参数说明、默认值、推荐组合、请求字段和
`preset.iterate`；`GET /api/config` 的 `preset.iterate` 也带 `kernel`。
`/api/analyze`、`/api/iterate` 等仍用原字段，只是 `kernel` 现在可以显式传入；
非 `layered2d` 内核供快速实验使用，正式结果仍建议 `layered2d`。

桌面端顶栏新增**模型实验台**（`模型实验台`按钮）：

* 四类下拉选择 load / flow / force / kernel，说明由目录自动生成；
* 可从当前设置加入最多 6 个方案，一键在同一工况（v、当前活塞/油液/阀片/迭代设置）
  上运行并对比 F、Δp、A_flow、h、迭代次数、耗时；
* “应用所选组合”把方案写回迭代面板，运行对比本身不修改主界面；
* 预置组合来自 `RECOMMENDED`，添加新的计算模型只需改目录/核心，UI 自动出现选项。

![模型实验台](desktop/doc/model-lab.png)

命令行检查目录一致性：

```powershell
.venv\Scripts\python.exe -X utf8 FlowSolver\model_registry.py --check
.venv\Scripts\python.exe -X utf8 FlowSolver\model_registry.py --json
```

扩展一个新模型的步骤：

1. 在 `model_registry.py` 增加 `ModelDescriptor`（ID、标签、参数、状态、默认）；
2. 在核心（`physics_models.py` / `channel_flow.py`）实现该 ID 并加测试；
3. 若涉及新请求字段，在 `backend/schemas.py` 增加可选字段并在 `service.py` 透传；
4. 跑 `/api/models`、模型实验台、`paper_validation.py` 回归，保持默认 legacy 数值不变。


**`port_ring` 等效载荷试验**：把 3 个窗口的 300.6 mm² 压到 `r_port=15 mm`
处的一条等面积环带（径向 13.41–16.60 mm，面积不变），观察载荷形状对 F–v 的影响。
用户 3 窗口案例（12×12）结果：

| 载荷口径 | F @0.05 | F @0.10 | F @0.20 | F @0.30 | F @0.40 | MAPE（对论文 Abs1 压缩闭） |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| legacy 全环带 | 233.1 | 425.1 | 769.0 | 1067.9 | 1337.3 | 35.3% |
| ports 窗口扇区 | 331.3 | 468.0 | 582.3 | 647.4 | 712.7 | 11.6% |
| port_ring 等面积环 | 408.6 | 604.5 | 749.2 | 809.1 | 876.3 | 28.2% |
| 论文实验 | 300 | 400 | 550 | 700 | 860 | — |

结论：`port_ring` 把 v=0.4 的峰值拉到 876 N（实验 860 N），但低速段偏硬、
曲线过早饱和；**对这条实验曲线 `ports` 的全程 MAPE 反而最低**。论文 6 工况
30 点中，`port_ring` 整体 MAPE 37.12%、RMSE 583.5 N，`paper` 36.30%/657.2 N；
`port_ring` 在 Abs2 压缩/回弹和 Abs1 回弹开三个工况更好，在 Abs1 压缩开和
Abs1 压缩闭上更差。因此 `port_ring` 只作为**载荷形状试验开关**保留，不替换
默认或 3 窗口推荐口径。

论文 6 工况 runner：

```bash
python FlowSolver/paper_validation.py --model paper --out paper_analysis/validation
python FlowSolver/paper_validation.py --model legacy --out paper_analysis/validation
python FlowSolver/paper_validation.py --model port_ring --out paper_analysis/validation
```

当前结果（24×12、h_deck=0.02、3 个等效窗口）：`legacy` 整体 MAPE 31.16%，Abs1 压缩闭
36.01%；`paper` 整体 36.30%，Abs1 压缩闭 12.57%。论文模式只解决了“载荷/流通/力”口径一致性，
仍缺腔室压力、真实针阀和完整窗口几何，**不应作为默认产品模型**；默认仍为 legacy。

### P1 外部数据标定（方向相关 Cd + 固定附加孔，可选）

`FlowSolver/calibration.py` 用论文 30 个实验点做**训练/留出分离**标定：

- 训练 v=0.05/0.20/0.40（18 点）；留出 v=0.10/0.30（12 点）；
- 7 个参数：`h_deck`、`C_d_comp`、`C_d_reb`、开阀压缩流量系数（abs1/abs2 各一）、压缩侧固定附加孔面积（abs1/abs2 各一）；
- 输出 `paper_analysis/validation/calibration.json`，同时写
  `paper_analysis/validation/validation.json`（训练/留出/全量指标、网格、
  数据集 id、`calibration_id`），再把参数交给
  `paper_validation.py --params` 重跑，避免把标定参数硬编码进正演模型。

```bash
python FlowSolver/calibration.py --fit --n-radial 12 --n-theta 8 --rounds 3
python FlowSolver/paper_validation.py --model paper \
  --params paper_analysis/validation/calibration.json --n-radial 24 --n-theta 12
```

当前标定结果（12×8，P0 复核后）：训练 MAPE 6.47%、留出 7.48%、全 30 点 **6.84%**（未标定 paper 为
36.30%）。旧 6.39%/8.79%/7.65% 是热启动面积种子伪影，已作废；验证/标定现默认逐点冷启动，并要求
`area_residual ≤ 0.5%`。标定参数为 `h_deck=0.014 mm`、`C_d_comp=0.471`、
`C_d_reb=0.320`、`C_d_open_abs1=0.550`、`C_d_open_abs2=0.370`、`A_fixed_comp1=4.125 mm²`、`A_fixed_comp2=0`；
这些参数是**等效补偿**，不是普适材料常数，默认仍不启用。开阀 Cd 只在该工况针阀面积 > 0 时生效。详见 `汇报/论文Skackauskas2017数据验证与精度提升规划.md` §10。

> 方向相关 `C_d` 与固定附加孔 Q2 都符合论文 Eq.1–2 的并联支路框架；下一步应补腔室/气室/
> 泄漏网络，而不是继续增加纯拟合参数。

### P2 并联支路分解（可选，默认全 0）

`PistonSpec` 现在把并联支路拆成四个独立面积，输出不再只给一个总和：

| 字段 | 含义 |
|---|---|
| `bypass_d_mm` / `bypass_n` | 可调针阀（可变孔 Q3） |
| `fixed_orifice_area_mm2` | 固定附加孔 Q2 |
| `clicker_area_mm2` | clicker / 单向阀等效面积 |
| `leak_area_mm2` | 泄漏等效面积（孔口近似） |

`area_bypass_m2()` 为四者之和；`solve_split` 按面积比例把 `Q_bypass` 拆到
`Q_needle/Q_fixed/Q_clicker/Q_leak`，并输出对应 `A_*`、`FlowResult` 字段。默认后两项为 0，
因此 legacy 结果不变。API 的 `PistonInput` 已暴露这些字段；这是 Level 2 的支路记账。

### P2 Teflon 层流泄漏（可选，默认关闭）

`PistonSpec.leak_clearance_mm` / `leak_length_mm` / `leak_diameter_mm` 启用论文 Eq.5：

```text
Q4 = |((p2-p1)·b^3/(12ηl) + ẋ·b/2)·πD|
```

其中 `b` 为 Teflon 带与缸壁间隙、`l` 为泄漏长度、`D` 为活塞直径（0=用
`d_piston_mm`）。它按固定点迭代并入 `solve_split` 的流量平衡：
`Q_main + Q_bypass + Q4 = Q_total`；`FlowResult.Q_leak_laminar_m3s` 输出该分项。
默认间隙 0 时完全关闭，不影响 legacy；开启后是“孔口 + 层流泄漏”并联的近似，
不是瞬态泄漏模型。API 字段为 `leak_clearance_mm/leak_length_mm/leak_diameter_mm`。

在 P1 标定参数下扫描泄漏间隙 0.01–0.05 mm，30 点 MAPE 为 7.51–7.56%（无泄漏 7.52%），
没有改善，因此默认仍为 0、不纳入标定；它仅用于泄漏敏感性/实验台研究。

### P2 准静态腔室网络（实验口径）

`FlowSolver/chamber.py` 提供 `force_model=chamber_network`：

```text
p_gas = p0 * (V0/V)^gamma,  V = V0 - A_rod*stroke
压缩: p2 = p_gas, p1 = max(p_gas - dp, 0)
回弹: p1 = p_gas + dp, p2 = p_gas
F = A_p*p2 - A_eff*p1 - (A_p - A_eff)*p0
```

`stroke=0`（中位/最大速度）时退化为 `±A_eff·Δp`；`stroke>0` 用于观察气室压缩。
这是准静态网络：气室绝热、浮活塞力平衡 `(Ff2+m2g)/A_p` 已计入，但不含 p1/p2/p3 质量守恒、瞬态项和泄漏耦合，**不是完整 Eq.11**。
用 P1 参数跑 30 点为 12.05%，差于 `paper_chambers` 的 P0 后 6.84%，因此状态标为 `experimental`，
默认仍为 `legacy`；它的价值是先把 ReSTACKOR §7.7 的接口/字段/实验台打通。
复现：`python FlowSolver/paper_validation.py --model chamber --params paper_analysis/validation/calibration.json --tag chamber_calibrated`。

### P3 瞬态腔室骨架（实验，未接入标定）

`FlowSolver/transient_chamber.py` 提供最小时间积分接口：

```text
状态: p1(回弹腔), p2(压缩腔=气室, 浮活塞质量忽略)
x2(p2) 由 p2 = p0*(V30/(V30-S3*x2))^gamma 代数反解
dp1/dt = E/(V10+S1*x1) * (Q_valve - S1*v1)
dp2/dt = gamma*p2*S3*v2/(V30-S3*x2)
```

其中 `Q_valve` 由调用方以 `q_valve_fn(t,p1,p2)` 注入；浮活塞速度由
油液体积模量方程与气室绝热方程联立消去。模块包含蒸气压截断和体积保护，
5 项测试覆盖静平衡、压缩/回弹符号、空化截断和参数校验。
它没有阀片升程 FSI，也不参与当前 6.84% 标定；下一步需把
`FlowSolver` 的阀片流量作为 `q_valve_fn` 接入，才能做真正的 F–v 瞬态验证。
现已提供最小 `orifice_flow(piston, fluid, C_d, flow_area_m2)` 回调，把固定孔口阀流量
`Q=C_d A sqrt(2|p2-p1|/ρ)·sign(p2-p1)` 接入腔室积分；它还不是升程 FSI，
只用于验证“腔室 + 阀流量”时间推进。

`FlowSolver/fsi_table.py` 进一步提供准静态 FSI 流量表：用
`build_fsi_table(piston, fluid, layers, velocities, spec)` 跑若干
`coupling.fv_curve` 工作点，得到 `(Q, Δp)` 表；`FlowTable.valve_flow()`
返回可直接传给 `transient_chamber.simulate` 的回调。这样时间推进时
每个 RHS 只做插值，不重复分层迭代；代价是表在工作点之间是准静态近似，
不能替代真正的升程 FSI。

#### p1/p2/p3 三腔室体积守恒网络

`FlowSolver/three_chamber.py` 把三腔体积显式写出：

```text
V1 = V10 + S1*x1
V2 = V20 + S3*x2 - S2*x1
V3 = V30 - S3*x2
p3 = p0*(V30/V3)^gamma = p2   (浮活塞无质量平衡)
dp1/dt = E/V1 * (Q - S1*v1)
dp2/dt = E/V2 * (-Q - (S3*v2 - S2*v1))
```

这是有限 IFP 质量模型的 `m2→0` 极限：p3 由气室绝热关系给出并与 p2
平衡，V1/V2/V3 三个体积仍独立守恒；测试验证
`V1+V2+V3 = V0 + (S1-S2)x1`。`three_chamber_validation.py` 用同一
30 点 FSI 表跑 2 Hz 环，F 峰值与两腔骨架一致（Abs1 闭 +746.5/−2647.6 N，
Abs2 开 +719.9/−2476.9 N），p3 峰值 2.04/1.68 MPa，V3 最小 40.1/46.2 mL。
有限浮活塞质量的 x2/v2 状态尚未实现。


快速瞬态验证：`python FlowSolver/transient_validation.py` 把
`paper_calibrated.csv` 的稳态 `(Q,Δp)` 表转成 `FlowTable`，用 2 Hz
余弦速度驱动腔室骨架，0.3 s、dt=1 ms、BDF 积分。各机型按
`S1=A_eff, S2=S3=A_p` 初始化。六工况峰值：

| 工况 | 实验 N | 瞬态峰值 N | 偏差 |
|---|---:|---:|---:|
| Abs1 压缩闭 | 860 | 746.5 | −13.2% |
| Abs1 压缩开 | 710 | 597.4 | −15.9% |
| Abs1 回弹闭 | 2890 | 2554.0 | −11.6% |
| Abs1 回弹开 | 2050 | 2152.8 | +5.0% |
| Abs2 压缩开 | 830 | 719.9 | −13.3% |
| Abs2 回弹开 | 2360 | 2111.7 | −10.5% |

这是峰值量级验证，不是完整滞回环；LSODA 在相同表下会因零压差/换向
附近刚性而变慢，故验证脚本改用 BDF（`rtol=1e-6, atol=1e-2`）。

完整 F–v 环：`python FlowSolver/transient_loop.py` 用压缩/回弹两张表
经 `bidirectional_valve_flow` 按 dp 符号切换，0.6 s、2 Hz、v=0.4 m/s：
Abs1 闭 +756 N/−2648 N（实验 +860/−2890）、Abs1 开 +599 N/−2199 N
（实验 +710/−2050）、Abs2 开 +724 N/−2477 N（实验 +830/−2360）。
正/负峰值误差均在 −15.6%~+7.3%。双表在零压差附近用 `blend_pa=2000`
做 tanh 平滑，减少换向折点。这是“腔室+准静态双表”的滞回环，
仍不是升程 FSI。
`transient_loop.py` 同时输出逐点 `transient_loop_timeseries.csv` 与
三联图 `transient_loop.png`，便于检查换向和形状。

FSI 表同时携带每个工作点的 `h_port_um`/`A_flow_mm2`；瞬态输出新增
`lift_um` 列，`transient_loops.csv` 记录峰值开度（本组工况 186–251 µm）。
该开度由稳态表按 Δp 插值，用于对照 ReSTACKOR 阀口开度/面积，
不是独立升程动力学状态。

自然频率筛查：`python FlowSolver/lift_frequency.py` 用阀片堆质量与稳态
割线刚度估算一阶频率。本组工况 f_n≈3.3–10.7 kHz，相对 2 Hz 激励的
频率比约 1700–5300，因此“准静态 FSI 表”在 2 Hz 台架下是合理近似；
真正需要升程 ODE 的是 >1 kHz 的高频/冲击工况。该筛查不是升程模型。



### 窗口分布载荷（v2，可选）

`iterate.window_load=true` 时，阀片载荷由"环向均布"改为**连续分布函数**（不是阶跃掩膜）：

**① 周向平滑调制**（均值 1，处处为正，无阶跃）：

$$W(\theta)=1+c\cos(N\theta),\qquad c=\texttt{window\_contrast}\ (\text{默认 }1-\text{覆盖率})$$

$$p_{base}(r,\theta)=p_{back}+\bigl(p_{raw}(r)-p_{back}\bigr)\,\bigl[1+(W(\theta)-1)\,D(r)\bigr]$$

其中 `p_raw` 在落座区为 `p_up`、流道区为 `p(r)`；`D(r)` 为下游衰减（落座区 1，流道区
`exp[-(r−r_port)/(r_out−r_port)]`），表示油在间隙内逐渐沿周向铺开。

**② 射流冲击斑**（椭圆高斯，叠加，不删除任何区域）：

$$p_{jet}(r,\theta)=\sum_{k=1}^{N}p_{jet}\exp\!\left[-\frac12\left(
\left(\frac{r-r_{port}}{\sigma_r}\right)^2+
\left(\frac{r\,\Delta\theta_k}{\sigma_c}\right)^2\right)\right]$$

$$\sigma_c=\frac{w_{port}}{2}\ (\text{周向}),\qquad
\sigma_r=\frac{d_{r,port}}{2}\ (\text{径向})$$

周向宽度与径向宽度相等时（`w_port=dr_port`）就是**圆形**过孔；长条窗口得到的是椭圆斑。
这样窗口数据同时包含周向、径向两个尺寸，而不是只用一个宽度描述所有形状。

总载荷 `p_load = p_base + p_jet`。关键在于：**窗口中心与窗间的射流斑都保留**（窗间只是
叠加值较小，不是 0），落座区压力也处处为正（只是周向起伏）。

* 开启后 `n_theta` 自动抬到 ≥48（分辨射流斑），并自动做**扇区降维**（1/N 扇区 + 周期边界），
  等效分辨率不变、DOF 降为 1/N；`iterate.sector_reduction=false` 可关闭（用于对照验证）；
* 旧参数 `sector_load` 作为兼容别名（等价于 `window_load`）；旧的"阶跃掩膜"已删除；
* `window_contrast` 缺省 = `1−覆盖率`（默认几何 47.7% 覆盖 → c≈0.52）。

## 与迭代器的衔接（已实现）

`ShimTunerPhysics.md`「模拟逻辑设计」的闭环已跑通：

1. 给定 `w_k(r)` 与 Q → 本求解器给出 `p_k(r)`（含窗口处射流压力包）；
2. `p_k(r)` 作为阀片底面载荷交给 DeflectionSolver 的分层模型 → `w_P(r)`；
3. 残差 `max|w_P − w_k|`，不满足则 `w_{k+1} = w_k + α·clip(w_P − w_k)`；
4. 收敛后输出 `F`（`meta.F_damper`）。

接口：后端 `POST /api/iterate` / 桌面端「耦合迭代」模式 / 命令行 `couple_demo.py`。

## Q–F 曲线接口 `/api/fv-curve`

请求：`layers[]` + `piston` + `fluid` + `coefficients` +
`curve{ v_min_mps, v_max_mps, n_points, alpha, tol_um, max_iter, relax_step_um, nl, n_radial, n_theta }`。

逐速度点执行一次 `/api/iterate` 的闭环（相邻点用上一点 `w` 热启动），返回：

```json
{
  "charts": {"curve": {...}, "convergence": {...}},
  "report": {"kpis": [...], "warnings": [...], "lines": [...]},
  "meta": {"points": [{"Q_m3s":..., "v_mps":..., "F_N":..., "iterations":...,
                        "residual_um":..., "converged": true}],
           "n_converged": 6, "n_points": 6, "total_ms": 26900}
}
```

默认演示（3 片，v 0.02→0.5 m/s，6 点，16×12 网格）：**F ≈ 43 → 481 N，6/6 收敛**，
平均 8.7 次迭代，约 1 s（优化后；热启动显著减少后续点迭代次数）。

## 杆速–阻尼力接口 `/api/rod-curve`

流量由**活塞杆侵入油缸的体积速度**决定，而不是独立给定：

```
A_p = π/4·D²          活塞面积
A_rod = π/4·d_rod²    杆面积
Q_rod  = A_rod·v      杆排开的体积速度（单筒进蓄能腔 / 双筒经底阀回油）
Q_valve = (A_p − A_rod)·v   通过活塞阀的流量 ← 本求解器输入
```

请求：`layers[]`（压缩堆叠）+ `layers_rebound[]`（可选，回弹堆叠）+
`piston` + `fluid` + `coefficients` + `curve{...}`。
返回 `charts.force`（F(v)，压缩实线/回弹虚线）；`meta.branches` 含每个分支的逐点数据。
`Q_valve / Q_rod` 随 v 是纯线性换算，只出现在报告表格与 `meta` 中，不再单独成图。

**阀类型切换**（`valve_type`）：
* `mid`（默认，活塞阀）：`Q_valve=(A_p−A_rod)·v`，阻尼力面积 `A_eff`；
* `base`（底阀/foot valve）：`Q_base=A_rod·v`（杆侵入油缸的体积速度），阻尼力面积 `A_rod`；底阀计算时应把活塞几何/窗口/阀片堆叠换成底阀自身的参数。
* 入口：桌面端「v–F 杆速」面板单选、API `valve_type`、CLI `--valve base`。

默认演示（Ø46/Ø18 → A_p=1661.9、A_rod=254.5、A_eff=1407.4 mm²）：

| 行程 | v=0.05 | v=0.15 | v=0.25 m/s |
|---|---|---|---|
| 压缩（3 片，mid） | 81.5 N | 193.5 N | 287.2 N |
| 回弹（2 片薄堆叠，mid） | 69.1 N | 162.5 N | 239.9 N |
| 压缩（base，同几何） | 4.5 N | 8.6 N | 11.7 N |
| 回弹（base，同几何） | 3.9 N | 7.2 N | 9.8 N |

> base 与 mid 使用同一组几何时，base 流量小得多（`A_rod/A_eff≈18%`），力也显著更低；实际底阀几何（窗口/阀片）更小，应单独输入。

对应 Q_valve = 70.4 / 211.1 / 351.9 mL/s，Q_rod = 12.7 / 38.2 / 63.6 mL/s；
每点内部仍是 Q→w→P→w′ 闭环迭代（压缩 6 点约 1 s）。

## 目标 v–F 反推接口 `/api/optimize`

给定单向目标曲线和离散阀片库，在小规模几何中搜索有序堆叠，使耦合模型算出的
v–F 曲线逼近目标。候选允许增删片、重排顺序、更换外径和厚度；内径固定为夹持直径。
第一版不拟合压缩/回弹双分支，也不把阀口、油液或夹持几何作为搜索变量。

关键词义：

* `target.points`：`v_mps`、`F_N`、可选 `weight/tolerance_pct`，至少 3 点；
* `target.direction`：`compression` / `rebound`，默认压缩；
* `catalog`：`d_in_mm`、`d_out_mm[]`、`t_mm[]`、`min_layers/max_layers/max_total_t_mm`；
* `search`：`effort=fast|balanced|deep`、可复现 `seed`、可选 `max_evaluations/verify_top_k`；
* `screen` / `verify`：两阶段的网格、耦合迭代、`nl` 和 `window_load` 参数。
* `acceleration`：`fast_axisymmetric`、`cache`、`workers`；`workers=1` 为默认单进程，
  `auto` 或 2/4/6 仅对彼此独立的 2D 终验候选并行。

调用是后台任务：

```text
POST /api/optimize                    -> 202 {job_id, poll_url}
GET  /api/optimize/{job_id}           -> queued/running/done/failed/cancelled + progress
POST /api/optimize/{job_id}/cancel    -> 请求在当前候选/目标点边界安全停止
```

第一版只允许一个逆优化任务运行；任务期间其他 `/api/analyze|iterate|fv-curve|rod-curve`
返回 409，状态、取消和健康检查仍可用。结果包含目标与预测曲线、逐点误差、收敛信息、
候选评估数、Pareto 标签、最佳堆叠及模型能力。只有高保真复核成功的候选会标记为
最终匹配；目标不可达时返回最佳努力方案并明确列出带外点。

默认预算：快速 `100` 次筛选/前 2 名复核，平衡 `300` 次/前 5 名，深度 `900` 次/前 8 名。
默认片库厚度 `0.10/0.15/0.20/0.25/0.30 mm`，1–5 片、最大总厚 2.0 mm；
均可在请求中修改。默认目标是 ±10% 误差带；排序依次比较带外点数、带外 L2 偏差、
归一化 RMSE、工程改动成本和稳定候选键。短名单始终保留原堆叠和每种层数的代表；
快路径关闭时原堆叠还会额外进入一次 2D 终验。

轴对称快路径与解析解及收敛 2D（nθ=48）一致；现有 2D 16×12 基准自身存在稳定的
周向离散偏硬。为了让快路径用于候选排序时仍与项目冻结基准一致，快路径仅对力使用
标定系数（线性 `1.092`、vK `1.0730`），结果标记为
`axisymmetric-calibrated`；对外最终曲线仍只来自未标定的 2D 16×12 vK。

当前开发机 6 点 vK 示例的实测：

* 旧 2D 平衡流程约 `196 s`；
* 新的轴对称筛选 + 显式终验进程、冷缓存 3 次基准：中位 `28.70 s`、
  P90 `29.01 s`，结果 0/6 带外；
* FEM 单曲线基准（存在机器波动）：轴对称 linear `0.02–0.03 s`、
  vK `0.20–0.24 s`；现有 2D linear `0.06 s`、vK 16×12 `7.1–8.0 s`（6 点）；
* 轴对称 vK 与 2D 16×12 的最大力差实测 `≤0.65%`，均低于 1% 力验收门槛。
* 相同输入复用进程内缓存：首次约 `8.35 s` 的低预算流程，第二次约 `0.004 s`。

### 接触模型诊断（实验开关，默认不变）

分层模型默认 `face` 全节点罚接触；为排查 ReStackor 小直径 C 几何的残差，`LayeredStack` 增加了仅用于实验的 `contact_mode`（`face`/`outer_edge`/`none`）、`contact_band_mm` 和 `k_n` 参数，并可通过 `build_stack(..., contact_mode=..., contact_band_mm=..., k_n=...)` 接入。诊断脚本：

```bash
python FlowSolver/contact_diagnostics.py --geometry C
```

输出 `paper_analysis/validation/contact_model_experiment.{md,json}`。12×12、C 几何结果：默认 `face` 8.58%；`outer_edge 0.5 mm` 9.87%、`0.25 mm` 17.78%；`none` 66.84%；`k_n=1e13/1e14/1e15/1e16/1e17` 为 14.33/8.70/8.58/8.56/8.56%。接触是必需承载路径，但把接触改得更像 ReStackor 的外缘接触反而更差，**接触模型形式不是 C 残差主因**；默认 `face`、`k_n=1e15` 不变。

与 `RESTACKOR_SHIM_DAMPING_MODEL.md` 的逐章对齐、测试证据和缺口见
[`../RESTACKOR_ALIGNMENT.md`](../RESTACKOR_ALIGNMENT.md)（每次实现后更新）。

当前 `MODEL_CAPABILITIES` 标记 `model_level=level2-partial`、`effective_flow_area=true`（最小法向候选截面，
`flow_area_model=min_normal`）、`physics_model_switch=true`（legacy/paper/ports，默认 legacy）、
`paper_validation_runner=true`、`crossover=false`、`preload_float=false`、
`combined_base_mid=false`。逆推结果只代表当前 Level 2 partial 正向模型内的工程候选，
不等价于 ReStackor Level 3。
CLI 目标 CSV 可直接写 `v_mps,F_N` 两列，也可追加 `weight,tolerance_pct`；
带表头时接受 `v/v_mps`、`F/F_N`、`weight`、`tolerance_pct`。命令行入口为：

```powershell
python -X utf8 ..\ShimTuner\optimize_curve.py --target ..\ShimTuner\sample_target.csv --effort balanced --out optimization-result.json --csv fit.csv
```

终端可显式启用并行、关闭快路径或关闭缓存：

```powershell
python -X utf8 ..\ShimTuner\optimize_curve.py `
  --target ..\ShimTuner\sample_target.csv --workers auto
python -X utf8 ..\ShimTuner\optimize_curve.py `
  --target ..\ShimTuner\sample_target.csv --no-axisym --no-cache
```

FEM 分项基准：

```powershell
cd desktop
npm run bench:efficiency
npm run bench:efficiency -- --optimize-runs 3   # 3 次完整优化 + 中位/P90
```

## 阀体设计模式（草图 → 标注 → 参数识别）

桌面端右上角「阀体设计」进入全屏草图模式（`desktop/renderer/design.js`），
用于从阀体几何草图直接识别求解所需的活塞/窗口参数：

![阀体设计模式](doc/design_mode.png)

操作流程：

1. 画布原点 = 活塞中心，单位为 mm，网格 1 mm；滚轮缩放、Shift+拖动平移；
2. 用「圆 / 多段线 / 矩形窗口」画出闭合轮廓（圆：圆心拖动半径；多段线：依次点顶点，
   双击/回车闭合）；
3. 切到「选择」点击图元，在右侧「标注」里指定角色：
   活塞外圆 / 杆孔 / 阀片最大外圆 / 窗口（单个）/ 夹持圆（可选）/ 常通孔（可选）；
4. 右侧「引导提示」实时列出还缺什么、下一步该画什么；「参数草稿」表可直接修改
   直径、窗口中心半径、周向弧长、径向宽度、个数 N、初始间隙和常通孔参数，
   草图及工程图立即更新；
5. 选中图元后可拖动；同心圆受原点约束，拖动直接改半径，其余图元按拖动位移移动；
   选中面板也可精确输入圆心、半径或多边形的中心/宽高；
6. 「应用到模拟参数并返回」或「应用后继续编辑」只写回输入框，不启动求解。
   主界面会把已有结果标记为“待重新计算”，由用户显式点击「运行」（初始间隙
   不是几何量，需手动输入）。

识别口径：

| 标注 | 识别结果 |
|---|---|
| 活塞外圆 / 杆孔 / 阀片最大外圆 / 夹持圆（不画则默认等于杆孔） | `D = 2R`（直径） |
| 窗口（圆） | `r_port=圆心半径`；周向弧长按 `2·r_port·asin(r/r_port)`；径向宽度 `2r` |
| 窗口（闭合多段线） | `r_port=面积质心半径`；周向弧长按该半径圆周与轮廓的交点求角向跨度；径向宽度按质心角向射线求交 |
| 窗口个数 N | 右侧输入框（其余按 N 等角均布） |
| 常通孔圆 | `bypass_d_mm=2r`，个数回求解页确认 |
| 初始间隙 h_deck | 手动输入（几何无法识别） |

自检：

```powershell
cd FlowSolver\desktop
npm run test:design     # Node 端识别逻辑测试（无需 Electron）
npm run smoke:design    # 双向同步→不自动计算→关闭重开保持→应用并标过期
```

CAD 草稿写入 `case.design`，与项目/工况文件一起保存；旧文件没有该字段时仍按
原格式加载。读取外部 DXF/SVG/图纸图像并自动提取闭合轮廓可作为下一步扩展。

## 常见问题

* **双击 `run-desktop.bat` 一闪而过 / 没反应**：多半是脚本带 UTF-8 BOM，cmd 会把首行
  读成 `锘緻echo off` 而立即报错。本仓库已修正为无 BOM；若再出现，用编辑器另存为
  「UTF-8 无 BOM」，或直接在 `desktop` 目录执行 `npm start`。
* **窗口空白 / 立刻退出**：确认 `ELECTRON_RUN_AS_NODE` 不是 `1`（批处理会自动清除；
  手动跑 `npm start` 前先执行 `set ELECTRON_RUN_AS_NODE=`）。
* **提示找不到 Python**：在仓库根 `.venv` 中执行
  `python -m pip install -r FlowSolver\requirements-ui.txt`，或设置 `SHIMTUNER_PYTHON`。
* **迭代模式慢**：默认 16×12 网格、约 8–9 s；可减小 `n_radial/n_theta` 或放宽容差。
