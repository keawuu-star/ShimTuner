# Shim Stacker · 阀片阻尼器数值仿真

阀片式减震器的两段式数值求解：**压力场 → 挠度场**（结构）与
**挠度场 + 流道 → 压力场**（流体），最终由定点迭代器耦合。
理论推导见 [`ShimTuner/ShimTunerPhysics.md`](ShimTuner/ShimTunerPhysics.md)。
与 ReStackor 工程标准的逐章对齐、当前能力与缺口见 [`RESTACKOR_ALIGNMENT.md`](RESTACKOR_ALIGNMENT.md)（每次实现后更新）。

```
Q ─▶ 流道几何 h=w+h_deck ─▶ 压力场 P(r) ─▶ 阀片挠度 w'(r) ─▶ 收敛? ─▶ F
        ▲                                    │
        └──────────── 修正 w_{k+1} ◀─────────┘
```

## 目录

| 目录 | 内容 | 入口 |
|---|---|---|
| [`DeflectionSolver/`](DeflectionSolver/) | 压力场→挠度场：1D 环元 / 2D Mindlin / 2D vK / 2D 分层接触，Tk GUI + FastAPI + Electron 桌面版 | `deflection_checker.py`、`run-desktop.bat`、`ShimTuner.exe` |
| [`FlowSolver/`](FlowSolver/) | 挠度场+流道→压力场：截流面积 + 射流效应 + 径向间隙流；Tk GUI + FastAPI + **Electron 桌面版（含耦合迭代模式）** | `flow_checker.py`、`run-desktop.bat`、`ShimTuner.exe` |
| [`ShimTuner/`](ShimTuner/) | 物理文档、目标曲线反推 CLI、`.agents` 网格技能与历史脚本 | `ShimTunerPhysics.md`、`optimize_curve.py` |
| [`Dyno_data_and_what_it_tells_us_about_shim_tuning/`](Dyno_data_and_what_it_tells_us_about_shim_tuning/) | ThumperTalk 帖转存的技术参考（shim factor / tsf / crossover / 预载） | `ShimTuning_Dyno数据技术参考.md` |

## 一键启动（推荐）

**双击项目根目录的 `ShimTuner.exe`**，不再需要批处理文件：

* 首次启动弹出「ShimTuner 集成启动器」，选择 **Flow Studio**（流道-压力场）或
  **Deflection Studio**（阀片挠度）；
* 勾选「记住选择」后，下次双击直接进入上次的应用；
* 按住 **Shift** 双击（或运行 `ShimTuner.exe --menu`）可强制回到启动器；
* 启动器自动检测两个 Electron 运行时、`.venv` Python 与项目路径，缺失项以 ✗ 标出；
* 两个应用仍共用项目内现有的 `node_modules`、`.venv` 与源码（不复制第二套环境）；
* 运行日志写入 `launcher-logs/`；`ShimTuner.exe --check` 输出环境检查文件，
  `--flow` / `--deflection` 直接启动对应应用。

原来的 `run-desktop.bat` 保留作为诊断/备用。启动器源码在 [`Launcher/`](Launcher/)。

## 快速开始

```powershell
# 结构端（挠度）
cd DeflectionSolver
python -X utf8 shim_layered.py        # 分层接触自检
python -X utf8 deflection_checker.py  # Tk GUI
run-desktop.bat                       # Electron 桌面版（Deflection Studio）

# 流道端（压力）
cd ..\FlowSolver
python -X utf8 channel_flow.py        # 物理自检
python -X utf8 flow_checker.py        # Tk GUI
python -X utf8 couple_demo.py         # Q→w→P→w′ 定点迭代演示
run-desktop.bat                       # Electron 桌面版（单点 / 耦合迭代 / Q–F / v–F 杆速）

# 数值后端（可选）
python -m backend --port 8761

# 总入口：杆速 → 阻尼力（调用两个 solver）
cd ..
python -X utf8 ShimTuner\fv_curve.py --direction both --csv fv_curve.csv
python -X utf8 ShimTuner\fv_curve.py --x-axis q --points 6     # 改看 Q–F
python -X utf8 ShimTuner\fv_curve.py --bypass-d 1.0 --bypass-n 2 # 常通孔旁通

# 目标 v–F 曲线 → 离散阀片堆叠（目标 CSV：v_mps,F_N）
python -X utf8 ShimTuner\optimize_curve.py --target ShimTuner\sample_target.csv --effort balanced --out optimization-result.json --csv fit.csv
```

