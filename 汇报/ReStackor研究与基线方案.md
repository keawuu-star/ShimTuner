# ReStackor 研究与基线标定方案

> 目标：研究 ReStackor 的实现方法，把 ReStackor 作为独立基线，用于校准 FlowSolver 的精度和效率。
> 范围：仅讨论 ReStackor 本体、输入/输出映射、授权限制与可执行的标定路线；不把缩放 demo 结果当作论文基线。
> 相关文件：[`restackor_adapter.py`](../FlowSolver/restackor_adapter.py)、[`用户手册`](../ReStackor/User_Manual/Shim_ReStackor_User_manual.pdf)、[`demo 参考算例`](../paper_analysis/restackor_demo/)、[`对齐跟踪`](../RESTACKOR_ALIGNMENT.md)。

## 1. 结论先行

1. **ReStackor 本体是可用的**：`ReStackor/Code/restackor.exe`（v0.93.3e）读取 `Stack.in`，输出 `restackor.csv` / `stack.out`，包含 Fstack、Fshaft、压力、流通面积、开阀升程等，正好可作为 FlowSolver 的外部基线。
2. **当前安装是 demo 限制版**：最大 shim 直径 10 mm、最大 valve 直径 11 mm、最多 10 片 shim；论文 Abs1/Abs2 的 45/40 mm 阀体、38/34 mm 阀片无法直接运行。重新解压 `D:\Desktop\ReStackor.zip` 并安装也不会解除该限制；`restackor.lic` 里写的是 `Demo ReStackor`。
3. **demo 几何缩放到 10 mm 不可信**：我试过 `s=0.238` 的相似缩放，ReStackor 能跑，但 Fshaft/Fstack 与按 `s²` 反算的论文值差 3 倍以上，且对 clamp washer/nut、Hdeck、seat 宽度极敏感；不能拿它标定论文模型。
4. **因此当前阻塞是授权，不是算法**：要得到有意义的 ReStackor 基线，必须先恢复**完整授权/20 次完整试用**，或者购买 pro license。没有完整几何，ReStackor 只能用于研究输入/输出格式和算法对照。
5. 已先落地一个**独立适配器** `FlowSolver/restackor_adapter.py`：生成与手册完全一致的 `Stack.in`（包括最后两行 clamp washer/nut 的规则）、解析 `restackor.csv` / `stack.out` 到 SI 单位，并用官方 demo 算例做了回归测试。这样一旦授权恢复，可以直接跑基线，不需要再改输入格式。

## 2. ReStackor 本体的实现结构

根据手册和输入/输出文件，ReStackor 的计算链可以拆成五层：

| 层 | ReStackor 输入/机制 | 输出/用途 |
|---|---|---|
| 阀口几何 | `Rport, Dport, Wport, Nport, Hdeck`；`Dvalve` 是减震器筒内径，`Wseat` 是阀口座宽 | 计算端口面积、座面泄漏、开阀后的流通面积 |
| 阀片结构 | `STACK CONFIGURATION` 最多 48 片 + 最后两行 clamp washer/nut；`Did` 为阀片内径；`Fmax` 为施加到阀片的最大流体作用力 | 用梁/板模型算阀片挠度、边缘升程、接触/限位 |
| 流动/压力 | 阀口面积、升程、泄漏 `Dleak`、针阀 `Nclick`、旁通 `Dbleed` | 由流量反算压差，迭代到流量-压力-升程自洽 |
| 腔室/空化 | mid-valve 模式有压缩腔/回弹腔/气室压力、 `Pr=Pc−dPmv`、空化判据 | 输出 Fshaft；空化时修正油液面积/力 |
| 输出 | `Uwhl, Uwo, Uclsd, Gv, Fstack, Fshaft, Pressure, A.wo, A.clsd, Yport...` | F-v 曲线、内部状态，用于与 FlowSolver 对照 |

手册明确的两条容易踩坑的规则：

- **STACK CONFIGURATION 的最后两行不是阀片**，而是 clamp washer 和 nut 的直径/厚度；只写阀片会导致“stack force=0”之类的假结果。
- **F.max 是计算扫描上限**，不是 clamp 预紧力；应设得略高于最大轴速下的 `Fstack`，否则程序会内部重置/迭代，输出不可信。

## 3. 当前授权状态（为什么不能直接跑论文几何）

安装目录 `C:\ReStackor` 的 `Work_Dir/restackor.lic` 为：

