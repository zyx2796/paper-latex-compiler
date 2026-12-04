# 写作13 实测记录

## 环境

- Windows x86_64，Python 标准库脚本。
- MiKTeX 25.12；实际调用 pdfTeX 4.23、BibTeX 与 direct-engine fallback。
- 所有输入均为本 Skill 的 synthetic 示例；没有正式案例或 Benchmark 数据。

## 命令

```bash
python resources/selftest_latex.py --with-tex --engine pdflatex
python resources/harbor_case.py selftest
```

## 实测结果

`--with-tex` 返回码为 0，共 **43 项检查通过**。除静态与负向测试外，实际执行了首次 PDF 编译、BibTeX、后续引擎轮次，以及修改 `source-copy/main.tex` 后的 `--rebuild`。最终 PDF 具有 `%PDF-` 签名，引用与交叉引用解析，initial/final 日志均保留。

测试还覆盖了一个真实 Windows 工具链问题：MiKTeX 的 `latexmk` 因缺少 Perl 无法启动时，失败命令被保留并标为 `superseded`，随后实际调用 `pdflatex` 完成构建。辅助文件和 PDF 使用主文件替换扩展名后的真实路径（如 `main.aux`、`main.pdf`），而非错误拼接为 `main.tex.aux`、`main.tex.pdf`。

这些结果仅证明 synthetic 示例的构建行为，不是官方挑战分数，也不证明任意模板、宏包或字体均已覆盖。

## 2026-12-03 复算记录（本仓库副本，Windows / Python 3.13）

- `python resources/selftest_latex.py`（静态 + 负向）：**34 项检查全部通过**，`ok=true`。
- `python resources/selftest_latex.py --with-tex --engine pdflatex`（本机无 TeX 发行版）：`actual_tex_test="unavailable_not_run"`、`actual_compilation_claimed=false` —— 无 TeX 时如实降级，不声称编译成功。
- `python resources/harbor_case.py selftest`：inspect / artifact 绑定 / null 与 partial / 不完整合同拒绝，**PASS**。
- 端到端合成案例（synthetic template 工程 + 示例 case/task）：`inspect` 识别 4 个合同字段；`latex_build.py` 首建产出 `source-copy/`、`latex-map.json`、`result.json`、`attempts/`，无 TeX 时 `compile_status="unavailable"`、`success=false`、`pdf=null`（诚实降级）。
- 故意破坏 `source-copy/main.tex`（itemize 不闭合）后 `--rebuild`：静态检查**精确命中** `unclosed_environment`（含文件、行号、证据片段、severity=error）。
- `harbor_case.py finalize`：合同中 `pdf` 未解析时如实报 `contract_complete=false, unresolved=["pdf"]`，不伪填。

## 2026-12-04 静态检测矩阵实测（resources/benchmark_static.py，无 TeX 环境可复现）

生成 8 个损坏夹具 + 1 个干净基线，运行与 `latex_build.py --rebuild` 相同的 `analyze_project` 静态分析：

| 夹具 | 注入缺陷 | 检出 | 证据（file/line） |
|---|---|---|---|
| 00_clean_baseline | 无（基线） | **0 issue** | — |
| 01_unclosed_itemize | `\begin{itemize}` 不闭合 | 2：unclosed_environment + mismatched_environment | 2/2 |
| 02_mismatched_environment | `\begin{table}` 误写为 figure 场景 | 3 | 3/3 |
| 03_unmatched_env_end | 多余 `\end{figure}` | 1：mismatched_environment | 1/1 |
| 04_duplicate_label | `\label{fig:demo}` 定义两次 | 1：duplicate_label | 1/1 |
| 05_unresolved_ref | `\ref{fig:missing}` 无定义 | 1：unresolved_ref | 1/1 |
| 06_unresolved_cite | `\cite{doe2024}` 无 BibTeX 条目 | 2：unresolved_cite + missing_cited_bib_key | 2/2 |
| 07_duplicate_bib_key | refs.bib 重复定义 | 1：duplicate_bib_key | 1/1 |
| 08_encoding_warning | 非 UTF-8 字节 | 1：source_encoding | 1/1 |

**结论**：9 类静态问题（8 类损坏 + 基线 0 误报）全部检出，每条 issue 均带 file/line/evidence 三元证据（`all_have_evidence=true`），`static_matrix.json` 机器可读可复核。静态检测在 TeX 不可用前先给出可修复的精确诊断，这正是"编译验证闭环"的第一道确定性护栏。

复现：`python3 resources/benchmark_static.py --out resources`

## 2026-12-04 v1.2.0 TeX 工具链多通道发现升级（评测环境健壮性）

**问题**：v1.1 的编译器只依赖 `shutil.which`（PATH）查找 `latexmk`/引擎。若评测镜像把 TeX 装在非 PATH 位置（如 `/usr/local/texlive/2025/bin/x86_64-linux`）或以单文件引擎 `tectonic` 提供，编译会误报 `unavailable`，导致"编译得通"维度全部失分。

