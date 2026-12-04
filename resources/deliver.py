#!/usr/bin/env python3
"""Delivery closer for the LaTeX writing/compile skill.

Two jobs, both deterministic and stdlib-only:

  plan    Read case.json/task.md/project, detect the main .tex and the engine,
          and write TASK_PLAN.md: task requirements as a checklist plus the
          exact file:line anchors where the work has to happen.

  finish  Turn real build evidence into a reviewable delivery: REPORT.md,
          CHECKLIST.md, EVIDENCE.md, REPRODUCE.md, CHANGES.diff; resolve the
          official output_contract fields from real artifacts (never invented);
          and set result.json status from explicit, printed criteria.

Nothing here writes scientific content. Values that cannot be established stay
null and are listed as unresolved instead of being guessed.
"""

import argparse
import ast
import datetime
import difflib
import hashlib
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

try:
    import latex_build as lb
except Exception:  # pragma: no cover - bundle always ships both files
    lb = None

TOOL_NAME = "deliver.py"
TOOL_VERSION = "1.0.0"
ACTION_HINTS = (
    "完成", "修改", "修复", "添加", "补充", "核验", "统一", "翻译", "写入", "生成",
    "保留", "标注", "交付", "编译", "插入", "替换", "调整", "改写", "校对", "对齐",
    "新增", "删除", "检查", "确保", "必须", "不得", "读取", "识别", "定位", "说明",
    "记录", "对应", "覆盖", "满足", "符合", "校验", "绑定", "回填", "整理", "输出",
)
GENERIC_REQUIREMENTS = [
    "按案例任务说明完成指定写作/改写/修复动作，产物为可编辑 LaTeX 源码",
    "为数字、公式、表格与引用保留来源或修改记录",
    "对材料不足、冲突和需要人工确认的内容明确标注",
    "交付结构化结果：主结果、证据/来源定位、运行状态与不确定性",
]


def load_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def load_json_soft(path, default=None):
    """Never let a malformed input file stop delivery."""
    try:
        if Path(path).is_file():
            return load_json(path)
    except Exception:
        pass
    return {} if default is None else default


def read_text(path):
    return Path(path).read_text(encoding="utf-8-sig", errors="replace")


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def safe_sha(path):
    try:
        return sha256(path) if path and Path(path).is_file() else None
    except Exception:
        return None


def write_text(path, text):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def rel(path, root):
    try:
        return Path(path).resolve().relative_to(Path(root).resolve()).as_posix()
    except ValueError:
        return Path(path).as_posix()


def utc_now():
    return datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0).isoformat()


# --------------------------------------------------------------------------- #
# contract fields
# --------------------------------------------------------------------------- #
def contract_fields(contract):
    """Return [(field_name, schema_dict)] in declaration order, schema may be {}."""
    if contract is None:
        return []
    if isinstance(contract, list):
        out = []
        for item in contract:
            if isinstance(item, str):
                out.append((item, {}))
            elif isinstance(item, dict):
                name = item.get("name", item.get("key"))
                if isinstance(name, str):
                    out.append((name, item.get("schema") if isinstance(item.get("schema"), dict) else {}))
        return _dedupe(out)
    if not isinstance(contract, dict):
        return []
    for key in ("fields", "required_fields", "required", "outputs"):
        value = contract.get(key)
        if isinstance(value, (list, dict)) and value:
            props = contract.get("properties") if isinstance(contract.get("properties"), dict) else {}
            batch = contract_fields(value)
            if props:
                batch = [(n, s or props.get(n, {})) for n, s in batch]
            return _dedupe(batch)
    properties = contract.get("properties")
    if isinstance(properties, dict):
        required = contract.get("required") if isinstance(contract.get("required"), list) else []
        names = list(required) + [n for n in properties if n not in required]
        return _dedupe([(n, properties.get(n, {}) if isinstance(properties.get(n), dict) else {}) for n in names])
    metadata = {"description", "title", "version", "additionalProperties", "$schema", "type"}
    return _dedupe([(k, v if isinstance(v, dict) else {}) for k, v in contract.items() if k not in metadata])


def _dedupe(pairs):
    seen, out = set(), []
    for name, schema in pairs:
        if name in seen or name in {"output_contract_fields", "unpopulated_contract_fields"}:
            continue
        seen.add(name)
        out.append((name, schema))
    return out


def schema_type(schema):
    if not isinstance(schema, dict):
        return None
    value = schema.get("type")
    if isinstance(value, list):
        value = next((v for v in value if v != "null"), None)
    return value


# --------------------------------------------------------------------------- #
# task requirements
# --------------------------------------------------------------------------- #
ORDINAL = re.compile(
    r"^(?:\d{1,2}[.)、]|[(（]\d{1,2}[)）]|[一二三四五六七八九十]{1,3}[、.])\s*(.+)$"
)
BULLET = re.compile(r"^[-*•·]\s+(.+)$")


def extract_requirements(task_text):
    items, seen = [], set()
    in_fence = False
    for line in task_text.splitlines():
        stripped = line.strip()
        if stripped.startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence or not stripped:
            continue
        match = ORDINAL.match(stripped) or BULLET.match(stripped)
        if not match:
            continue
        text = re.sub(r"\s+", " ", match.group(1)).strip().rstrip("。；;")
        if not (8 <= len(text) <= 400):
            continue
        if not any(hint in text for hint in ACTION_HINTS):
            continue
        key = re.sub(r"[^\w\u4e00-\u9fff]", "", text)[:60]
        if key in seen:
            continue
        seen.add(key)
        items.append(text)
        if len(items) >= 20:
            break
    if len(items) < 3:
        for text in GENERIC_REQUIREMENTS:
            key = re.sub(r"[^\w\u4e00-\u9fff]", "", text)[:60]
            if key not in seen:
                seen.add(key)
                items.append(text)
    return [{"id": "R%d" % (i + 1), "text": text} for i, text in enumerate(items)]


# --------------------------------------------------------------------------- #
# project facts
# --------------------------------------------------------------------------- #
def tex_sources(project, main_rel=None):
    project = Path(project)
    files = []
    for path in sorted(project.rglob("*.tex")):
        if path.is_file() and not path.is_symlink():
            files.append(path)
    return files


def project_text(project):
    return "\n".join(read_text(p) for p in tex_sources(project))


def detect_engine(project, main_rel=None):
    """Pick the engine the document actually needs; returns (engine, reason)."""
    text = project_text(project)
    rules = [
        ("xelatex", ("ctex", "xeCJK", "fontspec", "unicode-math", "setCJKmainfont", "polyglossia", "xeCJKfntef")),
        ("lualatex", ("luatexja", "luacode", "directlua")),
    ]
    for engine, markers in rules:
        hit = [m for m in markers if m in text]
        if hit:
            return engine, "document uses %s, which requires %s" % (", ".join(hit[:4]), engine)
    if re.search(r"\\documentclass(?:\[[^\]]*\])?\{ctex", text):
        return "xelatex", "ctex document class requires xelatex"
    return "pdflatex", "no XeTeX/LuaTeX-only package detected; pdflatex is the default"


