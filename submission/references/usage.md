# Usage and dependencies

Place the Skill directory, with `SKILL.md`, `scripts/` and `references/` together, in the Agent's supported skill location. In the competition the evaluator installs it at `/skills/weekly-skill`. Invoke with a request such as “Use latex-build-repair on this LaTeX project. Fix undefined references without changing the scientific content, and return editable files with build evidence.” Supply a task, manuscript/source materials, template and build constraints, and an output contract if applicable.

- The helper scripts use Python 3.10+ standard library. No Python packages, external API, network or secondary Agent are required. Use `python` in place of `python3` if that is the installed Python 3.10+ command.
- For compiled verification, probe for `latexmk`, the requested LaTeX engine, and `bibtex` or `biber` as specified by the project. In your own environment install these from the same TeX distribution (for example TeX Live, MacTeX or MiKTeX), including the project's approved packages and fonts. Prefer a provided distribution, version or local template bundle in pinned runtimes. This Skill ships no TeX installation, fonts or templates.
- Probe for `kpsewhich` or platform font discovery when diagnosing missing resources. For PDF inspection use an available renderer or Poppler (`pdftoppm`, `pdftotext`); scans may need the environment's OCR. Use the case's resource manifest or installed tools when present. Keep unperformed checks visible.

| Tool | Input | Output |
| --- | --- | --- |
| `verify_build.py` | Main `.tex`, engine, empty build directory, optional `--cwd`, `--project-root`, `--partial`, `--timeout`, `--project-rc`, and case-specific expectations | `verification.json`, transcript, compiler outputs and portable rebuild arguments. Exit 0 for verified build and passed requested checks, 1 for build failure, 2 for review or CLI error. See [manuscript verification](verification.md) and [repair](repair.md). |
| `evidence_diff.py` | Original and revised UTF-8 files, repeatable `--also BEFORE AFTER`, `--report` JSON, optional `--patch` | Candidate change groups and optional unified diff. A successful invocation does not approve the changes. See [evidence](evidence.md). |
| `check_result.py` | Case and result JSON, optional `--preserve PATH ORIGINAL_SHA256` attachments, `--file` paths, `--artifact` or `--require` pointers, final `--build-report`, optional `--output-root` | Checked files, structural errors and outstanding manual checks. See [verification](verification.md). |

Use the [minimal example](example.md) to test the local toolchain. Maintain the package by testing the example after updating TeX or the scripts. Real papers may use custom build chains, macros, bibliography conventions and manuscript-specific checks, which still require the Agent's project review.
