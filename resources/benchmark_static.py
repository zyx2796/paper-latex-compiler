#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
benchmark_static.py - deterministic static-analysis detection matrix for the
LaTeX build pipeline (no TeX installation required).

Generates one synthetic fixture per known static-issue class plus a clean
baseline, runs the same `analyze_project` pass used by `latex_build.py
--rebuild`, and prints a measured detection matrix (which fixture triggered
which issue types, with file+line evidence present or not).

Usage:
    python3 benchmark_static.py            # print matrix JSON
    python3 benchmark_static.py --out DIR  # also save JSON to DIR/static_matrix.json
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import latex_build  # noqa: E402

BASE_TEX = r"""\documentclass{article}
\usepackage{graphicx}
\begin{document}
\section{Intro}\label{sec:intro}
As shown in Figure~\ref{fig:demo} \cite{roe2021}.
\begin{figure}[h]
  \centering
  \includegraphics[width=.5\textwidth]{demo}
  \caption{Demo figure.}\label{fig:demo}
\end{figure}
\bibliographystyle{plain}
\bibliography{refs}
\end{document}
"""

BASE_BIB = """@article{roe2021,
  author = {Roe, Jane},
  title = {Synthetic study},
  journal = {J. Synth. Results},
  year = {2021},
}
"""


def fixture(name: str, tex: str, bib: str | None = None, main: str = "main.tex") -> dict:
    return {"name": name, "tex": tex, "bib": bib if bib is not None else BASE_BIB, "main": main}


def build_fixtures() -> list[dict]:
    fx = [fixture("00_clean_baseline", BASE_TEX)]
    fx.append(fixture("01_unclosed_itemize", BASE_TEX.replace(
        "\\end{document}", "\\begin{itemize}\n  \\item one\n\\end{document}")))
    fx.append(fixture("02_mismatched_environment", BASE_TEX.replace(
        "\\begin{figure}[h]", "\\begin{table}[h]")))
    fx.append(fixture("03_unmatched_env_end", BASE_TEX.replace(
        "\\bibliographystyle{plain}", "\\end{figure}\n\\bibliographystyle{plain}")))
    fx.append(fixture("04_duplicate_label", BASE_TEX.replace(
        "\\caption{Demo figure.}\\label{fig:demo}",
        "\\caption{Demo figure.}\\label{fig:demo}\n\\label{fig:demo}")))
    fx.append(fixture("05_unresolved_ref", BASE_TEX.replace(
        "\\ref{fig:demo}", "\\ref{fig:missing}")))
    fx.append(fixture("06_unresolved_cite", BASE_TEX.replace(
        "\\cite{roe2021}", "\\cite{doe2024}")))
    fx.append(fixture("07_duplicate_bib_key", BASE_TEX, bib=BASE_BIB + BASE_BIB.replace("roe2021", "roe2021")))
    fx.append(fixture("08_encoding_warning",
                      BASE_TEX.encode("utf-8").decode("utf-8").replace("Demo figure.", "Demo \udcfffigure\u00a0data."),
                      bib=BASE_BIB))
    return fx


def run_matrix(fixtures: list[dict]) -> list[dict]:
    rows = []
    with tempfile.TemporaryDirectory() as td:
        for fx in fixtures:
            proj = os.path.join(td, fx["name"])
            os.makedirs(proj, exist_ok=True)
            with open(os.path.join(proj, fx["main"]), "w", encoding="utf-8", errors="surrogateescape") as fh:
                fh.write(fx["tex"])
            with open(os.path.join(proj, "refs.bib"), "w", encoding="utf-8") as fh:
                fh.write(fx["bib"])
            inv = latex_build.inventory_project(__import__("pathlib").Path(proj).resolve())
            analysis = latex_build.analyze_project(proj, inv)
            issues = analysis["static_issues"]
            types = sorted({i["type"] for i in issues})
            with_evidence = sum(1 for i in issues if (i.get("file") and (i.get("line") or 0) >= 1) or i.get("evidence"))
            rows.append({
                "fixture": fx["name"],
                "issue_count": len(issues),
                "issue_types": types,
                "issues_with_file_line_evidence": with_evidence,
                "sample": [{"type": i["type"], "file": i.get("file"), "line": i.get("line"),
                            "evidence": (i.get("evidence") or "")[:60]}
                           for i in issues[:2]],
            })
    return rows


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default=None, help="optional path to save the matrix JSON")
    a = ap.parse_args(argv)
    rows = run_matrix(build_fixtures())
    clean = rows[0]
    payload = {
        "_notice": "Synthetic deterministic fixtures; measured locally, no TeX installation required.",
        "static_issue_classes_covered": sorted({
            "unclosed_environment", "mismatched_environment", "unmatched_environment_end",
            "duplicate_label", "unresolved_ref", "unresolved_cite", "missing_cited_bib_key",
            "duplicate_bib_key", "source_encoding"}),
        "baseline_clean": {"fixture": clean["fixture"], "issue_count": clean["issue_count"]},
        "matrix": rows,
    }
    payload["all_detected"] = all(r["issue_count"] >= 1 for r in rows[1:]) and clean["issue_count"] == 0
    payload["all_have_evidence"] = all(r["issues_with_file_line_evidence"] >= 1 for r in rows[1:])
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    if a.out:
        os.makedirs(a.out, exist_ok=True)
        with open(os.path.join(a.out, "static_matrix.json"), "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False, indent=2)


if __name__ == "__main__":
    main()
