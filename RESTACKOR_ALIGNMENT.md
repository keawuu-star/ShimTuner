# ReStackor 模型对齐跟踪

> 跟踪对象：[`RESTACKOR_SHIM_DAMPING_MODEL.md`](RESTACKOR_SHIM_DAMPING_MODEL.md)（文档版本 1.0）
>
> 规则：**每次实现/模型变更后，必须更新本文档**。新增版本记录、更新受影响章节、记录测试证据和新的缺口；
> 未经验证的条目不得标为通过。

- 当前代码基线：`4b140ac`（2026-12-08）
- 最近更新：2026-12-08
- 总体结论：**Level 2 partial**。已实现最小法向候选流通面积、Fstack/Fshaft 分离、
  可选物理口径与统一模型目录/实验台；**不等价于 ReStackor 完整模型**。

## 状态图例

| 标记 | 含义 |
|---|---|
| 已实现 | 有代码、测试/验证证据，且语义与文档要求一致 |
| 部分 | 有近似实现或仅覆盖部分分支，需按缺口继续验证 |
| 未实现 | 当前正向模型没有对应物理机制或输出 |

## 对齐矩阵

| 文档章节 | 文档要求 | 状态 | 当前实现 / 证据 | 主要缺口 |
|---|---|---|---|---|
| §7.1 | 杆速决定流量：基础阀 Qb=Ar·U，中阀 Qm=(Ap−Ar)·U | 已实现 | `channel_flow.rod_flows`；mid/base 切换测试 | 无（单阀流量恒等式） |
| §7.2 | 阀片结构平衡、接触、预载/弹簧 | 部分 | `shim_layered.py` / `shim_layered_axisym.py`；分层接触与 vK 测试 | clamp/nut 弹性、ring shim 预载、HSC/check spring 未建模 |
| §7.3 | 接触非穿透与互补条件、crossover 开闭 | 部分 | 罚函数 + 活动集；接触平台/穿透测试 | 非严格互补求解；crossover、face shim/clamp 接触未建模 |
| §7.4 | 阀口载荷按弯曲表面、压力中心/泄漏长度 | 部分 | 阀口环形压力面积与射流压力包 | 压力载荷仍主要按参考平面；侧向/向内 spill 几何简化 |
| §7.5 | 有效流通面积取所有候选截面的最小值 | 部分 | 新增 `effective_flow_area()`：外缘 + 径向侧边取最小；内缘可选；`min_normal` 单测 | 尚无完整周向/侧向/向内 spill 候选取并；圆孔按槽窗近似 |
| §7.6 | 主阀 + clicker/leak/float 并联液压网络及入口/喉口/出口损失 | 部分 | 主阀 + 常通孔并联；黏性/惯性/射流损失 | clicker、leak jet、float、throat、90° 转弯、出口压力恢复未建模 |
| §7.7 | 腔室压力与 Fshaft；Fb+Fm 组合 | 部分 | `F_stack_N` / `F_shaft_N` / `F_mid_N` / `F_base_N` / `C_sec_Ns_m` 已输出；mid/base 单阀力面积正确 | `combined_base_mid=false`；尚无腔室网络求 Fb+Fm |
| §7.8 | 油液黏度/密度随温度压力修正 | 部分 | ASTM D341/D2270 黏度；40/100℃ 输入 | 密度压力/温度修正、可压缩性未完整建模 |
| §7.9 | 空化状态：液相分数、压力平衡 | 未实现 | 仅有蒸气压告警 | 无液相分数 Nr、油气状态方程、空化后面积修正 |
| §8 | 载荷连续化、Fstack 状态表、多初值 | 部分 | 按杆速直接定点迭代 + 热启动；优化按目标点 | 无 Fstack 从零加载的对数扫描表；接触转折初值策略有限 |
| §9 | 结构/流量/压力残差阈值、Newton 保护、网格验收 | 部分 | 有容差、活动集、vK Newton；测试含部分收敛检查 | 未统一实现文档的 1e-8/1e-6 标准；无三次网格加密验收脚本 |
| §10 | 标准输出字段、单位、版本、输入哈希、标定版本 | 部分 | JSON/meta 已含模型版本、能力、Fstack/Fshaft、A_flow；`/api/models` 统一模型目录与请求字段 | 尚未提供文档规定的完整 CSV schema、输入哈希、标定版本 |
| §11 | 参考算例、流量/力一致性、网格/Dyno 验证 | 部分 | 面积恒等式、解析/分层/轴对称校准、单元测试 | 无 Dyno 数据验证；clicker 三位置、空化工况未覆盖 |
| §12 | 几何/油液/材料/损失/台架修正分层标定 | 部分 | 轴对称快路径标定系数有明确记录 | 无正式参数标定流程、目标函数/交叉验证集 |
| §13 | 常见错误防护 | 部分 | Fstack/Fshaft 已分离；最小面积已有初版 | Yport×perimeter 仍作为外缘候选；clamp/nut、crossover 等错误仍存在 |
| §14 | 项目迁移清单 | 部分 | 输入/输出/模型版本部分具备 | 模型/标定/验证清单未全部闭环 |
| §15 | Level 1/2/3 分级 | Level 2 partial | 有结构 FEA + 液压网络 + 逆推 | 未达到 Level 3；需继续补物理机制 |
| §16 | model.json / result.csv / calibration.json / validation.json | 已实现（部分） | 项目 JSON、优化结果 JSON/CSV、`calibration.json` + `validation.json`、`restackor_result.py` 标准 result schema/CSV | model.json 的 schema 版本/输入哈希仍未统一 |
| §18 | model/solver/calibration/schema 版本 | 已实现（部分） | `MODEL_VERSION=flow-fsi-v1.5`；`schema_version`/`input_hash`；标定输出含 `calibration_id`、`schema_version`、`dataset_id`；analyze/iterate 请求可传 `calibration_id` 并写入标准结果 | 服务层不会自动从 calibration.json 绑定参数 |