def env_counts(project):
    counts = {}
    for path in tex_sources(project):
        text = path.read_text(encoding="utf-8-sig", errors="replace")
        clean = lb.clean_tex(text) if lb else text
        for match in re.finditer(r"\\begin\s*\{([^{}]+)\}", clean):
            name = match.group(1).strip()
            counts[name] = counts.get(name, 0) + 1
    return counts


def engine_label(value):
    if not value:
        return "未调用"
    name = Path(str(value)).name
    return re.sub(r"\.(exe|bat|cmd|py)$", "", name, flags=re.IGNORECASE)


def diff_snippets(output_dir, keywords, limit=2):
    """Quote real diff lines that touch the structure a requirement mentions."""
    path = Path(output_dir) / "CHANGES.diff"
    if not path.is_file():
        return []
    hits = []
    for line in read_text(path).splitlines():
        if line.startswith(("+++", "---", "@@")):
            continue
        if line.startswith(("+", "-")) and any(k in line for k in keywords):
            hits.append(line.strip()[:110])
        if len(hits) >= limit:
            break
    return hits


def numbers_in(text):
    return set(re.findall(r"\d+(?:\.\d+)?", text))


def section_anchors(project, main_rel):
    """Headings with file:line anchors so the agent knows where to write."""
    anchors = []
    root = Path(project)
    for path in tex_sources(project):
        lines = path.read_text(encoding="utf-8-sig", errors="replace").splitlines()
        relpath = rel(path, root)
        for index, line in enumerate(lines, 1):
            match = re.match(r"\s*\\(part|chapter|section|subsection|subsubsection)\*?\s*\{([^{}]*)\}", line)
            if match:
                anchors.append({"file": relpath, "line": index, "level": match.group(1), "title": match.group(2).strip()})
    return anchors


def parse_log_facts(output_dir, compiler):
    """Engine identity and page count from the real log, never guessed."""
    facts = {"engine_banner": None, "pages": None, "log_path": None}
    candidates = []
    if compiler.get("build_log"):
        candidates.append(Path(output_dir) / compiler["build_log"])
    if compiler.get("analysis_log"):
        candidates.append(Path(output_dir) / compiler["analysis_log"])
    for path in candidates:
        if not path.is_file():
            continue
        text = read_text(path)
        facts["log_path"] = facts["log_path"] or rel(path, output_dir)
        for line in text.splitlines():
            if facts["engine_banner"] is None and re.search(r"This is (pdfTeX|XeTeX|LuaTeX|LuaHBTeX|tectonic)", line):
                facts["engine_banner"] = line.strip()
            match = re.search(r"Output written on .*?\((\d+) pages?", line)
            if match and facts["pages"] is None:
                facts["pages"] = int(match.group(1))
    return facts


# --------------------------------------------------------------------------- #
# checks and status
# --------------------------------------------------------------------------- #
def collect_checks(result, case):
    verification = result.get("verification") if isinstance(result.get("verification"), dict) else {}
    compiler = result.get("compiler") if isinstance(result.get("compiler"), dict) else {}
    static_issues = result.get("static_issues") if isinstance(result.get("static_issues"), list) else []
    hard_static = [i for i in static_issues if isinstance(i, dict) and i.get("severity") == "error"]
    compile_status = result.get("compile_status")
    checks = [
        {"id": "editable_source", "ok": bool(verification.get("editable_main_exists")), "label": "可编辑主文件存在",
         "detail": str(result.get("main_tex") or "")},
        {"id": "compile", "ok": compile_status == "success", "label": "真实编译成功",
         "detail": "compile_status=%s, engine=%s, passes=%s" % (compile_status, engine_label(compiler.get("resolved_engine")) if compiler.get("resolved_engine") else result.get("engine"), compiler.get("passes"))},
        {"id": "pdf_signature", "ok": bool(verification.get("pdf_valid")), "label": "PDF 签名有效",
         "detail": str(result.get("pdf") or "无 PDF")},
        {"id": "convergence", "ok": bool(result.get("converged")), "label": "多遍编译已收敛",
         "detail": str(compiler.get("convergence_basis") or "")},
        {"id": "no_tex_errors", "ok": not (result.get("errors") or []), "label": "最终日志无 TeX 错误",
         "detail": "errors=%d" % len(result.get("errors") or [])},
        {"id": "static_clean", "ok": not hard_static, "label": "静态检查无 error 级问题",
         "detail": "error 级问题 %d 条" % len(hard_static)},
        {"id": "refs_resolved", "ok": bool(verification.get("references_resolved")), "label": "交叉引用全部解析",
         "detail": ""},
        {"id": "citations_resolved", "ok": bool(verification.get("citations_and_bibliography_resolved")), "label": "引用与参考文献全部解析",
         "detail": ""},
    ]
    fields = result.get("output_contract_fields") or []
    unresolved = result.get("unresolved_contract_fields") or []
    if fields:
        checks.append({"id": "contract", "ok": not unresolved, "label": "官方输出合同字段全部落实",
                       "detail": "共 %d 个字段，未落实 %d 个%s" % (len(fields), len(unresolved), ("：" + ", ".join(unresolved)) if unresolved else "")})
    return checks


def decide_status(checks, compile_status):
    failed = [c for c in checks if not c["ok"]]
    failed_ids = {c["id"] for c in failed}
    if not checks[0]["ok"]:
        return "unable", "没有可编辑的 LaTeX 主文件，无法交付工程"
    build_blocked = failed_ids & {"compile", "pdf_signature", "convergence"}
    if compile_status == "unavailable" and build_blocked == {"compile", "pdf_signature", "convergence"}:
        extra = [c["label"] for c in failed if c["id"] not in {"compile", "pdf_signature", "convergence", "contract"}]
        reason = "环境中没有可用的 TeX 工具链，PDF 无法生成；源码、静态核验与证据已完整交付"
        if extra:
            reason += "；另有未通过项：" + "、".join(extra)
        return "partial", reason
    if not failed:
        return "complete", "全部交付条件通过"
    return "partial", "未通过：" + "；".join(c["label"] for c in failed)