```text
Demo ReStackor  v.0.93.3e
...
```

用论文 Abs1 几何直接运行 `restackor.exe` 时，输出：

```text
DEMO MODE ONLY ALLOWS 10mm SHIMS
  In demo mode the maximum shim diameter is 10 mm
  and the maximum valve diameter is 11 mm.
  Stacks are limited to ten shims.
```

`D:\Desktop\ReStackor.zip` 是安装包，不包含 pro license；重新解压到 `C:\ReStackor` 仍会生成 demo license，不会自动恢复 20 次完整试用。要做论文基线，需要：

- 恢复原来的**完整试用/正式 license**（用户手册的安装步骤 + 有效 Code Key），或
- 购买 pro license 后，在 `C:\ReStackor\Work_Dir\restackor.lic` 中激活。

在此之前，我不会把 demo 缩放结果写进论文验证表，也不会用它反向标定 FlowSolver。

## 4. 与 FlowSolver 的关键差异

| 方面 | ReStackor | FlowSolver 现状 | 影响 |
|---|---|---|---|
| 阀片结构 | 完整梁/板 stack，含 clamp washer/nut 柔度、ring shim、HSC/check spring | 分层 Mindlin 板 + penalty 接触；clamp 近似刚性 | 高载荷下 ReStackor 的 clamp/nut 柔度会降低刚度，FlowSolver 可能偏硬 |
| 阀口面积 | 由 `Rport/Dport/Wport/Nport/Wseat` 组合，开阀后按升程算 | 最小法向候选面积、3 窗口扇区、整圈外缘等模型可切换 | 几何映射不是一对一，必须统一“有效流通面积”定义 |
| 力 | `Fshaft` 综合 base/mid、腔室压力、空化；`Fstack` 是流体对阀片力 | `F_damper=Δp·A_eff`，或 `paper_chambers` 分项 | 直接比较 F 前必须统一力面/腔室假设 |
| 腔室/空化 | mid-valve 有 Pc/Pr/气室、空化修正 | `paper_chambers` 质量less 近似，空化仅告警 | 低/高速拐点、回弹段可能差 |
| 泄漏/针阀 | `Dleak`、`Nclick`、`Dbleed` 并联系数 | 层流泄漏、clicker 面积、旁通孔已有接口 | 参数含义需逐项核对 |
| 数值 | 内部按 Fstack 扫描 + 流量/力平衡迭代 | FSI 分层求解 + 固定点耦合 | 两者收敛路径不同，需在相同 v 点比较 |

## 5. 已交付的适配器

`FlowSolver/restackor_adapter.py` 提供：

- `RestackorCase`：用 mm/kgf/m/s/°C 描述一个 case，字段与 `Stack.in` 对齐；
- `build_stack_in()` / `write_stack_in()`：输出 ASCII `Stack.in`，自动处理 clamp/nut 和 `-1,-1,-1` 终止行；
- `parse_restackor_csv()`：把 `restackor.csv` 解析成 `RestackorPoint`，力转 N、压力转 Pa、流量转 m³/s；
- `parse_stack_out()`：解析人类可读的 `stack.out` 作为 fallback；
- `demo_sample_case()`：官方 demo 小算例，用于回归。

测试：`FlowSolver/tests/test_restackor_adapter.py`（5 项，含 clamp/nut 规则、非法几何、demo CSV 解析、stack.out 解析）；官方 demo 参考文件归档在 `paper_analysis/restackor_demo/`。

## 6. 基线标定路线

### P0：恢复授权并冻结基线环境

1. 在 `C:\ReStackor` 重新安装/激活完整 license，记录 exe 版本、license 类型、User Key。
2. 固定 `Work_Dir` 的 `Stack.in`、`restackor.csv`、`stack.out` 模板；每次运行前备份。
3. 设 `Fmax` 为预估峰值的 1.2 倍，`Uwheel` 覆盖 0.05–0.4 m/s；避免内部重置。

### P1：把 6 个论文工况映射为 ReStackor 输入