## 当前模型能力快照

```text
model_version      = flow-fsi-v1.5
model_level        = level2-partial
effective_flow_area= true（min_normal：outer + side；paper_perimeter：整圈外缘周向积分；inner 可选）
physics_model_switch = true（legacy_full_land / paper_annulus / ports / port_ring；
                        min_normal / curtain / paper_perimeter；
                        dp_effective / paper_chambers / chamber_network；默认 legacy）
direction_dependent_cd = true（C_d 与 C_d_rebound 分开；默认相等以保持旧行为）
fixed_additional_orifice = true（PistonSpec.fixed_orifice_area_mm2，与针阀并联）
parallel_branches        = true（needle/fixed/clicker/leak 分项面积与流量；clicker/leak 默认 0）
chamber_pressure_network = quasi-static experimental（chamber_network：气室绝热 p2/p1 + 浮活塞力平衡 + Eq.11 力）；three_chamber_transient = massless-IFP experimental（p1/p2 积分 + p3 气室代数 + V1/V2/V3 守恒；有限 IFP 质量未实现）
laminar_leakage = true（可选 Eq.5：leak_clearance/length/diameter；默认 0，输出 Q_leak_laminar）
external_calibration = true（`calibration.py`：训练/留出分离，7 参数标定，输出 calibration.json）
model_registry     = true（`model_registry.py` 单一清单；`GET /api/models`；CLI --check）
standard_result_schema = true（`restackor_result.py`；`meta.standard_result`；CSV 导出；schema_version/input_hash）
calibration_manifest = true（`calibration.json` + `validation.json`；calibration_id/dataset_id/网格/训练留出）
model_lab          = true（桌面“模型实验台”：多口径同工况对比/应用）
solver_kernel_switch = true（layered2d / axisymmetric / auto；默认 layered2d）
paper_validation_runner = true（Abs1/Abs2 共 6 工况 30 点）
crossover          = false
preload_float      = false
combined_base_mid  = false
axisymmetric_fast_kernel = true
```

当前默认有效面积：

