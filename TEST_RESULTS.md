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