**升级内容**（`resources/latex_build.py`）：
1. **三通道发现**：PATH → 常见 TeXLive/MiKTeX 安装根 glob（`/usr/local/texlive`、`/opt/texlive`、`C:/texlive` 等）→ `WEEKLY_LATEX_ENGINE`/`WEEKLY_LATEXMK`/`WEEKLY_BIBER`/`WEEKLY_BIBTEX` 环境变量显式指定。发现结果记录在 `result.json.compiler.tex_tool_discovery`，可复核。
2. **tectonic 支持**：`--engine tectonic`（tectonic 自带文献处理，单遍编译，`--keep-logs --keep-intermediates`）。
3. **诚实引擎回退**：请求引擎缺失而其他引擎存在时记录 `compiler.fallbacks`（含"文档类强依赖请求引擎时须标 partial"的提示）后继续编译；四种引擎全缺时 `tool_errors` 给出完整发现渠道清单。
4. **selftest 健壮性修复**：`test_layout` 跳过 `__pycache__`/`.pyc` 运行时产物（此前遇到字节码缓存会因强制 UTF-8 解码崩溃——评测 harness 导入脚本时同样可能生成）。

**实测**（Windows / Python 3.13，无 TeX + 伪引擎桩两种环境）：

| 场景 | 结果 |
|---|---|
| 无任何 TeX（本机） | `compile_status="unavailable"`，`tool_errors` 完整列出三通道均已尝试；静态分析照常交付 |
| 环境变量指定伪 tectonic 桩（产出有效 PDF+日志） | `compile_status="success"`、`pdf="main.pdf"`、`converged=true`、exit 0、PDF 签名通过 |
| 同桩指定为 `--engine pdflatex`（直调引擎分支） | 同上 success |
| `resolve_engine('xelatex', 只有 pdflatex)` | 记录 fallback note 并继续；不会误配 latexmk 引擎旗标 |
| `python resources/selftest_latex.py` | **34 项检查全部通过**（含 pycache 存在时） |
| `python resources/benchmark_static.py` | `all_detected=true`、`all_have_evidence=true`（9 类静态问题无回归） |


## 2026-12-04 v1.3.0 交付闭环实测（可复现，Windows / Python 3.13）

**改了什么**：v1.2.0 只解决了"能在不同镜像里找到 TeX"，但重放中仍出现两个结构性失分点——(1) `result.json` 是构建遥测的堆砌，评审看不到"做了什么、依据在哪"；(2) 官方合同字段需要模型手填，预算内常漏填 → 强制 `partial`。v1.3.0 新增 `deliver.py`（`plan` + `finish`）与 `--main auto` / `--engine auto` 跨引擎重试。

**实测环境**：本机无 TeX 发行版；用自建桩程序（`pdflatex.bat`/`xelatex.bat` 转发到 Python，产出固定日志与 `%PDF-` 签名）验证"有引擎"路径，用于验证调用链与证据生成，**不代表任何真实模板的编译结果**。

| 场景 | 输入 | 结果 |
|---|---|---|
| 端到端完整交付 | synthetic 工程 + 4 条任务 + 4 个合同字段 | `status=complete`、`contract_complete=true`、`pdf=main.pdf`（日志 3 页、签名有效）、需求 `verified 3 / delivered 1`、五份交付文档齐备 |
| 证据可核验性 | 同上 | `REPORT.md` 编译实录含引擎版本 `This is pdfTeX ... MiKTeX 25.12`、退出码 `[0]`、收敛依据、页数；`CHANGES.diff` 为真实 unified diff；`EVIDENCE.md` 列出 label/ref/cite 的 file:line |
| 结构类需求证据 | 表格列宽需求 | 自动引用真实 diff 行：`-\begin{tabular}{lcc}` / `+\begin{tabular}{p{4.2cm}cc}`，并给出 `表格 1→1、tabular 1→1` |
| 跨引擎重试 | 桩 `pdflatex` 故意报 `fontspec` 缺字体，`xelatex` 可用 | `pdflatex failed(engine_related=True) → xelatex success`，`engine_attempts` 两条记录，`fallbacks` 无静默项 |
| 引擎自动识别 | `\documentclass{ctexart}` 工程 | `engine_autodetect.primary=xelatex`（reason: document uses ctex），实际调用 xelatex |
| 主文件自动识别 | `--main auto`，工程含 `paper.tex` | 识别 `paper.tex`（structural），计划中给出候选与理由 |
| 无 TeX 环境 | 不加桩 PATH | `compile_status=unavailable`、`pdf=null`、`status=partial`，`status_reason` 明示"环境限制"；源码/静态核验/证据照常交付，`unresolved_contract_fields=["pdf"]` |
| 畸形 case.json | `{bad json` | 不崩溃：生成 4 份文档，`status=unable`，`case_id` 为空字符串，退出码 3 |
| 未改动源码 | 构建后直接交付 | 追加检查项 `changes_recorded=fail` → `partial`（防止"没做改动却声称完成"） |
| 自测 | `selftest_latex.py` | **37 项全部通过**（新增 deliver 合同自测 + SKILL.md 入口检查） |
| 静态矩阵 | `benchmark_static.py` | `all_detected=true`、`all_have_evidence=true`，9 类缺陷无回归 |

**顺带修复的真实缺陷**：`SKILL.md`、`resources.yaml`、`static_matrix.json`、`latex_build.py` 曾以 CRLF 落盘，`selftest_latex.py` 的 frontmatter 正则以 `\n` 匹配会误判；v1.3.0 统一为 LF 并在自测中固化。另修复了"只有 `latexmk` 没有引擎二进制"时 `resolve_engine` 返回 `None` 导致的 argv 崩溃路径。

**边界**：以上为 synthetic 工程 + 桩引擎的调用链验证；真实 TeX 发行版、宏包与字体版本仍需在具备 TeX 的环境中按 `REPRODUCE.md` 复跑。
