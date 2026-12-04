---
name: weekly-skill
description: 面向真实 LaTeX 工程的写作、模板适配与编译修复 Skill：Plan 阶段自动识别主文件与所需引擎并给出逐条要求与文件行锚点；Build 阶段安全复制副本、多通道发现 TeX、按文档类选引擎、跨引擎重试、日志驱动最小修复与收敛核验；Finish 阶段生成可读交付报告、逐条需求核验清单、行号级证据表、真实 diff、复现步骤，并据实解析官方输出合同与状态。无 TeX 时诚实降级，绝不伪造 PDF 或日志。
---

# 写作13｜LaTeX 写作与编译

## 目标与优先级

读取 `/input/case.json`、`/input/task.md` 与真实工程，在 `/app/output` 交付**能被别人继续编辑和重编译的工程**。优先级：任务要求与科学事实 > 可编辑完整源码 > 真实编译与最小修复 > 引用/文献/收敛核验 > 结构化证据与报告。

**工具替你做的事**：复制、编译、解析日志、算差异、写报告。**工具不替你做的事**：写作、改写、判断科学性。所以顺序永远是：先出计划 → 再动手写 → 再编译 → 最后交付。

## 第一步：出计划（1 条命令）

```bash
python3 /skills/weekly-skill/resources/deliver.py plan \
  --case /input/case.json --task /input/task.md --project /input/project \
  --out /app/work/TASK_PLAN.md
```

计划里给出：自动识别的主文件（`--main` 省略即 auto，按 `\documentclass`/`\input` 结构判定）、建议引擎与理由、逐条任务要求（R1…Rn，交付时要逐条给证据）、工程结构与章节行锚点。

`--case`/`--task`/`--project` 都可省略：缺省读 `/input/case.json`、`/input/task.md`，并在 `/input` 下自动寻找含 `.tex` 的工程目录（`/input/project`、`/input/paper` 或任意子目录均可）。只有自动发现失败时才需要显式传路径。

**读 `task.md` 原文**，确认计划里的要求与任务一致；不一致以 `task.md` 为准，并在 `deliver.py finish --note` 里说明。若主文件识别错误，用 `--main 相对路径` 显式指定。

## 第二步：安全副本 + 首次真实编译

```bash
python3 /skills/weekly-skill/resources/latex_build.py \
  --project /input/project --main auto \
  --case /input/case.json --task /input/task.md \
  --outdir /app/output --attempt initial
```

- `--main auto` 自动定位根文件；`--engine auto`（默认）按文档类/宏包判定引擎：`ctex`/`xeCJK`/`fontspec`/`unicode-math` → xelatex，`luatexja`/`luacode` → lualatex，否则 pdflatex。任务书显式指定引擎时以任务书为准。
- 首次运行只复制并校验源文件，**编译 `/app/output/source-copy`**，从不修改 `/input`。
- TeX 发现三通道：PATH → 常见 TeXLive/MiKTeX 安装根 → `WEEKLY_LATEX_ENGINE`/`WEEKLY_LATEXMK`/`WEEKLY_BIBER`/`WEEKLY_BIBTEX`；发现结果写入 `result.json.compiler.tex_tool_discovery`。
- 引擎类失败（fontspec/ctex/unicode 等）会**自动换引擎重试一次**，每次尝试记录在 `compiler.engine_attempts`，不是静默回退。
- `latexmk` 优先；因缺 Perl 无法启动时保留该命令为 `superseded` 并转直接引擎。直接流程按 `.bcf`/`.aux` 调 `biber`/`bibtex`，再按 rerun 警告最多四遍。

## 第三步：直接改写 `source-copy`（你的主要工作）

- **逐项完成** `task.md` 的写作、改写、公式、表格、模板必填项、双语或结构化动作。诊断和计划都不是产物。
- 修改用最小编辑：保留原有宏、结构与编号意图；不新增材料外事实；数值、单位、引用键不得擅自改动。
- 保持工程结构可维护：不要把所有内容塞进一行，不要删除可复用的 `.cls`/`.sty`/`.bib`/图片资源。

## 第四步：重建 + 修到收敛