| FlowSolver 字段 | ReStackor | 说明 |
|---|---|---|
| `D_piston` | `Dvalve` | ReStackor 的 valve body 内径，不是 clamp 直径 |
| `d_rod` | `Drod` | 直接 |
| `n_ports` | `Nport` | 论文 Abs1/2 用 3 个窗口 |
| `port_radial_mm` | `Dport` | 径向宽度 |
| 窗口周向弧长 | `Wport` | 按中心半径弧长换算 |
| `port_radius_mm` | `Rport` | 窗口中心半径 |
| `h_deck` | `Hdeck` | 需统一“deck 间隙”的定义 |
| 阀片外径/厚度 | 前 N 行 `Diameter, Thickness` | 顺序从 clamp 向外 |
| 阀片内径 | `Did` | 论文的 clamp 半径不等于 shim 内径，需实测/假设 |
| clamp washer/nut | 最后两行 | 必须给实际尺寸；没有时用等效刚度假设并记录 |
| `Dbleed` | `Dbleed` | 常通孔等效直径 |
| `Nclick` | `Nclick` | closed=0，open=30（按论文 2 mm 全开） |

缺失几何（`Wseat`、`Did`、clamp/nut 厚度、Hdeck）不能从论文表格直接得到，必须列为**标定自由量**，并给出边界；不能用它们单独拟合 30 点。

### P1.5：执行层与 demo 端到端校验

新增 [`FlowSolver/restackor_baseline.py`](../FlowSolver/restackor_baseline.py)：

- `--check`：读取 `C:\ReStackor\Work_Dir\restackor.lic`，报告 `demo/present/header` 与 exe 路径；
- `--demo`：用官方 demo 小算例走完整链路（写 `Stack.in` → 调用 exe → 解析 `restackor.csv`/`stack.out` → SI）；
- `run_case()` 默认写 `C:\ReStackor\Work_Dir\Stack.in`，调用前备份、调用后恢复原输入/输出；这是实测发现的关键点——ReStackor 读取的是固定 C 盘工作目录，不是进程 cwd；
- demo 运行成功，输出 `Fshaft≈14.36 N @ u=0`、`≈28.96 N @ u=0.51 m/s`，证明 adapter 的输入格式/输出单位链路可用；但 demo 仍不能跑论文 38/45 mm 几何。

因此当前不是“适配器没做完”，而是**被 license 的几何上限挡住**；恢复授权后可直接从 P2 开始。

### P2：跑 ReStackor 基线

- 对 Abs1 压缩闭/开、Abs1 回弹闭/开、Abs2 压缩/回弹共 6 个 case，在 0.05/0.10/0.20/0.30/0.40 m/s 运行；
- 保存 `Fshaft(v)`、`Fstack(v)`、`Pressure(v)`、`A.wo(v)`、`Yport(v)`；
- 与 FlowSolver 当前 `paper_chambers`、`legacy` 输出逐点对比，做误差分解（力面、面积、升程、压力）。

### P3：以 ReStackor 为基线校准，再用论文做外部验证

- **校准目标**：先让 FlowSolver 复现 ReStackor 的 F-v 和内部量；这一步是“实现正确性”校准。
- **验证目标**：再用论文实验数据评估；论文数据不参与 ReStackor 基线拟合。
- 参数分两级：全局物理参数（油液、Cd、deck）与 case 几何参数（Wseat、Did、clamp/nut）；后者要有边界/正则，避免过拟合。
- 目标：ReStackor 基线 MAPE ≤5%，论文外部验证 ≤10%；若达不到，优先检查力面/腔室而不是继续加自由参数。

### P4：效率

- 记录 ReStackor 单点耗时作为参考；FlowSolver 已有 12×8/24×12 分层网格与 warm start，保持 12×8 标定、24×12 复核的流程。
- 用 ReStackor 的敏感性结果决定哪些参数需要高保真、哪些可以固定，减少 FlowSolver 的优化维度。
- 不在 demo 缩放下做性能结论。

## 7. 当前阻塞与下一步

**阻塞**：ReStackor 完整几何需要 pro/完整试用 license；当前 demo 只能跑 ≤10 mm 阀片/≤11 mm 阀体，论文几何无法运行。

**下一步（授权恢复后）**：

1. 用 `RestackorCase` 生成 Abs1 压缩闭的第一个 `Stack.in`，先跑 5 个速度点，核对 `Fshaft/Fstack/Pressure` 量级和符号；
2. 把 6 个 case 的 `Stack.in` 和输出归档到 `paper_analysis/restackor/`；
3. 写 `compare_restackor.py` 输出 ReStackor vs FlowSolver 的 F-v 表和误差分解；
4. 按 P3 完成校准，再更新 `RESTACKOR_ALIGNMENT.md` 和论文验证报告。

