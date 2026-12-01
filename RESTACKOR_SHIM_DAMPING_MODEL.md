# ReStackor 阀片阻尼力建模方法与工程标准

> 文档版本：1.0  
> 整理日期：2026-12-01  
> 适用对象：ReStackor v0.93.3e 的基础阀、压缩中阀、回弹中阀及组合阀分析  
> 文档状态：可迁移工程说明，用于仿真实现、算法评审、模型验证和数据交换

## 目录

0. 文档目的
1. 标记约定
2. 核心结论
3. 符号与单位
4. 模型适用条件
5. 推荐系统结构
6. 规范化输入模型
7. 理论模型
8. 标准求解流程
9. 数值标准
10. 输出数据标准
11. 验证与验收标准
12. 标定规范
13. 常见实现错误
14. 项目迁移清单
15. 分级实现建议
16. 数据交换建议
17. 参考来源
18. 文档维护与版本控制

## 0. 文档目的

本文把 ReStackor 阀片阻尼力计算中的理论、实现结构和工程约束整理为一套可独立迁移的方法。

目标是让另一个项目在没有 ReStackor 原始源码的情况下，仍能：

1. 正确理解 `阀片挠度 -> 流通面积 -> 流量/压差 -> 阻尼力` 的计算链路。
2. 建立等价或近似的数值模型。
3. 使用统一的输入、输出、单位和验收标准。
4. 区分公开事实、物理推导和项目自定义标准。
5. 独立完成代码评审、网格收敛检查和台架数据验证。

本文覆盖：

- 阀片叠层结构有限元；
- 接触、crossover、预载和摩擦；
- 阀口几何与最小法向流通面积；
- clicker、leak jet、float、入口、喉口和出口损失；
- 基础阀与中阀的流量和阻尼力换算；
- 多阀腔室压力与空化修正；
- 数值求解、收敛判据、验证和项目迁移要求。

本文不包含：

- ReStackor 的原始 Fortran 源码；
- 未公开的损失系数、材料常数、空化状态方程和收敛容差；
- 减震器弹簧、轮胎、车架和悬架运动响应的完整动力学；
- 阀片屈服、疲劳和长期磨损分析；
- 对 ReStackor 结果进行逐位复刻的承诺。

## 1. 标记约定

为避免把商业实现细节误当成公开公式，本文使用以下标记：

| 标记 | 含义 |
|---|---|
| **事实** | 可由 ReStackor 公开资料、用户手册、示例工作簿或程序输出直接确认 |
| **推导** | 根据守恒关系、量纲和示例数据推导，并用算例校验 |
| **标准** | 为便于项目间迁移而建议采用的工程规范，不是 ReStackor 厂商公开承诺 |
| **待标定** | 需要台架试验或更完整资料才能确定的系数或修正项 |

## 2. 核心结论

ReStackor 不是直接用一个“阀片刚度系数”计算阻尼，而是求解一个准稳态流固耦合问题：

```text
减震器杆速
    -> 被迫通过的体积流量
    -> 阀片、clicker、leak jet 和 float 的并联流量分配
    -> 阀片两侧压差
    -> 压差使阀片弯曲并改变流通面积
    -> 更新流量分配和压差
    -> 迭代至流量、压力和结构力平衡
    -> 由有效活塞/杆面积换算轴向阻尼力
```

最重要的两个工程判断是：

1. **决定阀片高速流量的是弯曲后的最小法向流通面积，不是简单的阀口边缘升程乘周长。**
2. **`Fstack` 是作用在阀片上的局部流体力；`Fshaft` 才是减震器轴向阻尼力。二者不能混用。**

## 3. 符号与单位

推荐所有计算核心使用 SI 单位，只在输入输出适配层处理 ReStackor 或用户界面的单位。

| 符号 | 含义 | SI 单位 |
|---|---|---|
| `D_r`, `A_r` | 活塞杆直径、面积 | m, m² |
| `D_p`, `A_p` | 活塞或阀面直径、面积 | m, m² |
| `U` | 活塞杆相对缸筒速度 | m/s |
| `Q` | 体积流量 | m³/s |
| `p` | 压力 | Pa |
| `P_c` | 压缩腔压力 | Pa |
| `P_r` | 回弹腔压力 | Pa |
| `P_res` | 油液储罐或储油腔压力 | Pa |
| `Δp` | 某条阀路或支路的压差 | Pa |
| `q` | 阀片结构位移自由度向量 | m, rad |
| `K` | 结构切线刚度矩阵 | N/m、N/rad 等 |
| `F_stack` | 流体压力对阀片面的合力 | N |
| `F_shaft` | 减震器轴向阻尼力 | N |
| `A_eff` | 阀片开启后的有效流通面积 | m² |
| `ρ` | 油液密度 | kg/m³ |
| `μ` | 油液动力黏度 | Pa·s |
| `ν` | 油液运动黏度 | m²/s |
| `Re` | Reynolds 数 | 1 |
| `C` | 割线阻尼系数，`C = F_shaft / U` | N·s/m |

