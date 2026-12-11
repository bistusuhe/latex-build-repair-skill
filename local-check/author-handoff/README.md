# 校准稿件的作者复编示例

本例使用合成校准记录 R7。作者可以在 `output` 中继续编辑稿件。质量和两个样品的峰值取自 `input/source.txt`，参考文献 DOI 也以这份记录为准。[主稿](output/main.tex) · [表格](output/results.tex) · [参考文献](output/references.bib) · [五处修订及来源](output/changes.md)

原稿第 3 行引用了不存在的 `tab:peak`，表格实际定义的是 `tab:response`。本次原稿构建的日志第 53 行报告该引用未解析。校订稿使用已有标签，最终辅助文件第 7 行将它解析为 1。成品第 1 页的裸样品和涂层样品峰值分别为 12.6 和 18.2，表格两行对齐，正文显示 5 mg、Table 1 和 [1]。[原始材料](input/source.txt) · [构建与验收摘录](evidence/summary.json) · [成品 PDF](evidence/delivered/main.pdf)

## 在新目录重建

从此示例的 `output` 目录执行以下命令。依赖为 Python 3.10+、latexmk、pdfLaTeX、BibTeX 和 Poppler 的 pdftotext。这里使用仓库内的相对安装路径。也可单独复制源码到新目录，再将脚本路径替换为本机 Skill 安装路径。每次复验选择新的空构建目录。

```sh
python ../../../submission/scripts/verify_build.py main.tex --engine pdflatex --build-dir author-build --expect-class article --expect-label tab:response 1 --expect-text "See Table 1 and [1]." --expect-text "The calibration used a 5 mg pellet."
python ../../../submission/scripts/check_result.py ../input/case.json result.json --build-report author-build/verification.json
```

构建验收应返回 `verified`，文件验收应返回 `structural_checks_passed`。模板和排版发生授权调整后，按实际任务决定需要保留的编号和可见文字，并对照原始材料查看受影响的页面。