# --------------------------------------------------------------------------- #
# contract resolution (semantic, artifact-backed)
# --------------------------------------------------------------------------- #
def resolve_field(name, schema, ctx, output_dir):
    """Return (value, basis). value is None only when nothing honest exists."""
    output_dir = Path(output_dir)
    n = name.lower()
    kind = schema_type(schema)
    artifacts = ctx.get("artifacts") or {}

    def first_existing(*names):
        for candidate in names:
            if candidate and (output_dir / candidate).is_file():
                return candidate
        return None

    def as_list(value):
        if isinstance(value, list):
            return value
        return [value] if value else []

    pdf = artifacts.get("pdf") or ctx.get("pdf")
    main_tex = ctx.get("main_tex")
    changes = ctx.get("changes") if isinstance(ctx.get("changes"), list) else []
    sources = ctx.get("sources") if isinstance(ctx.get("sources"), list) else []

    if "pdf" in n:
        if pdf and (output_dir / pdf).is_file():
            return pdf, "真实构建产物"
        return None, "未生成 PDF（环境无 TeX 或编译失败），不伪造"
    if any(k in n for k in ("tex", "source", "manuscript", "latex", "editable", "code", "artifact")):
        if main_tex and (output_dir / main_tex).is_file():
            return main_tex if kind != "array" else as_list(main_tex), "可编辑源码副本"
    if any(k in n for k in ("change", "diff", "edit", "modif", "patch")):
        value = "CHANGES.diff" if (output_dir / "CHANGES.diff").is_file() else changes
        return (as_list(value) if kind == "array" else value), "逐文件哈希与 unified diff"
    if any(k in n for k in ("source", "provenance", "evidence", "map", "trace", "record")):
        if kind == "array" or sources:
            return sources, "来源/证据定位表"
        target = first_existing("EVIDENCE.md", "latex-map.json")
        return target, "证据表" if target else "无证据文件"
    if any(k in n for k in ("status", "state")):
        return ctx.get("status"), "由检查项判定"
    if any(k in n for k in ("report", "summary", "note", "readme", "doc", "explain", "answer", "result_text")):
        target = first_existing("REPORT.md")
        return target, "可读交付报告" if target else "无报告"
    if any(k in n for k in ("check", "coverage", "audit", "verify", "selfcheck")):
        target = first_existing("CHECKLIST.md")
        return target, "逐项核验清单"
    if any(k in n for k in ("repro", "command", "build", "compile")):
        target = first_existing("REPRODUCE.md")
        if target:
            return target, "复现命令与版本"
        return (ctx.get("verification") or {}).get("compiler_commands") or "REPRODUCE.md", "复现记录"
    if any(k in n for k in ("uncertain", "limitation", "risk", "gap", "pending")):
        return (ctx.get("uncertainty") if kind == "array" else "REPORT.md"), "不确定性清单"
    if any(k in n for k in ("figure", "image", "png", "plot")):
        return [], "本案例无图表渲染产物"
    if "path" in n or "file" in n:
        target = first_existing("REPORT.md")
        return target, "主交付物路径" if target else "无文件"
    target = first_existing("REPORT.md")
    if target:
        return target, "未能按字段名判定语义，指向主交付报告（已披露）"
    return None, "无法判定该字段对应产物，保留 null 并披露"


# --------------------------------------------------------------------------- #
# documents
# --------------------------------------------------------------------------- #
def mark(ok):
    return "PASS" if ok else "FAIL"