### 3.1 推荐坐标和符号标准

- **标准：** 压缩行程取杆速为正，回弹行程取杆速为正，行程方向由 `stroke_direction` 明确表示。
- **标准：** 不使用“正速度为压缩、负速度为回弹”的隐式约定。
- **标准：** `Δp` 定义为高压侧减低压侧。
- **标准：** `F_shaft` 报告为所选行程方向上的阻力大小；与运动方向相反的最终符号由调用层统一施加。
- **标准：** 所有角度使用 rad；用户界面可以显示 degree。
- **标准：** 输入文件中显式包含 `unit_system`，禁止依赖屏幕字段单位猜测。

## 4. 模型适用条件

### 4.1 基本假设

- **事实：** ReStackor 的基础阻尼曲线按不同杆速计算，主要输出为杆速与阻尼力的对应关系。
- **标准：** 将核心流体计算视为准稳态：每个杆速点求解流量、压差和阀片静力平衡。
- **标准：** 默认油液不可压缩；高压下密度变化作为可校准修正项。
- **标准：** 阀片使用线弹性材料；几何大变形、接触和边界变化使整体响应非线性。
- **标准：** 阀片运动的惯性力默认忽略，除非项目明确增加瞬态阀片动力学。
- **标准：** 流动方向决定入口、转弯和出口损失；压缩与回弹必须分别建模。
- **标准：** 浮动阀片、ring shim 预载和 HSC/check spring 通过结构载荷或接触边界参与平衡。

### 4.2 不适用或需要扩展的情况

- 入座冲击、阀片颤振和明显高频振荡；
- 需要解析油液压力波传播的三维瞬态问题；
- 阀片塑性变形、裂纹、疲劳或热变形；
- 油液夹气比例剧烈变化且没有空化状态模型；
- 同一模型同时覆盖明显不同的油液、温度和阀片材料而不重新标定。

## 5. 推荐系统结构

```text
输入适配层
  - JSON/CSV/表格字段
  - 单位转换
  - 几何与叠片校验
        |
        v
数值核心
  - 阀片柱坐标/周期性扇形 FEA
  - 接触与预载
  - 最小流通面积
  - 液压网络
  - 流固耦合迭代
        |
        v
结果层
  - 阀片挠度场
  - 流通面积
  - 压差和流量分配
  - 轴向阻尼力
  - 阻尼系数
  - 空化和收敛状态
        |
        v
验证与标定层
  - 单元测试
  - 网格收敛
  - Dyno 数据
  - 阀片刚度测量
```

**标准：** 数值核心不得硬编码 ReStackor 的 `C:\ReStackor\...` 路径。文件路径由配置、环境变量或命令行参数注入。

**标准：** 输入适配层、数值核心和结果输出层应分离，以便将 ReStackor 表格格式替换为 JSON/CSV。

## 6. 规范化输入模型

建议使用 `schema_version` 固定数据格式。以下是最小输入集合。

### 6.1 几何和工况

| 规范字段 | ReStackor 对应字段 | 含义 |
|---|---|---|
| `rod_diameter` | `D.rod` | 活塞杆直径 |
| `valve_diameter` | `D.valve` | 活塞或阀面直径 |
| `seat_width` | `w.seat` | 座面宽度 |
| `stroke_direction` | `Vspec` | `BVc`、`MVc` 或 `MVr` |
| `port_inner_radius` | `r.port` | 压力作用内半径 |
| `port_radial_length` | `d.port` | 阀口径向长度 |
| `port_width` | `w.port` | 阀口周向宽度或座面长度 |
| `port_count` | `N.port` | 阀口数量 |
| `deck_height` | `h.deck` | 阀口入口 deck 高度 |
| `leak_jet` | `d.leak` | 漏孔或 leak jet 参数 |
| `throat_diameter` | `d.thrt` | 阀口喉部最小有效直径 |
| `throat_count` | `N.thrt` | 喉部数量 |
| `clicker_position` | `n.click` | clicker 开度 |
| `max_stack_force` | `F.stack` | 阀片力扫描上限 |
| `max_shaft_speed` | `u.wheel` | 最大减震器杆速 |

### 6.2 阀片列表

每片阀片至少需要：

