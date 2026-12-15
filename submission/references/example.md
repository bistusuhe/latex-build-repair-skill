# Minimal example

This is an illustrative fixture input, outside the organizer's formal cases. Save the following as `main.tex` in a scratch project.

```tex
\documentclass{article}
\begin{document}
See Section~\ref{sec:method}.
\section{Method}\label{sec:method}
The fixture defines the normalized score as $s=x/x_0$.
\end{document}
```

Ask the Agent to repair and verify the LaTeX project and keep a source record. For the build below install Python 3.10+, latexmk, pdfLaTeX and Poppler’s `pdftotext`. The last tool is required by `--expect-ref` and `--expect-text`. If unavailable, that check remains unverified and the script returns `needs_review`. Replace `<skill-dir>` with the installation directory. Choose a new build directory for every independent run.

```sh
python3 <skill-dir>/scripts/verify_build.py main.tex --engine pdflatex --build-dir check --expect-class article --expect-label sec:method 1 --expect-ref sec:method "See Section {ref}."
```

Illustrative output excerpt from `check/verification.json` follows. The full report also contains the command, pass counts, diagnostics, project-relative input paths with SHA-256 digests and the PDF checksum.

```json
{"status":"verified","pdf":"main.pdf","return_code":0,"diagnostics":[]}
```

An example per-case evidence entry is `{"target":"main.tex:5","source":"main.tex:5 (fixture input)","item":"s=x/x_0"}`. Use the actual contract's field names. If the reference target is removed, the helper reports `needs_review` even if TeX writes a PDF. A missing class yields `failed` and a source-location diagnostic when available. The helper deliberately leaves scientific and visual checks to the Agent.

### Illustrative contract check

With `main.tex` and `result.json` side by side, save the following as the example `case.json`. It represents a deliberately small interface and is not a specification of the official case format.

```json
{"case_id":"demo","output_contract":{"type":"object","required":["case_id","artifact","status"],"properties":{"artifact":{"type":"string"},"status":{"enum":["complete","partial"]}}}}
```

Example `result.json`:

```json
{"case_id":"demo","artifact":"main.tex","status":"complete","evidence":[{"source":"main.tex:5 (input)","target":"main.tex:5","item":"s=x/x_0"}],"changes":["Verified the existing section reference and formula without editing."],"uncertainty":["Page layout requires visual review."]}
```

Run `python3 <skill-dir>/scripts/check_result.py case.json result.json --build-report check/verification.json`. With Poppler's `pdftotext` available, this fixture's class, final section number and printed reference pass and `checked_files` contains `main.tex`. Changing the result path to `missing.tex` yields `invalid`. Inserting an earlier numbered section shifts `sec:method` to 2 and a fresh build reports `needs_review` for the specified numbering and printed phrase.
