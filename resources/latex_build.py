#!/usr/bin/env python3
"""Stdlib-only safe-copy LaTeX builds, repair rebuilds, and honest evidence."""

import argparse
import bisect
import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time

TOOL_NAME = "latex_build.py"
TOOL_VERSION = "2.1.0"
COPY_MARKER = ".latex-build-source-copy.json"
MAX_ENGINE_PASSES = 4
COMMAND_TIMEOUT_SECONDS = 180
SOURCE_EXTENSIONS = {".tex", ".bib", ".cls", ".sty"}
EDITABLE_EXTENSIONS = SOURCE_EXTENSIONS | {
    ".bst", ".def", ".cfg", ".clo", ".fd", ".bbx", ".cbx", ".lbx",
    ".ins", ".dtx", ".ist", ".mst", ".lua",
}
ASSET_EXTENSIONS = {
    ".pdf", ".png", ".jpg", ".jpeg", ".eps", ".svg", ".gif", ".bmp",
    ".webp", ".csv", ".tsv", ".dat", ".txt", ".ttf", ".otf", ".pfb",
    ".afm", ".tfm", ".enc", ".map", ".json", ".xml",
}
LOGGED_SOURCE_EXTENSIONS = EDITABLE_EXTENSIONS | {".vrb", ".toc", ".aux"}
BASE_RESULT_FIELDS = [
    "case_id", "success", "compile_status", "engine", "passes", "errors",
    "warnings", "rerun_warnings", "converged", "static_issues",
    "static_issue_ids", "artifacts", "provenance", "output_contract_fields",
    "unpopulated_contract_fields",
]


