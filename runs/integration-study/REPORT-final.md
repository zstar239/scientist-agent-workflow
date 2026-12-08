# 32 次函数求值下，等宽分层何时降低一维积分误差？

为验收工作流能否从一句话启动研究，项目维护者选定了积分课题。系统收到的唯一研究输入是「固定函数调用预算，怎样降低一维数值积分估计误差？」。我们在三个预先选定的函数上比较两种随机积分方法。每次估计都调用函数 32 次，等宽分层把三个函数合并的平均绝对误差从 **0.052607** 降到 **0.004139**。当函数在每个分层内恰好振荡一个完整周期时，这种优势可以消失。[主评审批次](tasks/r1-judge-1/decision.json) · [振荡诊断](tasks/r1-ablation-review/result.json)

## 两种估计怎样比较

积分区间为 `[0, 1]`。基线在整个区间独立均匀抽取 32 个点。候选把区间等分为 32 层，在每层独立均匀抽一个点。两者均取 32 个函数值的算术平均作为积分估计。Haber 在 1966 年已给出这类分层方法和等预算方差比较。本实验检验的是固定算例上的绝对误差及其边界，属于已知方法的计算复验。[Haber 原论文](https://doi.org/10.2307/2003589) · [查新记录](tasks/novelty/result.json)

每个函数使用 64 个预定随机种子。每个「函数／种子」构成一个配对单位，两种方法共享该单位的 32 个基础均匀伪随机数，仅改变采样位置。单次误差为估计值与解析积分之差的绝对值，MAE 为这些误差的算术平均。主评估只纳入三个函数的 192 个配对单位。事先规定每次恰好调用函数 32 次，且基线 MAE 减候选 MAE 至少为 0.005 时判为 `Good`。这是预设的实用门槛。[冻结设计、种子与预算](artifacts/design.json) · [计数与评测实现](artifacts/integration.py)

## 实测误差与成本

| 评测组与函数 | 解析积分 | 基线 MAE | 分层 MAE | 基线减分层 |
|---|---:|---:|---:|---:|
| 主评估 · 平方函数 `x²` | 1/3 | 0.041265 | 0.001349 | +0.039917 |
| 主评估 · 抛物线 `4x(1−x)` | 2/3 | 0.040519 | 0.003412 | +0.037108 |
| 主评估 · 阶跃函数 `1[x ≥ 0.37]` | 0.63 | 0.076035 | 0.007656 | +0.068379 |
| **主评估 · 三个函数等权** | — | **0.052607** | **0.004139** | **+0.048468** |
| 独立列示的压力算例 · `cos(2π·32x)` | 0 | 0.091167 | 0.102025 | −0.010858 |

表中每行差值从未舍入的观测计算。主评估每种方法共调用函数 6,144 次；每个配对单位均满足 32 次约束。整体改善 0.048468，超过预设门槛。三个函数各自的 MAE 也都下降，下降最多的是只有一个跃点的阶跃函数。独立判读据此将候选送入机制诊断。[基线的 192 项观测](artifacts/baseline-observations.json) · [候选的 192 项观测](artifacts/strata-observations.json) · [判定与逐函数核算](tasks/r1-judge-1/decision.json)

## 振荡反例与适用边界

对于阶跃函数，除了含跃点的那一层，每层的函数值均为常量，分层后只有该层的取样位置会改变积分估计。作为反例，预先安排的余弦压力函数在每个宽为 1/32 的区间中都遍历恰好一个周期。写第 j 层的采样点为 `(j + U)/32`，其余弦值等于 `cos(2πU)`。整体均匀采样时，`32U` 的小数部分也均匀分布。因此在独立理想均匀随机数下，两种估计都是 32 个独立同分布余弦值的平均，估计量的分布相同。[机制方案](tasks/r1-ablation-plan/result.json) · [独立消融判读](tasks/r1-ablation-review/result.json)

本次压力诊断使用另 64 个种子，每种方法用 2,048 次函数调用。分层 MAE 在这些种子上高出 0.010858。同分布是针对理想随机采样的解析结论，固定种子的两个样本均值可以不同。这一组预先排除在主判定之外。仅用了固定预算、三个主函数及一个刻意选择的振荡反例，未检验不同预算、其他函数族、确定性求积或运行耗时，也未做统计显著性或等效性检验。[压力基线观测](artifacts/stress-iid_uniform.json) · [压力候选观测](artifacts/stress-stratified_uniform.json) · [独立消融判读](tasks/r1-ablation-review/result.json)

## 怎样复核

在项目聊天中要求主 Agent「只读复核运行 `runs/integration-study`，在新目录重跑两种方法和两组算例，保留原始记录」。以下代码也可由具备本地执行工具的子 Agent 从仓库根目录运行，仅依赖 Python 标准库。输出依次为组名、方法名、观测数、MAE 和总调用次数。[冻结实现](artifacts/integration.py)

```python
from runpy import run_path
from statistics import mean

measure = run_path("runs/integration-study/artifacts/integration.py")["measurements"]
for group in ("main", "stress"):
    for method in ("iid_uniform", "stratified_uniform"):
        rows = measure(method, group)
        errors = [r["metrics"]["mean_absolute_error"] for r in rows]
        calls = sum(r["metrics"]["calls"] for r in rows)
        print(group, method, len(rows), mean(errors), calls)
```