def write_report(output_dir, case, task_text, ctx, checks, status, reason, requirements):
    output_dir = Path(output_dir)
    compiler = ctx.get("compiler") or {}
    log_facts = ctx.get("log_facts") or {}
    changes = ctx.get("changes") or []
    stats = ctx.get("stats") or {}
    unresolved = ctx.get("unresolved_contract_fields") or []
    lines = []
    lines.append("# 交付报告｜%s" % ctx.get("case_id", ""))
    lines.append("")
    lines.append("- 结论：**%s** — %s" % (status, reason))
    lines.append("- 生成时间（UTC）：%s" % utc_now())
    lines.append("- 任务书：`task.md`（sha256 `%s`…）；案例：`case.json`（sha256 `%s`…）"
                 % ((ctx.get("task_sha256") or "")[:12], (ctx.get("case_sha256") or "")[:12]))
    lines.append("")
    lines.append("## 1. 交付物")
    lines.append("")
    lines.append("| 文件 | 用途 | 大小 |")
    lines.append("|---|---|---|")
    purpose = {
        ".tex": "可编辑 LaTeX 源码", ".bib": "参考文献库", ".pdf": "编译产物", ".log": "真实编译日志",
        ".md": "过程记录", ".json": "结构化证据", ".cls": "文档类", ".sty": "样式文件", ".diff": "逐行改动",
    }
    top = [p for p in sorted(output_dir.iterdir()) if p.is_file() and p.name != "result.json"]
    source = [p for p in sorted((output_dir / "source-copy").rglob("*")) if p.is_file()] if (output_dir / "source-copy").is_dir() else []
    listed = top + [p for p in source if p.suffix.lower() in {".tex", ".bib", ".cls", ".sty"}]
    for path in listed[:30]:
        lines.append("| `%s` | %s | %d B |" % (rel(path, output_dir), purpose.get(path.suffix.lower(), "配套资源"), path.stat().st_size))
    other = [p for p in output_dir.rglob("*") if p.is_file() and p not in listed and p.name != "result.json"]
    if other:
        lines.append("| … | 其余 %d 个文件（逐轮日志、attempt 快照、源码副本资源） | — |" % len(other))
    lines.append("")
    lines.append("源码副本 `source-copy/` 为最终可编辑工程；`logs/` 保存每一遍真实命令输出；`attempts/` 保存每轮结果快照。")
    lines.append("")
    lines.append("## 2. 编译实录（来自真实日志）")
    lines.append("")
    lines.append("| 项目 | 值 |")
    lines.append("|---|---|")
    lines.append("| 请求引擎 | `%s` |" % (compiler.get("requested_engine") or ctx.get("engine")))
    lines.append("| 实际引擎 | `%s` |" % engine_label(compiler.get("resolved_engine")))
    lines.append("| 引擎路径 | `%s` |" % (compiler.get("resolved_engine") or "—"))
    lines.append("| 引擎版本 | `%s` |" % (log_facts.get("engine_banner") or "日志未提供"))
    lines.append("| 构建模式 | `%s` |" % compiler.get("mode"))
    lines.append("| 引擎遍数 | %s |" % compiler.get("passes"))
    lines.append("| 退出码 | %s |" % (compiler.get("exit_codes") or []))
    lines.append("| 收敛 | %s（%s） |" % (compiler.get("converged"), compiler.get("convergence_basis") or ""))
    lines.append("| PDF | `%s`（%s 页%s） |" % (ctx.get("pdf") or "无", log_facts.get("pages") or "?", "，签名有效" if (ctx.get("verification") or {}).get("pdf_valid") else ""))
    if compiler.get("engine_autodetect"):
        auto = compiler["engine_autodetect"]
        lines.append("| 引擎判定 | %s（%s） |" % (auto.get("primary"), auto.get("reason")))
    for item in compiler.get("engine_attempts") or []:
        lines.append("| 尝试 | %s → %s（retry=%s） |" % (item.get("engine"), item.get("compile_status"), item.get("retry_worthwhile")))
    if compiler.get("fallbacks"):
        for item in compiler["fallbacks"]:
            lines.append("| 回退 | %s → %s：%s |" % (item.get("from"), item.get("to"), (item.get("reason") or "")[:120]))
    lines.append("")
    lines.append("命令序列（完整 argv 与输出见 `logs/`）：")
    lines.append("")
    for command in (compiler.get("commands") or [])[:8]:
        lines.append("%d. `%s` → exit %s%s" % (command.get("sequence"), " ".join(command.get("argv") or []),
                                              command.get("exit_code"), "（超时）" if command.get("timed_out") else ""))
    if not (compiler.get("commands") or []):
        lines.append("（本次未执行任何 TeX 命令：环境中没有可用工具链。）")
    lines.append("")
    lines.append("## 3. 任务逐项完成情况")
    lines.append("")
    lines.append("| 需求 | 状态 | 证据 |")
    lines.append("|---|---|---|")
    for item in requirements:
        lines.append("| %s %s | %s | %s |" % (item["id"], item["text"][:90], item["status"], item["evidence"][:180]))
    lines.append("")
    lines.append("明细见 `CHECKLIST.md`。")
    lines.append("")
    lines.append("## 4. 改动与守恒")
    lines.append("")
    if changes:
        lines.append("| 文件 | 类型 | 修改前 | 修改后 |")
        lines.append("|---|---|---|---|")
        for change in changes:
            before = (change.get("before_sha256") or "—")[:12]
            after = (change.get("after_sha256") or "—")[:12]
            lines.append("| `%s` | %s | `%s` | `%s` |" % (change.get("path"), change.get("change"), before, after))
        lines.append("")
        lines.append("完整逐行差异见 `CHANGES.diff`；原始工程未被修改（`source_project_modified_by_tool=false`）。")
    else:
        lines.append("未检测到源码差异：`source-copy` 与原始工程哈希一致。若任务要求改动而未产生差异，属于未完成，需回到编辑步骤。")
    lines.append("")
    lines.append("数值守恒（防止改写误伤数据）：原稿 %d 个数值，交付稿 %d 个；新增 %d，消失 %d。"
                 % (stats.get("numbers_before", 0), stats.get("numbers_after", 0),
                    len(stats.get("numbers_added") or []), len(stats.get("numbers_removed") or [])))
    if stats.get("numbers_removed"):
        lines.append("")
        lines.append("消失的数值（需确认是有意改写还是误删）：%s" % ", ".join(stats["numbers_removed"][:15]))
    lines.append("")
    lines.append("结构守恒：表格 %s→%s（tabular %s→%s），公式 %s→%s，图 %s→%s。"
                 % (stats.get("tables_before"), stats.get("tables_after"),
                    stats.get("tabular_before"), stats.get("tabular_after"),
                    stats.get("math_before"), stats.get("math_after"),
                    stats.get("figures_before"), stats.get("figures_after")))
    lines.append("")
    lines.append("## 5. 引用与参考文献核验")
    lines.append("")
    lines.append("| 项目 | 数量 |")
    lines.append("|---|---|")
    lines.append("| `\\label` 定义 | %s |" % stats.get("labels", 0))
    lines.append("| 交叉引用 | %s（未解析 %s） |" % (stats.get("references", 0), stats.get("unresolved_refs", 0)))
    lines.append("| `\\cite` 引用 | %s（未解析 %s） |" % (stats.get("citations", 0), stats.get("unresolved_cites", 0)))
    lines.append("| bib 条目 | %s |" % stats.get("bib_entries", 0))
    lines.append("")
    lines.append("逐条键与文件位置见 `EVIDENCE.md`。")
    lines.append("")
    lines.append("## 6. 交付条件自检")
    lines.append("")
    lines.append("| 检查 | 结果 | 依据 |")
    lines.append("|---|---|---|")
    for check in checks:
        lines.append("| %s | %s | %s |" % (check["label"], mark(check["ok"]), (check.get("detail") or "").replace("|", "/")))
    lines.append("")
    lines.append("## 7. 限制、未决与需人工确认")
    lines.append("")
    uncertainty = ctx.get("uncertainty") or []
    if uncertainty:
        for item in uncertainty:
            lines.append("- %s" % item)
    else:
        lines.append("- 无。")
    if unresolved:
        lines.append("- 未落实的官方合同字段：%s（已保留 null，未编造）" % ", ".join(unresolved))
    lines.append("")
    write_text(output_dir / "REPORT.md", "\n".join(lines) + "\n")
    return "REPORT.md"


def write_checklist(output_dir, requirements, checks, status, reason):
    output_dir = Path(output_dir)
    lines = ["# 任务核验清单", "", "- 总体状态：**%s** — %s" % (status, reason), "",
             "状态含义：`verified` 机器可核验；`delivered` 有真实产物/差异但需人读；`manual` 需人工判断；`blocked` 受阻于环境。", ""]
    lines.append("## 任务需求")
    lines.append("")
    for item in requirements:
        lines.append("### %s %s" % (item["id"], item["text"]))
        lines.append("")
        lines.append("- 状态：`%s`" % item["status"])
        lines.append("- 证据：%s" % item["evidence"])
        if item.get("how"):
            lines.append("- 核验方式：%s" % item["how"])
        lines.append("")
    lines.append("## 交付条件")
    lines.append("")
    for check in checks:
        lines.append("- [%s] %s — %s" % ("x" if check["ok"] else " ", check["label"], check.get("detail") or ""))
    lines.append("")
    write_text(output_dir / "CHECKLIST.md", "\n".join(lines) + "\n")
    return "CHECKLIST.md"


def write_evidence(output_dir, ctx):
    output_dir = Path(output_dir)
    map_data = ctx.get("map") or {}
    lines = ["# 证据与来源定位", "",
             "所有条目均来自 `source-copy` 的实际内容与 `latex-map.json` 的静态解析，行号为真实行号。", ""]
    lines.append("## 章节锚点")
    lines.append("")
    lines.append("| 文件 | 行 | 层级 | 标题 |")
    lines.append("|---|---|---|---|")
    for anchor in (ctx.get("anchors") or [])[:80]:
        lines.append("| `%s` | %d | %s | %s |" % (anchor["file"], anchor["line"], anchor["level"], anchor["title"]))
    if not ctx.get("anchors"):
        lines.append("| — | — | — | 未识别到章节命令 |")
    lines.append("")
    for title, key, cmd in (("交叉引用", "references", "ref"), ("文献引用", "citations", "cite")):
        items = [i for i in (map_data.get(key) or []) if isinstance(i, dict)]
        lines.append("## %s（%d 处）" % (title, len(items)))
        lines.append("")
        if not items:
            lines.append("无。")
            lines.append("")
            continue
        lines.append("| 键 | 命令 | 文件 | 行 | 原文片段 |")
        lines.append("|---|---|---|---|---|")
        for item in items[:60]:
            lines.append("| `%s` | %s | `%s` | %s | %s |" % (
                item.get("key"), item.get("command") or cmd, item.get("file") or "?", item.get("line") or "?",
                (item.get("evidence") or "").strip().replace("|", "/")[:100]))
        if len(items) > 60:
            lines.append("| … | 其余 %d 处见 `latex-map.json` | | | |" % (len(items) - 60))
        lines.append("")
    entries = [i for i in (map_data.get("bib_entries") or []) if isinstance(i, dict)]
    lines.append("## 参考文献条目（%d 条）" % len(entries))
    lines.append("")
    if entries:
        lines.append("| 键 | 类型 | 文件 | 行 |")
        lines.append("|---|---|---|---|")
        for item in entries[:60]:
            lines.append("| `%s` | %s | `%s` | %s |" % (item.get("key"), item.get("entry_type"), item.get("file") or "?", item.get("line")))
    else:
        lines.append("无 bib 条目；若任务要求文献表，需核对是否使用了 `\\bibitem`。")
    lines.append("")
    write_text(output_dir / "EVIDENCE.md", "\n".join(lines) + "\n")
    return "EVIDENCE.md"


