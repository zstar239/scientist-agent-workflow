# 从研究题目驱动原生 Agent

使用者在项目聊天中说「请研究：〈课题〉」即可。以下接口由主 Agent 和原生子会话在项目 Python 环境中调用。计算、实验执行和文献访问取决于宿主提供的工具。账本负责保存证据和约束阶段顺序；检索、选题、编写实验、解释和审稿由真正领取任务的会话完成。

## 从一句话立项

```python
from workflow.research import start, advance

run = "runs/my-study"  # 主 Agent 为新题分配独立目录
w = start(run, topic="〈用户提出的问题〉")
step = advance(run)
# {'status': 'dispatch', 'tasks': ['scope'], 'roles': {'scope': 'limitation_extractor'}}
```

用户已有的来源可以通过 `materials=["论文链接", "本地数据路径"]` 提供。默认最多 3 轮方法探索、每轮 3 个候选、每轮稿件最多 2 次同行评审。主 Agent 可以在立项时用 `max_rounds`、`max_candidates` 和 `review_rounds` 指定其他上限。另将每项实验的成本约束写入协议。恢复时直接调用 `advance(run)`。

### 如何处理 advance 的返回值

| status | 主 Agent 的动作 |
|---|---|
| dispatch | 为列出的每个 ID 打开相应角色的原生子会话，交付任务单、运行目录、上游证据和预算。等待提交后再次调用 advance。 |
| waiting / execution_error | 检查运行中或失败的任务。确认旧执行者已退出后，按 Ledger.retry 的规则用新工作标识重试。 |
| needs_protocol | 根据已完成的范围核验、候选假设、来源和查新，选择数值实验或证据综合路径，冻结其方案。 |
| blocked | 报告具体缺少的资源及已取得的证据。资源到位后，通过 resolve_block 记录独立核验、来源或附加材料，再继续。 |
| complete | 交付 report_artifacts 和独立审计记录，说明结论用哪些证据支持，以及适用于哪些条件。 |
| concluded_with_limits | 交付有证据的结案报告，说明失败、预算耗尽或审计未通过的具体原因。 |

每名子 Agent 通过 `w.claim(task_id, worker_id)` 领取任务。文字阶段可用 `submit_note(run, task_id, worker_id, summary, artifacts=[...], **findings)` 提交原始观察。实际引用应包含可核查的标题、作者、出处和支持的论点。把产物放在运行目录，用相对路径登记。报告、消融执行和补实验均需附上真实产物。研究受阻时可在结果中提供 `blocking_reason`。独立核验补足的材料后，用 `resolve_block(run, task_id, worker, resolution, artifacts=[...], sources=[...])` 保留原始问题和解阻证据。

## 路径 A · 计算或有配对实测数据的研究

主 Agent 根据课题生成方法实现或数据读取程序。在第一次看结果前冻结基线、候选、指标、评价单位、数据范围、比较门槛、成本和停止条件。下面是接口形状，替换字段即可应用于不同课题。只有单位是可合理配对的观测并适合算术平均时，才使用内置的配对判读器。

```python
from workflow.research import freeze_protocol, issue_experiments

protocol = {
    "question": question, "hypothesis": hypothesis, "design": experimental_design,
    "baseline": baseline_name, "candidates": candidate_names,
    "metrics": {"error": {"direction": "minimize", "unit": error_unit}},
    "primary_metric": "error", "good_delta": 0.02, "bad_delta": -0.02,
}
freeze_protocol(run, protocol, files=actual_evaluation_files, round_number=1)
issue_experiments(run, round_number=1)
```

`files` 为运行目录内真实存在的实现、数据清单或其他实验材料，登记时计算 SHA-256。阈值以主指标的单位表示。上述数值仅用于展示格式。附加指标全部存档。在指标配置中给出可选 min_mean 或 max_mean 时，程序会检查候选的相应均值，超限的 Good 会降为 Engineer 并列出 constraint_violations。逐样本成本、分组覆盖和其他研究特有的约束仍由实验程序和评审核验。需要额外全量开发评估时，在协议的 `full_benchmark` 指定基准，系统会在子集通过后分派 `full_evaluation` 和 `full_review`。

每个实验工程师把自己真实运行的原始观测写到独立 JSON 文件。一个有效记录的示意如下。

```json
[{"unit": "case-01/seed-03", "metrics": {"error": 0.014}}]
```

调用 `submit_measurement(run, task_id, worker_id, raw_artifact)` 提交。各方法须使用同一组配对单位，每项预注册指标均提供有限数值。引擎重新读取文件、核对指纹，按主指标方向计算有符号改善值。最小化指标使用「基线均值减候选均值」，最大化指标使用「候选均值减基线均值」。大于等于正门槛为 Good，小于等于负门槛为 Bad，其余为 Engineer。

独立评审领取对应的 `critique`，检查原始材料和可比性，使用 `w.compare(task_id)` 交叉验证，随后 `w.submit(task_id, worker, {"verdict": verdict, "reason": reason, "evidence": [baseline_id, candidate_id]})` 并 `w.export()`。存在不可比情况时登记具体执行问题，先处理证据缺口。无入选结果时系统把本轮记录派给假设演化 Agent；剩余预算允许时需登记新一轮协议。达到终止条件后，writer 写负结果或限定性报告。

入选候选由 selector 以 `selected_review` 指向依据的评审。随后依次执行消融规划、消融实验、消融判读、写稿、独立同行评审、需要的补实验和修订、元审及审计。同行评审给 Accept/Revise，答辩规划可通过 `needs_experiment` 指出是否需要新实验，元审给 Accept/Refine，独立审计给 Pass/Fail。最终报告应引用所有重要的原始证据。若研究设计需要最终盲测，可按已登记的规则通过底层 Ledger 签发独立 holdout；通用调度默认不额外消耗测试数据。

## 路径 B · 文献证据综合或理论问题

对无法用配对数值回答的问题，主 Agent 可以在初步查新后选择另一条路径。

```python
from workflow.research import freeze_evidence_plan

freeze_evidence_plan(run, question=review_question, method=inclusion_or_proof_check_method)
step = advance(run)
```

source_analysis 按预先说明的选源或推导规则工作，附件可以是「论点—来源—出处—局限」表，也可以是含假设和边界情况的可检验推导。提交时给出 `sources` 或 `derivation` 以及附件。独立 evidence_review 检查其证据，给 Supported、Limited 或 Revise；需要返工时受研究轮数预算约束。后续通过写稿、审稿与审计交付，并明确哪些结论只由文献或推导支持。若原问题实际需要物理实验或未获授权的数据，则在报告中明确剩余问题。

两个研究入口均可用账本的 task、result、decision 和 state JSON 逐步复核。[任务接口](native-session.md) · [指定课题的实际记录](../runs/integration-study/) · [研究角色和阶段](workflow.md)
