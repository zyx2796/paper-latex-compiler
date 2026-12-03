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