| 字段 | 含义 |
|---|---|
| `count` | 相同阀片数量 |
| `outer_diameter` | 外径 |
| `inner_diameter` | 内径 |
| `thickness` | 厚度 |
| `kind` | `solid`、`ring`、`centering`、`clamp`、`nut` 等 |
| `preload` | 可选预载 |
| `order` | 从阀面开始的叠层顺序 |

必须显式记录 clamp washer 和 nut。忽略其弹性会使高载荷下 `Yport` 和阻尼力出现明显偏差。

### 6.3 油液和压力系统

| 字段 | 含义 |
|---|---|
| `oil_temperature` | 计算温度 |
| `kinematic_viscosity_40c` | 40 ℃ 运动黏度 |
| `kinematic_viscosity_100c` | 100 ℃ 运动黏度 |
| `specific_gravity` | 参考温度比重 |
| `density_reference_temperature` | 比重参考温度 |
| `dissolved_gas_ostwald` | 溶解气体 Ostwald 系数 |
| `reservoir_pressure` | 储油腔或气囊压力 |
| `chamber_geometry` | 缸筒、杆、ICS、bladder 或 fork 油面参数 |
| `temperature_rise` | 可选温升修正 |

### 6.4 推荐 JSON 骨架

```json
{
  "schema_version": "1.0",
  "model": "restackor-compatible-multiphysics",
  "unit_system": "SI",
  "stroke_direction": "base_compression",
  "geometry": {
    "rod_diameter": 0.016,
    "valve_diameter": 0.050,
    "port_inner_radius": 0.0105,
    "port_radial_length": 0.0112,
    "port_width": 0.0175,
    "port_count": 4,
    "deck_height": 0.003,
    "leak_jet": 0.0,
    "throat_diameter": 0.0079,
    "throat_count": 4
  },
  "clicker": {
    "position": 0.0,
    "max_position": 20.0
  },
  "shim_stack": [
    {
      "count": 6,
      "outer_diameter": 0.044,
      "inner_diameter": 0.012,
      "thickness": 0.00025,
      "kind": "solid"
    }
  ],
  "oil": {
    "temperature_c": 40.0,
    "kinematic_viscosity_40c": 0.00002,
    "kinematic_viscosity_100c": 0.000007,
    "specific_gravity": 0.87,
    "reference_temperature_c": 15.0
  },
  "solver": {
    "relative_structural_tolerance": 1e-8,
    "relative_flow_tolerance": 1e-6,
    "max_nonlinear_iterations": 60
  },
  "operating_points": {
    "shaft_speed_min": 0.001,
    "shaft_speed_max": 5.0,
    "count": 40
  }
}
```

## 7. 理论模型

### 7.1 杆速决定总流量

**事实：** 对基础阀或压缩调节器，活塞杆进入缸体排开的体积形成基础阀流量：

```math
Q_b = A_r U
```

**事实：** 对中阀，活塞扫掠面积减活塞杆面积形成主活塞流量：

```math
Q_m = (A_p - A_r) U
```

其中：

```math
A_r = \frac{\pi D_r^2}{4}
```

```math
A_p = \frac{\pi D_p^2}{4}
```

在不可压缩、未空化条件下，总流量由几何和杆速直接给定，不随压差独立变化。

### 7.2 阀片结构平衡

阀片可以由柱坐标板单元、轴对称环单元或周期性扇形单元离散。复杂阀口和非轴对称弯曲需要至少保留周向扇区。

推荐将离散后的结构平衡写成：

```math
R_q(q,p)
=
K_c(q)q
-
F_{fluid}(p,q)
-
F_{contact}(q)
-
F_{spring}(q)
=
0
```

其中：

- `K_c` 是当前接触集合下的切线刚度矩阵；
- `F_fluid` 是阀口压力对弯曲阀片面的投影载荷；
- `F_contact` 是阀片之间、阀片和 clamp/nut 之间的接触力；
- `F_spring` 覆盖 ring shim 预载、HSC 弹簧、check spring 和 float 边界。

单元弯曲刚度应依据材料弹性模量、厚度和中性轴计算。近似薄片梁单元可写为：

```math
M = E I \kappa
```

其中 `I` 必须按单元宽度和真实厚度计算，不能用一个全局“shim factor”代替。

### 7.3 接触和间隙约束

对上下相邻阀片 `i`、`i+1`，定义有符号法向间隙：

```math
g_i(r,\theta)
=
y_i(r,\theta)
-
y_{i+1}(r,\theta)
-
\delta_i(r,\theta)
```

接触必须满足非穿透和压缩互补条件：

```math
g_i \ge 0
```

```math
\lambda_i \ge 0
```

```math
\lambda_i g_i = 0
```

其中 `λ_i` 是接触压力或接触约束乘子。

