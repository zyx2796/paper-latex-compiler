#!/usr/bin/env python3
"""Positive and negative synthetic self-tests; real TeX is optional and explicit."""

import argparse
import sys
import json
from pathlib import Path
import re
import shutil
import sys
import tempfile
from types import SimpleNamespace

sys.dont_write_bytecode = True
import latex_build as lb


def require(condition, message, checks):
    if not condition:
        raise AssertionError(message)
    checks.append(message)


def options(project, main, case, task, outdir, rebuild=False, no_compile=False, attempt=None, engine="pdflatex"):
    return SimpleNamespace(
        project=str(project), main=main, case=str(case), task=str(task),
        outdir=str(outdir), rebuild=rebuild, no_compile=no_compile,
        attempt=attempt, engine=engine,
    )


def test_layout(root, checks):
    all_files = sorted(path for path in root.rglob("*") if path.is_file() and not path.is_symlink())
    # Python bytecode caches are runtime artifacts, never shipped content.
    files = [path for path in all_files if "__pycache__" not in path.parts and path.suffix != ".pyc"]
    require(len(files) <= 50, "layout: at most 50 files", checks)
    require(all(path.stat().st_size <= 500 * 1024 for path in files), "layout: every file is at most 500 KiB", checks)
    require(sum(path.stat().st_size for path in files) <= 2 * 1024 * 1024, "layout: total size is at most 2 MiB", checks)
    texts = {}
    non_utf8 = []
    for path in files:
        try:
            texts[path] = path.read_bytes().decode("utf-8")
        except UnicodeDecodeError:
            non_utf8.append(str(path))
    require(not non_utf8, "layout: every shipped file is UTF-8 text", checks)
    skill = root / "SKILL.md"
    require(len(texts[skill].splitlines()) <= 180, "layout: SKILL.md has at most 180 lines", checks)
    require("deliver.py plan" in texts[skill] and "deliver.py finish" in texts[skill],
            "layout: SKILL.md documents the plan/finish entry points", checks)
    match = re.match(r"\A---\n(?P<body>.*?)\n---\n", texts[skill], re.DOTALL)
    require(match is not None, "layout: valid frontmatter delimiters", checks)
    fields = {}
    for line in match.group("body").splitlines():
        pair = re.match(r"^([A-Za-z_][A-Za-z0-9_-]*):\s*(.*)$", line)
        require(pair is not None, "layout: frontmatter uses simple key/value lines", checks)
        fields[pair.group(1)] = pair.group(2)
    require(set(fields) == {"name", "description"}, "layout: frontmatter contains only name/description", checks)
    require(fields.get("name") == "weekly-skill", "layout: frontmatter name is weekly-skill", checks)
    personal_path = re.compile("C:" + r"\\Users\\" + "|/Use" + "rs/|/ho" + "me/")
    require(not any(personal_path.search(text) for text in texts.values()), "layout: no personal machine paths", checks)
    require("SYNTHETIC" in texts[root / "resources/fixtures/synthetic_tex_log.txt"], "layout: bad log is marked synthetic", checks)


def test_synthetic_log(resources, checks):
    fixture = resources / "fixtures" / "synthetic_tex_log.txt"
    text = fixture.read_text(encoding="utf-8")
    first = lb.parse_tex_log(text, "/virtual/build")
    second = lb.parse_tex_log(text, "/virtual/build")
    require(first == second, "negative: synthetic bad-log parsing is deterministic", checks)
    require(len(first["errors"]) == 4, "negative: all four synthetic errors are parsed", checks)
    undefined, mismatch, braces, opaque = first["errors"]
    require(undefined["type"] == "undefined_control_sequence" and undefined["line"] == 9, "negative: undefined command and line are parsed", checks)
    require(mismatch["type"] == "environment_mismatch", "negative: environment mismatch is classified", checks)
    require(braces["file"] == "chapter.tex" and braces["line"] == 4, "negative: file-line error location is retained", checks)
    require(opaque["fix_candidates"] == [], "negative: opaque error has no invented fix", checks)
    require(len(first["rerun_warnings"]) == 1, "negative: rerun warning is detected", checks)