A_eff = min(A_outer, A_side)，其中 A_outer 为外缘弧长×间隙，A_side 为两个径向侧边沿径向积分；
内缘候选仅在 `inner_edge_open=True` 时参与。

`paper_annulus` / `paper_perimeter` / `paper_chambers` 是论文对照口径，不是新的默认产品模型：
它们只让“载荷区、流通面积、力输出”三者可显式对齐，仍缺腔室网络、真实针阀和完整窗口几何。

## 最近验证证据

- FlowSolver：105 项测试通过（标定、并联支路、开阀 Cd、标准结果 schema/哈希与标定元数据测试）；
- DeflectionSolver：22 项测试通过；
- `channel_flow.py` 自检通过；Electron `--smoke-test` / `--smoke-iterate` 通过；
- `restackor_result.py`：标准 result schema/CSV，`/api/analyze`/`/api/iterate` 的 `meta.standard_result` 已接入；
- `npm run smoke:optimize` 通过：归一化 RMSE 1.82%，带外 0/6；
- `paper_validation.py --model legacy`：3 窗口 30 点整体 MAPE 31.16%，Abs1 压缩闭 36.01%；
- `paper_validation.py --model paper`：3 窗口 30 点整体 MAPE 36.30%，Abs1 压缩闭 12.57%；
- `paper_validation.py --model port_ring`：3 窗口 30 点整体 MAPE 37.12%/RMSE 583.5 N（试验口径，不替代 ports）；
- `calibration.py` 12×8（P0 复核后）：训练 6.47%、留出 7.48%、全 30 点 6.84%/RMSE 99.5 N；旧 6.39%/8.79%/7.65% 为热启动面积种子伪影，已作废；
- 标定参数：h_deck=0.014 mm、C_d_comp=0.471、C_d_reb=0.320、C_d_open_abs1=0.550、C_d_open_abs2=0.370、A_fixed_comp1=4.125 mm²、A_fixed_comp2=0；
- 当前演示工况生效截面为 `side`：A_flow≈7.32 mm²；
- 轴对称快路径 vs 2D 16×12 最大力差 ≤0.65%，标定系数 vK 1.0730。

## 下一步优先缺口

1. 完整候选截面：周向侧边、向内 spill、圆孔/扇形窗口的最小法向面积；
2. 腔室压力网络与真实 Fshaft=Fb+Fm 组合；
3. clicker、leak jet、float、throat、入口/出口损失；
4. 空化液相分数与空化后面积修正；
5. 网格三次加密验收、Dyno 对比与 calibration/validation 数据文件。

## 版本记录（每次实现后追加）

| 日期 | 提交 | 变更 | 验证 | 对齐变化 |
|---|---|---|---|---|
| 2026-12-01 | `948d0d1` | 纳入 ReStackor 建模标准文档 | — | 建立跟踪基线 |
| 2026-12-01 | `c4bc326` | codex：v–F 反推、轴对称快路径、后台任务、UI | 75+22 测试、smoke:optimize | §7.1/7.2/7.7 部分推进；逆推能力建立 |
| 2026-12-01 | `ef333f7` | 最小法向有效面积 outer/side；Fstack/Fshaft 字段；level2-partial 能力 | 75+22 测试、smoke:optimize | §7.5 从“未实现”提升为“部分”；§7.7 部分 |
| 2026-12-04 | `e55debe` | 可切换物理口径（载荷/流通/力）、API/UI、论文 runner、内径不再误报 | 82+22 测试；smoke single/iterate；论文 30 点 ×2 口径；整圈外缘周向积分 | §7.4/7.5/7.7 对照能力增强；默认行为不变 |
| 2026-12-04 | `fdbe3cf` | 新增 `port_ring` 载荷口径（r_port 等面积环）与 UI/runner 开关 | 83+22 测试；用户 3 窗口 F–v 与论文 6 工况 30 点 ×3 口径 | 载荷形状对照能力；默认仍 legacy，ports 保持推荐 |
| 2026-12-04 | 待提交 | 新增 `model_registry.py`、`GET /api/models`、`kernel` 请求字段、桌面“模型实验台” | 90+22 测试；smoke / smoke:models | §10 模型目录与接口能力增强；默认行为不变 |
| 2026-12-04 | `0d3c38f` | 方向相关 `C_d`、固定附加孔 Q2、P1 外部标定/留出验证、`model_version=flow-fsi-v1.4` | 93+22 测试；calibration 训练/留出 8.80/8.83%；全 30 点 9.83%（12×8）/10.07%（24×12 冷启动） | §7.4/7.5/7.7/§18 标定与并联支路对齐；默认 legacy 不变 |
| 2026-12-04 | `a99559a` | P2 并联支路分项（needle/fixed/clicker/leak）与 `FlowResult` 分项流量、`model_version=flow-fsi-v1.5` | 97+22 测试；默认 legacy F=2917.3 N 不变 | §7.6 多支路记账对齐；腔室/气室/层流泄漏仍未实现 |
| 2026-12-04 | `b92d235` | 开阀压缩流量系数 `C_d_open`（abs1/abs2 独立）与 7 参数再标定 | 98+22 测试；训练/留出/全 30 点 6.54/6.40/6.39%（12×8），24×12 冷启动 7.65%；默认 legacy 不变 | §7.4/7.5 开阀状态与 Cd 标定细化；Abs1 压缩开 22.22%→14.65% |