实现必须允许：

- crossover 间隙在低压下打开；
- 载荷增加后接触闭合；
- face shim 与 clamp washer 接触；
- 接触集合变化导致刚度矩阵和流通面积改变；
- 接触闭合后不能继续穿透或产生负间隙。

**标准：** 每次接触状态发生变化后，必须重新组装或重新更新结构矩阵，并继续迭代到活动接触集合稳定。

### 7.4 阀口载荷

阀口载荷至少由以下几何量决定：

- 压力作用面积；
- 压力中心；
- 阀口周边泄漏长度；
- 径向、侧向和向内 spill 路径；
- 阀片弯曲后的局部法向间隙。

公开资料给出的主要输入为 `r.port`、`d.port`、`w.port` 和 `N.port`。这三个尺寸同时影响压力作用面积、力矩、阀口 perimeter 和后续流量面积，不能只把它们当作“开孔面积”。

**标准：** 压力载荷必须在当前弯曲表面上积分，不应始终投影到未变形的水平平面。

### 7.5 有效流通面积

不建议使用：

```text
A_flow = Yport * perimeter
```

作为唯一的流动面积模型。阀片弯曲后，最小间隙可能位于一条向阀口内部倾斜并随曲率移动的法向平面上。

推荐定义为所有候选流动截面中的最小有效面积：

```math
A_{eff}
=
\min_s
\int_{\Gamma_s}
\max[h_n(s),0]\,ds
```

其中：

- `s` 遍历径向、周向、侧向和向内 spill 的候选截面；
- `h_n` 是沿截面法向的局部有效间隙；
- 多个相同阀口按 `N.port` 累加；
- clicker、leak jet 和 float 作为独立并联面积或独立阻力支路处理。

ReStackor 输出字段可对应为：

| 字段 | 含义 |
|---|---|
| `Yport` | 阀口外缘升程，不是最终阻尼力的直接输入 |
| `A.clsd` | clicker 关闭时的叠片相关流通面积 |
| `A.clk` | 当前 clicker 位置的总流通面积 |
| `A.wo` | clicker 全开时的总流通面积 |

在这些字段中，clicker 面积与叠片面积通常按并联路径处理。项目实现应保存分项面积，不能只保存一个总和。

### 7.6 液压网络

每条液压支路可能包含多个串联损失元件，多条支路在阀口上游和下游之间并联：

```text
总扫掠流量 = 阀片支路 + clicker 支路 + leak 支路 + float 支路 + 其它旁通
```

推荐写成：

```math
Q_{sweep}(U)
=
Q_{stack}
+
\sum_j Q_{bleed,j}
+
\sum_k Q_{leak,k}
+
\sum_m Q_{float,m}
+
Q_{other}
```

更一般的多节点网络应满足每个节点的质量守恒：

```math
\sum_{j \in connected(i)}
s_{ij} Q_{ij}
=
S_i
```

其中 `s_ij` 表示流入或流出符号，`S_i` 是体积源项。

对单条支路：

```math
\Delta p_{path}
=
\sum_e \Delta p_e
```

典型损失包括：

```math
\Delta p_{inertial}
=
K(Re,\ geometry)
\frac{\rho Q^2}{2A^2}
```

```math
\Delta p_{viscous,slit}
\approx
\frac{12\mu L Q}{b h^3}
```

```math
\Delta p_{viscous,duct}
\approx
\frac{128\mu L Q}{\pi D^4}
```

真实模型还必须考虑：

- 入口收缩；
- 针阀喉口；
- 高流速黏性剪切；
- 下游压力恢复；
- 针尖和出口突扩；
- 沿程摩擦；
- 90°转弯；
- 阀口 deck 入口面积；
- `d.thrt` 喉口限制；
- 层流、湍流和过渡区；
- 空化后有效流动截面的变化。

**待标定：** ReStackor 的精确损失系数、Reynolds 过渡点和部分校准关系没有公开。上面给出的是通用理论形式，不能宣称为 ReStackor 的完整原始公式。

### 7.7 腔室压力和轴向阻尼力

**事实和推导：** 对基础阀压缩：

```math
P_c = P_{res} + \Delta p_b
```

```math
F_b = A_r \Delta p_b
```

**事实和推导：** 对中阀压缩：

```math
P_r = P_c - \Delta p_m
```

```math
F_m = (A_p - A_r)\Delta p_m
```

非空化条件下，基础阀与中阀同时作用时的总阻尼力：

```math
F_{shaft}
=
F_b + F_m
```

割线阻尼系数：

```math
C_{sec}
=
\frac{F_{shaft}}{U}
```

注意：