class BuildInputError(ValueError):
    """Invalid or unsafe input paths/configuration."""


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def sha256_file(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_bytes(path):
    with Path(path).open("rb") as handle:
        return handle.read()


def decode_utf8(data):
    return data.decode("utf-8")


def load_json(path):
    value = json.loads(decode_utf8(read_bytes(path)))
    if not isinstance(value, dict):
        raise BuildInputError("Case JSON must contain an object: %s" % path)
    return value


def json_write_atomic(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    fd, temporary = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(payload)
        os.replace(temporary, str(path))
    except Exception:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise


def text_write(path, text):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)


def is_within(path, directory):
    try:
        Path(path).resolve().relative_to(Path(directory).resolve())
        return True
    except ValueError:
        return False


def relative_posix(path, root):
    try:
        return Path(path).resolve().relative_to(Path(root).resolve()).as_posix()
    except ValueError:
        return Path(path).resolve().as_posix()


INCLUDE_PATTERN = re.compile(r"\\(?:input|include|subfile|InputIfFileExists)\s*\{([^{}]+)\}")


def detect_main(project, main_arg=None):
    """Locate the root .tex instead of guessing from a filename.

    Score = document class presence + number of existing \\input targets +
    \\begin{document} - penalty when the file is itself included by another.
    Returns {main, confidence, candidates:[{main,score,reason}]}.
    """
    project = Path(project).resolve()
    explicit = str(main_arg or "").strip()
    if explicit and explicit.lower() not in {"auto", "detect"}:
        candidate = Path(explicit).expanduser()
        if not candidate.is_absolute():
            candidate = project / candidate
        candidate = candidate.resolve()
        if is_within(candidate, project) and candidate.is_file() and candidate.suffix.lower() == ".tex":
            return {"main": relative_posix(candidate, project), "confidence": "explicit", "candidates": []}
        raise BuildInputError("Explicit --main is not an existing .tex inside the project: %s" % explicit)
    tex_files = []
    for root, dirs, names in os.walk(str(project)):
        dirs[:] = sorted(d for d in dirs if d not in {".git", ".svn", ".hg"})
        for name in sorted(names):
            path = Path(root) / name
            if path.suffix.lower() == ".tex" and path.is_file() and not path.is_symlink():
                tex_files.append(path)
    if not tex_files:
        raise BuildInputError("No .tex file found inside the project")
    texts, included = {}, set()
    for path in tex_files:
        text = read_bytes(path).decode("utf-8", errors="replace")
        texts[relative_posix(path, project)] = text
        for match in INCLUDE_PATTERN.finditer(strip_comments(text)):
            target = match.group(1).strip()
            base = Path(target)
            for suffix in ("", ".tex"):
                candidate = path.parent / (str(base) + suffix)
                if candidate.is_file():
                    included.add(relative_posix(candidate, project))
    candidates = []
    for relpath, text in texts.items():
        clean = strip_comments(text)
        score, reasons = 0, []
        if re.search(r"\\documentclass", clean):
            score += 40
            reasons.append("has \\documentclass")
        if re.search(r"\\begin\s*\{document\}", clean):
            score += 5
            reasons.append("has document body")
        targets = [m.group(1).strip() for m in INCLUDE_PATTERN.finditer(clean)]
        score += 3 * len(targets)
        if targets:
            reasons.append("includes %d file(s)" % len(targets))
        if relpath in included:
            score -= 30
            reasons.append("is included by another file")
        stem = Path(relpath).stem.lower()
        if stem in {"main", "thesis", "paper", "manuscript", "ms", "article", "root", "document"}:
            score += 4
            reasons.append("conventional root name")
        score += min(len(clean) // 4000, 3)
        candidates.append({"main": relpath, "score": score, "reason": "; ".join(reasons) or "no structural signal"})
    candidates.sort(key=lambda item: (-item["score"], item["main"]))
    best = candidates[0]
    if best["score"] <= 0:
        raise BuildInputError(
            "Could not identify a root .tex (no file has \\documentclass). Pass --main explicitly. Candidates: %s"
            % ", ".join(item["main"] for item in candidates[:5])
        )
    return {"main": best["main"], "confidence": "structural" if best["score"] >= 40 else "weak", "candidates": candidates}


def detect_engine_hint(project):
    """Engine the document actually needs, inferred from class/packages."""
    project = Path(project).resolve()
    chunks = []
    for path in sorted(project.rglob("*.tex")):
        if path.is_file() and not path.is_symlink():
            try:
                chunks.append(read_bytes(path).decode("utf-8", errors="replace"))
            except OSError:
                continue
    text = strip_comments("\n".join(chunks))
    for engine, markers in (
        ("lualatex", ("luatexja", "luacode", "\\directlua")),
        ("xelatex", ("ctex", "xeCJK", "fontspec", "unicode-math", "setCJKmainfont", "polyglossia", "xeCJKfntef")),
    ):
        hits = [marker for marker in markers if marker in text]
        if hits:
            return engine, "document uses %s, which requires %s" % (", ".join(hits[:4]), engine)
    return "pdflatex", "no XeTeX/LuaTeX-only package detected; pdflatex is the default"


ENGINE_RETRY_MARKERS = (
    "fontspec", "xecjk", "ctex", "unicode", "invalid utf-8", "not set up for use with latex",
    "luaotfload", "cannot use `fontspec' with", "utf8x", "invalid character", "missing character",
    "font mapping", "only works with xetex", "requires xelatex", "requires lualatex",
)


def engine_failure_suggests_other_engine(parsed):
    text = " ".join(
        str(item.get("message", "")) + " " + str(item.get("context", ""))
        for item in (parsed.get("errors") or [])
    ).lower()
    return any(marker in text for marker in ENGINE_RETRY_MARKERS)


PROJECT_NAME_HINTS = ("project", "paper", "manuscript", "latex", "src", "workspace", "source", "submission")
SKIP_DIR_NAMES = {".git", ".svn", ".hg", "__pycache__", "source-copy", "output", "out", "node_modules", ".venv"}


def _has_documentclass(directory):
    for path in sorted(Path(directory).glob("*.tex")):
        if path.is_file() and not path.is_symlink():
            try:
                if re.search(r"\\documentclass", strip_comments(read_bytes(path).decode("utf-8", errors="replace"))):
                    return True
            except OSError:
                continue
    return False


def discover_project(start=None):
    """Find the LaTeX project without assuming a fixed directory name.

    Prefers a shallow directory that directly holds a \\documentclass file,
    honours conventional names (project/paper/manuscript/...), and never
    descends into build outputs such as source-copy/ or out/.
    """
    bases = []
    if start and str(start).lower() not in {"auto", ""}:
        bases.append(Path(start).expanduser())
    for fallback in ("/input", "."):
        path = Path(fallback)
        if path.is_dir():
            bases.append(path)
    for base in bases:
        try:
            base = base.resolve()
        except OSError:
            continue
        if not base.is_dir():
            continue
        roots = []
        for directory in [base] + [p for p in base.rglob("*") if p.is_dir() and p.name not in SKIP_DIR_NAMES]:
            try:
                depth = len(directory.relative_to(base).parts)
            except ValueError:
                continue
            if depth > 2 or any(part in SKIP_DIR_NAMES for part in directory.relative_to(base).parts):
                continue
            if _has_documentclass(directory):
                tex_count = sum(1 for _ in directory.glob("*.tex"))
                roots.append((depth, directory.name.lower() not in PROJECT_NAME_HINTS, -tex_count, str(directory), directory))
        if roots:
            roots.sort()
            return roots[0][4]
        if any(base.rglob("*.tex")):
            return base
    raise BuildInputError(
        "No LaTeX project found. Pass --project explicitly; searched %s"
        % ", ".join(str(b) for b in bases)
    )


def validate_paths(project_arg, main_arg, case_arg, task_arg, outdir_arg):
    project = discover_project(project_arg)
    case = Path(case_arg).expanduser().resolve()
    task = Path(task_arg).expanduser().resolve()
    outdir = Path(outdir_arg).expanduser().resolve()
    if not project.is_dir():
        raise BuildInputError("Project is not a directory: %s" % project)
    detected = detect_main(project, main_arg)
    main = (project / detected["main"]).resolve()

    if not is_within(main, project) or not main.is_file() or main.suffix.lower() != ".tex":
        raise BuildInputError("Main must be an existing .tex file inside the project")
    if not case.is_file() or not task.is_file():
        raise BuildInputError("Case and task must be existing files")
    # Both containment directions are rejected: neither source nor outputs may be nested.
    if is_within(outdir, project) or is_within(project, outdir):
        raise BuildInputError("Output directory and project must not contain one another")
    if outdir.exists() and not outdir.is_dir():
        raise BuildInputError("Output path exists but is not a directory")
    return project, main, case, task, outdir


def inventory_project(project):
    project = Path(project).resolve()
    records = []
    skipped = []
    for root, dirs, names in os.walk(str(project)):
        dirs[:] = sorted(d for d in dirs if d not in {".git", ".svn", ".hg"})
        for name in sorted(names):
            path = Path(root) / name
            rel = path.relative_to(project).as_posix()
            suffix = path.suffix.lower()
            if suffix == ".tex":
                kind = "tex"
            elif suffix == ".bib":
                kind = "bib"
            elif suffix == ".cls":
                kind = "cls"
            elif suffix == ".sty":
                kind = "sty"
            elif suffix in ASSET_EXTENSIONS:
                kind = "asset"
            else:
                kind = "other"
            record = {"path": rel, "kind": kind, "symlink": path.is_symlink()}
            if path.is_symlink():
                record.update({"size": None, "sha256": None})
                skipped.append({"path": rel, "reason": "symbolic link not followed"})
            elif path.is_file():
                data = read_bytes(path)
                record.update({"size": len(data), "sha256": sha256_bytes(data)})
            else:
                record.update({"size": None, "sha256": None})
                skipped.append({"path": rel, "reason": "not a regular file"})
            records.append(record)
    records.sort(key=lambda item: item["path"])
    return {
        "files": records,
        "tex_files": [r["path"] for r in records if r["kind"] == "tex"],
        "bib_files": [r["path"] for r in records if r["kind"] == "bib"],
        "class_files": [r["path"] for r in records if r["kind"] == "cls"],
        "style_files": [r["path"] for r in records if r["kind"] == "sty"],
        "assets": [r["path"] for r in records if r["kind"] == "asset"],
        "other_files": [r["path"] for r in records if r["kind"] == "other"],
        "skipped": skipped,
    }


def strip_comments(text):
    output = []
    for line in text.splitlines(True):
        cut = None
        for index, char in enumerate(line):
            if char != "%":
                continue
            slashes = 0
            cursor = index - 1
            while cursor >= 0 and line[cursor] == "\\":
                slashes += 1
                cursor -= 1
            if slashes % 2 == 0:
                cut = index
                break
        if cut is None:
            output.append(line)
        else:
            ending = "\n" if line.endswith("\n") else ""
            output.append(" " * cut + ending)
    return "".join(output)


def mask_verbatim(text):
    pattern = re.compile(
        r"\\begin\{(verbatim\*?|lstlisting|minted|comment)\}.*?"
        r"\\end\{\1\}",
        re.DOTALL,
    )

    def blank(match):
        return "".join("\n" if char == "\n" else " " for char in match.group(0))

    return pattern.sub(blank, text)


def clean_tex(text):
    return mask_verbatim(strip_comments(text))


def line_starts(text):
    return [0] + [match.end() for match in re.finditer("\n", text)]


def position(starts, offset):
    index = bisect.bisect_right(starts, offset) - 1
    return index + 1, offset - starts[index] + 1


def source_line(text, line):
    lines = text.splitlines()
    if 1 <= line <= len(lines):
        return lines[line - 1].strip()[:300]
    return ""


def occurrence(text, starts, match, key, command):
    line, column = position(starts, match.start())
    return {
        "key": key,
        "file": None,
        "line": line,
        "column": column,
        "command": command,
        "evidence": source_line(text, line),
    }


def extract_tex_occurrences(text):
    clean = clean_tex(text)
    starts = line_starts(clean)
    labels = []
    references = []
    citations = []
    for match in re.finditer(r"\\label\s*\{([^{}]+)\}", clean):
        item = occurrence(clean, starts, match, match.group(1).strip(), "label")
        if item["key"]:
            labels.append(item)
    ref_commands = (
        "autoref|pageref|nameref|eqref|vref|fref|Cref|cref|Ref|ref"
    )
    ref_pattern = re.compile(
        r"\\(?P<cmd>" + ref_commands + r")\s*\*?\s*"
        r"(?:\[[^\]]*\]\s*)?\{(?P<keys>[^{}]*)\}"
    )
    for match in ref_pattern.finditer(clean):
        for key in match.group("keys").split(","):
            key = key.strip()
            if key:
                item = occurrence(clean, starts, match, key, match.group("cmd"))
                references.append(item)
    for match in re.finditer(r"\\hyperref\s*\[([^\]]+)\]", clean):
        key = match.group(1).strip()
        if key:
            references.append(occurrence(clean, starts, match, key, "hyperref"))
    cite_commands = (
        "citeyearpar|citeauthor|citeyear|citealp|citealt|parencite|textcite|"
        "autocite|footcite|smartcite|fullcite|citet|citep|nocite|cite"
    )
    cite_pattern = re.compile(
        r"\\(?P<cmd>" + cite_commands + r")\s*\*?\s*"
        r"(?:\[[^\]]*\]\s*){0,2}\{(?P<keys>[^{}]*)\}"
    )
    for match in cite_pattern.finditer(clean):
        for key in match.group("keys").split(","):
            key = key.strip()
            if key and key != "*":
                item = occurrence(clean, starts, match, key, match.group("cmd"))
                citations.append(item)
    bibitems = []
    for match in re.finditer(r"\\bibitem\s*(?:\[[^\]]*\]\s*)?\{([^{}]+)\}", clean):
        key = match.group(1).strip()
        if key:
            item = occurrence(clean, starts, match, key, "bibitem")
            item["entry_type"] = "bibitem"
            bibitems.append(item)
    environments = []
    env_pattern = re.compile(r"\\(?P<kind>begin|end)\s*\{(?P<name>[^{}]+)\}")
    for match in env_pattern.finditer(clean):
        line, column = position(starts, match.start())
        environments.append({
            "kind": match.group("kind"),
            "name": match.group("name").strip(),
            "line": line,
            "column": column,
            "evidence": source_line(clean, line),
        })
    return {
        "labels": labels,
        "references": references,
        "citations": citations,
        "bibitems": bibitems,
        "environments": environments,
    }


def extract_bib_entries(text):
    clean = strip_comments(text)
    starts = line_starts(clean)
    entries = []
    pattern = re.compile(
        r"@(?P<type>[A-Za-z]+)\s*[\{(]\s*(?P<key>[^,\s\}\)]+)\s*,",
        re.MULTILINE,
    )
    ignored = {"comment", "preamble", "string"}
    for match in pattern.finditer(clean):
        entry_type = match.group("type").lower()
        if entry_type in ignored:
            continue
        line, column = position(starts, match.start())
        entries.append({
            "key": match.group("key").strip(),
            "entry_type": entry_type,
            "file": None,
            "line": line,
            "column": column,
            "evidence": source_line(clean, line),
        })
    return entries


def make_issue(issue_type, severity, message, file, line, evidence, details=None):
    value = {
        "type": issue_type,
        "severity": severity,
        "message": message,
        "file": file,
        "line": line,
        "evidence": evidence or "",
        "details": details or {},
    }
    canonical = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    value["id"] = "LATEX-" + sha256_bytes(canonical.encode("utf-8"))[:16].upper()
    return value


def with_file(items, file):
    result = []
    for item in items:
        copied = dict(item)
        copied["file"] = file
        result.append(copied)
    return result


def environment_issues(environments, file):
    issues = []
    stack = []
    for token in environments:
        if token["kind"] == "begin":
            stack.append(token)
            continue
        name = token["name"]
        if not stack:
            issues.append(make_issue(
                "unmatched_environment_end", "error",
                "\\end{%s} has no matching \\begin." % name,
                file, token["line"], token["evidence"], {"environment": name},
            ))
            continue
        if stack[-1]["name"] == name:
            stack.pop()
            continue
        expected = stack[-1]["name"]
        issues.append(make_issue(
            "mismatched_environment", "error",
            "\\end{%s} closes \\begin{%s} instead of \\end{%s}." % (name, expected, expected),
            file, token["line"], token["evidence"],
            {"found": name, "expected": expected, "begin_line": stack[-1]["line"]},
        ))
        open_names = [entry["name"] for entry in stack]
        if name in open_names:
            while stack and stack[-1]["name"] != name:
                unclosed = stack.pop()
                issues.append(make_issue(
                    "unclosed_environment", "error",
                    "\\begin{%s} is not closed before \\end{%s}." % (unclosed["name"], name),
                    file, unclosed["line"], unclosed["evidence"],
                    {"environment": unclosed["name"], "closed_by": name},
                ))
            if stack:
                stack.pop()
    for unclosed in stack:
        issues.append(make_issue(
            "unclosed_environment", "error",
            "\\begin{%s} has no matching \\end." % unclosed["name"],
            file, unclosed["line"], unclosed["evidence"],
            {"environment": unclosed["name"]},
        ))
    return issues


def analyze_project(project, inventory=None):
    project = Path(project).resolve()
    inventory = inventory or inventory_project(project)
    labels = []
    references = []
    citations = []
    bib_entries = []
    issues = []
    analyzed_tex = []
    analyzed_bib = []
    for rel in inventory["tex_files"]:
        record = next(r for r in inventory["files"] if r["path"] == rel)
        if record["symlink"] or record["sha256"] is None:
            continue
        raw = read_bytes(project / rel)
        try:
            text = decode_utf8(raw)
        except UnicodeDecodeError:
            text = raw.decode("utf-8", errors="replace")
            issues.append(make_issue(
                "source_encoding", "warning", "TeX source is not valid UTF-8; replacement characters were used for static analysis.",
                rel, 1, "", {"encoding": "utf-8"},
            ))
        extracted = extract_tex_occurrences(text)
        labels.extend(with_file(extracted["labels"], rel))
        references.extend(with_file(extracted["references"], rel))
        citations.extend(with_file(extracted["citations"], rel))
        bib_entries.extend(with_file(extracted["bibitems"], rel))
        envs = with_file(extracted["environments"], rel)
        issues.extend(environment_issues(envs, rel))
        analyzed_tex.append(rel)
    for rel in inventory["bib_files"]:
        record = next(r for r in inventory["files"] if r["path"] == rel)
        if record["symlink"] or record["sha256"] is None:
            continue
        raw = read_bytes(project / rel)
        try:
            text = decode_utf8(raw)
        except UnicodeDecodeError:
            text = raw.decode("utf-8", errors="replace")
            issues.append(make_issue(
                "source_encoding", "warning", "Bib source is not valid UTF-8; replacement characters were used for static analysis.",
                rel, 1, "", {"encoding": "utf-8"},
            ))
        bib_entries.extend(with_file(extract_bib_entries(text), rel))
        analyzed_bib.append(rel)
    label_locations = {}
    for item in labels:
        label_locations.setdefault(item["key"], []).append(item)
    for key, locations in sorted(label_locations.items()):
        if len(locations) < 2:
            continue
        first = locations[0]
        for duplicate in locations[1:]:
            issues.append(make_issue(
                "duplicate_label", "error", "Label %r is defined more than once." % key,
                duplicate["file"], duplicate["line"], duplicate["evidence"],
                {"key": key, "first": {"file": first["file"], "line": first["line"]}},
            ))
    for item in references:
        if item["key"] not in label_locations:
            issues.append(make_issue(
                "unresolved_ref", "error", "Reference key %r has no static \\label definition." % item["key"],
                item["file"], item["line"], item["evidence"],
                {"key": item["key"], "command": item["command"]},
            ))
    bib_locations = {}
    for item in bib_entries:
        bib_locations.setdefault(item["key"], []).append(item)
    for key, locations in sorted(bib_locations.items()):
        if len(locations) < 2:
            continue
        first = locations[0]
        for duplicate in locations[1:]:
            issues.append(make_issue(
                "duplicate_bib_key", "error", "Bib key %r is defined more than once." % key,
                duplicate["file"], duplicate["line"], duplicate["evidence"],
                {"key": key, "first": {"file": first["file"], "line": first["line"]}},
            ))
    missing = {}
    for item in citations:
        if item["key"] not in bib_locations:
            missing.setdefault(item["key"], []).append(item)
            issues.append(make_issue(
                "unresolved_cite", "error", "Citation key %r has no static BibTeX entry." % item["key"],
                item["file"], item["line"], item["evidence"],
                {"key": item["key"], "command": item["command"]},
            ))
    for key, locations in sorted(missing.items()):
        first = locations[0]
        issues.append(make_issue(
            "missing_cited_bib_key", "error", "Cited bibliography key %r is absent from all analyzed .bib files." % key,
            first["file"], first["line"], first["evidence"],
            {"key": key, "citation_count": len(locations)},
        ))
    issues.sort(key=lambda item: (
        item["file"] or "", item["line"] or 0, item["type"], item["id"],
    ))
    return {
        "labels": labels,
        "references": references,
        "citations": citations,
        "bib_entries": bib_entries,
        "analyzed_tex": analyzed_tex,
        "analyzed_bib": analyzed_bib,
        "static_issues": issues,
        "static_issue_ids": [item["id"] for item in issues],
        "limitations": [
            "Static analysis does not fully expand TeX macros or evaluate conditionals.",
            "Labels, references, citations, and input paths generated dynamically may be incomplete.",
        ],
    }


def normalize_log_path(value, build_root):
    if value is None:
        return None
    value = value.strip().strip("'\"").replace("\\", "/")
    value = re.sub(r"^\./", "", value)
    if not value:
        return None
    path = Path(value)
    if path.is_absolute() and build_root:
        try:
            return path.resolve().relative_to(Path(build_root).resolve()).as_posix()
        except (ValueError, OSError):
            return path.as_posix()
    return path.as_posix()


def error_classification(message):
    lower = message.lower()
    if "could not find the script engine" in lower:
        return (
            "toolchain_infrastructure",
            "latexmk could not start because its required script engine is unavailable.",
            ["Use the requested TeX engine directly and retain the failed latexmk command as superseded evidence."],
        )
    if "undefined control sequence" in lower:
        return (
            "undefined_control_sequence",
            "TeX reported an undefined command at the logged location.",
            ["Check the command spelling near the logged line.", "Check whether the package that defines the command is loaded."],
        )
    if "file" in lower and "not found" in lower:
        return (
            "file_not_found",
            "TeX reported that a requested file was not found.",
            ["Check the logged file name and its path relative to the main file.", "Confirm that the required file or package is present in the project or TeX installation."],
        )
    if "missing $" in lower or "displaymath should" in lower:
        return (
            "math_mode", "TeX reported a math-mode delimiter or command problem.",
            ["Inspect math delimiters and math-only commands near the logged line."],
        )
    if "too many }" in lower or "extra }" in lower or "missing }" in lower or "forgotten \\endgroup" in lower:
        return (
            "brace_or_group", "TeX reported a brace or grouping problem.",
            ["Inspect brace and group matching near the logged line."],
        )
    if "\\begin" in lower and "\\end" in lower and "ended by" in lower:
        return (
            "environment_mismatch", "LaTeX reported that an environment was closed by a different environment name.",
            ["Make the logged \\begin and \\end environment names match and inspect nested environments."],
        )
    if "emergency stop" in lower or "fatal error" in lower:
        return (
            "fatal_tex_error", "TeX stopped fatally; inspect the preceding logged error and raw context.",
            [],
        )
    if message.startswith("! Package "):
        return "package_error", "A LaTeX package reported the logged error.", []
    if message.startswith("! LaTeX Error:"):
        return "latex_error", "LaTeX reported the logged error; no more specific cause was inferred.", []
    return "tex_error", "TeX reported an error; see the raw log excerpt.", []


def update_tex_file_stack(stack, line):
    index = 0
    while index < len(line):
        char = line[index]
        if char == "(":
            match = re.match(r"\(([^\s()]+)", line[index:])
            if match:
                candidate = match.group(1)
                suffix = Path(candidate).suffix.lower()
                if suffix in LOGGED_SOURCE_EXTENSIONS:
                    stack.append(candidate)
                index += max(1, match.end())
                continue
        elif char == ")" and stack:
            stack.pop()
        index += 1


def parse_tex_log(text, build_root=None):
    """Parse real TeX log text; unknown locations stay null and unknown fixes stay empty."""
    lines = text.splitlines()
    errors = []
    warnings = []
    rerun_warnings = []
    stack = []
    pending = None

    def current_file():
        if not stack:
            return None
        return normalize_log_path(stack[-1], build_root)

    def finish_pending():
        nonlocal pending
        if pending is not None:
            errors.append(pending)
            pending = None

    def new_error(message, log_line, file=None, line=None, context=None):
        error_type, root_cause, fixes = error_classification(message)
        return {
            "file": normalize_log_path(file, build_root) if file else current_file(),
            "line": line,
            "type": error_type,
            "message": message,
            "root_cause": root_cause,
            "fix_candidates": fixes,
            "log_line": log_line,
            "context": context if context is not None else lines[log_line - 1].strip(),
        }

    for number, raw_line in enumerate(lines, 1):
        stripped = raw_line.strip()
        file_line = re.match(r"^(?P<file>(?:\.?\.?[/\\]|[A-Za-z]:[/\\])?[^:\s][^:]*):(?P<line>\d+):\s*(?P<message>.+)$", stripped)
        bang = stripped.startswith("!")
        if file_line and not bang:
            finish_pending()
            message = file_line.group("message").strip()
            errors.append(new_error(
                message, number, file=file_line.group("file"),
                line=int(file_line.group("line")), context=stripped,
            ))
        elif "could not find the script engine" in stripped.lower():
            finish_pending()
            errors.append(new_error(stripped, number, context=stripped))
        elif bang:
            finish_pending()
            pending = new_error(stripped, number)
        if pending is not None:
            location = re.match(r"^l\.(?P<line>\d+)(?P<context>.*)$", stripped)
            if location:
                pending["line"] = int(location.group("line"))
                pending["context"] = (pending["context"] + "\n" + stripped).strip()
        warning_match = re.match(r"^((?:LaTeX|Package\s+[^:]+|Class\s+[^:]+)\s+Warning:\s*.*)$", stripped)
        if warning_match:
            message = warning_match.group(1)
            input_line = re.search(r"on input line\s+(\d+)", message)
            item = {
                "type": "rerun" if re.search(r"\brerun\b", message, re.IGNORECASE) else "latex_warning",
                "message": message,
                "file": current_file(),
                "line": int(input_line.group(1)) if input_line else None,
                "log_line": number,
            }
            warnings.append(item)
            if item["type"] == "rerun":
                rerun_warnings.append(item)
        update_tex_file_stack(stack, raw_line)
    finish_pending()
    return {"errors": errors, "warnings": warnings, "rerun_warnings": rerun_warnings}


def safe_copy_project(project, outdir, inventory):
    target = Path(outdir).resolve() / "source-copy"
    if target.exists():
        marker = target / COPY_MARKER
        if not target.is_dir() or not marker.is_file():
            raise BuildInputError("Refusing to replace unmarked existing source-copy directory: %s" % target)
        try:
            metadata = json.loads(decode_utf8(read_bytes(marker)))
        except Exception:
            raise BuildInputError("Refusing to replace source-copy with unreadable marker: %s" % target)
        if metadata.get("generated_by") != TOOL_NAME:
            raise BuildInputError("Refusing to replace source-copy with foreign marker: %s" % target)
        if not is_within(target, outdir) or target == Path(outdir).resolve():
            raise BuildInputError("Unsafe source-copy path")
        shutil.rmtree(str(target))
    target.mkdir(parents=True)
    copied = []
    skipped = list(inventory["skipped"])
    allowed = EDITABLE_EXTENSIONS | ASSET_EXTENSIONS
    for record in inventory["files"]:
        rel = record["path"]
        source = Path(project) / rel
        suffix = source.suffix.lower()
        if record["symlink"] or record["sha256"] is None:
            continue
        if suffix not in allowed:
            skipped.append({"path": rel, "reason": "extension not required for editable build copy"})
            continue
        destination = target / rel
        if not is_within(destination, target):
            raise BuildInputError("Unsafe copied path: %s" % rel)
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(str(source), str(destination))
        if sha256_file(destination) != record["sha256"]:
            raise BuildInputError("Copied file hash mismatch: %s" % rel)
        copied.append(rel)
    marker_data = {
        "generated_by": TOOL_NAME,
        "tool_version": TOOL_VERSION,
        "source_project": str(Path(project).resolve()),
        "copied_files": sorted(copied),
    }
    json_write_atomic(target / COPY_MARKER, marker_data)
    return target, sorted(copied), skipped


class CommandRunner:
    def __init__(self, outdir, attempt):
        self.outdir = Path(outdir)
        self.logs = self.outdir / "logs" / attempt
        self.logs.mkdir(parents=True, exist_ok=True)
        self.records = []

    def run(self, argv, cwd, role):
        number = len(self.records) + 1
        started = time.monotonic()
        timed_out = False
        exit_code = None
        try:
            completed = subprocess.run(
                argv, cwd=str(cwd), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                stdin=subprocess.DEVNULL, timeout=COMMAND_TIMEOUT_SECONDS,
                encoding="utf-8", errors="replace", check=False,
            )
            output = completed.stdout or ""
            exit_code = completed.returncode
        except subprocess.TimeoutExpired as error:
            timed_out = True
            output = error.stdout or ""
            if isinstance(output, bytes):
                output = output.decode("utf-8", errors="replace")
            output += "\n[latex_build.py] Command timed out after %s seconds; no real exit code is available.\n" % COMMAND_TIMEOUT_SECONDS
        console_name = "command-%02d-%s.console.log" % (number, role)
        console_path = self.logs / console_name
        text_write(console_path, output)
        record = {
            "sequence": number,
            "role": role,
            "argv": [str(item) for item in argv],
            "cwd": str(Path(cwd).resolve()),
            "exit_code": exit_code,
            "timed_out": timed_out,
            "duration_seconds": round(time.monotonic() - started, 6),
            "console_log": console_path.relative_to(self.outdir).as_posix(),
            "console_sha256": sha256_file(console_path),
        }
        self.records.append(record)
        return record


def remove_stale_main_outputs(main_copy):
    removed = []
    for suffix in (".pdf", ".log", ".aux", ".bbl", ".blg", ".bcf", ".fls", ".fdb_latexmk", ".out", ".toc", ".run.xml"):
        path = Path(main_copy).with_suffix(suffix)
        if path.is_file() and not path.is_symlink():
            path.unlink()
            removed.append(path.name)
    return removed


TEX_TOOL_NAMES = ("latexmk", "pdflatex", "xelatex", "lualatex", "tectonic", "biber", "bibtex", "latex-compiler")

def find_tex_binaries():
    """Robust TeX tool discovery.

    1. PATH lookup via shutil.which (standard TeXLive/MiKTeX installs).
    2. Glob common TeXLive/MiKTeX install roots that are often NOT on PATH in
       pinned containers (e.g. /usr/local/texlive/2024/bin/x86_64-linux).
    3. Environment overrides: WEEKLY_LATEX_ENGINE / WEEKLY_LATEXMK / WEEKLY_BIBER /
       WEEKLY_BIBTEX give an absolute path that wins over everything else.
    Returns {tool_name: absolute_path}.
    """
    import glob as _glob
    found = {}
    env_map = {
        "latexmk": "WEEKLY_LATEXMK",
        "pdflatex": "WEEKLY_LATEX_ENGINE",
        "xelatex": "WEEKLY_LATEX_ENGINE",
        "lualatex": "WEEKLY_LATEX_ENGINE",
        "tectonic": "WEEKLY_LATEX_ENGINE",
        "biber": "WEEKLY_BIBER",
        "bibtex": "WEEKLY_BIBTEX",
    }
    for name in TEX_TOOL_NAMES:
        env_var = env_map.get(name)
        if env_var:
            cand = os.environ.get(env_var, "").strip()
            if cand and os.path.isfile(cand) and os.access(cand, os.X_OK):
                found[name] = cand
                continue
        cand = shutil.which(name)
        if cand:
            found[name] = cand
    search_roots = ["/usr/local/texlive", "/opt/texlive", "/opt/homebrew/bin", "C:/texlive"]
    for base in search_roots:
        if not os.path.isdir(base):
            continue
        for sub in _glob.glob(os.path.join(base, "*", "bin", "*")) + _glob.glob(os.path.join(base, "*", "bin")):
            if not os.path.isdir(sub):
                continue
            for name in TEX_TOOL_NAMES:
                if name in found:
                    continue
                cand = os.path.join(sub, name + (".exe" if os.name == "nt" else ""))
                if os.path.isfile(cand) and os.access(cand, os.X_OK):
                    found[name] = cand
    return found


def resolve_engine(requested_engine, tools):
    """Resolve the best available engine honoring the request, with an honest,
    recorded fallback chain. Returns (engine_name, engine_path, fallback_note or None)."""
    order = [requested_engine]
    for alt in ("pdflatex", "xelatex", "lualatex", "tectonic"):
        if alt not in order:
            order.append(alt)
    for name in order:
        path = tools.get(name)
        if path:
            if name != requested_engine:
                return name, path, (
                    "Requested engine '%s' was not found; fell back to '%s' discovered at %s. "
                    "If the document class/packages require the requested engine (e.g. ctex needs xelatex), "
                    "treat the result as partial and record the limitation." % (requested_engine, name, path)
                )
            return name, path, None
    return None, None, None


def compile_project(work_root, main_relative, outdir, requested_engine, no_compile, attempt, label=None):
    label = label or attempt
    compiler = {
        "mode": "none",
        "requested_engine": requested_engine,
        "resolved_engine": None,
        "commands": [],
        "exit_codes": [],
        "passes": 0,
        "timed_out": False,
        "tool_errors": [],
        "fallbacks": [],
        "analysis_log": None,
        "build_log": None,
        "recorder": None,
        "pdf": None,
        "removed_stale_outputs": [],
        "converged": False,
        "convergence_basis": "Compilation was not attempted; convergence is not established.",
    }
    empty_parse = {"errors": [], "warnings": [], "rerun_warnings": []}
    if no_compile:
        return "skipped", compiler, empty_parse
    tools = find_tex_binaries()
    compiler["tex_tool_discovery"] = {k: v for k, v in sorted(tools.items())}
    engine_name, engine_path, engine_fallback_note = resolve_engine(requested_engine, tools)
    latexmk = tools.get("latexmk")
    if engine_name is None and latexmk:
        # latexmk can resolve its own engine binary; do not crash on a PATH without engines.
        engine_name = requested_engine if requested_engine in ("pdflatex", "xelatex", "lualatex") else "pdflatex"
        compiler["fallbacks"].append({
            "from": requested_engine, "to": "latexmk-managed " + engine_name,
            "reason": "No engine binary was found on PATH or in TeX roots, but latexmk exists; latexmk resolves the engine itself.",
        })
    if not latexmk and not engine_path:
        compiler["tool_errors"].append(
            "No TeX toolchain found: neither latexmk nor any of pdflatex/xelatex/lualatex/tectonic is available "
            "(PATH lookup + common TeXLive/MiKTeX roots + WEEKLY_* env overrides all failed)."
        )
        return "unavailable", compiler, empty_parse
    if engine_fallback_note:
        compiler["fallbacks"].append({"from": requested_engine, "to": engine_name, "reason": engine_fallback_note})
    if engine_name != requested_engine and latexmk and engine_path:
        latexmk = None  # latexmk engine flags only cover the standard three; do not misconfigure
    requested_engine = engine_name
    main_copy = Path(work_root) / main_relative
    cwd = main_copy.parent
    runner = CommandRunner(outdir, label)
    compiler["removed_stale_outputs"] = remove_stale_main_outputs(main_copy)
    logs = Path(outdir) / "logs" / label
    logs.mkdir(parents=True, exist_ok=True)
    raw_sections = []
    last_raw_log = None
    last_analysis_relative = None
    parsed = empty_parse
    pdf_candidate = Path(main_copy).with_suffix(".pdf")

    def capture_engine_log(pass_number):
        nonlocal last_raw_log, last_analysis_relative, parsed
        source_log = Path(main_copy).with_suffix(".log")
        output = ""
        if source_log.is_file():
            output = read_bytes(source_log).decode("utf-8", errors="replace")
            destination = logs / ("pass-%02d-%s.log" % (pass_number, main_copy.stem))
            text_write(destination, output)
            last_analysis_relative = destination.relative_to(Path(outdir)).as_posix()
            raw_sections.append("===== RAW ENGINE LOG: %s =====\n%s" % (destination.name, output))
        else:
            console_rel = runner.records[-1]["console_log"]
            output = read_bytes(Path(outdir) / console_rel).decode("utf-8", errors="replace")
            last_analysis_relative = console_rel
            raw_sections.append("===== CONSOLE LOG (engine .log absent): %s =====\n%s" % (console_rel, output))
        last_raw_log = output
        parsed = parse_tex_log(output, cwd)
        return parsed

    all_ok = True
    LATEXMK_ENGINE_FLAGS = {"pdflatex": "-pdf", "xelatex": "-xelatex", "lualatex": "-lualatex"}
    use_engine = not (latexmk and requested_engine in LATEXMK_ENGINE_FLAGS)
    if latexmk and not use_engine:
        compiler["mode"] = "latexmk"
        compiler["resolved_engine"] = requested_engine
        engine_flag = LATEXMK_ENGINE_FLAGS[requested_engine]
        argv = [
            latexmk, engine_flag, "-interaction=nonstopmode", "-halt-on-error",
            "-file-line-error", "-recorder", "-max_repeat=5", main_copy.name,
        ]
        record = runner.run(argv, cwd, "latexmk")
        compiler["passes"] = 1
        all_ok = record["exit_code"] == 0 and not record["timed_out"]
        parsed = capture_engine_log(1)
        infrastructure_failure = re.search(
            r"could not find the script engine|script engine 'perl'|perl.*(?:not installed|unavailable)",
            last_raw_log or "", re.IGNORECASE,
        )
        if not all_ok and engine_path and infrastructure_failure:
            record["superseded"] = True
            compiler["fallbacks"].append({
                "from": "latexmk", "to": requested_engine,
                "superseded_sequence": record["sequence"],
                "reason": "latexmk could not start because its Perl script engine is unavailable; direct engine fallback was attempted.",
            })
            use_engine = True
    if use_engine:
        compiler["mode"] = "engine_after_latexmk_infrastructure_failure" if latexmk else "engine"
        compiler["resolved_engine"] = engine_path
        compiler["passes"] = 0
        if requested_engine == "tectonic":
            engine_argv = [engine_path, "--keep-logs", "--keep-intermediates", main_copy.name]
        else:
            engine_argv = [
                engine_path, "-interaction=nonstopmode", "-halt-on-error",
                "-file-line-error", "-recorder", main_copy.name,
            ]
        first = runner.run(engine_argv, cwd, requested_engine + "-pass-1")
        compiler["passes"] = 1
        all_ok = first["exit_code"] == 0 and not first["timed_out"]
        parsed = capture_engine_log(1)
        bibliography_ran = False
        if all_ok and requested_engine != "tectonic":  # tectonic handles bibliography internally
            bcf = Path(main_copy).with_suffix(".bcf")
            aux = Path(main_copy).with_suffix(".aux")
            biber = tools.get("biber")
            bibtex = tools.get("bibtex")
            if bcf.is_file():
                if biber:
                    record = runner.run([biber, main_copy.stem], cwd, "biber")
                    bibliography_ran = True
                    all_ok = record["exit_code"] == 0 and not record["timed_out"]
                else:
                    compiler["tool_errors"].append("A .bcf file requires biber, but biber is unavailable.")
                    all_ok = False
            elif aux.is_file() and "\\bibdata" in read_bytes(aux).decode("utf-8", errors="replace"):
                if bibtex:
                    record = runner.run([bibtex, main_copy.stem], cwd, "bibtex")
                    bibliography_ran = True
                    all_ok = record["exit_code"] == 0 and not record["timed_out"]
                else:
                    compiler["tool_errors"].append("The aux file requests a bibliography, but bibtex is unavailable.")
                    all_ok = False
        needs_another = bibliography_ran or bool(parsed["rerun_warnings"])
        while all_ok and needs_another and compiler["passes"] < MAX_ENGINE_PASSES:
            number = compiler["passes"] + 1
            record = runner.run(engine_argv, cwd, "%s-pass-%d" % (requested_engine, number))
            compiler["passes"] = number
            all_ok = record["exit_code"] == 0 and not record["timed_out"]
            parsed = capture_engine_log(number)
            needs_another = bool(parsed["rerun_warnings"])
        if all_ok and needs_another:
            compiler["tool_errors"].append("Rerun warnings remained after the bounded engine-pass limit.")
    compiler["commands"] = runner.records
    compiler["exit_codes"] = [record["exit_code"] for record in runner.records]
    compiler["timed_out"] = any(record["timed_out"] for record in runner.records if not record.get("superseded"))
    if raw_sections:
        build_log = logs / "build.log"
        text_write(build_log, "\n".join(raw_sections))
        compiler["build_log"] = build_log.relative_to(Path(outdir)).as_posix()
    compiler["analysis_log"] = last_analysis_relative
    if parsed["rerun_warnings"]:
        compiler["converged"] = False
        compiler["convergence_basis"] = "The final parsed engine log contains rerun warnings."
    elif last_raw_log is not None:
        compiler["converged"] = True
        compiler["convergence_basis"] = "The final parsed engine log contains no rerun warnings."
    else:
        compiler["converged"] = False
        compiler["convergence_basis"] = "No final engine log was available."
    recorder = Path(main_copy).with_suffix(".fls")
    if recorder.is_file():
        recorder_output = logs / (main_copy.stem + ".fls")
        shutil.copy2(str(recorder), str(recorder_output))
        compiler["recorder"] = recorder_output.relative_to(Path(outdir)).as_posix()
    pdf_output = Path(outdir) / (main_copy.stem + ".pdf")
    if pdf_candidate.is_file():
        shutil.copy2(str(pdf_candidate), str(pdf_output))
        compiler["pdf"] = pdf_output.name
    elif pdf_output.is_file() and not pdf_output.is_symlink():
        pdf_output.unlink()
    pdf_valid = False
    if compiler["pdf"]:
        pdf_path = Path(outdir) / compiler["pdf"]
        pdf_valid = pdf_path.stat().st_size > 5 and read_bytes(pdf_path).startswith(b"%PDF-")
    compiler["pdf_valid"] = pdf_valid
    status = "success" if all_ok and not compiler["tool_errors"] and pdf_valid else "failed"
    return status, compiler, parsed


def contract_fields(contract):
    """Return (top-level field names, optional schema-by-name) without inventing values."""
    if contract is None:
        return [], {}
    if isinstance(contract, list):
        names = []
        for item in contract:
            if isinstance(item, str):
                names.append(item)
            elif isinstance(item, dict) and isinstance(item.get("name", item.get("key")), str):
                names.append(item.get("name", item.get("key")))
        return sorted(set(names)), {}
    if not isinstance(contract, dict):
        return [], {}
    for key in ("fields", "required_fields", "required"):
        value = contract.get(key)
        if isinstance(value, list):
            names, _ = contract_fields(value)
            if key == "required" and isinstance(contract.get("properties"), dict):
                names = sorted(set(names) | set(contract["properties"].keys()))
            return names, contract.get("properties", {}) if isinstance(contract.get("properties"), dict) else {}
        if isinstance(value, dict):
            return sorted(value.keys()), value
    if isinstance(contract.get("properties"), dict):
        properties = contract["properties"]
        names = set(properties.keys())
        if isinstance(contract.get("required"), list):
            names.update(str(item) for item in contract["required"])
        return sorted(names), properties
    metadata = {"description", "title", "version", "additionalProperties", "$schema", "type"}
    return sorted(key for key in contract.keys() if key not in metadata), {}


def apply_output_contract(result, contract):
    names, schemas = contract_fields(contract)
    names = sorted(set(names) | set(BASE_RESULT_FIELDS))
    aliases = {
        "status": result["compile_status"],
        "latex_map": "latex-map.json",
        "map": "latex-map.json",
        "commands": result["provenance"]["commands"],
        "exit_codes": [command["exit_code"] for command in result["provenance"]["commands"]],
        "log": result["artifacts"].get("build_log"),
        "pdf": result["artifacts"].get("pdf"),
        "source_copy": result["artifacts"].get("source_copy"),
    }
    missing = []
    for name in names:
        if name in {"output_contract_fields", "unpopulated_contract_fields"}:
            continue
        if name in result:
            continue
        if name in aliases:
            result[name] = aliases[name]
            continue
        schema = schemas.get(name, {}) if isinstance(schemas, dict) else {}
        if isinstance(schema, dict) and isinstance(schema.get("properties"), dict):
            nested, nested_schemas = contract_fields(schema)
            result[name] = {}
            for child in nested:
                if "default" in nested_schemas.get(child, {}):
                    result[name][child] = nested_schemas[child]["default"]
                else:
                    result[name][child] = None
                    missing.append(name + "." + child)
        elif isinstance(schema, dict) and "default" in schema:
            result[name] = schema["default"]
        else:
            result[name] = None
            missing.append(name)
    result["output_contract_fields"] = names
    result["unpopulated_contract_fields"] = sorted(missing)
    return result


def utc_now():
    return datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0).isoformat()


def source_changes(original_inventory, final_inventory, main_relative):
    """Hash-level edit evidence; exclude the safety marker and generated main PDF."""
    allowed = EDITABLE_EXTENSIONS | ASSET_EXTENSIONS
    generated_pdf = str(Path(main_relative).with_suffix(".pdf")).replace("\\", "/")
    before = {r["path"]: r for r in original_inventory["files"] if Path(r["path"]).suffix.lower() in allowed and r["path"] not in {COPY_MARKER, generated_pdf}}
    after = {r["path"]: r for r in final_inventory["files"] if Path(r["path"]).suffix.lower() in allowed and r["path"] not in {COPY_MARKER, generated_pdf}}
    changes = []
    for rel in sorted(set(before) | set(after)):
        old = before.get(rel)
        new = after.get(rel)
        old_hash = old.get("sha256") if old else None
        new_hash = new.get("sha256") if new else None
        if old_hash == new_hash:
            continue
        changes.append({
            "path": rel,
            "change": "added" if old is None else "deleted" if new is None else "modified",
            "before_sha256": old_hash,
            "after_sha256": new_hash,
        })
    return changes


def existing_source_copy(project, outdir):
    target = Path(outdir).resolve() / "source-copy"
    marker = target / COPY_MARKER
    if not target.is_dir() or not marker.is_file():
        raise BuildInputError("--rebuild requires the marked source-copy from an initial run")
    metadata = load_json(marker)
    if metadata.get("generated_by") != TOOL_NAME:
        raise BuildInputError("Refusing to rebuild an unmarked or foreign source-copy")
    if metadata.get("source_project") != str(Path(project).resolve()):
        raise BuildInputError("source-copy belongs to a different original project")
    return target, metadata


def compile_with_engine_plan(work_root, main_relative, outdir, requested, no_compile, attempt, project):
    """Compile with engine auto-detection and a bounded cross-engine retry.

    Every attempt is recorded in compiler["engine_attempts"] so the fallback is
    auditable rather than silent. Retries stop as soon as a verified PDF exists,
    and are capped at two attempts to protect the evaluation budget.
    """
    if no_compile:
        return compile_project(work_root, main_relative, outdir, "pdflatex", True, attempt)
    if str(requested or "").lower() in {"auto", "detect", ""}:
        primary, why = detect_engine_hint(project)
        auto = True
    else:
        primary, why = requested, "requested by caller"
        auto = False
    plan = [(primary, why)]
    for alt in ("xelatex", "pdflatex", "lualatex", "tectonic"):
        if alt != primary:
            plan.append((alt, "retry after the %s attempt did not produce a verified PDF" % primary))
    attempts, final = [], None
    for index, (engine, why) in enumerate(plan):
        if index > 0:
            if len(attempts) >= 2 or not attempts[-1].get("retry_worthwhile"):
                break
        label = attempt if index == 0 else "%s-%s" % (attempt, engine)
        status, compiler, parsed = compile_project(work_root, main_relative, outdir, engine, False, attempt, label)
        timed_out = bool(compiler.get("timed_out"))
        engine_related = engine_failure_suggests_other_engine(parsed)
        no_toolchain = status == "unavailable" and not compiler.get("tex_tool_discovery")
        retry = (
            status == "failed" and not timed_out
            and (engine_related or not parsed.get("errors") or auto)
        )
        attempts.append({
            "engine": engine,
            "why": why,
            "compile_status": status,
            "exit_codes": compiler.get("exit_codes"),
            "passes": compiler.get("passes"),
            "pdf": compiler.get("pdf"),
            "engine_related_failure": engine_related,
            "retry_worthwhile": bool(retry and not no_toolchain),
            "log": compiler.get("analysis_log"),
        })
        final = (status, compiler, parsed)
        if status == "success":
            break
        if no_toolchain:
            break
    status, compiler, parsed = final
    compiler["engine_plan"] = [
        {"engine": engine, "reason": why, "attempted": any(a["engine"] == engine for a in attempts)}
        for engine, why in plan[:2]
    ]
    compiler["engine_autodetect"] = {"auto": auto, "primary": primary, "reason": plan[0][1]}
    compiler["engine_attempts"] = attempts
    return status, compiler, parsed


def run_build(args):
    project, main, case_path, task_path, outdir = validate_paths(
        args.project, args.main, args.case, args.task, args.outdir,
    )
    case = load_json(case_path)
    if "case_id" not in case or not isinstance(case["case_id"], (str, int)) or not str(case["case_id"]).strip():
        raise BuildInputError("case.json requires a non-empty string or integer case_id")
    decode_utf8(read_bytes(task_path))
    attempt = args.attempt or ("final" if args.rebuild else "initial")
    if not re.match(r"^[A-Za-z0-9_-]+$", attempt):
        raise BuildInputError("Attempt name may contain only letters, digits, underscore, and hyphen")
    outdir.mkdir(parents=True, exist_ok=True)
    main_relative = main.relative_to(project).as_posix()
    inventory = inventory_project(project)
    if args.rebuild:
        work_root, marker = existing_source_copy(project, outdir)
        copied = marker.get("copied_files", [])
        copy_skipped = []
        if not (work_root / main_relative).is_file():
            raise BuildInputError("Editable main .tex is missing from source-copy")
    else:
        work_root, copied, copy_skipped = safe_copy_project(project, outdir, inventory)
    # On rebuild, analyze the model-edited copy rather than discarding repairs by recopying.
    final_inventory = inventory_project(work_root)
    analysis = analyze_project(work_root, final_inventory)
    status, compiler, parsed = compile_with_engine_plan(
        work_root, main_relative, outdir, args.engine, args.no_compile, attempt, work_root,
    )
    changes = source_changes(inventory, final_inventory, main_relative)
    artifacts = {
        "latex_map": "latex-map.json",
        "source_copy": "source-copy",
        "main_tex": "source-copy/" + main_relative,
        "build_log": compiler["build_log"],
        "analysis_log": compiler["analysis_log"],
        "recorder": compiler.get("recorder"),
        "pdf": compiler["pdf"],
        "attempt_result": "attempts/%s/result.json" % attempt,
        "attempt_map": "attempts/%s/latex-map.json" % attempt,
    }
    commands = compiler["commands"]
    provenance = {
        "tool": {"name": TOOL_NAME, "version": TOOL_VERSION, "stdlib_only": True},
        "created_utc": utc_now(),
        "python_version": sys.version.split()[0],
        "project_root": str(project),
        "main": main_relative,
        "case_path": str(case_path),
        "case_sha256": sha256_file(case_path),
        "task_path": str(task_path),
        "task_sha256": sha256_file(task_path),
        "project_files": inventory["files"],
        "source_project_modified_by_tool": False,
        "source_copy": {
            "path": "source-copy",
            "copied_files": copied,
            "skipped_files": copy_skipped,
            "initial_copy_hashes_verified": True,
            "rebuild_preserved_edits": bool(args.rebuild),
        },
        "final_source_files": final_inventory["files"],
        "build_root": str((work_root / main_relative).parent.resolve()),
        "attempt": attempt,
        "commands": commands,
        "analysis_log_sha256": (
            sha256_file(outdir / compiler["analysis_log"]) if compiler["analysis_log"] else None
        ),
    }
    success = (
        status == "success"
        and bool(commands)
        and all(command["exit_code"] == 0 and not command["timed_out"] for command in commands if not command.get("superseded"))
        and compiler["converged"] is True
        and not parsed["errors"]
    )
    issue_types = {item["type"] for item in analysis["static_issues"]}
    warning_text = "\n".join(item["message"] for item in parsed["warnings"])
    refs_ok = "unresolved_ref" not in issue_types and not re.search(r"reference.*undefined", warning_text, re.IGNORECASE)
    cites_ok = not ({"unresolved_cite", "missing_cited_bib_key"} & issue_types) and not re.search(r"citation.*undefined", warning_text, re.IGNORECASE)
    uncertainty = []
    if status == "unavailable":
        uncertainty.append("No usable TeX toolchain was found; no compilation or PDF generation was attempted.")
    elif status == "skipped":
        uncertainty.append("Compilation was explicitly skipped; source checks do not establish PDF reproducibility.")
    elif status == "failed":
        uncertainty.append("The final build did not produce a verified converged PDF; inspect the authentic final log.")
    result = {
        "schema_version": "2.0",
        "case_id": case["case_id"],
        "status": "partial",
        "pipeline_status": "Editable copy and build evidence saved. Run deliver.py finish to generate REPORT/CHECKLIST/EVIDENCE and resolve the output contract.",
        "task_complete": False,
        "success": success,
        "compile_status": status,
        "engine": (compiler.get("engine_autodetect") or {}).get("primary") if args.engine == "auto" else args.engine,
        "passes": compiler["passes"],
        "errors": parsed["errors"],
        "warnings": parsed["warnings"],
        "rerun_warnings": parsed["rerun_warnings"],
        "converged": compiler["converged"],
        "static_issues": analysis["static_issues"],
        "static_issue_ids": analysis["static_issue_ids"],
        "main_tex": artifacts["main_tex"],
        "pdf": compiler["pdf"],
        "build_log": compiler["build_log"],
        "sources": [],
        "changes": changes,
        "uncertainty": uncertainty,
        "artifacts": artifacts,
        "compiler": compiler,
        "verification": {
            "actual_tex_invoked": bool(commands),
            "editable_main_exists": (work_root / main_relative).is_file(),
            "pdf_valid": bool(compiler.get("pdf_valid", False)),
            "references_resolved": bool(refs_ok),
            "citations_and_bibliography_resolved": bool(cites_ok),
            "converged": compiler["converged"],
            "build_ready": bool(success and refs_ok and cites_ok),
            "task_requirements_reviewed": False,
        },
        "provenance": provenance,
    }
    apply_output_contract(result, case.get("output_contract"))
    latex_map = {
        "schema_version": "2.0",
        "case_id": case["case_id"],
        "project_root": str(project),
        "analysis_root": "source-copy",
        "main": main_relative,
        "inventory": final_inventory,
        "original_inventory": inventory,
        "labels": analysis["labels"],
        "references": analysis["references"],
        "citations": analysis["citations"],
        "bib_entries": analysis["bib_entries"],
        "analyzed_tex": analysis["analyzed_tex"],
        "analyzed_bib": analysis["analyzed_bib"],
        "static_issues": analysis["static_issues"],
        "static_issue_ids": analysis["static_issue_ids"],
        "source_changes": changes,
        "limitations": analysis["limitations"],
        "compile": {
            "status": status,
            "mode": compiler["mode"],
            "requested_engine": args.engine,
            "resolved_engine": compiler["resolved_engine"],
            "engine_autodetect": compiler.get("engine_autodetect"),
            "engine_attempts": compiler.get("engine_attempts"),
            "passes": compiler["passes"],
            "converged": compiler["converged"],
            "analysis_log": compiler["analysis_log"],
            "recorder": compiler.get("recorder"),
            "pdf": compiler["pdf"],
        },
        "provenance": {
            "case_sha256": provenance["case_sha256"],
            "task_sha256": provenance["task_sha256"],
            "project_files": inventory["files"],
            "created_utc": provenance["created_utc"],
        },
    }
    attempt_dir = outdir / "attempts" / attempt
    attempt_dir.mkdir(parents=True, exist_ok=True)
    if compiler["pdf"]:
        shutil.copy2(str(outdir / compiler["pdf"]), str(attempt_dir / compiler["pdf"]))
    json_write_atomic(attempt_dir / "latex-map.json", latex_map)
    json_write_atomic(attempt_dir / "result.json", result)
    json_write_atomic(outdir / "latex-map.json", latex_map)
    json_write_atomic(outdir / "result.json", result)
    return result


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", default="auto", help="LaTeX project directory; 'auto' searches /input then the current directory")
    parser.add_argument("--main", default="auto", help="Main .tex inside the project; 'auto' detects the root by structure")
    parser.add_argument("--case", default=None, help="case.json; defaults to /input/case.json when present")
    parser.add_argument("--task", default=None, help="task.md; defaults to /input/task.md when present")
    parser.add_argument("--outdir", required=True, help="Separate output directory")
    parser.add_argument("--engine", choices=("auto", "pdflatex", "xelatex", "lualatex", "tectonic"), default="auto",
                        help="'auto' (default) infers the engine from class/packages and retries one alternative on engine-specific failure")
    parser.add_argument("--no-compile", action="store_true", help="Inventory and static analysis only")
    parser.add_argument("--rebuild", action="store_true", help="Preserve and rebuild the existing edited source-copy")
    parser.add_argument("--attempt", help="Evidence label, for example initial, final, or repair2")
    return parser


def default_input(name):
    candidate = Path("/input") / name
    if candidate.is_file():
        return str(candidate)
    raise BuildInputError("Missing --%s and /input/%s does not exist" % (name.split(".")[0], name))


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        args.case = args.case or default_input("case.json")
        args.task = args.task or default_input("task.md")
        result = run_build(args)
    except (BuildInputError, OSError, UnicodeError, json.JSONDecodeError) as error:
        print("%s: %s" % (TOOL_NAME, error), file=sys.stderr)
        return 2
    print(json.dumps({
        "case_id": result["case_id"],
        "attempt": result["provenance"]["attempt"],
        "compile_status": result["compile_status"],
        "success": result["success"],
        "static_issue_count": len(result["static_issues"]),
        "output_contract_missing_values": result["unpopulated_contract_fields"],
    }, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