> 注：本文只记录可复现的事实；demo 缩放实验的异常输出不作为基线结论。授权恢复后，第一步应先用官方 demo 小算例确认适配器与 ReStackor 本体的输入/输出一致，再跑论文几何。

## 8. 2026-12-07 新试用包核查与力面口径试验（追加）

### 8.1 `ReStackor.zip` 仍然是 demo 包

用户新增了项目内 `D:\Desktop\shim stacker\ReStackor.zip`（15.3 MB，2026-01-18），并说明这是完整试用安装包。实际核查：

- 解压后 `ReStackor/Code/restackor.exe` 的 SHA256 为 `E715909EEAFF4021...`，与已安装的 `C:\ReStackor\Code\restackor.exe` **完全相同**；
- zip 内 `ReStackor/readme.txt` 第一行明确写 **"ReStackor demo install"**；
- zip 内没有 license/trial token，重新解压到 `C:\ReStackor` 只会生成 demo license（230 B）；
- 因此该包不是 20 次完整试用版，仍受 demo 几何限制（shim ≤10 mm、valve ≤11 mm），无法直接跑论文 38/45 mm 几何。

结论：恢复 ReStackor 论文基线仍需要**真正的试用/正式安装包或有效 license**；当前 zip 不能解决授权问题。用户在 m07274 指出 ReStackor 精度接近实测、可作为小直径测试数据，这个方向可行，但应使用**真实小直径 ReStackor 结果**，不能用 demo 缩放反推。

### 8.2 力面口径试验：A_eff 与 A_p

按 `RESTACKOR_SHIM_DAMPING_MODEL.md` 的中阀规范：
`Q_m=(A_p−A_r)U`、`F_m=(A_p−A_r)Δp`，即力面应为有效环面积 `A_eff`。据此临时把 `paper_chambers` 的压缩力面从 `A_p` 改为 `A_eff` 并重标定（12×8，冷启动）：

| 力面 | 训练 MAPE | 留出 MAPE | 全 30 点 MAPE | RMSE |
|---|---:|---:|---:|---:|
| 原 `A_p`（论文拟合） | 6.47% | 7.48% | **6.84%** | 99.5 N |
| 新 `A_eff`（ReStackor 口径） | — | 7.78% | 8.26% | 113.6 N |

`A_eff` 口径在 Abs1 压缩闭工况明显低估（MAPE 21.8%），说明单中阀模型缺少 base valve/回弹腔压力项；论文实验的 `F` 不是单纯 `F_m`，直接换力面会破坏总力平衡。因此该改动已回退，当前论文验证仍用 `A_p` 口径；ReStackor 的 `F_m/F_b` 分解应等腔室网络（p1/p2/p3、base valve）实现后再接入，而不是单独改一个面积乘子。

### 8.3 下一步

1. 请提供**能生成 20 次试用或正式 license 的安装包/激活方式**（或一台已激活机器的 `C:\ReStackor` 与 license）；仅有 demo zip 无法得到论文几何基线。
2. 若先做小直径对照：选一个真实小直径减振器几何（不是 demo 缩放），用 ReStackor 输出 `Fshaft/Fstack/Pressure/A.wo`，再用 FlowSolver 同几何对比；适配器与执行层已就绪。
3. 在得到 ReStackor 基线前，继续用 ReStackor 文档校准 FlowSolver 的端口有效面积、腔室/力分解，不再用论文数据拟合 ReStackor 的中间量。

### 8.4 2026-12-07 按“删除后重装”执行的结果

按用户要求删除了 `C:\ReStackor` 与项目内 `ReStackor/`，用 `ReStackor.zip` 重新解压、复制到 `C:\ReStackor`，并补齐 zip 缺失的 `Work_Dir/Mid_Valve/cav.in`，再运行官方 demo：

- 首次运行仍自动生成 230 B license，首行为 **`Demo ReStackor  v.0.93.3e`**；
- demo 可以运行其自带小算例，但仍是 demo 几何限制（shim ≤10 mm、valve ≤11 mm）；
- 因此“删除后重装”没有恢复 20 次试用；需要真正的 trial/pro 安装器或有效授权码。

结论：`ReStackor.zip` 是 demo 安装包，不是完整试用包；当前无法用 ReStackor 跑论文 45 mm 基线。后续小直径对照仍需真实小几何或正式授权。

