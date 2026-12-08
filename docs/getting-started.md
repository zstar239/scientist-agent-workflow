# 第一次在 Codex 里运行科学家 Agent

本教程从下载项目走到一份可核查的实验结果。准备一台能运行 Python 3.10 或更高版本的电脑，并登录能打开本地项目、创建原生子 Agent 的 Codex 桌面应用。Wine 示例自带数据和全部实验代码。

## 1. 打开哪个文件夹

下载发布 ZIP 或源码，解压到可写的本地目录。打开文件管理器，找到同一级里有 `README.md`、`AGENTS.md`、`examples/` 和 `workflow/` 的文件夹。如果解压后包着一层同名目录，就选里面这一层。保留以点开头的 `.codex/` 和 `.agents/`，它们存放角色定义。

在 Codex 的项目选择器中添加或打开这个本地文件夹，然后在项目下新建聊天。一个项目挂了多个文件夹时，把本仓库设为主目录。新的聊天会从主目录开始，Codex 会在启动时读取适用的 `AGENTS.md`。[OpenAI 官方项目说明](https://learn.chatgpt.com/docs/projects) · [项目指令发现规则](https://learn.chatgpt.com/docs/agent-configuration/agents-md)

## 2. 第一次怎么用 @

项目由上一步的目录选择确定。要让对话特别关注项目说明，在支持文件提及的输入框中键入 `@AGENTS.md`，从匹配结果选中**根目录的文件**。要讨论某次运行，可以用同样的方法选 `runs/wine-demo/REPORT.md`。如果输入框只列出应用、技能，或粘贴后只显示普通文字，直接写「请读取项目根目录的 AGENTS.md」即可。

选中文件后，一条完整的消息可以这样写：

```text
@AGENTS.md 请担任主 Agent，在新运行目录用原生子 Agent 复跑 Wine 示例。分别派出基线工程师、候选工程师和独立评审，按协议决定下一步，并给我这次的证据文件。
```

想先熟悉项目，可以发下面这句话。想直接跑实验，跳到第 3 步。

> 请读取根目录的 AGENTS.md、examples/wine/protocol.json 和 runs/wine-demo/REPORT.md。用三句话告诉我这个示例比较什么、哪个角色做判断、运行结果存在哪里。这次只读项目。

普通网页聊天也能阅读上传的报告。需要本地文件、实际派单和写回账本时，请在具备这些工具的本地项目会话里执行。[OpenAI 官方项目类型说明](https://learn.chatgpt.com/docs/projects)

## 3. 复制第一条运行提示词

> 请担任本项目的科研主 Agent，先读取根目录 AGENTS.md 和 examples/wine/protocol.json。新建 runs/wine-first（重名就加序号），告诉我实际运行目录。请用两个独立的原生子 Agent 分别运行验证集的基线和候选，再派第三个子 Agent 核对逐样本预测并按协议判读。若判为 Good，冻结候选并派出一次留出评估，然后建立消融规划待办。其他判定按协议处理。最后给我各任务的执行者、实测结果、决策理由和证据文件。

工作开始后，你应看到主 Agent 指定本次运行目录并委派子会话。两名实验工程师各领取一张任务单，把预测写回。评审接到两份验证结果后给出 `Good`、`Engineer` 或 `Bad`。其中 `Good` 才触发留出评估。宿主可能要求允许项目内写文件或执行本地 Python，这是生成真实实验记录所需的操作。[原生子 Agent 说明](https://learn.chatgpt.com/docs/agent-configuration/subagents)

## 4. 怎么确认真的跑了

打开**主 Agent 本轮报出的运行目录**。例如第一次使用 `runs/wine-first/`。仓库自带的 `runs/wine-demo/` 是公开演示的历史记录，可用来比对。

| 查看运行目录中的文件 | 你可以核对什么 |
|---|---|
| `state.json` | 基线和候选的 worker 是否不同、评审是否由第三个 worker 完成，以及领取和提交的先后顺序 |
| `tasks/baseline/result.json` 和 `tasks/candidate/result.json` | 数据与划分指纹、样本编号、真实标签、预测、正确数和分母 |
| `tasks/judge/decision.json` | 哪两个实验被比较、差多少、是否越过预设门槛、决策理由 |
| `tasks/holdout/result.json` | 候选获准后一次留出集评估的结果 |
| `tasks/ablation/task.json` | 下游任务、依赖和当前状态；`queued` 表示已经建单，仍待执行 |

固定协议下，随包记录的基线和候选验证正确数分别为 25/36、35/36，独立留出为 34/36。可以把自己的结果与它核对。若结果不同，先比较代码、数据、协议及划分的指纹，再看逐行预测。[随包对照报告](../runs/wine-demo/REPORT.md)

## 5. 关掉聊天后如何继续

在同一个项目新开对话。把下面的路径换成第 3 步实际返回的路径，继续自己的那次运行。

> 请从 runs/wine-first 的 SQLite 账本恢复。告诉我最后一个已完成任务、它的证据和下一个待办。若消融规划处于 queued，请派 ablation_planner 提交一份只用开发数据的诊断性计划，本轮到计划交付为止。

| 看到的情况 | 处理方法 |
|---|---|
| 找不到 AGENTS.md 或实验代码 | 让主 Agent 列出当前目录的顶层文件。把含这两个入口的仓库根目录设为主目录后新开聊天。 |
| 只看到一段推演，没有子任务和运行记录 | 让主 Agent 检查原生委派能力和项目角色入口，报告真实任务 ID。若宿主提供通用原生子会话，可让每个子会话读取对应的角色正文。 |
| 提示找不到 Python，或无法写入 runs | 确认宿主可使用本地 Python 3.10+，并通过其权限界面允许实验在项目目录写入。环境就绪后恢复原任务。 |
| 任务显示 execution_error，或会话中断 | 让主 Agent 查看该任务的 error 与事件，确认旧执行者状态，再按恢复规则处理。执行故障单独记录，避免把它算作研究失败。 |

想换自己的数据集或论文时，从任务书开始填写研究问题、基线、指标和预算。[提示词与课题模板](prompts.md) · [恢复接口](native-session.md)
