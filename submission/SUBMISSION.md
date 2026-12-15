# 科研 LaTeX 写作与编译

公开仓库提供 Skill、可编辑样稿、复编命令和本地回归测试。[GitHub 仓库](https://github.com/bistusuhe/latex-build-repair-skill)

## 好任务

科研手稿的修改经常跨越引用、公式、数据表、字体和模板。单次 LaTeX 编译可能生成 PDF，却仍留下问号、丢失字形或遗漏参考文献。学术内容也可能在修改后继续编译，但数值、公式或引用对应关系已经发生变化。这个 Skill 面向手稿作者和编辑，帮助他们在原始材料和指定模板约束下得到可编辑、可重建、可核查的成果。

## 好作品

Agent 从任务和原始材料列出改动点及应交文件。`evidence_diff.py` 记录数值与单位、表头与单元格、多组引文、书目字段及结论限定词的候选变化，保留两版行号和完整补丁。`verify_build.py` 从交付源码干净重建，记录编译轮次、依赖、缺失章节和首个错误线索。`check_result.py` 按交付清单和构建报告区分真正的主文件与被引用的章节，重算源码摘要，并将指定的成品 PDF 与同次构建的 SHA-256 核对。Agent 仍须对照原始记录、实际引用位置及渲染页面逐项确认。

输入包括工程或事实底稿、任务说明、模板和编译条件。Harbor 的最终产物含可编辑稿件、原契约要求的 `result.json`、来源定位、修改记录和运行证据。保留环境失败、材料缺失、未核验项和需要确认的判断。普通工具链使用 Python 3.10+ 标准库、latexmk 与选定 TeX 引擎，参考文献后端按工程选择。使用步骤、降级方式和自查方法见[使用说明](references/usage.md)。[最小示例](references/example.md)使用自造材料演示构建和契约检查。

设计借鉴了简洁入口与按需加载、学术内容保真检查、引用核验及分阶段写作。实现面向单 Agent 的本地运行，使用本包的原创流程和工具。[Scientific Agent Skills 编写说明](https://github.com/K-Dense-AI/claude-scientific-writer/blob/main/docs/SKILL_AUTHORING.md) · [AI Research Skills](https://github.com/Orchestra-Research/AI-Research-SKILLs) · [Academic Writing Skills](https://github.com/bahayonghang/academic-writing-skills) · [LaTeX Paper Skills](https://github.com/yunshenwuchuxun/latex-paper-skills)

## 好效果

### 本版验证

上版 `3a0c167` 对两个可搬迁工程误报，且在同一组反例中未发现缺章、错引和三处归属互换。本次以相同材料复测修订后的工具。下表列出新增检查需要的输入，均来自本地合成材料。验证脚本见仓库 [test_build.py](https://github.com/bistusuhe/latex-build-repair-skill/blob/main/local-check/test_build.py)、[test_delivery.py](https://github.com/bistusuhe/latex-build-repair-skill/blob/main/local-check/test_delivery.py) 和 [test_evidence.py](https://github.com/bistusuhe/latex-build-repair-skill/blob/main/local-check/test_evidence.py)。

| 复核场景 | 本版实测结果 |
| --- | --- |
| 交付树里有独立的模板示例 | 用 `--preserve` 绑定原件摘要后通过，修改、缺失或冒充主稿均被拦截 |
| 主稿从同树上级目录加载样式 | 指定 `--project-root` 后原目录和迁移副本均通过，改动样式后旧报告失效 |
| `\includeonly` 只排了引言 | 全文构建提示缺少结果章，明确的节选构建保留遗漏清单，恢复正文后全文通过 |
| 准确率表题正确，正文误指另一张表 | 根据原始要求提供 `--expect-ref` 上下文，源码和 PDF 两处均提示不符，修正后通过 |
| 英文给药组、中文样本组或两条论断互换，数字与引文键顺序保持不变 | 三例均产生带行号的原句和新句，交由作者判定改动是否有据 |

以上测量验证已知故障的修复。自定义宏、同一句多次出现和复杂版面仍需检查成品。本版增加了多文件统一差异报告，尚无新一轮独立 Agent 配对数据证明时间或质量增益。

### 历史配对与回归边界

上版 `3a0c167` 使用合成校准记录 R7 做了一次完整配对。两个独立的 Codex 会话收到逐字节相同的输入、Windows 路径说明和编译要求，使用 TeX Live 2026、pdfLaTeX 和 BibTeX，每组上限 8 分钟和 24 次工具调用。两组都可使用 latexmk。验收从交付目录重新编译，复用当时版本的构建与文件检查脚本，另行核查成品、表号、引文、书目和五条修改依据。仓库中的 `local-check/paired-assessment.json` 保留测试版本摘要及判定明细。

| 指标 | 停用 Skill | 启用 Skill |
| --- | --- | --- |
| 最终文件、契约和干净复编 | 通过 | 通过 |
| 科研错误（样品质量、两组峰值、同键 DOI，共四项） | 0 | 0 |
| 引用与书目检查通过数 | 8/8 | 8/8 |
| 能定位来源的修订数 | 5/5 | 5/5 |
| 首次核验后返修轮数（回执） | 0 | 0 |
| 工具调用次数（回执） | 7 | 9 |
| 从首次命令到写回执的耗时 | 107.5 秒 | 112.2 秒 |

该次两组质量持平，启用组多调用两次工具，耗时约多 4.8 秒。耗时包含调度等待。此前另一次修订版配对缺少启用组回执，未计入表格。该样例尚未显示效率提升，平台效果仍需正式测量。

对旧版 `366f13a` 的缺陷样例做同输入复验。经本地样式宏加载的章节缺失、工程外样式未交付这两种情况，原先构建和交付检查均通过，修订后构建提示复核，交付检查拒绝通过。将章节误报为主稿或用纯文本替换成品 PDF 也会被拒绝。正常工程和正文中的逐字代码示例能通过。

六个原先未产生提示的改动现均有候选记录，包括中文紧邻数字及单位、数学模式外接单位、首列表头单位、多组引文后续键和中文统计结论。去掉实际表格引用、引文及书目输出，并只写 `Done.` 作为修改记录的稿件，即使四项数值和 DOI 检查均正确，修订后的本地评分器也会拒绝通过。以上是针对已知缺陷的回归测试。

回归覆盖三种 TeX 引擎、BibTeX 和 Biber、缺件及空依赖、单位替换、表格标签错配、保留键名的 DOI 改动，以及跨行未解析引用的原始位置。完整移动表格行或列时，单元格核对保留其原有归属。自定义 TeX 宏、复合表头和含糊的契约仍需结合原文审查。

作者复编测试将自造工程的可编辑输入复制到新目录，沿用报告中的参数重建，核对模板摘要、类选项、宏包及公式、表格、插图的最终编号。错用另一文档类并改变公式号后，TeX 仍可输出 PDF，指定条件的验收返回待复核。科研差异还会标出常见否定、显著性和方向词的改动，保留两版原句供核查。