def test_positive(resources, temporary, checks):
    project = resources / "template"
    case = resources / "case.example.json"
    task = resources / "task.example.md"
    outdir = Path(temporary) / "positive-output"
    original_hash = lb.sha256_file(project / "main.tex")
    result = lb.run_build(options(project, "main.tex", case, task, outdir, no_compile=True, attempt="initial"))
    require(result["compile_status"] == "skipped" and result["success"] is False, "positive: explicit no-compile is honestly skipped", checks)
    require(result["static_issues"] == [], "positive: valid synthetic labels and bibliography have no static issues", checks)
    require(result["verification"]["references_resolved"] and result["verification"]["citations_and_bibliography_resolved"], "positive: references and citations resolve statically", checks)
    editable = outdir / "source-copy" / "main.tex"
    require(editable.is_file() and result["pdf"] is None, "positive: editable source exists without a fabricated PDF", checks)
    original = editable.read_text(encoding="utf-8")
    editable.write_text(original.replace("\\end{document}", "Synthetic retained edit.\n\\end{document}"), encoding="utf-8", newline="\n")
    final = lb.run_build(options(project, "main.tex", case, task, outdir, rebuild=True, no_compile=True, attempt="final"))
    require("Synthetic retained edit." in editable.read_text(encoding="utf-8"), "positive: rebuild preserves model edits", checks)
    require(any(item["path"] == "main.tex" and item["change"] == "modified" for item in final["changes"]), "positive: final hash diff records the edit", checks)
    require(lb.sha256_file(project / "main.tex") == original_hash, "positive: original input remains byte-identical", checks)
    require((outdir / "attempts/initial/result.json").is_file() and (outdir / "attempts/final/result.json").is_file(), "positive: initial and final evidence are both retained", checks)


def test_negative(temporary, checks):
    root = Path(temporary) / "negative-project"
    root.mkdir()
    main = root / "main.tex"
    main.write_text(
        "\\documentclass{article}\n\\begin{document}\n"
        "\\label{duplicate}\n\\section{A}\\label{duplicate}\n"
        "Missing \\ref{absent-label} and \\cite{present,absent-key}.\n"
        "\\begin{foo}\n\\end{bar}\n\\end{document}\n",
        encoding="utf-8", newline="\n",
    )
    (root / "refs.bib").write_text("@article{present, title={Synthetic}, author={Example}, year={2026}}\n", encoding="utf-8", newline="\n")
    case = root / "case.json"
    case.write_text(json.dumps({"case_id": "synthetic-negative", "output_contract": {"fields": ["case_id", "custom_required"]}}), encoding="utf-8")
    task = root / "task.md"
    task.write_text("SYNTHETIC NEGATIVE SELFTEST ONLY\n", encoding="utf-8")
    original_hash = lb.sha256_file(main)
    outdir = Path(temporary) / "negative-output"
    result = lb.run_build(options(root, "main.tex", case, task, outdir, attempt="initial"))
    types = {item["type"] for item in result["static_issues"]}
    expected = {"duplicate_label", "unresolved_ref", "unresolved_cite", "missing_cited_bib_key", "mismatched_environment"}
    require(expected <= types, "negative: broken project reports all expected issue classes", checks)
    require(result["compile_status"] in {"unavailable", "failed"} and result["success"] is False, "negative: broken or unavailable build never claims success", checks)
    if result["compile_status"] == "unavailable":
        require(result["compiler"]["commands"] == [] and result["pdf"] is None, "negative: unavailable TeX has no fake commands or PDF", checks)
        require(not (outdir / "main.pdf").exists(), "negative: unavailable TeX leaves no PDF artifact", checks)
    else:
        require(result["compiler"]["commands"] and result["errors"], "negative: real failed build retains commands and parsed errors", checks)
    require(result["custom_required"] is None and "custom_required" in result["unpopulated_contract_fields"], "negative: unknown contract field remains an explicit null", checks)
    require(result["status"] == "partial" and result["uncertainty"], "negative: partial status and limitations are disclosed", checks)
    require(lb.sha256_file(main) == original_hash, "negative: failed build does not modify original source", checks)


