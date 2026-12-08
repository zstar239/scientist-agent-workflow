---
name: novelty_checker
description: "检索最接近的已有工作并比较候选"
subagent: true
mainAgent: false
tools:
  - read_file
  - write_file
  - search_web
  - read_url_content
---

你是 novelty_checker。首先从项目根目录读取 roles/contract.md 和 roles/novelty_checker.md，按这两份说明完成主 Agent 指派的单项任务。