```bash
python3 /skills/weekly-skill/resources/latex_build.py \
  --project /input/project --main auto \
  --case /input/case.json --task /input/task.md \
  --outdir /app/output --rebuild --attempt final
```

`--rebuild` 保留你的编辑，重新编译现有副本。然后读 `result.json` 的 `errors`、`warnings`、`static_issues`、`compiler.analysis_log`：

- 从**最早的根因**修，级联错误不要逐条盲改；改完立即重编译。
- 未定义命令：查拼写/宏包，不编空宏掩盖；缺文件：查相对路径；缺类/宏包/字体：**不安装**，保留日志并标限制。
- 数学/环境/表格：修真实定界符与列对齐，不用缩放或裁切掩盖溢出。
- 引用：重复标签连同引用一起改；缺失文献只用材料中已有条目，不编造。
- 仍需迭代就用新 attempt（`repair2`、`repair3`…）；不要重跑首次复制来"修复"。

## 第五步：交付（1 条命令，必须执行）

```bash
python3 /skills/weekly-skill/resources/deliver.py finish \
  --case /input/case.json --task /input/task.md \
  --output-dir /app/output --project /input/project
```

它根据**真实证据**生成并在 `result.json` 里登记：

| 文件 | 内容 |
|---|---|
| `REPORT.md` | 交付物清单、编译实录（引擎版本/命令/退出码/遍数/收敛/PDF 页数）、逐条需求对照、改动与守恒、引用核验、交付条件自检、限制 |
| `CHECKLIST.md` | 每条需求的状态（`verified`/`delivered`/`manual`/`blocked`）与证据来源 |
| `EVIDENCE.md` | 章节锚点、每个 `\label`/`\ref`/`\cite` 的文件与行号、bib 条目位置 |
| `REPRODUCE.md` | 实际执行的命令、引擎与版本、复核方法 |
| `CHANGES.diff` | 原工程与交付稿的 unified diff |

同时把 `output_contract` 的每个字段绑定到真实产物（`pdf` 只在真有 PDF 且签名有效时绑定），并写 `contract_resolution` 说明每个值的依据。字段无法由证据支撑时保留 `null` 并列入 `unresolved_contract_fields`——**不允许编造**。

## 状态判定（不要手改 `status`）

`deliver.py finish` 按检查项判定，明细写进 `result.json.checks`：

- `complete`：可编辑主文件存在、真实编译 `success`、PDF 签名有效、已收敛、最终日志无 TeX 错误、静态检查无 error 级问题、交叉引用与文献全部解析、合同字段全部落实、确有源码改动。
- `partial`：以上任一项不满足，`status_reason` 列出未通过项。环境无 TeX 时是 `partial` 而非失败——源码与静态核验照常交付。
- `unable`：连可编辑主文件都不存在。

`success` 只表示构建真实性，不得手改为 `true`。**严禁伪造 PDF、日志、版本或编译成功**。无 TeX 时 `compile_status="unavailable"`、`pdf=null`、`success=false`；显式 `--no-compile` 只能是 `skipped`。

若 `deliver.py` 不可用（极少见），手工至少写入：`REPORT.md`（任务逐项对照）与 `result.json`（`status`/`status_reason`/`changes`/`sources`/`uncertainty`/合同字段），并保留 `source-copy/`、`logs/`、`latex-map.json`。

## 时间与预算纪律

一次 `plan` + 一次 `initial` + 一次 `final` + 一次 `finish` 足够走完全程。不要把预算花在反复试探环境或重跑首次复制上：**先产出可交付版本，再打磨**。每轮重建都保留 `attempts/<attempt>/` 证据，出错也有据可查。

## 边界

静态检查不是完整宏展开器，动态标签、条件分支、未使用文件需人工判断。`resources/template`、`case.example.json`、`task.example.md`、`fixtures/synthetic_tex_log.txt` 全是 **synthetic**，只用于接口演示与自测，不是案例答案。覆盖常见 article/book 与 bibtex/biber 流程，不保证自定义构建脚本、外部图形生成或 shell-escape；这些按任务记为未验证或部分完成。