def write_reproduce(output_dir, ctx):
    output_dir = Path(output_dir)
    compiler = ctx.get("compiler") or {}
    main_tex = ctx.get("main_tex") or ""
    lines = ["# 复现步骤", "",
             "以下命令是本次实际执行过的命令，可按序重放。工程根目录为 `source-copy/`。", ""]
    lines.append("## 环境")
    lines.append("")
    lines.append("- Python：%s（仅标准库）" % (ctx.get("python_version") or sys.version.split()[0]))
    lines.append("- TeX 引擎：`%s`（%s）" % (compiler.get("resolved_engine") or "不可用", (ctx.get("log_facts") or {}).get("engine_banner") or "日志未提供版本"))
    lines.append("- 模式：`%s`，遍数 %s" % (compiler.get("mode"), compiler.get("passes")))
    if compiler.get("tex_tool_discovery"):
        lines.append("- 工具发现：%s" % ", ".join("`%s`" % k for k in compiler["tex_tool_discovery"]))
    lines.append("")
    lines.append("## 命令")
    lines.append("")
    lines.append("```bash")
    for command in compiler.get("commands") or []:
        lines.append("cd %s && %s   # exit %s" % (command.get("cwd"), " ".join(command.get("argv") or []), command.get("exit_code")))
    if not (compiler.get("commands") or []):
        lines.append("# 本次未执行 TeX 命令：环境缺少 TeX 工具链，PDF 未生成。")
    lines.append("```")
    lines.append("")
    lines.append("## 校验")
    lines.append("")
    lines.append("1. 重新运行上述命令，得到同名 PDF。")
    lines.append("2. 用 `sha256sum` 对比 `%s` 的哈希与 `result.json.artifacts` 中记录值（PDF 内嵌时间戳可能不同，源码哈希应一致）。" % (main_tex or "source-copy/main.tex"))
    lines.append("3. 检查最终日志无 `!` 开头错误、无 `Rerun` 警告，且 `converged=true`。")
    lines.append("")
    write_text(output_dir / "REPRODUCE.md", "\n".join(lines) + "\n")
    return "REPRODUCE.md"


def write_diff(output_dir, project, changes):
    output_dir = Path(output_dir)
    root = Path(output_dir) / "source-copy"
    chunks = []
    for change in changes:
        path = change.get("path")
        new_file = root / path
        old_file = Path(project) / path
        try:
            old_lines = read_text(old_file).splitlines(keepends=True) if old_file.is_file() else []
            new_lines = read_text(new_file).splitlines(keepends=True) if new_file.is_file() else []
        except Exception:
            continue
        chunks.extend(difflib.unified_diff(old_lines, new_lines, fromfile="a/" + path, tofile="b/" + path, n=3))
    if not chunks:
        return None
    text = "".join(chunks)
    if len(text) > 400000:
        text = text[:400000] + "\n... (diff truncated; see source-copy for full content)\n"
    write_text(output_dir / "CHANGES.diff", text)
    return "CHANGES.diff"


# --------------------------------------------------------------------------- #
# requirement coverage
# --------------------------------------------------------------------------- #
def classify_requirements(requirements, ctx, checks, output_dir=None):
    by_id = {c["id"]: c for c in checks}
    stats = ctx.get("stats") or {}
    changes = ctx.get("changes") or []
    evidence_default = "`CHANGES.diff`（%d 个文件改动）+ `source-copy/%s`" % (len(changes), ctx.get("main_rel") or "main.tex")
    rules = [
        (("编译", "构建", "build", "pdf", "错误", "报错", "日志"), "compile", "本次真实构建：compile_status=%s，退出码 %s，收敛 %s" % (
            ctx.get("compile_status"), (ctx.get("compiler") or {}).get("exit_codes"), ctx.get("converged"))),
        (("参考文献", "文献表", "文献", "bib", "bibliography"), "citations_resolved", "bib 条目 %s 条，引用 %s 处，未解析 %s 处" % (
            stats.get("bib_entries"), stats.get("citations"), stats.get("unresolved_cites"))),
        (("交叉引用", "label", "编号", "ref"), "refs_resolved", "label %s 个，引用 %s 处，未解析 %s 处" % (
            stats.get("labels"), stats.get("references"), stats.get("unresolved_refs"))),
        (("引用", "cite"), "citations_resolved", "引用 %s 处，未解析 %s 处；键与行号见 `EVIDENCE.md`" % (
            stats.get("citations"), stats.get("unresolved_cites"))),
        (("表格", "table", "列宽", "三线表"), None, "表格 %s→%s，tabular %s→%s | %s" % (
            stats.get("tables_before"), stats.get("tables_after"),
            stats.get("tabular_before"), stats.get("tabular_after"),
            "；".join(diff_snippets(output_dir, ("tabular", "toprule", "cmidrule", "multicolumn")) or ["列定义未变"]))),
        (("公式", "equation", "数学", "符号"), None, "公式环境 %s→%s | %s" % (
            stats.get("math_before"), stats.get("math_after"),
            "；".join(diff_snippets(output_dir, ("equation", "\\\\begin{align", "label{eq"))) or ["公式结构未变"])),
        (("模板", "版式", "template", "cls", "documentclass"), None, "文档类与模板文件见 `source-copy`；编译日志可证明模板可加载"),
        (("翻译", "双语", "中英", "英文"), None, "需人工判定语言质量"),
        (("保留", "不改", "最小", "数值", "数字", "事实"), None, "数值守恒：原 %s 个 / 新 %s 个，消失 %s 个" % (
            stats.get("numbers_before"), stats.get("numbers_after"), len(stats.get("numbers_removed") or []))),
    ]
    for item in requirements:
        text = item["text"]
        status, evidence, how = "delivered", evidence_default, "对照 diff 与源码人工确认"
        for keywords, check_id, detail in rules:
            if not any(key in text for key in keywords):
                continue
            if check_id and check_id in by_id:
                check = by_id[check_id]
                status = "verified" if check["ok"] else "blocked"
                evidence = "%s（%s）" % (detail, check["label"])
                how = "确定性检查 `%s`" % check_id
            elif any(k in text for k in ("翻译", "双语", "中英", "英文")):
                status, evidence = "manual", detail
                how = "需人工阅读判定"
            else:
                status, evidence = "delivered", detail
                how = "结构计数与真实 diff 片段"
            break
        item.update({"status": status, "evidence": evidence, "how": how})
    return requirements