- 这里的 `Pressure` 是某个阀路的压差，不是缸内绝对压力。
- 基础阀、中阀和回弹阀使用不同的有效面积与流动方向，不能只交换一个速度符号。
- `F_stack` 和 `F_shaft` 之间没有固定的比例系数；它们由阀口压力面积、spill 几何和活塞扫掠面积分别决定。

### 7.8 油液属性

ReStackor 使用 40 ℃ 和 100 ℃ 黏度、参考温度和比重描述油液。项目实现推荐：

```math
\mu(T) = \rho(T)\nu(T)
```

```math
\nu(T)
=
a_\nu \exp\left(\frac{b_\nu}{T}\right)
```

其中 `T` 使用绝对温度。`a_ν`、`b_ν` 可以由两个黏度点拟合。

密度可先由参考比重计算，再按压力和温度修正。高压油液可压缩性、蒸汽压和温升必须显式版本化。

### 7.9 空化

工程上至少应检查：

```math
P_r < P_{sat}
```

当回弹腔压力低于溶解气体饱和压力时：

- 溶解气体析出；
- 油液液相分数下降；
- 体积模量和流动阻力改变；
- 流量可能在基础阀和中阀之间重新分配；
- 阻尼力可能升高或降低，不能简单乘一个固定衰减系数。

输出应保存：

- 压缩腔压力；
- 回弹腔压力；
- 液相体积分数 `Nr`；
- 储油腔或 bladder 压力；
- 空化标志；
- 是否满足压力平衡。

**待标定：** 精确的油气混合物状态方程和空化修正系数必须由实现方定义并验证。

## 8. 标准求解流程

### 8.1 推荐的未知量

每个运行点至少包含：

```text
q        阀片节点位移
p        各腔室和网络节点压力
Q        各支路流量
A_eff    当前有效流通面积
u        活塞杆速度
```

给定一系列杆速 `U_i`，求解满足结构平衡、流量守恒和压力边界的状态。

### 8.2 与 ReStackor 表格兼容的载荷连续化

**事实：** ReStackor 从零阀片载荷开始，按偏重低速区的对数分布增加 `Fstack`，再生成对应的挠度、面积、压力和阻尼力表。

推荐新实现保留这种连续化方式作为初值路径：

1. 将最大阀片力归一化为 `s in [0,1]`。
2. 使用低载荷加密的非均匀序列生成 `F_stack,k`。
3. 每次使用上一点的位移作为下一点初值。
4. 每个点更新接触状态、面积和液压网络。
5. 将生成的状态表用于目标杆速插值，再对每个目标杆速做一次完整非线性求解。

参考输出通常给出约 40 个阀片力状态。新项目可以把数量做成可配置参数，但低速开阀区必须有足够采样。

### 8.3 建议伪代码

```text
load_and_validate_input()
convert_to_internal_SI()
compute_oil_properties()
build_shim_mesh()
build_hydraulic_topology()

state = initial_state_at_zero_load()
state_table = []

for F_stack_target in nonlinear_low_load_dense_grid:
    q = state.q
    active_contacts = state.active_contacts

    repeat:
        assemble_K(q, active_contacts)
        solve_structural_equilibrium(q, p, F_stack_target)
        solve_hydraulic_network(p, Q, effective_area(q))
        enforce_flow_balance(Q_total(U), Q_paths)
        new_contacts = detect_contacts(q)

        if new_contacts != active_contacts:
            active_contacts = new_contacts
            continue

        if residuals_below_tolerance():
            break

    area = compute_effective_flow_area(q)
    store_state(F_stack_target, q, p, Q, area)
    state = latest_state

for U_target in requested_shaft_speed_grid:
    seed = interpolate_nearest_state(state_table, U_target)
    state = solve_coupled_state(U_target, seed)
    write_result(state)
```

如果项目不按阀片力扫描，也可以直接按杆速求解，但必须有可靠的连续化和多个初值策略。接触和开阀转折处容易出现活动约束切换，不能只使用一次 Newton 迭代。

## 9. 数值标准

下列阈值是**建议项目标准**，不是 ReStackor 厂商公开参数。实际项目可以更严格，但不应无记录地放宽。

### 9.1 非线性收敛

| 检查项 | 推荐阈值 |
|---|---|
| 结构残差 | `||R_q||_2 / max(1, ||F_ext||_2) <= 1e-8` |
| 流量守恒 | `abs(sum(Q) - Q_sweep) / max(1e-12, Q_sweep) <= 1e-6` |
| 压力边界 | `abs(p_boundary - p_target) / max(1, abs(p_target)) <= 1e-8` |
| 接触穿透 | 相对特征厚度小于 `1e-6` |
| 活动接触集合 | 连续两次迭代不变化 |
| 面积变化 | 最后一轮 Newton 的相对变化小于 `1e-7` |
| 非物理压力 | 除空化模型区域外不得出现负绝对压力 |

