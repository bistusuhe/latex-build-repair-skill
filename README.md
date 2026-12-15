# 科研 LaTeX 写作与编译 Skill

用原始科研材料校订 LaTeX 稿件，从交付源码干净重建，并为作者保留修改依据、错误位置和复编命令。[Skill 入口](submission/SKILL.md) · [提交说明](submission/SUBMISSION.md) · [GitHub 仓库](https://github.com/bistusuhe/latex-build-repair-skill)

本版可识别被 `\includeonly` 跳过的章节，核对正文中的引用键和 PDF 句子，并提示数值或引文键不变时的归属变化。工作目录与交付根目录可分别声明，原样保留的附件可用原件摘要验证。[查看调用示例](submission/references/example.md)

## 打开可编辑示例

校准稿件包含一个主文件、一张可编辑的表和一份 BibTeX 数据库。示例保留了原始材料、五处修改的来源、最终 PDF，以及复编时实际解析出的表号。[作者复编说明](local-check/author-handoff/README.md)

## 在自己的工程使用

将 `submission` 目录作为完整的 Skill 安装。向 Agent 提供科研底稿、现有工程、指定模板和交付要求。Agent 可调用构建、差异与交付验收脚本。运行条件为 Python 3.10+、latexmk、案例要求的 TeX 引擎及书目后端。需要核对成品文字时使用 Poppler 的 pdftotext。[使用说明](submission/references/usage.md)

例如，任务明确要求使用 article 类并保留公式号 1 时，在工程根目录运行以下命令，将脚本路径替换为安装位置。

```sh
python <skill-dir>/scripts/verify_build.py main.tex --engine pdflatex --build-dir check --expect-class article --expect-label eq:score 1
```

报告列出依赖文件的 SHA-256、模板与宏包声明、最终编号、已执行的稿件检查及编译诊断。作者在新目录使用报告中的参数复编后，可以逐项核对。公式含义、复杂表格关系和版面仍需对照原始材料与渲染页面。[交付验收](submission/references/verification.md)

## 运行回归

在仓库根目录运行 `python -B local-check/test_skill.py`。入口会发现 `local-check/test_*.py`，包括缺章、外部样式、错误入口、成品替换、中文数值、首列表头和评分器的反例。完整运行需要 pdfLaTeX、XeLaTeX、LuaLaTeX、BibTeX、Biber、ctex、Fandol 和 Poppler。检查输出中的跳过项，缺少依赖的用例不会计作实测通过。

## 复核本地配对试验

1. 运行 `python -B local-check/paired_eval.py prepare local-check/trial`，使用尚不存在的目录。两组收到相同的合成校准记录 R7 和交付契约。
2. 用两个无历史会话分别处理 `trial/off` 和 `trial/on`，只访问本组输入、产物和相同的本机编译工具。仅 on 组使用 `submission/SKILL.md` 和配套资源。两组各限 8 分钟、24 次工具调用。首条命令在组目录写入 UTC 时间 `start.utc`。成品放入 `output`，验证记录放入 `work`。最后写 `receipt.json`，含 UTC 结束时间 `end_utc`、自报工具调用次数 `tool_calls` 和首稿核验后因失败修改并复验的轮数 `repair_rounds`。
3. 运行 `python -B local-check/paired_eval.py score local-check/trial --report local-check/trial/assessment.json`。评分前核对输入摘要。评分器用本包脚本重编和检查文件，另读 PDF、源码、辅助文件、BibTeX 日志及逐项修改记录。核对 `reference_checks`、`change_evidence` 和 `review_reasons`。该评分器只针对本样例的 plain 样式和逐行修订说明。其他格式需要人工核查。

上版 `3a0c167` 的[本地完整配对记录](local-check/paired-assessment.json)包含输入、验证脚本、Skill 指引的 SHA-256 和成品核对结果。两组质量持平。耗时含工具及调度等待，工具次数来自回执。单次配对不能估计平均增益，正式案例由平台评测。