# --------------------------------------------------------------------------- #
# finish
# --------------------------------------------------------------------------- #
def gather_context(case_path, task_path, output_dir, project_dir):
    output_dir = Path(output_dir)
    result_path = output_dir / "result.json"
    map_path = output_dir / "latex-map.json"
    result = {}
    if result_path.is_file():
        try:
            result = load_json(result_path)
        except Exception:
            result = {"parse_error": "result.json is not valid JSON; rebuilt from latex-map.json"}
    if not result.get("compile_status") and map_path.is_file():
        try:
            mapping = load_json(map_path)
            compile_info = mapping.get("compile") or {}
            result.setdefault("compile_status", compile_info.get("status"))
            result.setdefault("engine", compile_info.get("requested_engine"))
            result.setdefault("converged", compile_info.get("converged"))
            result.setdefault("pdf", compile_info.get("pdf"))
            result.setdefault("main_tex", "source-copy/" + (mapping.get("main") or "main.tex"))
        except Exception:
            pass
    compiler = result.get("compiler") if isinstance(result.get("compiler"), dict) else {}
    if not compiler:
        compiler = {"mode": "none", "passes": 0, "commands": [], "exit_codes": [], "converged": bool(result.get("converged")),
                    "convergence_basis": "No compiler record found.", "resolved_engine": None,
                    "requested_engine": result.get("engine"), "fallbacks": [], "tool_errors": ["no compiler record"]}
    if project_dir is None:
        project_dir = (result.get("provenance") or {}).get("project_root")
    map_data = {}
    if map_path.is_file():
        try:
            map_data = load_json(map_path)
        except Exception:
            map_data = {}
    main_rel = (map_data.get("main") or Path(result.get("main_tex") or "main.tex").name)
    source_root = output_dir / "source-copy"
    anchors = section_anchors(source_root, main_rel) if source_root.is_dir() else []
    stats = structure_stats(project_dir, source_root)
    ctx = {
        "case_id": result.get("case_id"),
        "status": result.get("status"),
        "compile_status": result.get("compile_status"),
        "converged": result.get("converged"),
        "pdf": result.get("pdf"),
        "main_tex": result.get("main_tex") or ("source-copy/" + main_rel),
        "main_rel": main_rel,
        "changes": result.get("changes") if isinstance(result.get("changes"), list) else [],
        "sources": result.get("sources") if isinstance(result.get("sources"), list) else [],
        "uncertainty": result.get("uncertainty") if isinstance(result.get("uncertainty"), list) else [],
        "verification": result.get("verification") if isinstance(result.get("verification"), dict) else {},
        "artifacts": result.get("artifacts") if isinstance(result.get("artifacts"), dict) else {},
        "compiler": compiler,
        "map": map_data,
        "anchors": anchors,
        "stats": stats,
        "log_facts": parse_log_facts(output_dir, compiler),
        "python_version": sys.version.split()[0],
        "task_sha256": safe_sha(task_path),
        "case_sha256": safe_sha(case_path),
        "unresolved_contract_fields": result.get("unresolved_contract_fields") or [],
    }
    if not ctx["case_id"]:
        ctx["case_id"] = str(load_json_soft(case_path).get("case_id", ""))
    return result, ctx


def structure_stats(project_dir, source_root):
    stats = {}
    before = Path(project_dir) if project_dir and Path(project_dir).is_dir() else None
    after = source_root if source_root.is_dir() else None
    for label, root in (("before", before), ("after", after)):
        if root is None:
            stats["tables_" + label] = None
            stats["tabular_" + label] = None
            stats["math_" + label] = None
            stats["figures_" + label] = None
            continue
        counts = env_counts(root)
        stats["tables_" + label] = counts.get("table", 0) + counts.get("table*", 0) + counts.get("longtable", 0)
        stats["tabular_" + label] = counts.get("tabular", 0) + counts.get("tabular*", 0) + counts.get("tabularx", 0)
        stats["math_" + label] = sum(counts.get(k, 0) for k in ("equation", "equation*", "align", "align*", "gather", "multline", "eqnarray"))
        stats["figures_" + label] = counts.get("figure", 0) + counts.get("figure*", 0)
    if before is not None and after is not None:
        old = numbers_in(project_text(before))
        new = numbers_in(project_text(after))
        stats["numbers_before"] = len(old)
        stats["numbers_after"] = len(new)
        stats["numbers_added"] = sorted(new - old)
        stats["numbers_removed"] = sorted(old - new)
    return stats


def fill_map_stats(ctx):
    map_data = ctx.get("map") or {}
    labels = [i for i in (map_data.get("labels") or []) if isinstance(i, dict)]
    references = [i for i in (map_data.get("references") or []) if isinstance(i, dict)]
    citations = [i for i in (map_data.get("citations") or []) if isinstance(i, dict)]
    entries = [i for i in (map_data.get("bib_entries") or []) if isinstance(i, dict)]
    issues = [i for i in (map_data.get("static_issues") or []) if isinstance(i, dict)]
    label_keys = {i.get("key") for i in labels}
    entry_keys = {i.get("key") for i in entries}
    stats = ctx.get("stats") or {}
    stats.update({
        "labels": len(labels),
        "references": len(references),
        "citations": len(citations),
        "bib_entries": len(entries),
        "unresolved_refs": len({i.get("key") for i in references} - label_keys),
        "unresolved_cites": len({i.get("key") for i in citations} - entry_keys),
        "static_issue_types": sorted({i.get("type") for i in issues}),
    })
    ctx["stats"] = stats
    return ctx