### 9.2 Newton 求解保护

- 使用位移和压力的缩放变量，避免结构残差与流量残差量级严重不平衡。
- 采用线搜索或信赖域。
- 接触状态变化时不直接接受牛顿步。
- 检测负刚度、奇异矩阵和压差反号。
- 连续失败时缩小载荷步，不得静默外推。
- 结果必须保存迭代次数和退出原因。

### 9.3 网格和离散标准

- 至少进行三次网格加密，最后一次 `Yport` 和 `Fshaft` 变化小于 1%。
- 最小流动间隙附近必须有足够的径向和周向采样。
- 每层阀片的 clamp、nut、ring 和 crossover 都应有明确的节点或约束。
- 周期扇形边界的节点位移和旋转必须满足周期条件。
- 阀片接触候选面必须先建立，不能等发生穿透后再临时截断数据。
- 单元厚度不得小于该材料薄板模型适用范围。

## 10. 输出数据标准

建议使用下列规范字段，而不是直接暴露 ReStackor 表格列名。

| 规范字段 | ReStackor 近似字段 | 说明 |
|---|---|---|
| `stroke_direction` | `BVc`、`MVc`、`MVr` | 行程类型 |
| `shaft_speed` | `U.clk` | 当前 clicker 对应杆速 |
| `shaft_speed_wide_open` | `U.wo` | 同状态、clicker 全开 |
| `shaft_speed_closed` | `U.clsd` | 同状态、clicker 关闭 |
| `pressure_drop` | `Pressure` | 阀路压差 |
| `damping_force` | `Fshaft` | 轴向阻尼力 |
| `damping_coefficient` | `C.clk` | `Fshaft / U` |
| `stack_force` | `Fstack` | 阀片端面流体力 |
| `port_edge_lift` | `Yport` | 阀口边缘升举 |
| `area_closed` | `A.clsd` | clicker 关闭 |
| `area_current` | `A.clk` | 当前 clicker |
| `area_wide_open` | `A.wo` | clicker 全开 |
| `volume_flow` | `Gv` | 总流量 |
| `pressure_compression` | `Pc` | 压缩腔压力 |
| `pressure_rebound` | `Pr` | 回弹腔压力 |
| `pressure_reservoir` | `Pres`、`Pbld`、`Pics` | 由压力系统类型决定 |
| `liquid_fraction` | `Nr` | 液相体积分数 |
| `converged` | 无标准字段 | 布尔标志 |
| `iterations` | 无标准字段 | 迭代次数 |

每个结果点还应记录：

- 单位；
- 模型版本；
- 输入哈希；
- 油液参数来源；
- 标定版本；
- 网格级别；
- 收敛状态；
- 是否发生空化；
- 是否触发外推。

### 10.1 推荐 CSV 列

```text
case_id,stroke_direction,shaft_speed,pressure_drop,damping_force,
damping_coefficient,stack_force,port_edge_lift,area_closed,
area_current,area_wide_open,volume_flow,pressure_compression,
pressure_rebound,pressure_reservoir,liquid_fraction,converged,iterations
```

所有列均使用 SI 单位。显示单位由查看层转换。

## 11. 验证与验收标准

### 11.1 必做单元测试

#### 随附参考算例

原项目 `Excel/ReStackor.xls` 提供了一个可直接迁移的基础阀数值基准：

| 项目 | 参考值 |
|---|---:|
| 行程 | `BVc` |
| 活塞杆直径 | 2.5 mm |
| 杆速 | 29.403092834942 in/s |
| 阀压差 | 28.301922729776 psi |
| 总流量 | 0.219961926136 L/min |
| 阻尼力 | 0.2153366931959 lbf |
| 阻尼系数 | 0.0073236068874 lbf·s/in |

使用杆面积 `A_r = 0.00760856 in²` 检查：

```text
A_r * U * 0.983223 = 0.219962 L/min
A_r * Δp           = 0.215337 lbf
Fshaft / U         = 0.00732361 lbf·s/in
```

新实现的转换常量和面积公式应使这三项在有效数字范围内一致。该类测试不能依赖 FEA 网格，应作为 I/O 和单位层的快速回归测试。

#### 流量面积一致性

给定 `D_r`、`U` 和输出流量 `Gv`，必须满足：

```math
Q = A_r U
```

#### 基础阀力一致性

给定基础阀压差和杆面积，必须满足：

```math
F_b = A_r \Delta p_b
```

#### 中阀力一致性

给定 `P_c`、`P_r`、杆径和阀径，必须满足：

