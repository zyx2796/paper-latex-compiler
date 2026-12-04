# 写作13｜LaTeX 写作与编译（可交付构建版 v1.3.0）

本 Skill 面向已有科研 LaTeX 工程的实际写作、模板适配和编译修复。它把工作拆成**计划 → 构建 → 改写 → 重建 → 交付**五步：模型负责写作与修复，脚本负责复制、编译、解析、核验与出证据。它不会把静态诊断当作任务答案，也不会在没有 TeX 时声称生成了 PDF。

## 组成

- `SKILL.md`：五步工作流、修复纪律、交付与诚实状态约束。
- `resources/deliver.py`：**交付收尾器**。`plan` 自动识别主文件/引擎并输出逐条要求与文件行锚点；`finish` 生成 `REPORT.md`、`CHECKLIST.md`、`EVIDENCE.md`、`REPRODUCE.md`、`CHANGES.diff`，把官方 `output_contract` 字段绑定到真实产物，并按检查项判定 `status`。
- `resources/latex_build.py`：仅 Python 标准库；清点、哈希校验、安全复制、静态引用分析、引擎自动选择与跨引擎重试、实际构建、日志解析、重建与证据保存。
- `resources/harbor_case.py`：Harbor 输入清点与 `result.json` 合同收尾适配器（`deliver.py` 之外的轻量兜底路径）。
- `resources/selftest_latex.py`：无需 TeX 的正向/负向自测，并串联 `deliver.py` 的合同自测；可选真实 TeX 构建。
- `resources/benchmark_static.py` + `static_matrix.json`：9 类静态缺陷的检测矩阵，可复现、带 file/line/evidence。
- `examples/walkthrough.md`：端到端命令与产出片段（**SYNTHETIC**，只演示接口）。
- `resources/template/`、`case.example.json`、`task.example.md`、`fixtures/synthetic_tex_log.txt`：均为 **synthetic 示例**，不是案例答案。

不包含正式案例、预写答案、白板或测评分数。

## 环境与可复现性

运行只需 Python 3（无第三方依赖，不执行安装）。实际编译需要环境已有 `latexmk`，或 `pdflatex`/`xelatex`/`lualatex`/`tectonic`；传统参考文献可能需要 `bibtex`，`biblatex` 可能需要 `biber`。本 Skill 不捆绑 TeX、宏包或字体。

**TeX 发现三通道**：`PATH` → 常见安装根（`/usr/local/texlive`、`/opt/texlive`、`/opt/homebrew/bin`、`C:/texlive` 下的 `*/bin/*`）→ 环境变量 `WEEKLY_LATEX_ENGINE` / `WEEKLY_LATEXMK` / `WEEKLY_BIBER` / `WEEKLY_BIBTEX`。全部发现结果记录在 `result.json.compiler.tex_tool_discovery`，可复核"当时到底找到了什么"。

**引擎选择**：`--engine auto`（默认）按文档类与宏包判定——`ctex`/`xeCJK`/`fontspec`/`unicode-math`/`polyglossia` → xelatex，`luatexja`/`luacode` → lualatex，否则 pdflatex。任务书显式指定引擎时以任务书为准。引擎类失败（fontspec 缺字体、Unicode 字符、ctex 不匹配等）会**自动换引擎重试一次**，两次尝试都写入 `compiler.engine_attempts`（引擎、退出码、是否引擎相关、是否继续重试），不做静默回退。重试上限为两次，保护评测预算。

**构建路径**：`latexmk` 优先（`-pdf`/`-xelatex`/`-lualatex`、非交互、遇错停止、file-line-error、recorder、最多五轮）；`latexmk` 因缺 Perl 无法启动时保留失败命令为 `superseded` 并转直接引擎；直接流程按 `.bcf`/`.aux` 调 `biber`/`bibtex`，再按 rerun 警告最多四遍。每条命令记录 argv、工作目录、真实退出码、超时状态、耗时与合并控制台输出；原始 `.log`、分遍日志、`.fls` 保留在 `logs/<attempt>/`。

## 调用

```bash
S=/skills/weekly-skill/resources

# 1) 计划：主文件 auto + 引擎建议 + 逐条要求 + 章节行锚点
python3 $S/deliver.py plan --case /input/case.json --task /input/task.md \
  --project /input/project --out /app/work/TASK_PLAN.md

# 2) 首次构建：安全副本 + 真实编译
python3 $S/latex_build.py --project /input/project --main auto \
  --case /input/case.json --task /input/task.md --outdir /app/output --attempt initial

# 3) 直接编辑 /app/output/source-copy 完成写作与修复（不要改 /input）

# 4) 重建：保留编辑 + 重新编译（需要多轮就用 repair2/repair3）
python3 $S/latex_build.py --project /input/project --main auto \
  --case /input/case.json --task /input/task.md --outdir /app/output --rebuild --attempt final

# 5) 交付：报告 + 清单 + 证据 + 复现 + diff + 合同字段 + 状态
python3 $S/deliver.py finish --case /input/case.json --task /input/task.md \
  --output-dir /app/output --project /input/project
```

