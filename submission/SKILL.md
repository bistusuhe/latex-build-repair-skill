---
name: latex-build-repair
description: Write, revise, format, debug and deliver editable scholarly LaTeX manuscripts from source material. Use for TeX projects, bilingual drafts, equations, tables, citations, templates and reproducible builds. 适用于科研论文写作、双语改稿、排版、引用核对与编译修复。
---

# 科研 LaTeX 写作、修改与编译

按任务要求的语言与体裁交付可编辑成品。优先把原始材料中的内容落实到稿件，再用成品核对改动。简短编辑直接走下列三步，按需查阅各专题。

## 1. 从实际输入确定交付清单

- Harbor 中先读 `/input/case.json`、随附 `task.md` 和它们指向的原文件。查看可用的 `environment/resources.yaml`，核实实际路径、引擎、模板、字体与书目工具。领域标签与原文冲突时依原文。Skill 位于 `/skills/weekly-skill`，工作目录为 `/app/work`，最终文件放在 `/app/output`。其他环境沿用用户指定路径和格式。
- 按要求列出**交付相对路径、应包含的内容、材料位置、验收办法**。区分完整主稿、供合并的片段和仅需原样保留的附件。复制工程时保留目录结构、类文件、图表、文献库与本地依赖，保留原件供比对。
- 确定受众、文体、必填项、语言、字数、入口与构建命令。尽早保存可用初稿与如实标明进度的结果。Harbor 限制为 64 次模型请求、900 秒，预留复编和交付时间。

## 2. 写作时就建立可追溯关系

- **新写或双语写作**。先从原文、数据和图表提取对象、条件、数值及单位、结论限定词、支持该论断的文献与位置。按任务结构写成连贯正文。两种语言共享事实记录，逐条对齐组别、方向、分母、术语和不确定性。关键内容从原始材料查到稿件，再从稿件逆查来源。不要用草稿为自身佐证。
- **改稿或模板迁移**。保留无需修改的内容。用原生公式、表格、标签与文献命令。逐项核对公式符号和编号、表头与行列归属、图注、正文引用对象及书目字段。迁移时沿用模板的标题、作者、摘要、浮动体与参考文献接口。对照[科研核对方法](references/evidence.md)。
- **编译修复**。必要时先复现，读取首个可操作错误的文件、行、源码及前后日志，识别级联报错。修复一个根因后在新目录复编，保留原始错误和改动依据。相同失败无新线索时回到最后可用稿，记录缺件、尝试和受影响部分。见[诊断与替代命令](references/repair.md)。

在工作记录中为每项关键事实或修订写下原始文件与页码、行号或表格坐标，原值和新值或论断，修改理由，目标 TeX 位置及成品核对结果。推导写明输入、算法和舍入。材料冲突保留双方定位，缺失内容标明影响，待确认项与工具失败分别列出。

## 3. 验证实际交付文件

有规定的构建流程时严格执行并留存命令、工作目录、退出状态、轮次及日志。普通 latexmk 工程可用下面的示例。按原材料替换路径、引擎和预期句子，只运行适用步骤。多文件改稿可重复 `--also`，单文件去掉该项，新写作直接核对原始材料。

```sh
S=/skills/weekly-skill/scripts
cd /app/output
python3 "$S/evidence_diff.py" /app/work/original/main.tex main.tex --also /app/work/original/refs.bib refs.bib --report /app/work/edits.json --patch /app/work/changes.diff
python3 "$S/verify_build.py" main.tex --engine pdflatex --build-dir /app/work/final-check --expect-label tab:accuracy 1 --expect-ref tab:accuracy "Accuracy is shown in Table {ref}." --expect-text "Group A received 5 mg."
```

1. 阅读完整补丁。即使数字和引文键未变，也要看 `claim_context` 中组名和论断有没有互换。候选提示须回到材料判断。
2. 检查 `verification.json`、最终日志、书目收敛、缺字和溢出。每个关键章节选一条能区分正文和目录的短语。引用要核对使用处的完整句子，单查 “Table 1” 会命中表题。查看渲染页，检查公式、列宽、跨页、裁切、脚注和双语字形。提取失败时保留人工核验结果和未验项。
3. 从交付树复编每个入口，用同次构建的 PDF 交付。工作目录在子目录时可用 `paper/main.tex --cwd paper --project-root .` 同时核验同树共享资源。全文检查跳过的章节，明确要求节选时才用 `--partial`。片段可用指定模板或临时包装稿试编，确认实际引入交付片段。
4. Harbor 中写入 `/app/output/result.json`，逐字段遵守原 `output_contract`，原样保留 `case_id`。将主结果、真实文件路径、来源、修改记录、运行状态和不确定性放进契约允许的位置。按要求交付证据，避免只指向临时目录。缺件或部分完成时明确范围。其他环境没有 JSON 要求时直接验收所需文件。

```sh
python3 "$S/check_result.py" /input/case.json /app/output/result.json --build-report /app/work/final-check/verification.json
```

每个入口提供一份报告。文字约定的交付物用 `--file`，自定义文件字段用 `--artifact /指针`，明确要求原样附送的模板示例用 `--preserve 相对路径 原件SHA256`。逐项对照 `checked_files` 与清单，处理 `errors` 和 `manual_checks`。源码改动后重新构建。见[交付与复编](references/verification.md)、[环境要求](references/usage.md)和[可运行示例](references/example.md)。