| 2026-12-04 | `8d37ac3` | 标准结果 schema/CSV（`restackor_result.py`）与 `/api/*` `meta.standard_result` | 103+22 测试；默认 legacy 输出不变 | §10/§16/§18 输出标准与版本字段对齐；腔室动态压力/空化/输入哈希仍未实现 |
| 2026-12-04 | `45bc374` | 标准结果增加 `schema_version` 与请求 `input_hash`（§18 可追溯性） | 103+22 测试；API meta 输出稳定 | §18 版本/哈希对齐；calibration_id 未自动绑定 |
| 2026-12-04 | `b5c84db` | `validation.json` 标准输出、`calibration_id`/`dataset_id`/schema 版本与网格记录 | 105+22 测试；12×8 训练/留出/全量 6.54/6.40/6.39% | §16/§18 标定清单与验证文件对齐；服务层自动绑定待做 |
| 2026-12-04 | `da838af` | 请求级 `calibration_id` 透传到 `meta.standard_result`，README/§18 补充 | 106+22 测试；smoke:iterate 193.5 N 不变 | §18 标定版本可追溯性提升；自动套用仍不做 |
| 2026-12-04 | `889f2fe` | 标准结果 `area_closed`/`area_wide_open` 由 P2 支路面积填充（旧结果仍空） | 107+22 测试 | §10 标准输出字段更完整 |
| 2026-12-04 | `e03ddb2` | `F_mid_N`/`F_base_N` 按 valve_type 输出，API meta 暴露 | 109+22 测试 | §7.7 Fshaft 分解可调试；腔室耦合仍未做 |
| 2026-12-04 | `5bd202d` | P2 准静态腔室网络 `chamber_network`（气室绝热/行程项/Eq.11 力）、API/模型台/runner | 114+22 测试；30 点 12.05%（P1 参数，差于 paper_chambers 6.39%，仅实验口径） | §7.7 从“仅支路记账”推进到“准静态腔室压力”；瞬态 p1/p2/p3/浮活塞/泄漏仍未实现 |
| 2026-12-04 | `b83e0e2` | P2 可选 Teflon 层流泄漏 Eq.5（默认 0；`Q_leak_laminar` 分项） | 118+22 测试；默认 legacy 不变 | §7.6/§7.7 层流泄漏支路对齐；瞬态泄漏仍缺 |
| 2026-12-04 | `6b00f54` | 准静态腔室网络加入浮活塞力平衡 `(Ff2+m2g)/A_p` | 120+22 测试；默认 legacy 不变 | §7.7 浮活塞静平衡；瞬态 p1/p2/p3 仍缺 |
| 2026-12-04 | `c42e357` | P3 瞬态腔室骨架 `transient_chamber.py`（p1/p2、气室绝热、蒸气压截断；阀流量回调） | 125+22 测试；未接入标定 | §7.7 瞬态接口起步；阀片 FSI/浮活塞动力学仍缺 |
| 2026-12-04 | `0185a80` | 瞬态腔室接入固定孔口阀流量回调 `orifice_flow` | 127+22 测试；未接入标定 | §7.7 瞬态“腔室+阀流量”接口；升程 FSI 仍缺 |
| 2026-12-04 | `753b0d2` | 准静态 FSI 流量表 `fsi_table.py`（Q–Δp 表 + 瞬态回调） | 131+22 测试；未接入标定 | §7.7 瞬态“腔室+准静态阀”接口；升程 FSI 仍缺 |
| 2026-12-05 | `b5ca1ff` | 准静态表瞬态峰值验证（`transient_validation.py`） | Abs1 四工况峰值误差 0.6–18.3%；Abs2 刚性未纳入 | §7.7 瞬态峰值量级验证；完整滞回/升程 FSI 仍缺 |
| 2026-12-05 | `1e914b5` | 瞬态腔室按机型 D/杆径设置 S1/S2/S3，修正 Abs2 刚性 | 133+22 测试；短时峰值验证进行中 | §7.7 腔室面积一致性；完整滞回仍缺 |
| 2026-12-05 | `67cf8fe` | BDF 瞬态六工况峰值验证（准静态 FSI 表） | 133+22 测试；峰值误差 −15.9%~+5.0% | §7.7 瞬态峰值量级；完整滞回/升程 FSI 仍缺 |
| 2026-12-05 | `a24c52b` | 瞬态双表完整 F–v 滞回环（`transient_loop.py`） | 134+22 测试；正/负峰值误差 −15.6%~+7.3% | §7.7 滞回环量级验证；升程 FSI 仍缺 |
| 2026-12-05 | `2fae457` | 瞬态输出阀口开度/面积（FSI 表 `h/A` + `lift_um`） | 138+22 测试；峰值开度 186–251 µm | §10 标准输出开度/面积可追溯；升程 ODE 仍缺 |
| 2026-12-05 | `49c2bfb` | 阀片升程自然频率筛查（准静态表适用性） | 141+22 测试；f_n=3.3–10.7 kHz，2 Hz 频率比 1700–5300 | §7.7 升程动力学量级；高频/冲击仍需升程 ODE |
| 2026-12-05 | `93096be` | p1/p2/p3 三腔室体积守恒网络（无质量 IFP，p3=p2，V1/V2/V3 显式） | 149+22 测试；体积和恒等式通过；三工况 F 峰值与两腔一致 | §7.7 气室压力/体积进入网络；有限 IFP 质量/摩擦仍缺 |
| 2026-12-05 | P0 复核（163d93e） | 修复验证管线热启动面积种子/面积残差判据；验证与标定逐点冷启动；12×8 重标定 6.84% | 150+22 测试；热/冷启动 Abs1 回弹闭 0.1 m/s 差 <2%；calibration_id=80dbbed986548755 | §10/§11 验证一致性与可复现性；旧 6.39/8.79/7.65 作废 |
| 2026-12-07 | `d76e306` | ReStackor 执行层 `restackor_baseline`：固定工作目录、备份/恢复、license 检测、demo 端到端 | 158+22 测试；demo 链路通过 | §10 ReStackor 执行接口；完整几何仍待授权 |
| 2026-12-07 | `963116f` | ReStackor `Stack.in`/`restackor.csv` 适配器、demo 参考算例与基线方案；记录 demo license 几何限制 | 155+22 测试；适配器 5 项 | §10/§18 ReStackor 外部基线接口；完整几何基线待授权恢复 |

