# 科研 LaTeX 写作与编译

公开仓库提供 Skill、可编辑样稿、复编命令和本地回归测试。[GitHub 仓库](https://github.com/bistusuhe/latex-build-repair-skill)

## 好任务

科研手稿的修改经常跨越引用、公式、数据表、字体和模板。单次 LaTeX 编译可能生成 PDF，却仍留下问号、丢失字形或遗漏参考文献。学术内容也可能在修改后继续编译，但数值、公式或引用对应关系已经发生变化。这个 Skill 面向手稿作者和编辑，帮助他们在原始材料和指定模板约束下得到可编辑、可重建、可核查的成果。

## 好作品

Agent 载入 `SKILL.md` 后，从真实材料确定改动范围及应交文件。`evidence_diff.py` 按数值与单位、表格行列标签与单元格、引用键与书目字段列出候选变化，报告两版文件名和行号。Agent 据原始记录确认每项改动。`verify_build.py` 从交付源码干净重建，记录引擎与后端轮次、依赖、诊断和首个错误候选。跨行警告保留原始日志文件与行段。`check_result.py` 默认检查契约声明的产物、常见 TeX 依赖和文件非空性。自然语言约定先列成交付清单，逐项传入检查器，再核对最终构建记录。

输入包括工程或事实底稿、任务说明、模板和编译条件。Harbor 的最终产物含可编辑稿件、原契约要求的 `result.json`、来源定位、修改记录和运行证据。保留环境失败、材料缺失、未核验项和需要确认的判断。普通工具链使用 Python 3.10+ 标准库、latexmk 与选定 TeX 引擎，参考文献后端按工程选择。使用步骤、降级方式和自查方法见[使用说明](references/usage.md)。[最小示例](references/example.md)使用自造材料演示构建和契约检查。

设计借鉴了简洁入口与按需加载、学术内容保真检查、引用核验及分阶段写作。实现面向单 Agent 的本地运行，使用本包的原创流程和工具。[Scientific Agent Skills 编写说明](https://github.com/K-Dense-AI/claude-scientific-writer/blob/main/docs/SKILL_AUTHORING.md) · [AI Research Skills](https://github.com/Orchestra-Research/AI-Research-SKILLs) · [Academic Writing Skills](https://github.com/bahayonghang/academic-writing-skills) · [LaTeX Paper Skills](https://github.com/yunshenwuchuxun/latex-paper-skills)

## 好效果

本地用一个合成校准记录做了配对试验。两次运行使用相同的 Codex Agent 配置和独立空白上下文，输入文件逐字节相同，均使用 TeX Live 2026、pdfLaTeX 和 BibTeX，每组上限 8 分钟和 24 次工具调用。两组收到相同的校订任务与 Windows 构建路径说明，分别停用和启用本 Skill。独立验收从两组实际交付目录重新编译，并核对成品和书目条目。

| 指标 | 停用 Skill | 启用 Skill |
| --- | --- | --- |
| 最终文件、契约和干净复编 | 通过 | 通过 |
| 科研错误（样品质量、两组峰值、同键 DOI，共四项） | 0 | 0 |
| 首个候选稿核验后的修复轮数（Agent 回执） | 0 | 0 |

两组的表号与引文均已解析，修改记录均给出了来源位置。一次完整配对中，三项指标持平。另一次尝试因服务配额中断，两组均未完成回执，未纳入表格。平台固定案例的使用增益仍需平台实测。

在同一自造工程、同一 TeX Live 2026 环境中，对比一次干净的 pdfLaTeX 构建和 Skill 的干净构建验证。单次 pdfLaTeX 退出码为 0，PDF 仍有 `Eq. (??)` 和 `[?]`。验证工具经 latexmk 运行三次 pdfLaTeX 和两次 BibTeX，成品中的编号为 `Eq. (1)` 和 `[1]`。已通过 PDF 文本提取和页面渲染确认公式编号、行文引用和参考文献对应。

回归覆盖三种 TeX 引擎、BibTeX 和 Biber、缺件及空依赖、单位替换、表格标签错配、保留键名的 DOI 改动，以及跨行未解析引用的原始位置。完整移动表格行或列时，单元格核对保留其原有归属。自定义 TeX 宏、复合表头和含糊的契约仍需结合原文审查。

作者复编测试将自造工程的可编辑输入复制到新目录，沿用报告中的参数重建，核对模板摘要、类选项、宏包及公式、表格、插图的最终编号。错用另一文档类并改变公式号后，TeX 仍可输出 PDF，指定条件的验收返回待复核。科研差异还会标出常见否定、显著性和方向词的改动，保留两版原句供核查。