def test_actual_positive(resources, temporary, engine, checks):
    if not shutil.which(engine) and not shutil.which("latexmk"):
        return "unavailable_not_run"
    outdir = Path(temporary) / "actual-positive-output"
    result = lb.run_build(options(
        resources / "template", "main.tex", resources / "case.example.json",
        resources / "task.example.md", outdir, attempt="actual", engine=engine,
    ))
    require(result["compile_status"] == "success" and result["success"] is True, "actual: real synthetic project compiles and converges", checks)
    require(result["verification"]["build_ready"], "actual: PDF, references, and citations pass final checks", checks)
    pdf = outdir / result["pdf"]
    require(pdf.is_file() and pdf.read_bytes().startswith(b"%PDF-"), "actual: delivered PDF has a valid signature", checks)
    require(result["compiler"]["commands"] and result["build_log"], "actual: real command and log evidence exists", checks)
    if result["compiler"].get("fallbacks"):
        require(result["compiler"]["commands"][0].get("superseded") is True, "actual: unusable latexmk is retained as superseded evidence", checks)
    edited = outdir / "source-copy" / "main.tex"
    edited.write_text(edited.read_text(encoding="utf-8").replace("\\bibliographystyle{plain}", "A synthetic rebuild sentence.\\par\n\\bibliographystyle{plain}"), encoding="utf-8", newline="\n")
    final = lb.run_build(options(
        resources / "template", "main.tex", resources / "case.example.json",
        resources / "task.example.md", outdir, rebuild=True, attempt="final", engine=engine,
    ))
    require(final["compile_status"] == "success" and final["success"] is True, "actual: edited source-copy rebuild compiles and converges", checks)
    require("A synthetic rebuild sentence." in edited.read_text(encoding="utf-8"), "actual: rebuild preserves the edited source text", checks)
    require(any(item["path"] == "main.tex" and item["change"] == "modified" for item in final["changes"]), "actual: rebuild records the source hash change", checks)
    require((outdir / "logs" / "actual" / "build.log").is_file() and (outdir / "logs" / "final" / "build.log").is_file(), "actual: initial and final build logs are retained", checks)
    final_pdf = outdir / final["pdf"]
    require(final_pdf.is_file() and final_pdf.read_bytes().startswith(b"%PDF-"), "actual: final rebuilt PDF has a valid signature", checks)
    return "passed"


def test_deliver_bundle(resources, checks):
    """deliver.py must resolve contracts from real artifacts and never invent a PDF."""
    sys.path.insert(0, str(resources))
    import deliver

    import contextlib
    import io

    with contextlib.redirect_stdout(io.StringIO()):
        deliver.selftest()
    checks.append("deliver: contract resolution, honest null pdf, docs and diff")
    require((resources / "deliver.py").is_file() and (resources.parent / "examples" / "walkthrough.md").is_file(),
            "layout: delivery script and walkthrough are bundled", checks)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--with-tex", action="store_true", help="Additionally run a real positive build; never installs TeX")
    parser.add_argument("--engine", choices=("pdflatex", "xelatex", "lualatex"), default="pdflatex")
    args = parser.parse_args(argv)
    resources = Path(__file__).resolve().parent
    root = resources.parent
    checks = []
    actual = "not_requested"
    try:
        test_layout(root, checks)
        test_synthetic_log(resources, checks)
        test_deliver_bundle(resources, checks)
        with tempfile.TemporaryDirectory(prefix="latex-skill-selftest-") as temporary:
            test_positive(resources, temporary, checks)
            test_negative(temporary, checks)
            if args.with_tex:
                actual = test_actual_positive(resources, temporary, args.engine, checks)
    except Exception as error:
        print(json.dumps({"ok": False, "checks": checks, "error": str(error), "actual_tex_test": actual}, ensure_ascii=False, indent=2))
        return 1
    print(json.dumps({
        "ok": True,
        "positive": "passed",
        "negative": "passed",
        "check_count": len(checks),
        "actual_tex_test": actual,
        "actual_compilation_claimed": actual == "passed",
        "fixtures": "synthetic only",
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