## ReStackor 基线适配器（2026-12-07）

- 新增 [`FlowSolver/restackor_adapter.py`](FlowSolver/restackor_adapter.py)：`RestackorCase` 生成 `Stack.in`，`parse_restackor_csv`/`parse_stack_out` 解析输出到 SI。
- 关键规则：STACK CONFIGURATION 最后两行是 clamp washer/nut，不是 shim；缺失会把 stack force 算成 0。
- 新增测试 `FlowSolver/tests/test_restackor_adapter.py`（5 项），并归档官方 demo 输入/输出到 `paper_analysis/restackor_demo/`。
- **阻塞**：当前 `C:\ReStackor` 为 demo license，只允许 shim ≤10 mm、valve ≤11 mm，论文 45/40 mm 几何不能直接跑；demo 缩放结果不可信。需恢复完整试用/pro license 后才能产出论文基线。
| 2026-12-07 | `5ab61c2` | ReStackor 小直径基线：`parse_stack_out` 取最后一张表、修复 CSV 首列误当速度；新增 `restackor_small_reference` 与 3 项测试 | 165+22 测试；小直径 demo Fshaft 56.09 kgf@0.1 m/s 解析正确 | §10/§18 小直径外部基线接口；论文 45 mm 仍不跑 |
| 2026-12-07 | `ad9ec9f` | 修正 `w.port` 外缘→中心弧长换算（B/C/D），新增 D 独立几何；按几何单独选 Cd | A 3.78%/4.30%；B 6.85%/6.89%；C 11.03%/10.81%；D 3.51%/3.24%；168+22 测试 | §10 映射修正后 B/C/D 大幅改善；C 仍低速偏低，需显式损失模型 |
| 2026-12-07 | `9744416` | 径向载荷权重诊断 `load_radial_power`（外缘加权，面积归一化，默认 0） | p=0 最优：A 3.81/B 6.18/C 11.08/D 6.06%；p≥.05 全部恶化；170+22 测试 | §10.7 否定“C 误差来自载荷径向集中”，C 转向接触/开阀局部模型 |
| 2026-12-07 | `8db594b` | C 逐几何参考标定：`C_d=.52`、`load_scale=.70`，保存于 `SMALL_VALVE_CALIBRATION` | C 压缩 8.62%/RMSE 143.9 N（24×8）；A/B/D 仍 `load_scale=1.0` | §10.9；两参数仅参考，不进入生产默认 |
| 2026-12-07 | `8db594b` | 参考对比默认网格 16×12→12×12（B 6 窗口 θ 需≥12），四几何总耗时 1.79→1.16 s | A 3.74/B 4.99/C 8.58/D 5.09%；平均 5.60%（16×12 为 5.68%） | §10.10；C 标定不变，D 略差、B 改善 |
| 2026-12-08 | `7147e2f` | 接触模型诊断：`contact_mode=face/outer_edge/none`、`k_n` 扫描；新增 `contact_diagnostics.py` 与 2 项回归测试 | C：face 8.58%、outer_edge .5 mm 9.87%、.25 mm 17.78%、none 66.84%；k_n≥1e15 8.56–8.58%；Fstack/Fshaft≈.101 vs ReStackor .049 | §10.11；接触模型形式非主因，默认不变，下一步查力/承压面积分配 |
| 2026-12-08 | `3446278` | 力分配核查：A/B/D 的 Fstack/Fshaft 约为 ReStackor 2.0–2.3×，C 1.44×；修正 `F_stack` 的 `load_scale` 报告口径（C 10.10%→7.08%） | `FlowSolver/force_allocation.py`、`汇报/力分配核查.md`、177+22 测试 | §10.12 力定义/施力模型差异；Fstack/Fshaft 不作标定目标 |
| 2026-12-08 | `f8fce2c` | 阻尼力“压差+流道阻力”核查：新增 `pressure_drop_sum`/`pressure_plus_channel`/`pressure_plus_viscous` 实验口径 | 压降相加 6.84%（与基准逐点相同）；力相加 6.90%；黏性力相加 38.38%；小直径仅 C 压缩受益（9.17→4.89%） | §10.13；默认口径不变，压降相加正确、力相加重复计数 |
| 2026-12-08 | `4b140ac` | 默认力口径切换为 `pressure_drop_sum`（与 `dp_effective` 数值等价）；删除 `pressure_plus_channel`/`pressure_plus_viscous` 的代码分支、模型目录、UI 选项 | 179+22 测试全过；默认 smoke F=2917.3 N、迭代 smoke F=193.5 N、模型实验台 smoke 通过 | §7.7/§10.13；`paper_chambers` 保留论文 A_p/A_eff 面积口径，`chamber_network` 保留实验口径 |
| 2026-12-08 | `a6a82ea` | 新增独立开阀压力 `opening_pressure_MPa`（默认 0；结构载荷扣除、总力不扣），API/UI/论文 CLI 接入 | 183+22 测试；默认 smoke 不变；论文 30 点 0/0.05/0.10/0.20/0.30 MPa = 6.84/9.73/14.47/24.91/35.20% | §10.14 当前定义恶化论文拟合，保留为可选实验项，需闭合分支/座面预紧模型 |

