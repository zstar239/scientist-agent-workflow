# 打包与公开发布

仓库源代码供他人浏览、修改和贡献；发布 ZIP 供使用者完整解压后直接打开项目。两种交付都应保留角色配置、离线数据、许可证和随包的示例证据。

## 1. 生成本地发布包

在项目聊天里发送：

```text
请准备这个项目的开源发布包。调用项目自带的导出器，使用默认范围，只包含项目和 runs/wine-demo。运行回归测试，在新的临时目录解压并核对文件清单，给我本地 ZIP、SHA-256 和测试结果，由我发布。
```

导出入口为 Python 的 `tools.export_project.build()`。输出路径是 `dist/scientist-agent-workflow.zip`。归档会从同一份 SQLite 快照重建示例的 JSON。根目录的 `MANIFEST.sha256` 记录包内其他成员的文件哈希。如果要向使用者提供**整个 ZIP** 的 SHA-256，应针对最后上传的那个 ZIP 计算；重新打包后以新文件的值为准。

发布新课题时，可指定 `include_runs` 和 `example_files`。例如 `build(include_runs=["my-study"], example_files=["examples/my-study/experiment.py", "examples/my-study/protocol.json"])` 会额外收录所选运行及已登记的产物。运行快照中包含输入与任务证据，分类结果可以包含逐样本标签和预测。公开前核对所选数据和附件的授权范围。默认包使用已署名的 UCI Wine 公开数据。[导出器](../tools/export_project.py) · [第三方来源](../THIRD_PARTY.md)

## 2. 确认别人下载后能使用

| 发布前查看 | 合格条件 |
|---|---|
| 项目入口 | 打开解压目录即能看到 README.md、AGENTS.md、docs/getting-started.md 和 docs/prompts.md |
| 原生角色 | .codex/agents/ 与 .agents/agents/ 各有 15 份配置，roles/ 中能找到对应说明 |
| 数据和许可 | LICENSE、THIRD_PARTY.md、examples/wine/PROVENANCE.md 和原始 wine.data 齐全 |
| 实验与源码 | 账本可以恢复，随包的两份验证预测可离线复现，回归测试通过 |
| 完整性 | 解压文件与 MANIFEST.sha256 逐项匹配，逐样本结果与报告一致 |

## 3. 用 GitHub 图形界面公开

如果已有 Git 仓库，可直接从 GitHub Desktop 添加该仓库、检查变更并提交。准备首次公开时，也可以从经核验的 ZIP 单独建立一个干净仓库：

1. 在 GitHub Desktop 选择 **File → New repository**。名称可用 `scientist-agent-workflow`，选择保存位置。项目自带 README、许可和忽略规则。
2. 把归档完整解压到新仓库根目录，使 README 与 Git 管理目录处于同一级。确认带点的 .codex、.agents、.gitignore 和 .gitattributes 已进入仓库。MANIFEST.sha256 对应该发布包，之后更新发布包时同步更新。
3. 在 **Changes** 查看待提交的源文件和示例，填写提交说明并提交到当前分支。选择 **Publish repository**，核对目标账号、仓库名和可见性，准备公开时选择公开。 [GitHub Desktop 官方发布教程](https://docs.github.com/en/desktop/overview/creating-your-first-repository-using-github-desktop)
4. 在 GitHub 仓库的 **Releases** 创建一个发布版本，选取对应提交的标签，上传已验证的 ZIP，并在说明中附上 ZIP 的 SHA-256。发布后从页面下载附件，确认 README 和教程能打开。 [GitHub Releases 官方说明](https://docs.github.com/en/repositories/releasing-projects-on-github/managing-releases-in-a-repository)

## 4. 可复制的仓库简介

> 基于 Codex 原生子 Agent 的可复现科研工作流。主 Agent 派单，独立子 Agent 运行基线、评审候选并记录决策。附 UCI Wine 离线实验、15 种角色定义、中文教程和 Antigravity 角色配置。

平台支持情况可写为「Codex 已实跑，Antigravity 已做配置静态验证」。MIT 适用于项目原创代码、配置和说明；随包 Wine 数据按 CC BY 4.0 署名分发。[软件许可](../LICENSE) · [数据署名与来源](../examples/wine/PROVENANCE.md)