依赖：`numpy` / `scipy`；GUI 另需 `matplotlib`；后端需 `fastapi` / `uvicorn`。
仓库根 `.venv` 已安装全部依赖（`python -m pip install -r DeflectionSolver/requirements-ui.txt`）。

## 数值核验

```powershell
# 结构端
cd DeflectionSolver
python -X utf8 shim_physics_core.py     # 1D vs 解析 (~1e-7)
python -X utf8 shim_fem_plate.py        # 2D vs 1D/解析
python -X utf8 shim_nl_plate.py         # vK 切线/网格收敛
python -X utf8 shim_layered.py          # 分层接触验收门
python -m unittest discover -s tests -v # 后端回归 9 项

# 流道端
cd ..\FlowSolver
python -X utf8 channel_flow.py          # 8 组解析/极限/收敛断言
python -m unittest discover -s tests -v # 后端回归 15 项
```

## 版本状态

* 结构端：四种求解器可用，分层接触（μ=0）已验收；摩擦按项目决策不做。
* 流道端：v1 定常模型（截流面积 + 射流 + 黏性/惯性 + **定常旁通孔**），轴对称、不可压、层流；
  空化/湍流/choked flow 未建。
* 桌面端：两套 Electron 工作台均可运行——DeflectionSolver（挠度）与
  FlowSolver（流道-压力场：单点 / 耦合迭代 / Q–F 曲线 / **v–F 杆速**）。
* Q–F 曲线：`ShimTuner/fv_curve.py`（总入口）或后台 `/api/fv-curve` / 桌面端「Q–F 曲线」模式，
  逐点闭环迭代（热启动）；默认 6 点 F ≈ 43→481 N，6/6 收敛。
* **v–F 杆速**：流量由杆侵入油缸的体积速度决定（`Q_valve=(A_p−A_rod)·v`，
  `Q_rod=A_rod·v`）；后台 `/api/rod-curve` / 桌面端「v–F 杆速」/ CLI `--direction both`
  可切换 **mid-valve（活塞阀，Q=(A_p−A_rod)·v）/ base-valve（底阀，Q=A_rod·v）**，也可同时给压缩、回弹两条分支（各自阀片堆叠）。默认压缩 6 点 F ≈ 43→481 N；
  示例双分支（压缩 3 片 / 回弹 2 片薄堆叠）v≤0.25 m/s：压缩 212 N、回弹 176 N。
* 油液黏度：支持工作温度 T + KV40/KV100/VI（ASTM D341 外推 ν(T)、ASTM D2270 校验 VI）；
  未启用时仍用手动 cSt，后端/桌面端/CLI 均已接入。
* **阀片物理口径（P0，可选）**：FlowSolver 新增 `load_model`（legacy 全环带 / paper 等效环 /
  ports 窗口扇区 / port_ring 窗口中心等面积环试验）、`flow_area_model`（min_normal / curtain / paper 整圈外缘周向积分）、
  `force_model`（Δp·A_force / 论文有效面积），默认全部 legacy 保持旧结果；
  `paper_validation.py` 提供论文 6 工况 30 点外部验证。详见
  [`FlowSolver/README.md`](FlowSolver/README.md) 与
  [`汇报/活塞3窗口物理核验.md`](汇报/活塞3窗口物理核验.md)。
