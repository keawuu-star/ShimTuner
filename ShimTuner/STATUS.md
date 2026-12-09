# ShimTuner 子项目状态

> 与 ReStackor 建模标准的实时对齐状态见 [`../RESTACKOR_ALIGNMENT.md`](../RESTACKOR_ALIGNMENT.md)；每次实现后更新。

最后更新：2026-12-09

## 当前主线

正向链路与目标曲线逆推均已落地：

* `FlowSolver/optimization.py`：无 Web 依赖的 v–F 逆优化内核；
* `FlowSolver/backend`：`/api/optimize` 后台任务、进度、取消和并发保护；
* Flow Studio「目标反推」：图表/CSV 目标、离散片库、Pareto 候选、套用与保存方案；
* Flow Studio「阀体设计」：可编辑参数草稿、草图与参数双向同步、图元拖动、
  关闭重开/项目保存恢复，以及显式应用且不自动求解；
* `ShimTuner/optimize_curve.py`：无界面的批次/脚本入口。

典型轴对称载荷可使用 1D FEM 快路径做筛选，最终候选仍由 2D 16×12 vK 复核。
桌面端和 CLI 的并行加速默认关闭；用户可显式选择 Auto/2/4/6 个终验进程。
进程内曲线/装配缓存默认开启，应用重启后清空。窗口分布载荷继续走 2D 路径。

效率验收（2026-12-01，当前开发机）：

* 6 点 vK 平衡模式从旧流程约 196 s 降至冷缓存并行中位 `28.70 s`、
  P90 `29.01 s`；
* 轴对称快路径与 2D 16×12 的最大力差实测 `≤0.65%`，低于 1% 力验收门槛；
* 2D vK 非线性热路径本身约提速 46%，力结果差 `<1e-12`；
* 相同低预算输入第二次运行命中缓存约 `0.004 s`。

轴对称 1D 内核与解析解、收敛 2D（nθ=48）一致；针对项目冻结的欠收敛 2D 16×12
筛选基准，仅对候选排序力应用线性 `1.092` / vK `1.0730` 标定。该标定不进入最终
2D 结果，执行元数据会明确标注。

逆优化使用当前已实现的分层接触、流固耦合、可选的 vK 与窗口分布载荷。默认采用
线性快速筛选、完整目标重排，再对少量候选做高保真复核；结果受目标、搜索预算和
随机种子共同约束。

阀体 CAD 工具与求解链路保持解耦：绘图和参数编辑只更新进程内草稿及工程图，
不会调用任何求解 POST。显式应用后，主界面保留旧曲线并把结果标记为过期，
必须由用户点击“运行”才发起计算。草稿写入兼容工况的 `case.design` 扩展字段，
旧 `shimtuner-shock-project/1` / `shimtuner-flow-case/1` 文件无需迁移。

## 当前模型边界

v1 只搜索有序阀片堆叠的层数、顺序、外径和厚度，内径固定为夹持直径。正向模型已实现
文档 §7.5 的最小法向候选截面（`flow_area_model=min_normal`；旧帘幕模型保留为 `curtain`），
并输出 `F_stack` / `F_shaft` 分离；crossover、预载/float、clicker/leak/throat 仍未实现，
`model_capabilities` 会把这些能力标为 `false`，`model_level=level2-partial`。
`combined_base_mid=false`：当前是 mid/base 单阀切换，尚无用腔室网络求 $F_b+F_m$ 的组合模型。
逆推结果不应被解释为已覆盖这些机制；先完成对应正向模型的验证，再通过现有 evaluator
接口接入搜索器。

## 历史原型

本目录中的 `ShimTuner.py`、根目录 `shock_absorber_sim.html` 是早期交互/物理原型，
使用集中刚度或简化 JS 模型，仅保留作历史研究资料：

* 它们不调用当前的分层接触与流固耦合求解器；
* 不作为逆优化的结果依据或回归基准；
* 可借鉴的目标拖动、候选展示和“套用”交互已在新桌面工作台中重新实现。

物理推导、网格约定和模型决策仍以 `ShimTunerPhysics.md` 及相关
`Dyno_data_and_what_it_tells_us_about_shim_tuning/` 文档为准。