## ReStackor 小直径基线（2026-12-07）

- 当前 ReStackor 仍为 demo，只跑小直径：A `Dvalve=10, Drod=4, 4 ports, shim OD 9.8/9/8/7/6, clamp/nut Ø4.2`；B `6 ports, shim OD 9.5/8.5/7.5/6.5/5.5, clamp Ø4.2`；C `3 ports, r/d/w=1.8/2.0/1.5, shim OD 9.6/8.6/7.6/6.6/5.6, clamp Ø4.2`；D `5 ports, r/d/w=1.8/2.0/2.4, shim OD 9.6/8.4/7.2/6.0/4.8, clamp Ø4.2`。
- **关键修正**：ReStackor 的 `w.port` 是外缘宽度，FlowSolver 的 `port_width` 是中心弧长，正确换算 `w_center=w.port·r_center/(r.port+d.port)`；旧 B/C/D 的宽度换算错误，导致 A_flow 偏大、力偏低。
- `parse_stack_out` 只取最后一张 `Uwhl/Fshaft/Pressure` 表；`restackor.csv` 第一列是时间/位移，不是速度。
- A 单几何标定 `h_deck=0.002 mm`、`C_d=0.75`：压缩 **MAPE 3.78%**、回弹 **4.30%**。
- 修正映射后，每套几何单独选 Cd：B（Cd=.70）**6.85%/6.89%**；C（Cd=.50）**11.03%/10.81%**；D（Cd=.70）**3.51%/3.24%**。统一 Cd=.75 时 B/D 约 9–10%、C 约 49%，说明几何相关损失仍存在。
- `h_deck=0.002 mm` 是 FlowSolver 的等效密封间隙，不是 ReStackor 输入里的 `Hdeck`（0.4–0.6 mm 端口 deck 几何）；不能把两者直接等同。
- 结论：映射修正后 B/C/D 大幅改善，但 C 低速仍偏低约 25%，需要显式端口/通道损失模型；不能宣称小直径模型已通用。
- **力分配观察**：ReStackor 的 `Fstack/Fshaft` 在 A/B/C/D 近似常数 **14.6/12.0/4.9/13.3%**，对应阀片有效承压面积≈**0.5×真实窗口面积**（A/B/C/D 约 9.6/7.9/3.2/8.8 mm²）。C 仅 4.9%，说明其总力主要不是阀片刚度；下一步应同时建模“承压面积分配 + 端口入口损失”，不能只调 Cd。
- **网格敏感性**：A/C 在 8×6 与 16×12 差 <0.1 个百分点；B/D 非单调（B 4.08→6.85→4.64%，D 6.62→3.51→5.38%），继续加密到 32×12 收敛为 **B 6.43%、D 6.03%**。因此 B 的 4.08%、D 的 3.51% 是粗网格接触节点碰巧抵消，不能当作可信精度；参考验证应读 32×12，后续先稳定径向接触状态。
- **承压面积缩放**：诊断参数 `load_scale`（默认 1.0）扫描表明 B/D 在 1.0 最优（6.2%/5.6%），缩到 0.5 反而 30%+；C 在 ~0.7 略好（11.1→9.1%）。进一步联合 `(load_scale,Cd)` 的最优为 A(1.0,.75)=3.81%、B(1.0,.70)=6.18%、C(0.5,.55)=8.19%、D(0.9,.70)=5.08%；比例随几何变化，不能作为通用 0.5 修正。
- **流通面积模型**：32×12 下保持各自 Cd，`min_normal` 对 B/C/D 为 6.18/11.08/5.63%，`paper_perimeter` 恶化到 19.7/63.7/24.1%，`curtain` 为 13.6/11.7/14.0%；`min_normal` 仍最优。
- **入口损失 K**：`Δp_entry=K·½ρv²` 叠加后 K=1 即让 A/B/C/D 恶化到 21–32%，K>0 全差；现有 Cd 已含入口损失，不能叠乘，默认 `entry_loss_k=0`。联合重标定 `(K,Cd)` 后仅 C 在 K=1/Cd=.65 时从 8.19% 到 7.50%，A/B/D 均恶化，故无通用 K；C 的差异转向开阀/接触/3 窗口局部几何。
- **`h.deck` 语义**：ReStackor `h.deck` 是端口入口台肩高度，面积 `A_entry=N·w.port·h.deck`（A/B/C/D 约 6.0/7.2/1.8/6.0 mm²），不是阀片初始间隙；FlowSolver 的 `deck_height_mm` 是初始间隙（标定 2 µm）。直接代入会 F≈0；串联 `A_entry` 试算 A 9.52%、B 6.14%、C 11.33%、D 5.95%，无改善，未默认。下一步拆分入口面积与初始间隙两个参数。
- **C 几何内部诊断**：32×12/Cd=.50 下 v=.1–1.0 的 Δp=10.86–52.78 MPa、A_flow=.099–.375 mm²、F_stack=72–353 N；ReStackor 1 kgf 边缘位移 1.36 µm（刚度 735 kgf/mm，介于 A 366、B 1370、D 505 之间），8.9 kgf 时 Awo=.133 mm²，与模型同量级。全局流量面积没有数量级错误；结构刚度是否偏低见下一条升程对照。
- **径向载荷权重（负结果）**：`load_radial_power` 让 `ports` 压力按 `((r-r_in)/(r_out-r_in))^p` 外缘加权，p=0 为均匀。32×12 扫描 p=0/.05/.1/.2：A 3.81/4.0/4.1/4.5%，B 6.18/6.2/6.2/7.0%，C 11.08/11.1/11.2/11.2%，D 6.06/6.4/6.6/7.2%；p=0 最优，外缘加权无改善。该参数默认关闭，仅作诊断；C 的剩余误差不是载荷径向分布，下一步查 3 窗口接触/开阀阈值与非对称流动。
- **升程/刚度对照（待核实）**：同 `F_stack` 下 FlowSolver `h_port` 是 ReStackor `Yedge` 的 1.3–2.2 倍，C 约 2 倍；但 `Yedge` 与 `h_port` 位置定义不同，不能直接当刚度误差。统一放大 E 1.3–2.0 倍会让 A/B/C/D 全部恶化（C 15.6/28.8/49.4%），因此不能用整体变硬修正 C；需先确认 `Yedge` 定义再建同位置对照。
- **接触模型诊断（2026-12-08）**：在 C 几何、12×12、同一 `Cd/load_scale` 下比较 `face`/`outer_edge`/`none` 与 `k_n`。`face`（默认）8.58%；`outer_edge 0.5 mm` 9.87%、`0.25 mm` 17.78%；`none` 66.84%；`k_n=1e13` 14.33%、`1e14` 8.70%、`1e15` 8.58%、`1e16/1e17` 8.56%。说明接触是必需承载路径，但把接触改得更像 ReStackor 的“外缘接触”反而更差，**接触模型形式不是 C 残差主因**；罚刚度 ≥1e15 已收敛。另发现 FlowSolver `Fstack/Fshaft≈0.101`，ReStackor≈0.049，且不随接触模式改变，下一步应查载荷/承压面积与力定义。默认接触模型不变，`contact_mode` 仅用于诊断。
- 报告：[`汇报/ReStackor小直径基线研究.md`](汇报/ReStackor小直径基线研究.md)。