```math
F_m = (A_p - A_r)(P_c - P_r)
```

#### 零载荷连续性

- 杆速趋近零时，基础阀压差和阻尼力趋近同一极限；
- 不允许因为面积除零产生非有限值；
- 初始泄漏和 clicker 面积必须单独建模。

#### 单孔口和单缝基准

- 用单个圆孔或槽缝替换复杂阀片，和标准孔口/黏性缝解析解比较。
- 纯惯性流给出平方关系近似；
- 纯黏性流给出流量和压差近似线性关系；
- 检查 Reynolds 数过渡是否连续。

### 11.2 网格和数值收敛

每个新增阀片几何至少完成：

1. 径向单元加倍；
2. 周向扇区加倍；
3. 载荷步加倍；
4. 收敛阈值收紧 10 倍；
5. 比较 `Yport`、`A_eff`、`Δp` 和 `Fshaft`。

**建议验收：** 最后两级的 `Yport` 和 `Fshaft` 相对变化均小于 1%，且流动状态和接触状态没有改变。

### 11.3 Dyno 验证

台架验证至少覆盖：

- 低速 bleed 区；
- 阀片开启转折区；
- 中等速度阀片弯曲区；
- 高速端口或喉口限制区；
- clicker 至少三个位置；
- 有代表性的一组温度和油液。

建议项目验收指标：

| 指标 | 建议门槛 |
|---|---|
| 归一化 RMSE | 不超过最大实验阻尼力的 10% |
| 峰值误差 | 不超过 15% |
| 开阀转折速度误差 | 不超过实验转折速度的 15% |
| 曲线符号和单调性 | 不允许出现非物理解释的反向跳变 |
| 重复性 | 相同输入和版本结果差异小于 1e-6 相对值 |

以上是**项目建议标准**，不是厂商保证值。

### 11.4 独立结构验证

阻尼力拟合良好并不证明阀片 FEA 正确。推荐分别验证：

1. 固定压差下的阀片挠度和 `Yport`；
2. 固定阀片力下的径向弯曲轮廓；
3. 接触闭合位置和 crossover 转折；
4. 再验证完整流量分配和阻尼力。

有条件的项目应使用 finger press、光学测量或独立有限元软件测量阀片刚度。

## 12. 标定规范

必须把参数区分为：

1. 可直接测量的几何；
2. 油液物性；
3. 材料属性；
4. 流体损失系数；
5. 接触摩擦系数；
6. 台架修正项。

**标准：** 一条整体阻尼力曲线不足以同时标定几何、材料、多个损失系数和空化修正。每次标定应记录：

- 被标定参数；
- 固定参数；
- 数据范围；
- 目标函数；
- 权重；
- 参数上下界；
- 交叉验证集；
- 参数敏感性。

推荐目标函数：

```math
J(\theta)
=
\sum_k w_k
\left[
\frac{F_{sim,k}(\theta)-F_{exp,k}}
{\max(F_{exp,max},F_{floor})}
\right]^2
+
\lambda R(\theta)
```

其中 `R` 是参数正则项，避免让多个不可辨识系数相互抵消。

## 13. 常见实现错误

| 错误 | 后果 |
|---|---|
| 用 `Yport * perimeter` 代替最小流通面积 | 高速阻尼和阀片曲率影响错误 |
| 把 `Fstack` 直接当成 `Fshaft` | 阻尼力量级和标定全部失真 |
| 用固定孔口系数覆盖所有流动范围 | 无法同时拟合低速和高速曲线 |
| 忽略 clamp washer 和 nut 弹性 | 高载荷下升程和阻尼明显偏差 |
| 接触后不允许支点位置变化 | crossover 和面片碰撞结果不连续 |
| 压缩与回弹共用同一损失方向 | 入口、出口和针阀损失错误 |
| 只用一个网格级别验证 | 把离散误差当作模型参数 |
| 用一条 Dyno 曲线同时调太多参数 | 参数不可辨识，换工况失效 |
| 隐藏失败点或静默线性外推 | 结果看似完整但不可审计 |
| 在文件名和路径中绑定 `C:\ReStackor` | 无法跨项目、操作系统和服务器运行 |

## 14. 项目迁移清单

### 14.1 模型层面

- [ ] 明确是基础阀、压缩中阀、回弹中阀还是组合分析。
- [ ] 明确所有压力和速度的方向约定。
- [ ] 把阀片、clamp、nut、ring、crossover 和预载完整录入。
- [ ] 把阀口 deck、throat、leak jet、float 和 clicker 分开建模。
- [ ] 确认阀片面积来自弯曲曲面和最小法向截面。
- [ ] 确认空化和压力平衡状态可观测。