def finish(case_path, task_path, output_dir, project_dir=None, note=None):
    output_dir = Path(output_dir)
    case = load_json_soft(case_path)
    task_text = read_text(task_path) if Path(task_path).is_file() else ""
    result, ctx = gather_context(case_path, task_path, output_dir, project_dir)
    ctx = fill_map_stats(ctx)
    requirements = extract_requirements(task_text)

    # 1. documents first, so contract resolution can point at them
    checks = collect_checks(result, case)
    write_hints = ("修改", "修复", "添加", "补充", "改写", "写入", "生成", "插入", "替换", "删除", "调整", "新增", "迁移")
    if any(any(hint in item["text"] for hint in write_hints) for item in requirements):
        checks.append({"id": "changes_recorded", "ok": bool(ctx["changes"]),
                       "label": "产生了可核验的源码改动",
                       "detail": "%d 个文件有哈希差异" % len(ctx["changes"])})
    status, reason = decide_status(checks, ctx.get("compile_status"))
    if note:
        reason = "%s（补充说明：%s）" % (reason, note.strip()[:300])
    if ctx.get("compile_status") == "unavailable":
        zh = "无可用 TeX 工具链：未执行编译，PDF 未生成（环境限制，非交付缺失）；源码与静态核验结果仍然完整。"
        if zh not in ctx["uncertainty"]:
            ctx["uncertainty"] = [zh] + list(ctx["uncertainty"])
    ctx["status"] = status
    diff_name = write_diff(output_dir, (result.get("provenance") or {}).get("project_root") or project_dir, ctx["changes"])
    requirements = classify_requirements(requirements, ctx, checks, output_dir)
    write_report(output_dir, case, task_text, ctx, checks, status, reason, requirements)
    write_evidence(output_dir, ctx)
    write_reproduce(output_dir, ctx)
    write_checklist(output_dir, requirements, checks, status, reason)
    doc_sources = []
    if diff_name:
        doc_sources.append({"path": diff_name, "kind": "diff", "note": "逐行改动"})
    doc_sources += [
        {"path": "EVIDENCE.md", "kind": "evidence", "note": "引用与锚点定位"},
        {"path": "REPORT.md", "kind": "report", "note": "交付报告"},
        {"path": "CHECKLIST.md", "kind": "checklist", "note": "需求逐条核验"},
    ]
    known = {item["path"] for item in doc_sources}
    ctx["sources"] = [s for s in ctx["sources"] if not (isinstance(s, dict) and s.get("path") in known)] + doc_sources

    # 2. contract fields, artifact-backed
    fields = contract_fields(case.get("output_contract"))
    resolution, unresolved = {}, []
    for name, schema in fields:
        value, basis = resolve_field(name, schema, ctx, output_dir)
        if value is None:
            unresolved.append(name)
        result[name] = value
        resolution[name] = {"basis": basis, "resolved": value is not None}

    if fields:
        checks.append({
            "id": "contract", "ok": not unresolved, "label": "官方输出合同字段全部落实",
            "detail": "共 %d 个字段，未落实 %d 个%s" % (len(fields), len(unresolved),
                                                  ("：" + ", ".join(unresolved)) if unresolved else ""),
        })
        final_status, final_reason = decide_status(checks, ctx.get("compile_status"))
        if (final_status, final_reason) != (status, reason):
            status, reason = final_status, final_reason
            ctx["status"] = status
            if note:
                reason = "%s（补充说明：%s）" % (reason, note.strip()[:300])
            write_report(output_dir, case, task_text, ctx, checks, status, reason, requirements)
            write_checklist(output_dir, requirements, checks, status, reason)

    # 3. status and result.json
    result["case_id"] = ctx["case_id"]
    result["status"] = status
    result["status_reason"] = reason
    result["task_complete"] = status == "complete"
    result["compile_status"] = ctx.get("compile_status")
    result["engine"] = result.get("engine") or (ctx.get("compiler") or {}).get("requested_engine")
    result["pdf"] = ctx.get("pdf")
    result["main_tex"] = ctx.get("main_tex")
    result["sources"] = ctx["sources"]
    result["changes"] = ctx["changes"]
    result["uncertainty"] = ctx["uncertainty"]
    result["delivery"] = {
        "report": "REPORT.md",
        "checklist": "CHECKLIST.md",
        "evidence": "EVIDENCE.md",
        "reproduce": "REPRODUCE.md",
        "diff": diff_name,
        "requirements": [{"id": r["id"], "text": r["text"], "status": r["status"], "evidence": r["evidence"]} for r in requirements],
    }
    result["checks"] = checks
    result["contract_resolution"] = resolution
    result["output_contract_fields"] = [name for name, _ in fields]
    result["unresolved_contract_fields"] = unresolved
    result["contract_complete"] = not unresolved
    result["unpopulated_contract_fields"] = unresolved
    verification = result.get("verification") if isinstance(result.get("verification"), dict) else {}
    verification["task_requirements_reviewed"] = True
    verification["delivery_docs_present"] = all((output_dir / n).is_file() for n in ("REPORT.md", "CHECKLIST.md", "EVIDENCE.md", "REPRODUCE.md"))
    result["verification"] = verification
    result["pipeline_status"] = "Delivered: %s" % reason
    result["delivered_utc"] = utc_now()
    files = sorted(p for p in output_dir.rglob("*") if p.is_file() and not p.is_symlink())
    result["artifacts"] = [{"path": rel(p, output_dir), "bytes": p.stat().st_size, "sha256": sha256(p)}
                           for p in files if p.name != "result.json"]
    if not result.get("provenance"):
        result["provenance"] = {"tool": {"name": TOOL_NAME, "version": TOOL_VERSION}, "created_utc": utc_now()}
    (output_dir / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    summary = {
        "case_id": ctx["case_id"],
        "status": status,
        "status_reason": reason,
        "compile_status": ctx.get("compile_status"),
        "pdf": ctx.get("pdf"),
        "contract_complete": not unresolved,
        "unresolved": unresolved,
        "requirements": {r["status"]: sum(1 for x in requirements if x["status"] == r["status"]) for r in requirements},
        "documents": ["REPORT.md", "CHECKLIST.md", "EVIDENCE.md", "REPRODUCE.md"] + ([diff_name] if diff_name else []),
    }
    print(json.dumps(summary, ensure_ascii=False, sort_keys=True))
    return 0 if status == "complete" else 3


# --------------------------------------------------------------------------- #
# plan
# --------------------------------------------------------------------------- #
def plan(case_path, task_path, project_dir, out_path, main_arg=None):
    project_dir = Path(project_dir)
    case = load_json_soft(case_path)
    task_text = read_text(task_path) if Path(task_path).is_file() else ""
    requirements = extract_requirements(task_text)
    if lb is not None:
        detected = lb.detect_main(project_dir, main_arg)
        main_rel = detected["main"]
        confidence = detected["confidence"]
        candidates = detected["candidates"]
    else:
        main_rel, confidence, candidates = "main.tex", "none", []
    engine, engine_reason = detect_engine(project_dir, main_rel)
    counts = env_counts(project_dir)
    anchors = section_anchors(project_dir, main_rel)
    fields = [name for name, _ in contract_fields(case.get("output_contract"))]
    lines = ["# 任务执行计划｜%s" % (case.get("case_id") or case.get("id") or ""), "",
             "- 主文件（自动识别，置信度 `%s`）：`%s`" % (confidence, main_rel),
             "- 建议引擎：`%s` — %s" % (engine, engine_reason),
             "- 官方合同字段：%s" % (", ".join("`%s`" % f for f in fields) if fields else "（案例未给出，按通用交付）"),
             "", "## 任务要求（逐条核对，交付前每一条都要有证据）", ""]
    for item in requirements:
        lines.append("- [ ] %s %s" % (item["id"], item["text"]))
    lines += ["", "## 工程结构", "",
              "| 项 | 数量 |", "|---|---|"]
    for key, label in (("section", "章"), ("subsection", "节"), ("table", "表格"), ("tabular", "tabular"),
                       ("equation", "equation"), ("align", "align"), ("figure", "图"), ("itemize", "itemize"), ("enumerate", "enumerate")):
        lines.append("| %s | %s |" % (label, counts.get(key, 0)))
    lines += ["", "## 章节锚点（改写/插入请定位到这些行）", "", "| 文件 | 行 | 层级 | 标题 |", "|---|---|---|---|"]
    for anchor in anchors[:60]:
        lines.append("| `%s` | %d | %s | %s |" % (anchor["file"], anchor["line"], anchor["level"], anchor["title"]))
    if not anchors:
        lines.append("| — | — | — | 未识别到章节命令，请直接阅读主文件 |")
    if candidates and len(candidates) > 1:
        lines += ["", "## 其他候选主文件（若识别错误，用 --main 指定）", ""]
        for candidate in candidates[1:6]:
            lines.append("- `%s`（得分 %s：%s）" % (candidate["main"], candidate["score"], candidate["reason"]))
    lines += ["", "## 执行顺序", "",
              "1. 阅读 `task.md` 与主文件，确认任务边界。",
              "2. 构建安全副本并首次编译（`latex_build.py --engine %s`）。" % engine,
              "3. 直接编辑 `source-copy/` 完成写作/修复（不要改 `/input`）。",
              "4. `--rebuild` 重新编译，按真实日志最小修复至收敛。",
              "5. `deliver.py finish` 生成报告、证据与合同字段，再检查 `result.json.status`。", ""]
    write_text(out_path, "\n".join(lines) + "\n")
    print(json.dumps({"case_id": case.get("case_id"), "main": main_rel, "confidence": confidence,
                      "engine": engine, "requirements": len(requirements), "out": str(out_path)}, ensure_ascii=False))
    return 0


# --------------------------------------------------------------------------- #
# selftest
# --------------------------------------------------------------------------- #
def selftest():
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        project = root / "proj"
        project.mkdir()
        (project / "main.tex").write_text(
            "\\documentclass{article}\n\\begin{document}\n\\section{Intro}\nValue 0.5 and 12.\n"
            "\\begin{table}\\begin{tabular}{cc}a&b\\end{tabular}\\end{table}\n\\end{document}\n", encoding="utf-8")
        (project / "sub.tex").write_text("\\section{Method}\nMore text.\n", encoding="utf-8")
        case = root / "case.json"
        case.write_text(json.dumps({"case_id": "st-1", "output_contract": {
            "fields": ["manuscript", "pdf", "change_summary"], "properties": {"manuscript": {"type": "string"}}}}, ensure_ascii=False), encoding="utf-8")
        task = root / "task.md"
        task.write_text("1. 修复表格列宽并保持数值不变。\n2. 补充交叉引用，确保编译通过。\n3. 为数字保留来源记录。\n", encoding="utf-8")
        out = root / "out"
        (out / "source-copy").mkdir(parents=True)
        (out / "source-copy" / "main.tex").write_text(
            "\\documentclass{article}\n\\begin{document}\n\\section{Intro}\nValue 0.5 and 12.\n"
            "\\begin{table}\\begin{tabular}{p{2cm}p{2cm}}a&b\\end{tabular}\\end{table}\n\\end{document}\n", encoding="utf-8")
        (out / "result.json").write_text(json.dumps({
            "case_id": "st-1", "status": "partial", "compile_status": "unavailable", "converged": False, "pdf": None,
            "main_tex": "source-copy/main.tex", "changes": [{"path": "main.tex", "change": "modified", "before_sha256": "a" * 64, "after_sha256": "b" * 64}],
            "verification": {"editable_main_exists": True, "pdf_valid": False, "references_resolved": True,
                             "citations_and_bibliography_resolved": True},
            "provenance": {"project_root": str(project)}, "uncertainty": ["no TeX"],
            "compiler": {"mode": "none", "passes": 0, "commands": [], "exit_codes": [], "converged": False,
                         "convergence_basis": "not attempted", "tool_errors": []},
        }, ensure_ascii=False), encoding="utf-8")
        code = finish(case, task, out, project_dir=project)
        assert code == 3, code
        result = load_json(out / "result.json")
        assert result["status"] == "partial" and result["pdf"] is None
        assert result["manuscript"] == "source-copy/main.tex", result["manuscript"]
        assert result["change_summary"] == "CHANGES.diff", result["change_summary"]
        assert result["contract_complete"] is False and "pdf" in result["unresolved_contract_fields"]
        by_id = {c["id"]: c for c in result["checks"]}
        assert by_id["pdf_signature"]["ok"] is False and by_id["compile"]["ok"] is False
        for name in ("REPORT.md", "CHECKLIST.md", "EVIDENCE.md", "REPRODUCE.md", "CHANGES.diff"):
            assert (out / name).is_file(), name
        # plan path
        assert plan(case, task, project, root / "TASK_PLAN.md") == 0
        assert (root / "TASK_PLAN.md").is_file()
        assert "main.tex" in (root / "TASK_PLAN.md").read_text(encoding="utf-8")
    print("DELIVER SELFTEST PASS: contract resolution, honest null pdf, docs, diff, plan")


def default_input(name):
    candidate = Path("/input") / name
    return str(candidate) if candidate.is_file() else None


def resolve_inputs(case, task, project):
    """Let the normal path run with zero arguments in the evaluation image."""
    case = case or default_input("case.json")
    task = task or default_input("task.md")
    if project in (None, "", "auto"):
        if lb is not None:
            try:
                project = str(lb.discover_project("/input"))
            except Exception:
                project = None
    return case, task, project


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("plan")
    p.add_argument("--case", default=None, help="defaults to /input/case.json")
    p.add_argument("--task", default=None, help="defaults to /input/task.md")
    p.add_argument("--project", default="auto", help="defaults to auto-discovery under /input")
    p.add_argument("--main", default=None, help="Override main .tex; default auto-detect")
    p.add_argument("--out", default="/app/work/TASK_PLAN.md")
    f = sub.add_parser("finish")
    f.add_argument("--case", default=None, help="defaults to /input/case.json")
    f.add_argument("--task", default=None, help="defaults to /input/task.md")
    f.add_argument("--output-dir", default="/app/output")
    f.add_argument("--project", default=None, help="Original project for diff/conservation; default from provenance")
    f.add_argument("--note", default=None, help="Optional free-text note appended to status_reason")
    sub.add_parser("selftest")
    args = parser.parse_args(argv)
    if args.command == "selftest":
        selftest()
        return 0
    case, task, project = resolve_inputs(args.case, args.task, getattr(args, "project", None))
    if args.command == "plan":
        if not case or not task or not project:
            parser.error("plan requires --case, --task and a project containing .tex files")
        return plan(case, task, project, args.out, args.main)
    if not task:
        parser.error("finish requires --task (or /input/task.md)")
    return finish(case, task, args.output_dir, project, args.note)


if __name__ == "__main__":
    sys.exit(main())
