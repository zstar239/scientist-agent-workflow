# 科学家 Agent 工作流 · Scientist Agent Workflow

在 Codex 里给出一个研究问题，主 Agent 派单，子 Agent 分别做实验、比较结果、提出下一步。每次运行留下任务单、逐样本预测和判定记录。项目参考了 [ScientistTwo](https://arxiv.org/abs/2609.19644)，附带一个已经跑通的 UCI Wine 分类实验。

## 第一次使用

1. 下载源码或发布 ZIP 并完整解压。在 **Codex 桌面应用**中打开或添加本地项目，选择能直接看到 `AGENTS.md` 和 `README.md` 的文件夹。
2. 在这个项目中新建聊天。想显式引用入口文件时，在输入框键入 `@AGENTS.md` 并从文件候选中选中它。如果界面没有列出文件，直接使用下面这段话即可。
3. 复制并发送：

> 请担任本项目的科研主 Agent，先读取根目录 AGENTS.md 和 examples/wine/protocol.json。新建 runs/wine-first（重名就加序号），告诉我实际运行目录。请用两个独立的原生子 Agent 分别运行验证集的基线和候选，再派第三个子 Agent 核对逐样本预测并按协议判读。若判为 Good，冻结候选并派出一次留出评估，然后建立消融规划待办。其他判定按协议处理。最后给我各任务的执行者、实测结果、决策理由和证据文件。

示例运行需要本地 Python 3.10+、项目读写权限和支持原生子 Agent 的 Codex 会话。数据已随包提供，运行仅使用 Python 标准库；用户无需安装厂商 CLI、配置 API key 或手动输入命令。

**[逐步使用教程](docs/getting-started.md) · [可复制的提示词](docs/prompts.md) · [开源打包与发布](docs/publishing.md)**

## 看一次真实结果

这次实验比较了两种葡萄酒品种分类方法。两名工程师分别运行原尺度最近类中心模型和训练集标准化模型。独立评审在同一批 36 个验证样本中核实，正确数从 **25 增至 35**，超过事先登记的 3 个百分点门槛。主 Agent 据此冻结候选，再派一次留出测试，答对 **34/36**。消融规划已建单，等待下一次派工。[实验报告](runs/wine-demo/REPORT.md) · [评审原始判定](runs/wine-demo/tasks/judge/decision.json) · [全部任务与事件](runs/wine-demo/state.json)

## 项目导航

| 你想做什么 | 从这里开始 |
|---|---|
| 打开项目、发第一条消息、找回结果 | [首次使用教程](docs/getting-started.md) |
| 从论文开始新课题，或继续消融、审稿 | [按场景复制提示词](docs/prompts.md) |
| 阅读或修改 Agent 的实际指令 | [主 Agent 指令](AGENTS.md) · [共用派单约定](roles/contract.md) · [15 个角色正文](roles/) |
| 理解条件分支、扩展新的指标或任务类型 | [科研流程与角色](docs/workflow.md) · [原生派单与恢复接口](docs/native-session.md) |
| 确认数据来源、复现实验 | [预注册协议](examples/wine/protocol.json) · [实验实现](examples/wine/experiment.py) · [数据署名](examples/wine/PROVENANCE.md) |
| 在 GitHub 公开源码，或分享指定实验 | [发布指南](docs/publishing.md) · [导出程序](tools/export_project.py) |

Codex 原生子会话已经完成上述实验。仓库同时提供 [Codex](.codex/agents/) 和 [Antigravity](.agents/agents/) 两套角色入口，后者已做静态检查，仍待客户端实测。当前内置数值判读器支持分类准确率；其他研究指标需要对应的比较与校验逻辑。原创代码、配置和说明采用 MIT，UCI Wine 数据采用 CC BY 4.0。[软件许可](LICENSE) · [第三方来源与许可](THIRD_PARTY.md)
