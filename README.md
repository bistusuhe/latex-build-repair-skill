# 科研 LaTeX 写作与编译 Skill

用原始科研材料校订 LaTeX 稿件，从交付源码干净重建，并为作者保留修改依据、错误位置和复编命令。[Skill 入口](submission/SKILL.md) · [提交说明](submission/SUBMISSION.md) · [GitHub 仓库](https://github.com/bistusuhe/latex-build-repair-skill)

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

在仓库根目录运行 `python local-check/test_skill.py`。完整回归使用 pdfLaTeX、XeLaTeX、LuaLaTeX、BibTeX、Biber 和 Poppler。工具缺失时，测试结果会标出跳过项。本地配对样例的三个指标持平，正式案例由平台评测。