`--main auto` 按结构判定根文件（`\documentclass` 存在、被 `\input`/`\include` 引用计数、是否被别的文件包含、是否常规根名），置信度与候选列表写在计划里；识别错误时用 `--main 相对路径` 覆盖。`--no-compile` 仅用于明确只需静态检查，状态固定 `skipped`。

## 产物与字段

| 路径 | 内容 |
|---|---|
| `source-copy/` | 最终可编辑 `.tex`/`.bib`/类样式/资源，原始工程不被修改 |
| `<主文件名>.pdf` | 仅在实际编译产生且 `%PDF-` 签名核验后出现 |
| `logs/<attempt>/` | 每条命令的控制台、原始 TeX 日志、合并 `build.log`、`.fls` |
| `attempts/<attempt>/` | 该轮 `result.json`、`latex-map.json` 与 PDF 快照 |
| `latex-map.json` | 标签/引用/引文/bib 条目/环境问题/源哈希差异/限制 |
| `REPORT.md` | 交付物清单、编译实录、逐条需求对照、改动与守恒、引用核验、自检、限制 |
| `CHECKLIST.md` | 每条需求 `verified`/`delivered`/`manual`/`blocked` 与证据 |
| `EVIDENCE.md` | 章节锚点与每个 `\label`/`\ref`/`\cite` 的 file:line |
| `REPRODUCE.md` | 实际命令、引擎版本、复核方法 |
| `CHANGES.diff` | 原工程与交付稿的 unified diff |
| `result.json` | 真实性证据 + 合同解析（`contract_resolution`）+ 检查项（`checks`）+ 状态 |

`compile_status` ∈ `success|failed|skipped|unavailable`。`success=true` 只表示"真实编译成功、最终日志无已解析 TeX 错误且已收敛"，不代表写作任务自动完成。

`status=complete` 需同时满足：可编辑主文件存在、编译 `success`、PDF 签名有效、已收敛、最终日志无错误、静态检查无 error、交叉引用与文献全部解析、合同字段全部落实、确有源码改动。否则 `partial`，`status_reason` 列出未通过项；无 TeX 时是 `partial` 并说明这是环境限制。`unable` 仅指连可编辑主文件都不存在。

**合同字段解析**：`deliver.py` 按字段名语义把值绑定到真实产物（`pdf`→构建产物、`manuscript/source/tex`→`source-copy` 主文件、`change*`→`CHANGES.diff`、`source/evidence/map`→证据表、`report/summary`→`REPORT.md`、`check/coverage`→`CHECKLIST.md`、`repro/command`→`REPRODUCE.md`），每个值在 `contract_resolution` 里记录依据。无法由证据支撑时保留 `null` 并列入 `unresolved_contract_fields`——**不编造**。

## 最小 synthetic 示例

见 `examples/walkthrough.md`（含真实命令与产出片段）。快速验证接口：

```bash
python3 resources/latex_build.py --project resources/template --main auto \
  --case resources/case.example.json --task resources/task.example.md \
  --outdir .example-output --no-compile
# {"case_id":"synthetic-latex-positive","compile_status":"skipped","success":false,...}
```

## 自测

```bash
python3 resources/selftest_latex.py          # 37 项：布局/日志/正负向/交付合同
python3 resources/deliver.py selftest        # 合同解析、诚实 null、文档与 diff
python3 resources/harbor_case.py selftest    # inspect/finalize/合同拒绝
python3 resources/benchmark_static.py --out resources   # 9 类静态缺陷矩阵
python3 resources/selftest_latex.py --with-tex          # 有 TeX 时额外跑真实构建
```

自测全部在临时目录中进行，不写回工程、不安装软件；`--with-tex` 才会真实调用 TeX，未调用时如实报 `actual_tex_test=not_run`。实测记录见 `TEST_RESULTS.md`。

## 限制与失败处理

缺类、宏包、字体、参考文献事实或模板信息时，不安装、不补造；保留可编辑结果、真实错误与人工确认项。超时退出码为 `null`，不能伪写为 0。对权限失败、非 UTF-8 源、符号链接、动态宏和模板特有检查保留限制。覆盖常见 article/book 与 bibtex/biber 流程，不保证自定义构建脚本、外部图形生成或 shell-escape。静态检查不是完整宏展开器，动态标签与条件分支需人工判断。