### 14.2 代码层面

- [ ] 输入格式有版本号。
- [ ] 内部计算统一使用 SI。
- [ ] 文件路径和操作系统无硬编码。
- [ ] 求解器输出残差、迭代次数和退出原因。
- [ ] 接触、流量和压力残差分别检查。
- [ ] 数值失败时不返回伪成功结果。
- [ ] 生成结果时可追溯模型、网格和标定版本。

### 14.3 验证层面

- [ ] 完成杆速、流量和杆面积恒等式测试。
- [ ] 完成基础阀和中阀压力面积测试。
- [ ] 完成单孔口和单缝基准测试。
- [ ] 完成网格收敛测试。
- [ ] 完成低速、转折区、高速 Dyno 对比。
- [ ] 至少测试三个 clicker 位置。
- [ ] 至少测试一种空化或接近空化工况。
- [ ] 保存未通过验证的算例，防止参数回归。

## 15. 分级实现建议

### Level 1：等效液压网络

使用经验阀片开启曲线或固定阀片刚度，主要目的是快速获得压差和阻尼力量级。适合参数筛选，不适合替代结构 FEA。

### Level 2：阀片 FEA + 液压网络

实现每层阀片弯曲、接触、面积积分和多支路流量分配。满足正常工程调阀和基础验证。

### Level 3：ReStackor 类完整模型

在 Level 2 上增加：

- 阀片间摩擦；
- clamp/nut 弹性；
- ring shim 和 HSC 弹簧；
- 针阀和入口/出口损失；
- Reynolds 数过渡；
- 溶解气体和空化；
- 温度依赖；
- 多阀腔室质量与体积守恒。

项目间交换算法时，应明确声明的不是“ReStackor 相同”，而是“按本文标准实现的 Level 2/3 模型”。

## 16. 数据交换建议

为了让模型能跨项目、跨语言和跨机器转移，建议同时提供：

```text
model.json           # 几何、阀片、油液、求解器设置
operating_points.csv # 杆速和 clicker 工况
calibration.json     # 标定参数、边界和版本
result.csv           # 规范输出
validation.json      # 测试数据、误差和验收状态
README.md            # 本文或项目专用说明
```

不要只交付一个可执行文件和 Excel 表格。至少应交付：

- 可读输入；
- 可读输出；
- 单位和符号说明；
- 算法版本；
- 已知限制；
- 可重复的验证案例。

## 17. 参考来源

### 17.1 官方公开技术说明

- Shim stack stiffness: <https://restackor.com/physics/shim-stack-stiffness/>
- Fluid dynamics: <https://restackor.com/physics/fluid-dynamics/>
- Flow rate: <https://restackor.com/physics/fluid-dynamics/flow-rate/>
- Flow resistance: <https://restackor.com/physics/fluid-dynamics/flow-resistance/>
- Valve geometry: <https://restackor.com/physics/fluid-dynamics/valve-geometry/>

### 17.2 原项目内参考

- `User_Manual/Shim_ReStackor_User_manual.pdf`：第 48 页描述阀片 FEA 和节点输出；第 50-52 页描述力扫描、面积、流量、阻尼力及阻尼系数；第 53 页描述中阀组合与空化。
- `Excel/ReStackor.xls`：基础阀输入/输出示例。
- `Excel/ReStackor-midvalve.xls`：基础阀与中阀组合输出示例。
- `Code/restackor.exe`：ReStackor v0.93.3e 可执行程序。

### 17.3 事实边界

公开资料确认了模型架构、主要流量关系、阀片 FEA 思路和主要损失类别，但没有公开全部商业系数。本文中的通用孔口、缝流、Andrade 黏度、接触互补条件和收敛阈值属于工程建模或项目标准，不应表述为 ReStackor 原始源码。

## 18. 文档维护与版本控制

以下变化必须提升文档版本号并记录变更原因：

- 新增或修改主导方程；
- 改变有效流通面积的积分定义；
- 改变阀片材料、油液混合物或空化模型；
- 改变单位、坐标或阻尼力符号约定；
- 修改收敛阈值或验证门槛；
- 更换参考 Dyno 数据或重新标定关键系数；
- 从 Level 1/2 升级为 Level 3 实现。

版本应区分：

- `model_version`：主导方程和物理模型版本；
- `solver_version`：离散、矩阵求解和迭代策略版本；
- `calibration_version`：台架标定参数版本；
- `schema_version`：输入输出数据格式版本。

一个 `model_version` 必须能关联到固定的验证算例、参考数据、网格设置和求解器设置。若只改变了显示单位或导出格式，应提升 `schema_version`，不应暗示底层物理模型发生变化。

