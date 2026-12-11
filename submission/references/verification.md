# Verification and delivery

1. Walk the actual task's acceptance items and verify requested sections, edits, target format, template metadata, terminology and any bilingual output. Use the original material and the [evidence guide](evidence.md) for scientific checks. In a template migration, check each changed float, heading, citation and label where the old and new builds differ.
2. Rebuild the actual deliverable tree in a fresh build directory, using the required working directory. Check engine exit, bibliography and reference convergence, log diagnostics, and that the current build emitted a PDF. Inspect the affected pages using available rendering tools. Check spurious placeholder text, glyphs, bounding boxes, float captions and table edges. If layout render is unavailable, use PDF text extraction where possible and record the unverified layout. Treat warnings such as overfull boxes using the actual affected pages. A provided fragment can be built in the authorized template or in a clearly identified verification wrapper.
3. Keep editable source and all project-local assets needed to rebuild. For reproducibility record the command, working directory, actual compiler and distribution, observed LaTeX and bibliography passes, relevant packages/class/font versions or located files, log/report paths and any unresolved warnings. `verification.json` provides raw build observations. Add version checks or relevant log lines where the recipe requires more. Include requested PDFs or previews, and render Office/slide/diagram artifacts if the Harbor contract applies to them. A build checksum identifies the observed binary and does not guarantee that TeX timestamps or metadata will be byte-identical on later runs.
4. Read the contract and task while planning delivery. List the required output-relative paths in the working notes, including the main manuscript, project-local inputs and any named sidecars. For prose such as “return the revised source and change record”, choose concrete filenames where unspecified. Write the result using the exact case fields. Check the delivered tree and its fresh build report. For example, when the case specifies a change record in prose:

```sh
python3 /skills/weekly-skill/scripts/check_result.py /input/case.json /app/output/result.json --file changes.md --build-report /app/work/final-check/verification.json
```

The checker reads declared schema fields such as `artifact`, `main_tex` and `artifacts[].path`, and literal filenames in contract lists such as `required_files`. A custom schema can mark a path with `"x-artifact":true`. For an existing custom contract, use repeatable `--artifact /pointer`, `--require /pointer` and `--file relative/path` without changing its shape. Check the resulting `checked_files` against the inventory. Every checked path must resolve to a nonempty regular file inside the output root.

A successful `verify_build.py` report includes `project_input_sha256`, keyed by project-relative path. It covers the entry file and the project inputs observed in the TeX recorder, backend logs and latexmk database, including local bibliography styles. With `--build-report`, delivery verification rehashes the current file bytes. If an input changed, or an older report lacks complete hashes, rebuild the final tree in a fresh directory and supply the new report. Identical bytes still match after a timestamp change.

The static scan follows literal TeX includes, bibliography and graphic references. Macro-built paths, conditional branches, local classes, fonts, graphics search paths and custom recipes require the actual final build. Pass its report to check the observed project inputs in their build working directory. For a custom build, examine its own recorder and backend logs. Exit 0 indicates the implemented structural checks passed, 1 indicates invalid delivery, and 2 indicates manual review or a CLI error. Review the original wording and document each unresolved item, including for partial deliveries.

## Check explicit manuscript requirements

Add only the options supported by the case or an authorized baseline. Each expectation is recorded together with its result in `manuscript_checks`. An unmet expectation or an unavailable PDF text extractor gives `needs_review` after an otherwise successful build.

| Option | Evidence |
| --- | --- |
| `--expect-class NAME`, `--expect-class-option OPTION`, `--expect-package NAME` | The final log identifies the class and loaded packages. A literal entry-file class declaration supplies the options. An option reported unused by LaTeX fails the check. Check macro-generated options and their layout effects in the template and PDF. |
| `--expect-input PATH SHA256` | The digest of the compiled project input must match the supplied original. Use this when the template version or an unchanged resource is required. |
| `--expect-label KEY NUMBER` | Final label number and its auxiliary file/line. The helper follows included auxiliary files. Where a reference could resolve to the wrong existing label, also check the specific use site and the printed phrase. |
| `--expect-text "PHRASE"` | Case-sensitive, whitespace-normalized text on one PDF page and matching page indices. Use a distinctive required title, metadata value or cross-reference in context. Inspect placement, cropping and mathematical typography on the rendered page. |

## Rebuild as the author

Copy the editable project to a new directory with its relative structure, omitting previous build outputs. From its project root run the installed `verify_build.py` with the report's `rebuild_arguments`, replacing `<fresh-build-dir>` with a new empty directory. Keep the stated TeX distribution, tools and required fonts available. The report records compiler and backend banners, class/package declarations, and the font files visible in the recorder. When a particular font version matters, inspect the rendered PDF and record the installed file/version or digest. Compare the new input digests, resolved labels and manuscript checks. Supply the new build report to delivery verification at the new location.