* **阻尼力两部分叠加核查**：正确口径是压降先相加再乘力面积（`pressure_drop_sum`，默认），
  与旧基准逐点相同（6.84%）；把槽道压力积分当第二个力相加会重复计数，小直径 A/B/D 明显恶化，
  两个错误实验口径已从模型目录移除。详见
  [`汇报/阻尼力两部分叠加核查.md`](汇报/阻尼力两部分叠加核查.md)。
* **开阀压力判据（实验项，默认 0）**：`opening_pressure_MPa` 从阀片结构载荷中扣除座面
  预紧，总阻尼力仍按完整压差计算；默认 0 与旧结果一致。论文 30 点扫描显示开阀压力
  0→0.30 MPa 时 MAPE 从 6.84% 单调升至 35.20%，因此不进入生产默认，只作为闭合分支/
  座面预紧模型入口。详见 [`汇报/开阀压力判据实验.md`](汇报/开阀压力判据实验.md)。
* **模型接口与实验台（v1.3）**：`FlowSolver/model_registry.py` 统一登记
  load/flow/force/kernel 四类模型，`GET /api/models` 输出目录、参数与推荐组合；
  Electron 顶栏「模型实验台」可对同一工况并行对比最多 6 个口径，并一键应用所选组合。
  新增模型只需改目录 + 核心 + 测试，UI 自动出现选项。
* 窗口分布载荷（可选，v2）：`iterate.window_load`（后端/桌面端复选框/CLI
  `--window-load`）用平滑周向调制 W(θ)=1+c·cos(Nθ) + N 个高斯射流冲击斑叠加，
  窗间压力与射流均保留（无阶跃、不删除）；nθ 自动 ≥48，并自动做**扇区降维**
  （1/N 扇区 + 旋转周期约束，精确等价）：vK + 窗口分布 183.6→3.0 s/点（≈60×）。
* 阀体设计模式：桌面端「阀体设计」→ 草图（圆/多段线/矩形）→ 标注角色
  （活塞外圆/杆孔/窗口/夹持圆/阀片外圆）→ 自动识别直径、窗口弧长/径向宽度/中心半径/N
  → 一键写回输入框；带"还需要画什么"引导提示（`desktop/renderer/design.js`）。
* 阀体设计：Flow Studio 顶栏「阀体设计」→ 草图（绘制/标注/自动识别，支持从当前参数生成、
  撤销/重做、缩放）与**工程图**（半剖 CAD：剖面线、尺寸、标题栏，可导出 SVG/PNG）。
* 避震项目管理：项目文件含项目信息 + **多套阀片组/限流孔方案**，可切换对比；
  读取时自动填回工况并读取 `reserved` 预留字段，未知字段原样保留（示例见
  `FlowSolver/projects/示例-前减震.json`）。
* 端到端演示：`FlowSolver/backend /api/iterate` 调用 DeflectionSolver 的分层模型，
  默认 3 片堆叠、v=0.15 m/s 迭代收敛，F ≈ 193.5 N（第 1 片贴活塞、油压作用其底面）；Electron 冒烟
  `npm run smoke` / `smoke:iterate` / `smoke:curve` / `smoke:rod` /
  `smoke:optimize` 均通过。
* **目标曲线反推**：Flow Studio「目标反推」模式与
  `ShimTuner/optimize_curve.py` 支持单向 v–F、离散阀片库、增删/重排/换尺寸，
  使用线性筛选、完整目标重排和 vK/窗口载荷复核。后台任务
  `POST /api/optimize` 可轮询进度并取消，结果为 Pareto 候选而非单一黑盒答案。
  典型轴对称工况可使用 1D 快路径筛选并由 2D 16×12 vK 终验；并行默认关闭，
  用户可显式选择 Auto/2/4/6 个工作进程，缓存只存在于当前后端进程。
  6 点 vK 平衡模式在当前开发机上从约 196 s 降至冷缓存并行中位 `28.70 s`；
  快路径与冻结 2D 参考的最大力差实测 `≤0.65%`，最终结果仍由 2D 复核。
  当前 v1 只优化现有模型中的层序、外径和厚度；crossover、预载/float
  和连续有效流量面积尚未建模。
