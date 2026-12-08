# 在原生会话中执行和恢复

下列 Python 片段是给主 Agent 和被委派的子 Agent 的项目接口。用户只需在宿主里发出自然语言指令。工作目录为仓库根目录；主 Agent 给每个课题或重复实验分配唯一运行目录。示例中的 RUN 应替换为这次的实际值。

## 可执行的 Wine 路径

| 执行者 | 操作 | 交付物 |
|---|---|---|
| 主 Agent | 调用 prepare(RUN)，并通过宿主委派两个独立的 experiment_engineer | 基线与候选的 task.json，包含冻结协议与评测入口 |
| 基线子 Agent | run_experiment(RUN, "baseline", 自己的工作标识) | 可独立复核的基线 result.json |
| 候选子 Agent | run_experiment(RUN, "candidate", 自己的工作标识) | 可独立复核的候选 result.json |
| 主 Agent | 看到账本中两项 done 才调用 issue_critique(RUN)，随后另开 experiment_critic 会话 | judge/task.json |
| 独立判读 | 从逐行预测重算，调用 claim、compare、submit、export | judge/decision.json，包含证据和理由 |
| 主 Agent | 调用 route_decision(RUN)，读取返回的任务 | Good 触发冻结并派 holdout；Engineer 派演化规划；Bad 在此结束 |
| 留出评测子 Agent | 执行获准的 holdout 任务，使用相同的 run_experiment | 只读一次留出结果供最终汇报 |
| 主 Agent | 确认留出结果已提交，调用 queue_ablation(RUN) | 下一个 ablation_plan 任务，保持 queued 直到真正委派 |

示例函数来自 `examples.wine.session`。任务领取者应使用明确的原生工作标识，将结果写入同一账本。两个工程师使用相同冻结代码且不修改源文件，各自产物写入自己的任务目录。研究项目并行修改代码时应采用不同的实验工作目录。

原生判读角色的操作示意：

```python
from workflow import Ledger

w = Ledger(RUN)
task = w.claim("judge", WORKER)
baseline, candidate = (w.get(key)["result"] for key in task["depends"])
# 判读者独立读取两份逐样本预测和协议，核对样本、标签和指标。
# 以下函数可与独立计算交叉检查。
comparison = w.compare("judge")
w.submit("judge", WORKER, {
    "verdict": independent_verdict,
    "evidence": task["depends"],
    "reason": reason_with_counts_and_threshold,
    "delta": comparison["delta"],
})
w.export()
```

## 添加课题、消融与审稿

1. 为新课题提供带版本的数据、候选实现、评测入口和成功条件。用 Ledger.configure 固定数据、评测入口和协议指纹。当前内置判定依据可复算的逐行分类预测；换指标须同步增加结果校验、比较规则及边界测试。
2. 主 Agent 通过 Ledger.issue 登记任务 ID、阶段、模型、依赖和输入。相同任务 ID 和相同内容可重复提交。换模型或协议时使用新任务 ID，必要时另开一次运行。
3. 下游角色只领取分配给自己的任务。扩展阶段的提交含 summary 和 evidence。evidence 按顺序列出直接依赖的任务 ID；产物路径、限制及复跑记录可放进附加字段。主 Agent 在分派下游前核验产物内容。需要强类型指标或自动核验的扩展应实现阶段专用的校验。
4. 消融用 ablation_plan → ablation_run → ablation_review。审稿用 draft → peer_review → rebuttal_plan → supplementary_run → revision → meta_review → audit。判读节点分别使用 Good/Refine、Accept/Refine 及 Pass/Fail。方法修订和新候选使用新的任务 ID。测试集已开放后启动新一轮方法选择，应使用新运行目录和独立评测。
5. 由主 Agent 读取 verdict 并真正委派下一项。单纯建立任务或登记模拟审稿意见时，该阶段仍需对应的实验和证据才能完成。

例如，消融规划子 Agent 完成计划后，主 Agent 可以这样登记执行任务：

```python
from workflow import Ledger

w = Ledger(RUN)
w.issue("ablate-scaling", "ablation_run", depends=["ablation"],
        inputs={"question": "各特征按训练集方差缩放产生了哪些可检验的影响？",
                "split": "validation", "budget": "一组配对验证对照"})
w.export()
```

## 恢复、错误与打包

- 用 Ledger(RUN).snapshot() 读取任务、事件和已冻结的指纹，下次对话沿用同一运行目录。SQLite 是唯一可写的任务状态来源。
- 运行异常通过 fail 记录诊断；数值不佳由实验判读给出 Bad。确认旧进程终止后，主 Agent 可用 retry 指明原因，再派新的 worker 标识领取。已运行过的留出任务有单独的保护，需查清失败原因和数据访问情况。
- export() 从账本生成 state.json、tasks/<id>/task.json 和对应的 result.json 或 decision.json。未领取的任务只有任务单。
- 主 Agent 完成导出后，可用 tools.export_project.build() 生成本地 ZIP。MANIFEST.sha256 列出了各成员文件的摘要，便于解压后核验。

## 全量开发集与最终留出集

当验证子集通过后，主 Agent 可派 `full_evaluation`，依赖一个 Good 的 `critique`，指定该候选模型、开发基准名称和各指标的方向。执行者在结果中提供 `split: full_development`、模型、基准、划分 SHA-256、每个指标的 baseline/candidate 实测值，以及运行目录中真实存在的原始产物路径。独立的 `full_review` 给出 Good、Engineer 或 Bad。主 Agent 可把多个通过的评审交给 `selection`，其结果的 `selected_review` 指向胜者。一旦启用了全量开发分支，冻结时的 `holdout` 必须引用已完成的选优任务。这与 Wine 小实验直接从验证通过进入报告用留出集的简化路径并存。

留出集开放后，只有诊断性消融允许沿用本次运行。消融规划、执行和判读的 result 须带 `mode: diagnostic`，其中消融执行的 result 另带 `split: validation` 或 `split: full_development`。消融规划只接收开发阶段的证据。若诊断触发新方法，用独立研究版本和新的最终评测来验证。

若宿主对某个角色只提供读写文件工具，子 Agent 可提交结构化产物给主 Agent 代写账本。主 Agent 应登记原生子会话的工作标识、核对返回文件，并保持评审的原始意见。具备本地执行工具的工程师和判读者可直接使用上述领取与提交接口。
