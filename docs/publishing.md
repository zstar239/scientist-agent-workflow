# 打包与公开发布

这个项目供使用者解压后在 Codex 原生会话中以自己的题目开始研究。完整源码和开放角色配置便于二次开发。默认发布 ZIP 收录通用框架、中文教程、附带的数值积分研究及 Wine 回归样例。其他个人研究按需要选入。

## 1. 生成本地发布包

在项目会话中发送：

```text
请生成本项目的本地开源发布 ZIP，采用默认范围。请实际运行回归检查，在新的临时目录解压并核验清单、两个公开运行的证据和角色配置，给我 ZIP 路径与整个文件的 SHA-256。
```

主 Agent 通过项目解释器调用 `tools.export_project.build()`。归档路径为 `dist/scientist-agent-workflow.zip`。包内的 `MANIFEST.sha256` 列出其他成员文件的哈希。供下载者校验的整个 ZIP 的 SHA-256 另外计算，重新打包后应使用新值。[导出器](../tools/export_project.py)

若要附上自己指定的课题，请提供运行 ID 与授权分享的实验源码、原始观测及数据范围。导出器可以通过 `include_runs` 指定额外运行，通过 `example_files` 指定额外实验文件。记录中可能含逐行数据、论文原稿或服务返回的信息，分享前逐项核对使用与再分发权限。[第三方来源及许可](../THIRD_PARTY.md)

## 2. 在干净目录确认下载者可以使用

| 核对项 | 应能看到或执行什么 |
|---|---|
| 项目入口 | 根目录有 README、AGENTS.md 和工作流程序。新用户打开后发送「请研究：〈自己的课题〉」，主 Agent 能为新运行立项。 |
| 原生角色 | `.codex/agents/` 与 `.agents/agents/` 各有 15 个角色，引用的共享正文和派单约定都存在。 |
| 计算研究证据 | 随包包含积分研究的设计、代码、原始数值、任务和结果，评审与报告能追溯到对应观测。检查归档中的实际完成状态。[积分研究目录](../runs/integration-study/) |
| 回归与授权 | 独立复算 Wine 样例的验证预测，检查数据文件、出处、数据许可及软件许可。[回归样例](../runs/wine-demo/) · [数据署名](../examples/wine/PROVENANCE.md) |
| 完整性 | 在新目录解压，核对全部成员哈希，读回账本并抽查原始观测与数字；用最终 ZIP 计算发布哈希。 |

## 3. 用 GitHub 图形界面公开

1. 在 GitHub Desktop 加入已有仓库，或选择 **File → New repository** 创建干净的本地仓库。
2. 将核验后的发布内容放入仓库，确保 `.codex`、`.agents`、忽略规则、许可及数据署名完整。在 **Changes** 查看文件，并提交到当前分支。
3. 准备对外发布时，选择 **Publish repository**，核对账号、名称和可见性。[GitHub Desktop 官方教程](https://docs.github.com/en/desktop/overview/creating-your-first-repository-using-github-desktop)
4. 在仓库的 **Releases** 创建发布版本，选对应提交和标签，上传验证过的 ZIP，在说明中提供整个 ZIP 的 SHA-256。若只是请主 Agent 准备交付，则止于本地包。[GitHub Releases 官方说明](https://docs.github.com/en/repositories/releasing-projects-on-github/managing-releases-in-a-repository)

## 4. 可复制的仓库简介

> 用一句话指定课题，由 Codex 原生主 Agent 调度 15 种科研角色，执行文献检索、假设、预注册实验、独立比较、消融、审稿与证据审计。提供可复查的计算研究、中文教程和 Antigravity 角色配置。

支持情况写为「Codex 已实际委派原生子会话，Antigravity 已做配置静态核查」。原创代码、配置和说明采用 MIT。公开数据及材料沿用各自的署名和许可。[软件许可](../LICENSE) · [第三方来源](../THIRD_PARTY.md)
