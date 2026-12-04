---
name: weekly-skill
description: 对真实 LaTeX 工程完成任务修改、安全副本编译、日志驱动的最小修复与多遍重编译，交付可编辑源码、真实 PDF/日志、引用与参考文献核验、来源和变更记录；无 TeX 时诚实降级。
---

# 写作13｜LaTeX 写作与编译

## 目标与优先级

读取 `/input/case.json`、`/input/task.md` 及实际材料，在 `/app/output` 交付**完成任务的工程**，而非只给诊断。优先级依次为：任务要求和科学事实 > 可编辑完整源码 > 实际编译与修复 > 引用/参考文献/收敛核验 > 结构化证据。不得修改 `/input`，不得安装依赖，不得把示例当作案例答案。

## 正常流程（四条命令）

1. 清点真实输入和合同：

   ```bash
   python3 /skills/weekly-skill/resources/harbor_case.py inspect --case /input/case.json --task /input/task.md --out /app/work/context.json
   ```

   阅读 `task.md`、`context.json` 和实际工程。按任务指定主文件；否则寻找含 `\documentclass` 的入口，结合 `\input`/`\include` 判断根目录。不得仅凭文件名猜测内容。记录模板、引擎、字体、参考文献和交付约束。

2. 建立安全副本并做首次真实构建（按实际路径替换工程与主文件）：

   ```bash
   python3 /skills/weekly-skill/resources/latex_build.py --project /input/project --main main.tex --case /input/case.json --task /input/task.md --outdir /app/output --engine pdflatex --attempt initial
   ```

   任务或模板指定引擎时从其指定；中文/`ctex`/`fontspec` 通常选 `xelatex`，不要为绕过错误擅自换模板。构建器先复制并校验源文件，再只编译 `/app/output/source-copy`；TeX 工具链采用**多通道发现**：PATH → 常见 TeXLive/MiKTeX 安装根（`/usr/local/texlive`、`/opt/texlive`、`C:/texlive` 等）→ `WEEKLY_LATEX_ENGINE`/`WEEKLY_LATEXMK`/`WEEKLY_BIBER`/`WEEKLY_BIBTEX` 环境变量显式指定；`--engine tectonic` 支持单文件 TeX 引擎（自带文献处理）。请求的引擎缺失而其他引擎存在时会记录 fallback（`compiler.fallbacks`）并继续——若文档类/宏包强依赖请求引擎（如 `ctex` 需 xelatex），须把结果标 `partial` 并写明限制。`result.json.compiler.tex_tool_discovery` 记录全部发现路径，便于复核；`latexmk` 优先，否则执行引擎及必要的 `biber`/`bibtex` 和至多四遍引擎。若 `latexmk` 因缺少 Perl 等脚本引擎无法启动，保留并标记该失败命令为 `superseded`，在真实引擎存在时自动回退到直接构建。编译失败仍保存源码和日志，不应中断后续修复。

3. **直接编辑 `source-copy` 完成任务并修复，然后重建现有副本：**

   ```bash
   python3 /skills/weekly-skill/resources/latex_build.py --project /input/project --main main.tex --case /input/case.json --task /input/task.md --outdir /app/output --engine pdflatex --rebuild --attempt final
   ```

   `--rebuild` 不会重新覆盖模型修改。若仍需修复，可再次编辑并以 `repair2` 等新 attempt 重建；不要重新运行首次复制来“修复”。每次根据真实最终日志核验，而不是只看退出码。

4. 完成结果字段与说明后，绑定全部实际产物：

   ```bash
   python3 /skills/weekly-skill/resources/harbor_case.py finalize --case /input/case.json --task /input/task.md --output-dir /app/output
   ```

   finalize 因未填合同字段返回 1 时，产物仍保留；补齐字段再执行，不要伪填或删除证据。

## 在首次与最终构建之间必须做的工作

- 先逐项完成任务要求的写作、改写、公式、表格、模板必填项、双语或结构化动作；诊断不能替代产物。保留工程结构、可维护宏和必要 `.bib`/类/样式/图片资源。
- 阅读 `result.json` 的 `errors`、`warnings`、`static_issues` 与 `artifacts.analysis_log`，从最早根因及后续独立错误入手；打开日志所指实际文件和上下文，做最小、语义保持的修复并立即重编译验证。
- 未定义命令：核对拼写、参数和宏包，不编造空宏掩盖错误。缺文件：核对相对路径和已提供材料；缺类、宏包或字体时不得安装，保留日志并标记限制。
- 数学、括号和环境：修复真实定界符、配对和列对齐，不改变符号含义、数值、编号意图。表格不得靠缩小或裁切掩盖错误。
- 引用：重复标签须连同所有引用一致修改；缺失引文只能使用材料中已有条目或明确标缺口，不编造文献。核对 `.aux`/`.bbl`、最终日志中的 undefined/rerun，以及静态映射；多遍后仍不收敛必须标 `partial`。
- 若错误来自级联，修根因后重跑，不逐条盲改。脚本建议只是候选，模型负责实际编辑；任何脚本失败都不能成为不交付可编辑源码的理由。

## 完整交付与真实状态

始终保留 `source-copy/`（可编辑工程）、`latex-map.json`、`result.json`、`attempts/` 和真实 `logs/`。另写 `/app/output/CHANGES.md` 与 `/app/output/SOURCES.md`：逐项对应任务，列出原文件/行或页、修改文件/行、事实与数字来源、bib 键、人工确认项和未覆盖约束。不得新增材料外事实。

最终重建后更新 `result.json`，保留构建器原始证据，并做到：

- 填入每个原始 `output_contract` 字段的可靠值或真实产物相对路径；已填字段从 `unpopulated_contract_fields` 移除，未知字段保留 `null` 并解释。
- `sources` 记录来源定位，`changes` 记录语义修改及哈希变化，`uncertainty` 记录材料缺口、冲突、环境和未决问题。
- 仅当任务逐项完成、最终真实命令成功、PDF 签名有效、无最终 TeX 错误、引用与文献无未决项且已收敛时，设 `status="complete"`、`task_complete=true`、`verification.task_requirements_reviewed=true`。否则用 `partial` 并说明缺什么。
- `success` 仅表示真实构建核验结果，不得手改为 true。找到 TeX 且实际运行后才可交付根目录 PDF；无 TeX 时为 `compile_status="unavailable"`、`success=false`、`pdf=null`。显式 `--no-compile` 只能是 `skipped`。严禁伪造 PDF、日志、版本或编译成功。

## 边界

静态检查不是完整宏展开器，动态标签、条件分支和未使用文件可能需人工判断。最终日志、源映射和任务原文共同决定结论。`resources/template`、示例元数据及 `fixtures/synthetic_tex_log.txt` 全是 **synthetic**，只用于接口演示和自测。
